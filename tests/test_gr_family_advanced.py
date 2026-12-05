"""GR choice survives split-sample runs, reuse, uncertainty and climate forcing."""

import numpy as np
import pandas as pd
import pytest

from aquascope import advanced
from aquascope.models import rainfall_runoff as rr


def _parameters(name: str, snow: bool = False) -> dict[str, float]:
    values = {"X1": 280.0, "X2": 0.4, "X3": 85.0, "X4": 2.2}
    if name != "gr4j":
        values["X5"] = 0.35
    if name == "gr6j":
        values["X6"] = 4.5
    if snow:
        values.update(DDF=3.7, T0=0.2)
    return values


def _station_fixture(monkeypatch: pytest.MonkeyPatch, name: str, snow: bool) -> dict[str, float]:
    dates = pd.date_range("2009-12-02", "2017-12-31", freq="D")
    rng = np.random.default_rng(73)
    temperature = 12 * np.sin(np.arange(len(dates)) * 2 * np.pi / 365.25) if snow else np.full(len(dates), 15.0)
    forcing = pd.DataFrame({"p": rng.gamma(0.8, 7, len(dates)), "pet": 1.5, "t": temperature}, index=dates)
    params = _parameters(name, snow)
    model = rr.GR_MODEL_CLASSES[name](**{key.lower(): params[key] for key in rr.GR_MODEL_PARAM_BOUNDS[name]})
    liquid = rr.degree_day_snow(forcing.p, forcing.t, params["DDF"], params["T0"]) if snow else forcing.p
    flow = model.simulate(liquid, forcing.pet).streamflow * 500 / 86.4
    flow = flow.loc["2010-01-01":]
    monkeypatch.setattr(advanced, "_station", lambda *a, **k: (flow, {"unit": "m3/s", "note": "synthetic"}))
    monkeypatch.setattr(advanced, "_forcing", lambda lat, lon, start, end: forcing.loc[str(start) : str(end)])
    return params


@pytest.mark.parametrize("name", ["gr5j", "gr6j"])
@pytest.mark.parametrize("snow", [False, True])
def test_reuse_and_scenarios_keep_the_selected_gr_model(monkeypatch: pytest.MonkeyPatch, name: str, snow: bool) -> None:
    params = _station_fixture(monkeypatch, name, snow)
    out = advanced.catchment_model(
        "usgs",
        "fixture",
        45,
        5,
        area_km2=500,
        hydro_model=name,
        params=params,
        warmup_days=30,
        snow=snow,
        members=3,
        scenarios=[{"label": "drier", "dp_pct": -10}],
    )
    assert "error" not in out, out.get("error")
    assert out["hydro_model"] == name
    assert out["calibration_reused"] is True
    assert out["params"] == params
    assert out["snow"]["used"] is snow
    assert out["validation"]["nse"] == pytest.approx(1.0)
    assert out["validation"]["kge"] == pytest.approx(1.0)
    assert out["scenarios"][0]["mean_flow_change_pct"] < 0
    assert out["ensemble"]["tried"] == 3 and out["ensemble"]["kept"] >= 1
    assert "transformed" in out["ensemble"]["rule"]
    assert out["verdict"].startswith(name.upper())
    assert any(name.upper() in method["name"] and "2011" in method["citation"] for method in out["methods"])


@pytest.mark.parametrize("name", ["gr5j", "gr6j"])
@pytest.mark.parametrize("snow", [False, True])
def test_live_fit_path_uses_all_gr_and_snow_parameters(monkeypatch: pytest.MonkeyPatch, name: str, snow: bool) -> None:
    params = _station_fixture(monkeypatch, name, snow)
    # Keep this integration test small while running the real SciPy optimizer:
    # only the search domain is fixed, and forcing/simulation/scoring are real.
    original = rr.calibrate_snow if snow else rr.calibrate

    def fixed_domain(*args, **kwargs):
        return original(*args, **kwargs, param_bounds={key: (value, value) for key, value in params.items()})

    monkeypatch.setattr(rr, "calibrate_snow" if snow else "calibrate", fixed_domain)
    out = advanced.catchment_model(
        "usgs",
        "fit",
        45,
        5,
        area_km2=500,
        hydro_model=name,
        warmup_days=30,
        snow=snow,
        maxiter=0,
        scenarios=[],
    )
    assert "error" not in out, out.get("error")
    assert out["params"] == params
    assert out["validation"]["nse"] == pytest.approx(1.0)
    assert "calibration_reused" not in out


@pytest.mark.parametrize("function", [advanced.catchment_model, advanced.climate_projection])
def test_model_parameter_mismatch_is_rejected_before_fetch(monkeypatch: pytest.MonkeyPatch, function) -> None:
    def no_fetch(*args, **kwargs):
        pytest.fail("mismatched parameters must be rejected before fetching data")

    monkeypatch.setattr(advanced, "_station", no_fetch)
    monkeypatch.setattr(advanced, "_cmip6", no_fetch)
    args = ("usgs", "bad", 45, 5) if function is advanced.catchment_model else (45, 5)
    out = function(*args, params=_parameters("gr6j"), area_km2=500)
    assert "Parameters do not match GR4J" in out["error"]


@pytest.mark.parametrize("name", ["gr5j", "gr6j"])
def test_climate_projection_replays_the_selected_model(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    dates = pd.date_range("2000-01-01", "2010-12-31", freq="D")
    rng = np.random.default_rng(91)
    rain = rng.gamma(0.8, 7, len(dates)) * np.where(dates.year >= 2007, 1.2, 1.0)
    frame = pd.DataFrame({"p": rain, "t": 15.0, "pet_oudin": 2.5}, index=dates)
    monkeypatch.setattr(advanced, "_cmip6", lambda *a: {key: frame for key in ("A", "B", "C")})
    params = _parameters(name)
    out = advanced.climate_projection(
        45,
        5,
        params=params,
        hydro_model=name,
        area_km2=500,
        baseline=(2001, 2004),
        future=(2007, 2010),
        pet_climatology=[1.5] * 366,
    )
    expected = (
        rr.GR_MODEL_CLASSES[name](**{key.lower(): value for key, value in params.items()})
        .simulate(frame.p, pd.Series(1.5, index=dates))
        .streamflow
    )
    change = 100 * (expected.loc["2007":"2010"].mean() / expected.loc["2001":"2004"].mean() - 1)
    assert "error" not in out, out.get("error")
    assert out["hydro_model"] == name
    # Public percentage payloads retain the existing two-decimal precision.
    assert out["ensemble"]["mean_flow_change_pct"]["median"] == pytest.approx(change, abs=0.005)
    assert out["ensemble"]["mean_flow_change_pct"]["n"] == 3
    assert any(name.upper() in method["name"] for method in out["methods"])
    assert any(f"calibrated {name.upper()} parameters" in note for note in out["notes"])


@pytest.mark.parametrize("name", ["gr5j", "gr6j"])
def test_missing_model_parameter_cannot_fall_back_to_gr4j(name: str) -> None:
    params = _parameters(name)
    del params["X5"]
    assert advanced._given_params(params, name) is None
    out = advanced.climate_projection(45, 5, params=params, hydro_model=name, area_km2=500)
    assert "Parameters do not match" in out["error"]


@pytest.mark.parametrize("name", ["gr5j", "gr6j"])
@pytest.mark.parametrize("bad", ["precip_nan", "missing_day", "pet_nan", "snow_temperature_nan"])
def test_climate_forcing_gaps_return_an_error_without_compressing_days(
    monkeypatch: pytest.MonkeyPatch, name: str, bad: str
) -> None:
    dates = pd.date_range("2000-01-01", "2010-12-31", freq="D")
    frame = pd.DataFrame({"p": 8.0, "t": 15.0, "pet_oudin": 2.5}, index=dates)
    if bad == "precip_nan":
        frame.iloc[800, frame.columns.get_loc("p")] = np.nan
    elif bad == "missing_day":
        frame = frame.drop(dates[800])
    elif bad == "pet_nan":
        frame.iloc[800, frame.columns.get_loc("pet_oudin")] = np.nan
    else:
        frame.iloc[800, frame.columns.get_loc("t")] = np.nan
    monkeypatch.setattr(advanced, "_cmip6", lambda *a: {key: frame for key in ("A", "B", "C")})
    out = advanced.climate_projection(
        45,
        5,
        params=_parameters(name, snow=bad == "snow_temperature_nan"),
        hydro_model=name,
        area_km2=500,
        baseline=(2001, 2004),
        future=(2007, 2010),
        pet_climatology=[1.5] * 366,
    )
    assert "error" in out
    assert name.upper() in out["error"] and "CMIP6 model A" in out["error"]
