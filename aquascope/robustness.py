"""Would another analyst reach the same verdict?

The method registry already lists the defensible alternatives. This module
re-runs a headline claim across those forks, with a run cap and a time budget,
and grades the claim **holds**, **shifts** or **flips**. Forks come from
:data:`aquascope.methods.FORKS`. Numbers come from the same fitters the rest of
the package uses. No model is in the loop.

This is the first slice of #786: frequency analysis and Mann-Kendall trend,
callable from Python, the workbench and ``aquascope robustness``.
"""

from __future__ import annotations

import math
import time
from typing import Any

import numpy as np
import pandas as pd

from aquascope.methods import FORKS, MethodFork

__all__ = [
    "DEFAULT_MAX_RUNS",
    "DEFAULT_TIME_BUDGET_S",
    "HOLD_REL",
    "TREND_SLOPE_REL",
    "assess_frequency",
    "assess_trend",
    "caveats",
    "grade_return_level",
    "grade_trend",
]

#: Alternative runs per claim, not counting the baseline.
DEFAULT_MAX_RUNS = 8
#: Wall-clock budget for the alternative runs of one claim, in seconds.
DEFAULT_TIME_BUDGET_S = 15.0
#: A return level that stays within this relative change holds.
HOLD_REL = 0.10
#: A trend whose Sen slope moves by more than this relative change shifts.
TREND_SLOPE_REL = 0.25
#: Same floor the Study Desk uses for a post-change flood fit.
MIN_POST_YEARS = 10
ESTIMATORS = ("gev_lmoments", "lp3", "gev_bootstrap")
ESTIMATOR_LABELS = {
    "gev_lmoments": "GEV (L-moments)",
    "lp3": "Log-Pearson III",
    "gev_bootstrap": "GEV (maximum likelihood)",
}


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _annual_peaks(series: pd.Series) -> pd.Series:
    """Annual maxima. A series already at one value per year is left as it is."""
    clean = series.dropna().astype(float)
    if not isinstance(clean.index, pd.DatetimeIndex):
        raise ValueError("Flood frequency needs a dated series.")
    per_year = clean.groupby(clean.index.year).size()
    if len(per_year) and float(per_year.median()) <= 1.5:
        peaks = clean.copy()
        peaks.index = pd.to_datetime([f"{int(y)}-01-01" for y in peaks.index.year])
        return peaks[~peaks.index.duplicated(keep="last")].sort_index()
    from aquascope.hydrology.flood_frequency import _extract_annual_max

    return _extract_annual_max(clean)


def _annual_means(series: pd.Series) -> pd.Series:
    """Annual means for a trend test. An annual series is left as it is."""
    clean = series.dropna().astype(float)
    if not isinstance(clean.index, pd.DatetimeIndex):
        raise ValueError("A trend test needs a dated series.")
    per_year = clean.groupby(clean.index.year).size()
    if len(per_year) and float(per_year.median()) <= 1.5:
        annual = clean.copy()
        annual.index = pd.to_datetime([f"{int(y)}-01-01" for y in annual.index.year])
        return annual[~annual.index.duplicated(keep="last")].sort_index()
    return clean.resample("YS").mean().dropna()


def _pettitt(values: np.ndarray, years: list[int]) -> dict[str, Any]:
    from aquascope.advanced import _pettitt as pettitt

    if len(values) < 10:
        return {"significant": False, "change_year": None, "p_value": None, "n_years": int(len(values))}
    t, _k, p_value = pettitt(values)
    change_year = years[t + 1] if t + 1 < len(years) else None
    return {
        "test": "Pettitt",
        "significant": bool(p_value < 0.05),
        "change_year": change_year,
        "p_value": float(p_value),
        "n_years": int(len(values)),
    }


def _fit_return_level(peaks: pd.Series, return_period: float, estimator: str) -> float:
    from aquascope.hydrology.flood_frequency import fit_gev, fit_gev_lmoments, fit_lp3

    rp = int(return_period) if float(return_period).is_integer() else float(return_period)
    if estimator == "gev_lmoments":
        fitted = fit_gev_lmoments(peaks, return_periods=[rp])
    elif estimator == "lp3":
        fitted = fit_lp3(peaks, return_periods=[rp])
    elif estimator == "gev_bootstrap":
        fitted = fit_gev(peaks, return_periods=[rp], ci_level=None)
    else:
        raise ValueError(f"Unknown estimator {estimator!r}; choose from {list(ESTIMATORS)}")
    value = _finite(fitted.return_periods[rp])
    if value is None:
        raise ValueError(f"{estimator} returned a non-finite return level")
    return value


def _trend_fit(annual: pd.Series, method: str = "original", alpha: float = 0.05) -> dict[str, Any]:
    from aquascope.analysis.trends import mann_kendall, sens_slope

    mk = mann_kendall(annual.values, alpha=alpha, method=method)
    slope = sens_slope(annual.values, years=annual.index.year)
    return {
        "method": method,
        "trend": str(mk.trend),
        "significant": bool(mk.h),
        "p_value": float(mk.p_value),
        "slope": float(slope.slope),
        "n_years": int(mk.n_samples),
        "alpha": float(alpha),
    }


def _hamed_rao_available() -> bool:
    try:
        import pymannkendall  # noqa: F401
    except ImportError:
        return False
    return True


def grade_return_level(
    baseline: float,
    alternatives: list[dict[str, Any]],
    *,
    threshold: float | None = None,
    hold_rel: float = HOLD_REL,
) -> dict[str, Any]:
    """Grade a return-level claim from the finished alternative runs.

    **holds** when every finished alternative stays within ``hold_rel`` of the
    baseline. **shifts** when the size moves by more than that. **flips** when a
    ``threshold`` is given and an alternative lands on the other side of it.
    Without a threshold a return level has no verdict to reverse, so the grade
    stops at shifts.
    """
    finished = [row for row in alternatives if row.get("ok") and _finite(row.get("value")) is not None]
    run_ids = [str(row["id"]) for row in finished]
    if not finished:
        return {"grade": None, "reason": "no alternative finished", "run_ids": run_ids, "max_rel_change": None}
    rels = [abs(float(row["value"]) - baseline) / abs(baseline) for row in finished] if baseline else []
    max_rel = max(rels) if rels else None
    if threshold is not None:
        base_above = baseline >= threshold
        crossed = [row for row in finished if (float(row["value"]) >= threshold) != base_above]
        if crossed:
            return {
                "grade": "flips",
                "reason": "an alternative lands on the other side of the stated threshold",
                "run_ids": run_ids,
                "max_rel_change": max_rel,
            }
    if max_rel is not None and max_rel > hold_rel:
        return {
            "grade": "shifts",
            "reason": f"an alternative moves the return level by more than {hold_rel:.0%}",
            "run_ids": run_ids,
            "max_rel_change": max_rel,
        }
    return {
        "grade": "holds",
        "reason": f"every finished alternative stays within {hold_rel:.0%} of the baseline",
        "run_ids": run_ids,
        "max_rel_change": max_rel,
    }


def grade_trend(
    baseline: dict[str, Any],
    alternatives: list[dict[str, Any]],
    *,
    slope_rel: float = TREND_SLOPE_REL,
) -> dict[str, Any]:
    """Grade a trend claim.

    **flips** when an alternative changes significance, or changes the direction
    of a significant trend. **shifts** when the verdict holds and Sen's slope
    moves by more than ``slope_rel``. **holds** otherwise.
    """
    finished = [row for row in alternatives if row.get("ok")]
    run_ids = [str(row["id"]) for row in finished]
    if not finished:
        return {"grade": None, "reason": "no alternative finished", "run_ids": run_ids}
    flipped = []
    for row in finished:
        if bool(row.get("significant")) != bool(baseline.get("significant")):
            flipped.append(row)
        elif baseline.get("significant") and row.get("significant") and row.get("trend") != baseline.get("trend"):
            flipped.append(row)
    if flipped:
        return {
            "grade": "flips",
            "reason": "an alternative changes whether the trend is significant, or its direction",
            "run_ids": run_ids,
        }
    base_slope = _finite(baseline.get("slope")) or 0.0
    shifted = []
    for row in finished:
        slope = _finite(row.get("slope"))
        if slope is None:
            continue
        scale = max(abs(base_slope), 1e-12)
        if abs(slope - base_slope) / scale > slope_rel:
            shifted.append(row)
    if shifted:
        return {
            "grade": "shifts",
            "reason": f"the verdict holds and Sen's slope moves by more than {slope_rel:.0%}",
            "run_ids": run_ids,
        }
    return {
        "grade": "holds",
        "reason": "every finished alternative keeps the same trend verdict and a similar slope",
        "run_ids": run_ids,
    }


def _skip(fork: MethodFork, reason: str) -> dict[str, Any]:
    return {
        "id": fork.id,
        "fork": fork.id,
        "label": fork.label,
        "axis": fork.axis,
        "alternative": fork.alternative,
        "ok": False,
        "skipped": True,
        "reason": reason,
    }


def _budget_stop(started: float, time_budget_s: float, ran: int, max_runs: int) -> str | None:
    if ran >= max_runs:
        return "run_cap"
    if time.monotonic() - started >= time_budget_s:
        return "time_budget"
    return None


def assess_frequency(
    series: pd.Series,
    *,
    return_period: float = 100.0,
    estimator: str = "gev_lmoments",
    threshold: float | None = None,
    max_runs: int = DEFAULT_MAX_RUNS,
    time_budget_s: float = DEFAULT_TIME_BUDGET_S,
) -> dict[str, Any]:
    """Re-run a return-level claim across the registry forks and grade it."""
    if estimator not in ESTIMATORS:
        raise ValueError(f"Unknown estimator {estimator!r}; choose from {list(ESTIMATORS)}")
    peaks = _annual_peaks(series)
    if len(peaks) < MIN_POST_YEARS:
        raise ValueError(f"Flood frequency needs at least {MIN_POST_YEARS} annual peaks; this series has {len(peaks)}.")
    years = [int(y) for y in peaks.index.year]
    change = _pettitt(peaks.to_numpy(dtype=float), years)
    baseline_value = _fit_return_level(peaks, return_period, estimator)
    baseline = {
        "id": "baseline",
        "estimator": estimator,
        "label": ESTIMATOR_LABELS[estimator],
        "value": baseline_value,
        "n_years": int(len(peaks)),
        "return_period": float(return_period),
        "ok": True,
    }
    started = time.monotonic()
    ran = 0
    stopped = None
    runs: list[dict[str, Any]] = []
    for fork in FORKS:
        if fork.claim != "return_level":
            continue
        if fork.axis == "estimator" and fork.alternative == estimator:
            continue
        stop = _budget_stop(started, time_budget_s, ran, max_runs)
        if stop:
            stopped = stop
            runs.append(_skip(fork, f"stopped at the {stop.replace('_', ' ')}"))
            continue
        if "pettitt_significant" in fork.requires:
            if not change.get("significant") or change.get("change_year") is None:
                runs.append(_skip(fork, "Pettitt's test found no significant change in the annual peaks"))
                continue
            post = peaks[peaks.index.year >= int(change["change_year"])]
            if estimator == "lp3":
                post = post[post > 0]
            if len(post) < MIN_POST_YEARS:
                runs.append(
                    _skip(fork, f"only {len(post)} annual peaks after the change year; {MIN_POST_YEARS} needed")
                )
                continue
            ran += 1
            try:
                value = _fit_return_level(post, return_period, estimator)
            except Exception as exc:  # noqa: BLE001 - a fork that cannot be fitted is recorded, not raised
                runs.append({**_skip(fork, str(exc)), "skipped": False})
                continue
            runs.append(
                {
                    "id": fork.id,
                    "fork": fork.id,
                    "label": fork.label,
                    "axis": fork.axis,
                    "alternative": fork.alternative,
                    "ok": True,
                    "skipped": False,
                    "value": value,
                    "n_years": int(len(post)),
                    "estimator": estimator,
                    "change_year": int(change["change_year"]),
                    "change_pct": (value - baseline_value) / baseline_value * 100 if baseline_value else None,
                }
            )
            continue
        ran += 1
        try:
            value = _fit_return_level(peaks, return_period, fork.alternative)
        except Exception as exc:  # noqa: BLE001
            runs.append({**_skip(fork, str(exc)), "skipped": False})
            continue
        runs.append(
            {
                "id": fork.id,
                "fork": fork.id,
                "label": fork.label,
                "axis": fork.axis,
                "alternative": fork.alternative,
                "ok": True,
                "skipped": False,
                "value": value,
                "n_years": int(len(peaks)),
                "estimator": fork.alternative,
                "change_pct": (value - baseline_value) / baseline_value * 100 if baseline_value else None,
            }
        )
    graded = grade_return_level(baseline_value, runs, threshold=threshold)
    return {
        "claim": "return_level",
        "method": "at_site_flood_frequency",
        "baseline": baseline,
        "change_point": change,
        "runs": runs,
        "grade": graded["grade"],
        "reason": graded["reason"],
        "run_ids": graded["run_ids"],
        "max_rel_change": graded.get("max_rel_change"),
        "threshold": threshold,
        "cap": {
            "max_runs": int(max_runs),
            "time_budget_s": float(time_budget_s),
            "ran": ran,
            "stopped": stopped,
        },
    }


def assess_trend(
    series: pd.Series,
    *,
    alpha: float = 0.05,
    max_runs: int = DEFAULT_MAX_RUNS,
    time_budget_s: float = DEFAULT_TIME_BUDGET_S,
) -> dict[str, Any]:
    """Re-run a Mann-Kendall trend claim across the registry forks and grade it."""
    annual = _annual_means(series)
    if len(annual) < 8:
        raise ValueError(f"A trend test needs at least 8 annual values; this series has {len(annual)}.")
    years = [int(y) for y in annual.index.year]
    change = _pettitt(annual.to_numpy(dtype=float), years)
    baseline_fit = _trend_fit(annual, method="original", alpha=alpha)
    baseline = {"id": "baseline", **baseline_fit, "ok": True}
    started = time.monotonic()
    ran = 0
    stopped = None
    runs: list[dict[str, Any]] = []
    for fork in FORKS:
        if fork.claim != "trend":
            continue
        stop = _budget_stop(started, time_budget_s, ran, max_runs)
        if stop:
            stopped = stop
            runs.append(_skip(fork, f"stopped at the {stop.replace('_', ' ')}"))
            continue
        if "hamed_rao_available" in fork.requires and not _hamed_rao_available():
            runs.append(_skip(fork, "Hamed-Rao needs pymannkendall, which is not installed"))
            continue
        sample = annual
        extra: dict[str, Any] = {}
        if "pettitt_significant" in fork.requires:
            if not change.get("significant") or change.get("change_year") is None:
                runs.append(_skip(fork, "Pettitt's test found no significant change in the annual series"))
                continue
            sample = annual[annual.index.year >= int(change["change_year"])]
            if len(sample) < 8:
                runs.append(_skip(fork, f"only {len(sample)} annual values after the change year; 8 needed"))
                continue
            extra["change_year"] = int(change["change_year"])
        ran += 1
        method = fork.alternative if fork.axis == "mk_variant" else "original"
        try:
            fitted = _trend_fit(sample, method=method, alpha=alpha)
        except Exception as exc:  # noqa: BLE001
            runs.append({**_skip(fork, str(exc)), "skipped": False})
            continue
        runs.append(
            {
                "id": fork.id,
                "fork": fork.id,
                "label": fork.label,
                "axis": fork.axis,
                "alternative": fork.alternative,
                "ok": True,
                "skipped": False,
                **fitted,
                **extra,
            }
        )
    graded = grade_trend(baseline, runs)
    return {
        "claim": "trend",
        "method": "trend_mann_kendall",
        "baseline": baseline,
        "change_point": change,
        "runs": runs,
        "grade": graded["grade"],
        "reason": graded["reason"],
        "run_ids": graded["run_ids"],
        "cap": {
            "max_runs": int(max_runs),
            "time_budget_s": float(time_budget_s),
            "ran": ran,
            "stopped": stopped,
        },
    }


def caveats(result: dict[str, Any]) -> list[str]:
    """Sentences a report can quote when a claim flips. Empty when nothing flipped."""
    if result.get("grade") != "flips":
        return []
    claim = "return level" if result.get("claim") == "return_level" else "trend"
    ids = ", ".join(result.get("run_ids") or [])
    return [f"The {claim} claim flips under {ids}: {result.get('reason')}."]
