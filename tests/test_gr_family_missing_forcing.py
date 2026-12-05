"""Missing forcing is rejected consistently before GR-family calibration or reuse."""

import numpy as np
import pandas as pd
import pytest

from aquascope import advanced
from aquascope.models.rainfall_runoff import GR_MODEL_CLASSES, degree_day_snow


def _parameters(name: str, snow: bool = False) -> dict[str, float]:
    params = {"X1": 280.0, "X2": 0.4, "X3": 85.0, "X4": 2.2, "X5": 0.35}
    if name == "gr6j":
        params["X6"] = 4.5
    if snow:
        params.update(DDF=3.7, T0=0.2)
    return params


def _catchment(monkeypatch: pytest.MonkeyPatch, name: str) -> tuple[pd.DataFrame, dict[str, float]]:
    dates = pd.date_range("2009-12-02", "2017-12-31", freq="D")
    forcing = pd.DataFrame(
        {
            "p": np.random.default_rng(73).gamma(0.8, 7, len(dates)),
            "pet": 1.5,
            "t": 12 * np.sin(np.arange(len(dates)) * 2 * np.pi / 365.25),
        },
        index=dates,
    )
    params = _parameters(name)
    model = GR_MODEL_CLASSES[name](**{key.lower(): value for key, value in params.items()})
    liquid = degree_day_snow(forcing.p, forcing.t, ddf=3.7, t0=0.2)
    observed = model.simulate(liquid, forcing.pet).streamflow.loc["2010-01-01":] * 500 / 86.4
    params.update(DDF=3.7, T0=0.2)
    monkeypatch.setattr(advanced, "_station", lambda *a, **k: (observed, {"unit": "m3/s", "note": "synthetic"}))
    monkeypatch.setattr(advanced, "_forcing", lambda lat, lon, start, end: forcing.loc[str(start) : str(end)])
    return forcing, params


@pytest.mark.parametrize("name", ["gr5j", "gr6j"])
@pytest.mark.parametrize("reuse", [False, True])
@pytest.mark.parametrize("nullable", [False, True])
def test_snow_temperature_missing_is_rejected_for_both_fit_and_reuse(
    monkeypatch: pytest.MonkeyPatch, name: str, reuse: bool, nullable: bool
) -> None:
    forcing, params = _catchment(monkeypatch, name)
    if nullable:
        forcing["t"] = forcing["t"].astype("Float64")
    forcing.iloc[400, forcing.columns.get_loc("t")] = pd.NA if nullable else np.nan
    out = advanced.catchment_model(
        "usgs",
        "fixture",
        45,
        5,
        hydro_model=name,
        params=params if reuse else None,
        area_km2=500,
        warmup_days=30,
        snow=True,
        scenarios=[],
        maxiter=0,
    )
    assert "error" in out
    assert name.upper() in out["error"]


@pytest.mark.parametrize("name", ["gr5j", "gr6j"])
@pytest.mark.parametrize("column", ["p", "pet"])
@pytest.mark.parametrize("position", [0, -1])
def test_missing_boundary_forcing_is_not_silently_dropped(
    monkeypatch: pytest.MonkeyPatch, name: str, column: str, position: int
) -> None:
    forcing, params = _catchment(monkeypatch, name)
    forcing[column] = forcing[column].astype("Float64")
    forcing.iloc[position, forcing.columns.get_loc(column)] = pd.NA
    out = advanced.catchment_model(
        "usgs",
        "fixture",
        45,
        5,
        hydro_model=name,
        params=params,
        area_km2=500,
        warmup_days=30,
        scenarios=[],
    )
    assert "error" in out
    assert name.upper() in out["error"] and "ERA5" in out["error"]


@pytest.mark.parametrize("name", ["gr5j", "gr6j"])
@pytest.mark.parametrize("column", ["p", "pet_oudin", "t"])
def test_nullable_climate_forcing_returns_a_structured_error(
    monkeypatch: pytest.MonkeyPatch, name: str, column: str
) -> None:
    dates = pd.date_range("2000-01-01", "2010-12-31", freq="D")
    frame = pd.DataFrame({"p": 8.0, "t": 15.0, "pet_oudin": 2.5}, index=dates).astype("Float64")
    frame.iloc[800, frame.columns.get_loc(column)] = pd.NA
    monkeypatch.setattr(advanced, "_cmip6", lambda *args: {key: frame for key in ("A", "B", "C")})
    out = advanced.climate_projection(
        45,
        5,
        params=_parameters(name, snow=column == "t"),
        hydro_model=name,
        area_km2=500,
        baseline=(2001, 2004),
        future=(2007, 2010),
        pet_climatology=[1.5] * 366,
    )
    assert "error" in out
    assert name.upper() in out["error"] and "CMIP6 model A" in out["error"]


@pytest.mark.parametrize("name", ["gr5j", "gr6j"])
def test_valid_nullable_snow_forcing_preserves_the_real_simulation(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    forcing, params = _catchment(monkeypatch, name)
    options = dict(hydro_model=name, params=params, area_km2=500, warmup_days=30, scenarios=[])
    ordinary = advanced.catchment_model("usgs", "fixture", 45, 5, **options)
    for column in ("p", "pet", "t"):
        forcing[column] = forcing[column].astype("Float64")
    nullable = advanced.catchment_model("usgs", "fixture", 45, 5, **options)
    assert "error" not in ordinary and "error" not in nullable
    assert ordinary["params"] == nullable["params"]
    assert ordinary["validation"] == nullable["validation"]
    assert ordinary["monthly"] == nullable["monthly"]
