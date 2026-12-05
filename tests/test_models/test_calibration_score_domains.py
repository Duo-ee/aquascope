"""All GR calibration entry points require a mathematically defined objective."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from aquascope.models import rainfall_runoff as models
from aquascope.models.cemaneige import CemaNeige


def _case(model="gr4j", mode="rain", dtype=None):
    index = pd.date_range("2020-01-01", periods=39)
    precip = pd.Series(np.resize([6.0, 0.0, 2.0], len(index)), index=index)
    pet = pd.Series(0.5, index=index)
    temp = pd.Series(np.resize([-3.0, 2.0, 5.0], len(index)), index=index)
    params = dict(X1=250.0, X2=0.6, X3=75.0, X4=2.0)
    if model != "gr4j":
        params["X5"] = 0.3
    if model == "gr6j":
        params["X6"] = 4.0
    rainfall_model = models.GR_MODEL_CLASSES[model](*params.values())
    snow = CemaNeige(precip, temp)
    liquid = precip
    if mode == "cemaneige":
        params.update(CTG=0.4, Kf=3.0)
        liquid = snow.simulate(ctg=0.4, kf=3.0).liquid
    elif mode == "snow":
        params.update(DDF=3.0, T0=0.0)
        liquid = models.degree_day_snow(precip, temp)
    observed = rainfall_model.simulate(liquid, pet).streamflow
    if dtype is not None:
        observed = observed.astype(dtype)
        observed.iloc[8] = pd.NA

    def fit(values, **overrides):
        options = dict(
            model=model, warmup_days=0, maxiter=0, param_bounds={key: (value, value) for key, value in params.items()}
        )
        options.update(overrides)
        if mode == "snow":
            return models.calibrate_snow(precip, pet, temp, values, **options)
        return models.calibrate(snow if mode == "cemaneige" else precip, pet, values, **options)

    return observed, fit


@pytest.mark.parametrize("model", ["gr4j", "gr5j", "gr6j"])
@pytest.mark.parametrize("mode", ["rain", "snow", "cemaneige"])
@pytest.mark.parametrize("domain", ["constant", "constant_log"])
def test_undefined_observation_domain_is_rejected_before_optimizer(monkeypatch, model, mode, domain):
    observed, fit = _case(model, mode)
    observed[:] = 0.1 if domain == "constant" else np.linspace(1e-300, 2e-300, len(observed))

    def forbidden(*args, **kwargs):
        pytest.fail("An undefined calibration objective reached the optimizer")

    monkeypatch.setattr("scipy.optimize.differential_evolution", forbidden)
    with pytest.raises(ValueError, match="Cannot evaluate"):
        fit(observed, objective="nse" if domain == "constant" else "log_nse")


@pytest.mark.parametrize("mode", ["rain", "snow", "cemaneige"])
@pytest.mark.parametrize("dtype", ["object", "Float64"])
def test_default_gr4j_accepts_nullable_observations_without_scoring_missing_days(mode, dtype):
    observed, fit = _case(mode=mode, dtype=dtype)
    result = fit(observed, objective="nse")
    assert result.objective_value == pytest.approx(1.0)
    assert len(result.simulated) == len(observed)
    assert np.isfinite(result.simulated).all()


@pytest.mark.parametrize("mode", ["rain", "snow"])
def test_default_gr4j_rejects_an_undefined_fitted_score(monkeypatch, mode):
    observed, fit = _case(mode=mode)

    class ConstantSimulation:
        def __init__(self, *args):
            pass

        def simulate(self, precip, pet):
            return SimpleNamespace(streamflow=pd.Series(0.1, index=precip.index))

    def fake_optimizer(fn, bounds, **options):
        return SimpleNamespace(x=np.array([low for low, high in bounds]), fun=1e6, nit=0)

    monkeypatch.setitem(models.GR_MODEL_CLASSES, "gr4j", ConstantSimulation)
    monkeypatch.setattr("scipy.optimize.differential_evolution", fake_optimizer)
    with pytest.raises(ValueError, match="No finite kge score"):
        fit(observed, objective="kge")


@pytest.mark.parametrize("mode", ["rain", "snow", "cemaneige"])
@pytest.mark.parametrize("warmup", [True, -1, 39])
def test_default_gr4j_rejects_invalid_warmup_before_optimizer(monkeypatch, mode, warmup):
    observed, fit = _case(mode=mode)

    def forbidden(*args, **kwargs):
        pytest.fail("An invalid warm-up reached the optimizer")

    monkeypatch.setattr("scipy.optimize.differential_evolution", forbidden)
    with pytest.raises(ValueError, match="warm-up"):
        fit(observed, warmup_days=warmup)
