"""Degree-day snow calibration uses the selected GR model and physical parameters."""

import numpy as np
import pandas as pd
import pytest

from aquascope.analysis import metrics
from aquascope.models.rainfall_runoff import (
    GR4J,
    GR5J,
    GR6J,
    GR_MODEL_CLASSES,
    GR_MODEL_PARAM_BOUNDS,
    calibrate_snow,
    degree_day_snow,
)


def _forcing(days: int = 60) -> tuple[pd.Series, pd.Series, pd.Series]:
    dates = pd.date_range("2021-01-01", periods=days, freq="D")
    temperature = np.resize([-4.0, -3.0, -2.0, -1.0, 0.0, 0.5, 1.0, 1.5, 2.0, 4.0], days)
    rain = np.random.default_rng(106).gamma(1.5, 4.0, days)
    return (
        pd.Series(rain, index=dates),
        pd.Series(0.6, index=dates),
        pd.Series(temperature, index=dates),
    )


def _model(name: str) -> GR5J | GR6J:
    if name == "gr5j":
        return GR5J(280.0, 1.4, 85.0, 2.2, 0.35)
    return GR6J(280.0, 1.4, 85.0, 2.2, -0.25, 4.5)


@pytest.mark.parametrize("name", ["gr5j", "gr6j"])
@pytest.mark.parametrize("free_parameter", ["DDF", "T0"])
def test_recovers_snow_parameters_after_selected_gr_parameters(name: str, free_parameter: str) -> None:
    precip, pet, temperature = _forcing()
    true_model = _model(name)
    ddf, t0 = 3.7, 0.25
    observed = true_model.simulate(degree_day_snow(precip, temperature, ddf=ddf, t0=t0), pet).streamflow
    observed.iloc[:10] = 1e6  # Excluded from scoring, but not from state initialization.
    observed = observed.astype(object)
    observed.iloc[25] = pd.NA
    physical = {**true_model.params, "DDF": ddf, "T0": t0}
    bounds = {key: (value, value) for key, value in physical.items()}
    bounds[free_parameter] = (2.5, 5.0) if free_parameter == "DDF" else (-0.3, 0.8)

    result = calibrate_snow(
        precip,
        pet,
        temperature,
        observed,
        objective="nse",
        warmup_days=10,
        seed=17,
        maxiter=12,
        model=name,
        param_bounds=bounds,
    )

    assert set(result.params) == set(physical)
    assert result.params[free_parameter] == pytest.approx(physical[free_parameter], abs=0.01)
    for key, value in physical.items():
        if key != free_parameter:
            assert result.params[key] == value
    assert result.objective_value > 0.9999
    assert result.n_iterations > 0
    liquid = degree_day_snow(precip, temperature, ddf=result.params["DDF"], t0=result.params["T0"])
    fitted_model = type(true_model)(**{key.lower(): result.params[key] for key in true_model.params})
    replay = fitted_model.simulate(liquid, pet).streamflow
    pd.testing.assert_series_equal(result.simulated, replay)
    expected_score = metrics.nse(observed.iloc[10:].to_numpy(dtype=float, na_value=np.nan), replay.iloc[10:].to_numpy())
    assert result.objective_value == pytest.approx(expected_score, abs=1e-12)


def test_default_and_old_positional_call_remain_gr4j() -> None:
    precip, pet, temperature = _forcing(days=30)
    observed = GR4J(320, 0.6, 100, 2).simulate(degree_day_snow(precip, temperature), pet).streamflow
    default = calibrate_snow(precip, pet, temperature, observed, "nse", 5, 31, 1)
    explicit = calibrate_snow(precip, pet, temperature, observed, "nse", 5, 31, 1, model="gr4j")
    assert set(default.params) == {"X1", "X2", "X3", "X4", "DDF", "T0"}
    assert default.params == explicit.params
    assert default.objective_value == explicit.objective_value
    assert default.n_iterations == explicit.n_iterations
    pd.testing.assert_series_equal(default.simulated, explicit.simulated)


@pytest.mark.parametrize("name", ["gr4j", "gr5j", "gr6j"])
def test_shared_model_registry_agrees_with_parameter_counts(name: str) -> None:
    assert GR_MODEL_CLASSES[name].__name__.lower() == name
    assert list(GR_MODEL_PARAM_BOUNDS[name]) == [f"X{i}" for i in range(1, int(name[2]) + 1)]


def test_rejects_unknown_model() -> None:
    precip, pet, temperature = _forcing(days=8)
    with pytest.raises(ValueError, match="Unknown model"):
        calibrate_snow(precip, pet, temperature, precip, warmup_days=0, model="GR5J")


@pytest.mark.parametrize(
    "name,bounds",
    [
        ("gr5j", {"X6": (1, 2)}),
        ("gr6j", {"X6": (0, 5)}),
        ("gr5j", {"X4": (-1, 2)}),
        ("gr6j", {"DDF": (-1, 2)}),
        ("gr5j", {"T0": (1, -1)}),
        ("gr6j", {"T0": (0, np.nan)}),
        ("gr4j", {"DDF": (-1, 2)}),
    ],
)
def test_rejects_invalid_parameter_bounds(name: str, bounds: dict[str, tuple[float, float]]) -> None:
    precip, pet, temperature = _forcing(days=8)
    with pytest.raises(ValueError):
        calibrate_snow(precip, pet, temperature, precip, warmup_days=0, model=name, param_bounds=bounds, maxiter=0)


@pytest.mark.parametrize("name", ["gr5j", "gr6j"])
@pytest.mark.parametrize("bad", ["temperature_dates", "missing_temperature", "negative_precip", "warmup", "constant"])
def test_new_models_reject_invalid_calibration_inputs(name: str, bad: str) -> None:
    precip, pet, temperature = _forcing(days=8)
    observed = precip.copy()
    warmup = 1
    if bad == "temperature_dates":
        temperature = temperature.shift(freq="D")
    elif bad == "missing_temperature":
        temperature.iloc[2] = np.nan
    elif bad == "negative_precip":
        precip.iloc[2] = -1
    elif bad == "warmup":
        warmup = len(precip)
    else:
        observed[:] = 1.0
    with pytest.raises(ValueError):
        calibrate_snow(precip, pet, temperature, observed, warmup_days=warmup, model=name, maxiter=0)
