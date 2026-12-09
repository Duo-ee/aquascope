"""Chronological separation, continuous state and low-flow scoring stay independent."""

import json
import sys

import numpy as np
import pandas as pd
import pytest

from aquascope.models.cemaneige import CemaNeige
from aquascope.models.rainfall_runoff import CalibrationResult
from aquascope.models.rainfall_runoff import calibrate as real_calibrate
from benchmarks import gr_family_low_flow as benchmark

GR_MODEL_CLASSES = benchmark.GR_MODEL_CLASSES

PARAMS = {
    "gr4j": {"X1": 250.0, "X2": 0.5, "X3": 75.0, "X4": 2.0},
    "gr5j": {"X1": 250.0, "X2": 0.6, "X3": 75.0, "X4": 2.0, "X5": 0.3},
    "gr6j": {"X1": 250.0, "X2": 0.6, "X3": 75.0, "X4": 2.0, "X5": 0.3, "X6": 4.0},
}


def _model(name):
    return GR_MODEL_CLASSES[name](**{key.lower(): value for key, value in PARAMS[name].items()})


def _frame(days=60):
    dates = pd.date_range("2020-01-01", periods=days, freq="D")
    return pd.DataFrame(
        {
            "P": np.resize([20.0, 5.0, 0.0, 0.0, 10.0], days),
            "E": np.full(days, 1.0),
            "Qmm": np.linspace(1.0, 20.0, days),
        },
        index=dates,
    )


def _stub_calibration(monkeypatch):
    calls = []

    def fit(precip, pet, observed, *, model, **options):
        calls.append((model, precip.index.copy(), pet.copy(), observed.copy(), dict(options)))
        params = dict(PARAMS[model])
        if isinstance(precip, CemaNeige):
            params.update(CTG=0.4, Kf=3.0)
        return CalibrationResult(
            params, 0.0, options["objective"], 0, pd.Series(0.0, index=observed.index, name="streamflow")
        )

    monkeypatch.setattr(benchmark, "calibrate", fit)
    return calls


def _real_fixed_calibration(monkeypatch):
    def fit(precip, pet, observed, *, model, **options):
        params = dict(PARAMS[model])
        if isinstance(precip, CemaNeige):
            params.update(CTG=0.4, Kf=3.0)
        return real_calibrate(
            precip,
            pet,
            observed,
            model=model,
            param_bounds={key: (value, value) for key, value in params.items()},
            **options,
        )

    monkeypatch.setattr(benchmark, "calibrate", fit)


def test_holdout_observations_never_enter_any_calibration(monkeypatch):
    calls = _stub_calibration(monkeypatch)
    frame = _frame()
    split = frame.index[40]
    original = benchmark.run_comparison(frame, split_date=str(split.date()), warmup_days=5, maxiter=1)
    first_calls = list(calls)
    calls.clear()
    changed = frame.copy()
    changed.loc[split:, "Qmm"] = changed.loc[split:, "Qmm"] * 20 + 100
    modified = benchmark.run_comparison(changed, split_date=str(split.date()), warmup_days=5, maxiter=1)

    assert len(first_calls) == len(calls) == 3
    for before, after in zip(first_calls, calls, strict=True):
        name, dates, pet, observed, options = before
        assert dates.equals(frame.index[:40]) and (dates < split).all()
        assert pet.index.equals(dates) and observed.index.equals(dates)
        pd.testing.assert_series_equal(observed, frame["Qmm"].iloc[:40])
        assert after[0] == name and after[1].equals(dates)
        pd.testing.assert_series_equal(after[2], pet)
        pd.testing.assert_series_equal(after[3], observed)
        assert after[4] == options
        assert original["models"][name]["params"] == modified["models"][name]["params"]
        assert original["models"][name]["holdout"]["nse"] != modified["models"][name]["holdout"]["nse"]
    assert original["protocol"]["low_flow_threshold_mm_day"] == modified["protocol"]["low_flow_threshold_mm_day"]


@pytest.mark.parametrize("name", ["gr4j", "gr5j", "gr6j"])
def test_real_fixed_model_replays_states_across_the_split(monkeypatch, name):
    _real_fixed_calibration(monkeypatch)
    frame = _frame(days=110)
    split = frame.index[45]
    frame.loc[split:, "P"] = 0.0
    frame.iloc[42:45, frame.columns.get_loc("P")] = [100.0, 120.0, 60.0]
    continuous = _model(name).simulate(frame["P"], frame["E"]).streamflow
    frame["Qmm"] = continuous

    result = benchmark.run_comparison(frame, split_date=str(split.date()), warmup_days=8, maxiter=1)

    fitted = result["models"][name]
    assert fitted["params"] == PARAMS[name]
    assert fitted["holdout"]["paired_days"] == 65
    assert fitted["holdout"]["nse"] == pytest.approx(1.0, abs=1e-12)
    assert fitted["holdout"]["log_nse"] == pytest.approx(1.0, abs=1e-12)
    restarted = _model(name).simulate(frame.loc[split:, "P"], frame.loc[split:, "E"]).streamflow
    # A reset at the boundary would lose the stores filled by the late training storms.
    assert not np.allclose(restarted, continuous.loc[split:])
    json.dumps(result, allow_nan=False)


def test_low_flow_threshold_is_training_post_warmup_nonexceedance_quantile(monkeypatch):
    _stub_calibration(monkeypatch)
    frame = _frame()
    split = frame.index[45]
    frame["Qmm"] = (
        [1000.0] * 5 + list(np.arange(1.0, 41.0)) + [0, 2, 8, 9, np.nan, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110]
    )
    expected_threshold = 8.8

    result = benchmark.run_comparison(frame, split_date=str(split.date()), warmup_days=5, maxiter=1)

    assert result["protocol"]["low_flow_threshold_mm_day"] == pytest.approx(expected_threshold)
    assert result["protocol"]["training_score_start"] == str(frame.index[5].date())
    assert result["protocol"]["training_end"] == str(frame.index[44].date())
    assert result["protocol"]["holdout_start"] == str(split.date())
    low_dates = frame.loc[split:, "Qmm"].le(expected_threshold)
    observed = frame.loc[split:, "Qmm"][low_dates].to_numpy()
    assert list(observed) == [0, 2, 8]
    for name in PARAMS:
        full = _model(name).simulate(frame["P"], frame["E"]).streamflow
        simulated = full.loc[split:][low_dates].to_numpy()
        score = result["models"][name]["holdout"]
        assert score["paired_days"] == 14 and score["missing_observation_days"] == 1
        low = score["low_flow"]
        assert low["days"] == 3
        assert low["observed_mean_mm_day"] == pytest.approx(np.mean(observed))
        assert low["simulated_mean_mm_day"] == pytest.approx(np.mean(simulated))
        assert low["mae_mm_day"] == pytest.approx(np.mean(np.abs(simulated - observed)))
        assert low["bias_mm_day"] == pytest.approx(np.mean(simulated - observed))
    json.dumps(result, allow_nan=False)


def test_snow_replay_uses_the_training_only_snow_climate(monkeypatch):
    _real_fixed_calibration(monkeypatch)
    frame = _frame()
    split = frame.index[40]
    frame["T"] = np.resize([-8.0, -4.0, 1.0, 6.0], len(frame))
    frame.loc[split:, "P"] = 75.0
    frame.loc[split:, "T"] = -10.0
    bands = [500.0, 1500.0]
    expected = CemaNeige(
        frame.loc[frame.index < split, "P"],
        frame.loc[frame.index < split, "T"],
        band_elevations=bands,
        forcing_elevation=1000.0,
    ).mean_annual_snowfall
    contaminated = CemaNeige(
        frame["P"], frame["T"], band_elevations=bands, forcing_elevation=1000.0
    ).mean_annual_snowfall
    assert contaminated != pytest.approx(expected)
    recorded = []

    class RecordingSnow(CemaNeige):
        def __init__(self, precip, temperature, **options):
            super().__init__(precip, temperature, **options)
            recorded.append((precip.index.copy(), dict(options), self.mean_annual_snowfall))

    monkeypatch.setattr(benchmark, "CemaNeige", RecordingSnow)
    result = benchmark.run_comparison(
        frame, split_date=str(split.date()), warmup_days=5, maxiter=1, snow_bands=bands, forcing_elevation=1000.0
    )

    full = next(record for record in recorded if len(record[0]) == len(frame))
    assert full[1]["mean_annual_snowfall"] == pytest.approx(expected)
    assert full[2] == pytest.approx(expected)
    assert result["protocol"]["snow"]["mean_annual_snowfall_training_mm"] == pytest.approx(expected)
    assert all({"CTG", "Kf"} <= set(model["params"]) for model in result["models"].values())
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize(
    "bad", ["gap", "negative_discharge", "missing_pet", "missing_rain", "constant_training", "missing_snow_temperature"]
)
def test_invalid_input_is_rejected_before_calibration(monkeypatch, bad):
    frame = _frame()
    options = {}
    if bad == "gap":
        frame = frame.drop(frame.index[3])
    elif bad == "negative_discharge":
        frame.iloc[50, frame.columns.get_loc("Qmm")] = -1
    elif bad == "missing_pet":
        frame = frame.drop(columns="E")
    elif bad == "missing_rain":
        frame.iloc[50, frame.columns.get_loc("P")] = np.nan
    elif bad == "constant_training":
        frame.iloc[:40, frame.columns.get_loc("Qmm")] = 1
    else:
        options["snow_bands"] = [500, 1500]

    def forbidden(*args, **kwargs):
        pytest.fail("Invalid data reached the optimizer")

    monkeypatch.setattr(benchmark, "calibrate", forbidden)
    with pytest.raises(ValueError):
        benchmark.run_comparison(frame, split_date="2020-02-10", warmup_days=5, maxiter=1, **options)


@pytest.mark.parametrize("holdout", ["missing", "zero"])
def test_undefined_holdout_metrics_are_json_null(monkeypatch, holdout):
    _stub_calibration(monkeypatch)
    frame = _frame()
    split = frame.index[45]
    frame.loc[split:, "Qmm"] = np.nan if holdout == "missing" else 0.0
    result = benchmark.run_comparison(frame, split_date=str(split.date()), warmup_days=5, maxiter=1)
    for model in result["models"].values():
        score = model["holdout"]
        assert score["nse"] is None and score["kge"] is None and score["log_nse"] is None
        assert score["pbias_percent"] is None
        if holdout == "missing":
            assert score["paired_days"] == 0 and score["missing_observation_days"] == 15
            assert score["low_flow"] == {
                "days": 0,
                "observed_mean_mm_day": None,
                "simulated_mean_mm_day": None,
                "mae_mm_day": None,
                "bias_mm_day": None,
            }
    json.dumps(result, allow_nan=False)


def test_cli_refuses_to_overwrite_its_observation_csv(tmp_path, monkeypatch):
    path = tmp_path / "observations.csv"
    _frame().to_csv(path, index_label="date")
    original = path.read_bytes()
    optimizer_calls = []

    def forbidden(*args, **kwargs):
        optimizer_calls.append((args, kwargs))
        pytest.fail("An output-path error reached the optimizer")

    monkeypatch.setattr(benchmark, "calibrate", forbidden)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "gr_family_low_flow",
            "--input",
            str(path),
            "--output",
            str(path),
            "--source",
            "Synthetic test observations",
            "--split-date",
            "2020-02-10",
            "--warmup-days",
            "5",
            "--maxiter",
            "1",
        ],
    )
    with pytest.raises(SystemExit) as error:
        benchmark.main()
    assert error.value.code == 2
    assert path.read_bytes() == original
    assert optimizer_calls == []


@pytest.mark.parametrize("seed", [True, -1, 2**32, "42"])
def test_invalid_seed_is_rejected_before_calibration(monkeypatch, seed):
    def forbidden(*args, **kwargs):
        pytest.fail("An invalid seed reached the optimizer")

    monkeypatch.setattr(benchmark, "calibrate", forbidden)
    with pytest.raises(ValueError, match="Seed"):
        benchmark.run_comparison(_frame(), split_date="2020-02-10", warmup_days=5, maxiter=1, seed=seed)


def test_nonconstant_training_with_constant_log_domain_is_rejected(monkeypatch):
    frame = _frame()
    tiny = np.linspace(1e-300, 2e-300, 39)
    frame.iloc[1:40, frame.columns.get_loc("Qmm")] = tiny
    assert np.unique(tiny).size == 39
    assert np.unique(np.log(tiny + 1e-6)).size == 1

    def forbidden(*args, **kwargs):
        pytest.fail("A constant log-score domain reached the optimizer")

    monkeypatch.setattr(benchmark, "calibrate", forbidden)
    with pytest.raises(ValueError, match="variable log-transformed"):
        benchmark.run_comparison(frame, split_date="2020-02-10", warmup_days=1, maxiter=1)


def test_holdout_log_domain_collapse_is_null_without_erasing_bias():
    dates = pd.date_range("2020-03-01", periods=39, freq="D")
    observed = pd.Series(np.linspace(1e-300, 2e-300, len(dates)), index=dates)
    simulated = 2 * observed
    assert observed.nunique() == 39
    assert np.unique(np.log(observed.to_numpy() + 1e-6)).size == 1

    score = benchmark._scores(observed, simulated, low_flow_threshold=2e-300)

    assert score["log_nse"] is None
    assert score["pbias_percent"] == pytest.approx(100.0)
    assert score["paired_days"] == 39 and score["missing_observation_days"] == 0
    assert score["first_observed_day"] == "2020-03-01"
    assert score["last_observed_day"] == "2020-04-08"
    json.dumps(score, allow_nan=False)
