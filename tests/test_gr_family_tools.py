"""The offline GR engine is shared by workbench, CLI and MCP surfaces."""

import json
import sys

import numpy as np
import pandas as pd
import pytest

from aquascope import cli, mcp_server, workbench
from aquascope.ai_engine import analyst
from aquascope.methods import DEFENSIBLE, NOT_DEFENSIBLE, SiteContext, assess_method
from aquascope.models.rainfall_runoff import GR_MODEL_CLASSES


def _inputs(name="gr6j"):
    dates = pd.date_range("2024-01-01", periods=40, freq="D")
    precip = pd.Series(np.resize([45.0, 10.0, 0.0, 0.0, 0.0], len(dates)), index=dates)
    pet = pd.Series(1.2, index=dates)
    params = {"X1": 280.0, "X2": 1.2, "X3": 85.0, "X4": 2.2}
    if name != "gr4j":
        params["X5"] = 0.4
    if name == "gr6j":
        params["X6"] = 4.5
    expected = GR_MODEL_CLASSES[name](**{key.lower(): value for key, value in params.items()}).simulate(precip, pet)
    frame = pd.DataFrame(
        {"date": dates, "precip": precip.to_numpy(), "pet": pet.to_numpy(), "observed": expected.streamflow.to_numpy()}
    )
    return frame, params, expected


@pytest.mark.parametrize("name", ["gr4j", "gr5j", "gr6j"])
def test_offline_workbench_matches_core_and_preserves_input(name):
    frame, params, expected = _inputs(name)
    before = frame.copy(deep=True)

    result = workbench.run("rainfall_runoff", frame, hydro_model=name, params=params, observed_column="observed")

    json.dumps(result, allow_nan=False)
    assert result["hydro_model"] == name and result["mode"] == "simulate"
    assert result["params"] == params
    assert result["n_days"] == len(frame)
    assert result["units"]["streamflow"] == "mm/day"
    assert result["series"]["index"] == [date.isoformat() for date in frame["date"]]
    np.testing.assert_array_equal(result["series"]["streamflow"], expected.streamflow)
    np.testing.assert_array_equal(result["series"]["routing_store"], expected.routing_store)
    assert result["skill"]["nse"] == pytest.approx(1)
    if name == "gr6j":
        np.testing.assert_array_equal(result["series"]["exponential_store"], expected.exponential_store)
    assert result["methods"][0]["citation"]
    pd.testing.assert_frame_equal(frame, before)


def test_workbench_real_calibration_returns_replayable_parameters():
    frame, params, expected = _inputs("gr5j")
    result = workbench.run(
        "rainfall_runoff",
        frame,
        hydro_model="gr5j",
        calibrate=True,
        observed_column="observed",
        objective="nse",
        warmup_days=5,
        param_bounds={key: (value, value) for key, value in params.items()},
        maxiter=0,
    )
    assert result["mode"] == "calibrate"
    assert result["calibration"]["score"] == pytest.approx(1)
    assert result["params"] == params
    np.testing.assert_allclose(result["series"]["streamflow"], expected.streamflow, rtol=0, atol=1e-12)
    json.dumps(result, allow_nan=False)


def test_workbench_accepts_explicit_columns_and_a_datetime_index():
    frame, params, expected = _inputs()
    frame = frame.set_index("date").rename(columns={"precip": "rain_mm", "pet": "et_mm"})
    result = workbench.rainfall_runoff(
        frame,
        hydro_model="gr6j",
        params=params,
        precip_column="rain_mm",
        pet_column="et_mm",
    )
    np.testing.assert_array_equal(result["series"]["streamflow"], expected.streamflow)


@pytest.mark.parametrize("bad", ["missing_params", "bad_model", "date_gap", "missing_rain", "negative", "no_observed"])
def test_workbench_rejects_invalid_daily_requests(bad):
    frame, params, _ = _inputs()
    options = {"hydro_model": "gr6j", "params": params}
    if bad == "missing_params":
        options.pop("params")
    elif bad == "bad_model":
        options["hydro_model"] = "gr7j"
    elif bad == "date_gap":
        frame = frame.drop(index=3)
    elif bad == "missing_rain":
        frame.loc[3, "precip"] = np.nan
    elif bad == "negative":
        frame.loc[3, "pet"] = -1
    else:
        options = {"hydro_model": "gr6j", "calibrate": True}
    with pytest.raises(ValueError):
        workbench.run("rainfall_runoff", frame, **options)


def test_cli_runs_the_shared_offline_engine(tmp_path, monkeypatch, capsys):
    frame, params, expected = _inputs()
    path = tmp_path / "daily.csv"
    frame.to_csv(path, index=False)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "aquascope",
            "hydro",
            "--analysis",
            "rainfall-runoff",
            "--file",
            str(path),
            "--hydro-model",
            "gr6j",
            "--params",
            json.dumps(params),
        ],
    )
    cli.main()
    result = json.loads(capsys.readouterr().out)
    assert result["hydro_model"] == "gr6j"
    np.testing.assert_allclose(result["series"]["streamflow"], expected.streamflow, rtol=0, atol=1e-12)


def test_mcp_analysis_uses_the_same_csv_engine_and_lists_it():
    frame, params, expected = _inputs("gr5j")
    result = mcp_server.analyse_table(
        frame.to_csv(index=False),
        "rainfall_runoff",
        {"hydro_model": "gr5j", "params": params},
    )
    np.testing.assert_allclose(result["series"]["streamflow"], expected.streamflow, rtol=0, atol=1e-12)
    assert any(item["name"] == "rainfall_runoff" for item in mcp_server.list_analyses()["analyses"])
    json.dumps(result, allow_nan=False)


def test_analyst_exposes_hydrologic_model_selection_without_calling_ai():
    specs = {tool.name: tool for tool in analyst._advanced_specs({"type": "number"})}
    for name in ("catchment_model", "climate_projection"):
        option = specs[name].parameters["properties"]["hydro_model"]
        assert option["enum"] == ["gr4j", "gr5j", "gr6j"]
        assert option["default"] == "gr4j"


@pytest.mark.parametrize("name", ["gr5j_calibration", "gr6j_calibration"])
def test_new_method_preconditions_and_citations_are_visible(name):
    context = SiteContext(
        years_by_variable={"discharge": 8},
        resolution_by_variable={"discharge": "daily"},
        area_km2=500,
        available={"forcing"},
    )
    assert assess_method(name, context)["status"] == DEFENSIBLE
    context.available.clear()
    assert assess_method(name, context)["status"] == NOT_DEFENSIBLE
    described = mcp_server.describe_methods()
    assert "Pushpalatha" in described["methods"][name]["citation"]
    assert described["preconditions"][name]["needs"] == ("forcing",)
