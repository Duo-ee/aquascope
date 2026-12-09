"""Offline, chronological GR-family comparison on user-supplied daily observations.

This is an exploratory basin case, not an assertion that any model is superior.
No observations are downloaded or redistributed by this harness.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
from pathlib import Path

import numpy as np
import pandas as pd
import scipy

from aquascope.analysis import metrics
from aquascope.models.cemaneige import CemaNeige
from aquascope.models.rainfall_runoff import (
    GR4J,
    GR4J_PARAM_BOUNDS,
    GR5J,
    GR5J_PARAM_BOUNDS,
    GR6J,
    GR6J_PARAM_BOUNDS,
    calibrate,
)

# Keep this experiment independent of the Workbench/advanced integration.
GR_MODEL_CLASSES = {"gr4j": GR4J, "gr5j": GR5J, "gr6j": GR6J}
GR_MODEL_PARAM_BOUNDS = {"gr4j": GR4J_PARAM_BOUNDS, "gr5j": GR5J_PARAM_BOUNDS, "gr6j": GR6J_PARAM_BOUNDS}


def _number(value: float | np.floating) -> float | None:
    return float(value) if np.isfinite(value) else None


def _scores(observed: pd.Series, simulated: pd.Series, low_flow_threshold: float) -> dict:
    obs = observed.to_numpy(dtype=float, na_value=np.nan)
    sim = simulated.to_numpy(dtype=float)
    paired = np.isfinite(obs) & np.isfinite(sim)
    obs, sim = obs[paired], sim[paired]
    low = obs <= low_flow_threshold
    with np.errstate(divide="ignore", invalid="ignore"):
        scores: dict = {
            name: _number(fn(obs, sim))
            for name, fn in (
                ("nse", metrics.nse),
                ("kge", metrics.kge),
                ("log_nse", metrics.log_nse),
                ("pbias_percent", metrics.pbias),
            )
        }
    if len(obs) < 2 or (obs == obs[0]).all():
        # Avoid tiny floating-point variance manufacturing a finite NSE/KGE
        # for a mathematically constant (including constant log) record.
        scores.update(nse=None, kge=None, log_nse=None)
    elif np.unique(np.log(obs + 1e-6)).size < 2:
        scores["log_nse"] = None
    scores["paired_days"] = len(obs)
    scores["missing_observation_days"] = len(observed) - len(obs)
    dates = observed.index[paired]
    scores["first_observed_day"] = str(dates[0].date()) if len(dates) else None
    scores["last_observed_day"] = str(dates[-1].date()) if len(dates) else None
    scores["low_flow"] = {
        "days": int(low.sum()),
        "observed_mean_mm_day": _number(np.mean(obs[low])) if low.any() else None,
        "simulated_mean_mm_day": _number(np.mean(sim[low])) if low.any() else None,
        "mae_mm_day": _number(np.mean(np.abs(sim[low] - obs[low]))) if low.any() else None,
        "bias_mm_day": _number(np.mean(sim[low] - obs[low])) if low.any() else None,
    }
    return scores


def run_comparison(
    frame: pd.DataFrame,
    *,
    split_date: str,
    warmup_days: int = 365,
    maxiter: int = 2,
    seed: int = 42,
    snow_bands: list[float] | None = None,
    forcing_elevation: float = 0.0,
) -> dict:
    """Fit before *split_date*, replay continuous forcing, score both periods.

    ``frame`` needs consecutive daily dates and P/E/Qmm (mm/day), plus T
    (degrees C) when equal-area CemaNeige elevation bands are supplied.
    Missing Qmm is allowed; missing forcing and negative discharge are rejected.
    The training-only 20th non-exceedance percentile defines low-flow days in
    both periods. Missing/constant score domains return null metrics.
    """
    index = frame.index
    if (
        not isinstance(index, pd.DatetimeIndex)
        or len(index) < 3
        or index.hasnans
        or index.tz is not None
        or not index.equals(pd.date_range(index[0].normalize(), periods=len(index), freq="D"))
    ):
        raise ValueError("Use consecutive daily dates without a timezone, gaps or duplicates.")
    required = ["P", "E", "Qmm"] + (["T"] if snow_bands is not None else [])
    if missing := set(required) - set(frame.columns):
        raise ValueError(f"Missing daily columns: {sorted(missing)}")
    if not frame.columns.is_unique:
        raise ValueError("Daily columns must be unique.")
    data = frame[required].apply(pd.to_numeric, errors="raise").astype(float)
    for column in ["P", "E"] + (["T"] if snow_bands is not None else []):
        values = data[column].to_numpy()
        if not np.isfinite(values).all() or (column != "T" and (values < 0).any()):
            raise ValueError("Forcing must be finite; precipitation and PET must be non-negative.")
    observations = data["Qmm"].to_numpy()
    if np.isinf(observations).any() or (observations < 0).any():
        raise ValueError("Observed runoff must be non-negative, with NaN allowed for missing days.")
    split = pd.Timestamp(split_date)
    if split.tz is not None or split not in index:
        raise ValueError("The split date must be present in the daily record.")
    training = data.loc[index < split]
    if (
        isinstance(warmup_days, bool)
        or not isinstance(warmup_days, int)
        or not 0 <= warmup_days < len(training)
        or isinstance(maxiter, bool)
        or not isinstance(maxiter, int)
        or maxiter < 1
    ):
        raise ValueError("Warm-up must leave training data, and maxiter must be a positive integer.")
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**32:
        raise ValueError("Seed must be an integer in [0, 2**32), not a boolean.")
    evaluation = training["Qmm"].iloc[warmup_days:].dropna()
    if len(evaluation) < 2 or evaluation.nunique() < 2:
        raise ValueError("Calibration requires at least two nonconstant observations after warm-up.")
    if np.unique(np.log(evaluation.to_numpy() + 1e-6)).size < 2:
        raise ValueError("Calibration requires variable log-transformed observations.")
    threshold = float(evaluation.quantile(0.2))
    snow_options = {"band_elevations": snow_bands, "forcing_elevation": forcing_elevation}
    snow_train = CemaNeige(training["P"], training["T"], **snow_options) if snow_bands is not None else None
    snow_full = (
        CemaNeige(data["P"], data["T"], mean_annual_snowfall=snow_train.mean_annual_snowfall, **snow_options)
        if snow_train is not None
        else None
    )
    models = {}
    for name, model_class in GR_MODEL_CLASSES.items():
        fit = calibrate(
            training["P"] if snow_train is None else snow_train,
            training["E"],
            training["Qmm"],
            objective="log_nse",
            warmup_days=warmup_days,
            maxiter=maxiter,
            seed=seed,
            model=name,
        )
        if not np.isfinite(fit.objective_value):
            raise ValueError(f"{name} calibration did not return a usable objective score.")
        liquid = (
            data["P"] if snow_full is None else snow_full.simulate(ctg=fit.params["CTG"], kf=fit.params["Kf"]).liquid
        )
        model = model_class(*(fit.params[key] for key in GR_MODEL_PARAM_BOUNDS[name]))
        simulated = model.simulate(liquid, data["E"]).streamflow
        if not np.isfinite(simulated).all() or (simulated < 0).any():
            raise ValueError(f"{name} produced invalid runoff; no incomplete comparison was written.")
        train_index = training.index[warmup_days:]
        holdout_index = data.index[data.index >= split]
        bounds = dict(GR_MODEL_PARAM_BOUNDS[name])
        if snow_train is not None:
            bounds.update({"CTG": (0.0, 1.0), "Kf": (0.0, 10.0)})
        training_scores = _scores(data.loc[train_index, "Qmm"], simulated.loc[train_index], threshold)
        if training_scores["log_nse"] is None:
            raise ValueError(f"{name} calibration did not return a usable log_nse score.")
        models[name] = {
            "params": fit.params,
            "physical_search_bounds": bounds,
            "search_coordinates": "physical" if name == "gr4j" else "airGR 1.7.9 transformed GR coordinates",
            "completed_generations": fit.n_iterations,
            "training": training_scores,
            "holdout": _scores(data.loc[holdout_index, "Qmm"], simulated.loc[holdout_index], threshold),
        }
    return {
        "schema_version": 1,
        "units": {"P": "mm/day", "E": "mm/day", "Qmm": "mm/day", "T": "degrees C"},
        "versions": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "scipy": scipy.__version__,
        },
        "protocol": {
            "forcing_start": str(index[0].date()),
            "forcing_end": str(index[-1].date()),
            "training_score_start": str(training.index[warmup_days].date()),
            "training_end": str(training.index[-1].date()),
            "holdout_start": str(split.date()),
            "warmup_days": warmup_days,
            "objective": "log_nse",
            "log_epsilon_mm_day": 1e-6,
            "seed": seed,
            "max_generations": maxiter,
            "polish": True,
            "low_flow_definition": "Qmm <= training post-warm-up 20th non-exceedance percentile",
            "low_flow_threshold_mm_day": threshold,
            "state_protocol": "Replay all forcing from initial stores; no holdout discharge enters calibration.",
            "snow": None
            if snow_train is None
            else {
                **snow_options,
                "lapse_rate_degC_per_km": 6.5,
                "precip_gradient_per_m": 0.0004,
                "mean_annual_snowfall_training_mm": snow_train.mean_annual_snowfall,
            },
            "limitations": [
                "Single basin and seed; exploratory case, not evidence of general model superiority.",
                "Default model search ranges and optimizer population sizes differ; "
                "equal generations are not equal evaluations.",
                "Default initial GR stores differ; continuous forcing and warm-up reduce, "
                "but do not quantify, this sensitivity.",
                "No snow module unless explicitly supplied; cold catchments require appropriate snow forcing.",
            ],
        },
        "models": models,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="Daily CSV: date,P,E,Qmm[,T]. Fluxes mm/day.")
    parser.add_argument("--source", required=True, help="Dataset citation, version and source URL.")
    parser.add_argument("--split-date", required=True, help="First held-out day (YYYY-MM-DD).")
    parser.add_argument("--start-date", help="Optional first forcing day, before warm-up.")
    parser.add_argument("--end-date", help="Optional last forcing day, inclusive.")
    parser.add_argument("--warmup-days", type=int, default=365)
    parser.add_argument("--maxiter", type=int, default=2)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--snow-bands", type=float, nargs="+", help="Equal-area elevation-band medians (m).")
    parser.add_argument(
        "--forcing-elevation",
        type=float,
        default=0.0,
        help="Reference elevation for snow forcing (m).",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.input.resolve() == args.output.resolve():
        parser.error("Output must differ from the original observation CSV.")
    raw = args.input.read_bytes()
    frame = pd.read_csv(args.input, parse_dates=["date"], index_col="date")
    frame = frame.loc[args.start_date : args.end_date]
    result = run_comparison(
        frame,
        split_date=args.split_date,
        warmup_days=args.warmup_days,
        maxiter=args.maxiter,
        seed=args.seed,
        snow_bands=args.snow_bands,
        forcing_elevation=args.forcing_elevation,
    )
    result["input"] = {"citation": args.source, "csv_sha256": hashlib.sha256(raw).hexdigest()}
    root = Path(__file__).resolve().parent.parent
    result["implementation_sha256"] = {
        relative: hashlib.sha256((root / relative).read_bytes()).hexdigest()
        for relative in (
            "benchmarks/gr_family_low_flow.py",
            "aquascope/models/rainfall_runoff.py",
            "aquascope/models/cemaneige.py",
            "aquascope/analysis/metrics.py",
        )
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
