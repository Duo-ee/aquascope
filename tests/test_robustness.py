"""The robustness pass: registry forks, capped re-runs, and holds / shifts / flips."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from aquascope.methods import FORKS, METHODS, describe_forks
from aquascope.robustness import (
    assess_frequency,
    assess_trend,
    caveats,
    grade_return_level,
    grade_trend,
)


def _daily_discharge(years: int = 30, *, seed: int = 3, jump_year: int | None = None) -> pd.Series:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("1980-01-01", periods=365 * years, freq="D")
    seasonal = 20 + 8 * np.sin(np.arange(len(idx)) / 365.25 * 2 * np.pi)
    q = np.clip(seasonal + rng.gamma(1.4, 4.0, len(idx)), 0.2, None)
    series = pd.Series(q, index=idx, name="discharge")
    if jump_year is not None:
        series.loc[series.index.year >= jump_year] *= 1.8
    return series


def test_fork_table_starts_with_frequency_and_trend():
    methods = {fork.method for fork in FORKS}
    assert methods == {"at_site_flood_frequency", "trend_mann_kendall"}
    assert all(fork.method in METHODS for fork in FORKS)
    ids = [fork.id for fork in FORKS]
    assert len(ids) == len(set(ids))
    rows = describe_forks(claim="return_level")
    assert {row["alternative"] for row in rows if row["axis"] == "estimator"} == {
        "gev_lmoments",
        "lp3",
        "gev_bootstrap",
    }
    assert describe_forks(method="trend_mann_kendall")


def test_return_level_grades_holds_shifts_and_flips():
    holds = grade_return_level(100.0, [{"id": "ffa.lp3", "ok": True, "value": 104.0}])
    assert holds["grade"] == "holds" and holds["run_ids"] == ["ffa.lp3"]
    shifts = grade_return_level(100.0, [{"id": "ffa.lp3", "ok": True, "value": 125.0}])
    assert shifts["grade"] == "shifts" and "ffa.lp3" in shifts["run_ids"]
    flips = grade_return_level(
        100.0,
        [{"id": "ffa.lp3", "ok": True, "value": 125.0}],
        threshold=110.0,
    )
    assert flips["grade"] == "flips" and flips["run_ids"] == ["ffa.lp3"]
    empty = grade_return_level(100.0, [{"id": "ffa.lp3", "ok": False, "value": None}])
    assert empty["grade"] is None


def test_trend_grades_holds_shifts_and_flips():
    baseline = {"significant": True, "trend": "increasing", "slope": 1.0}
    holds = grade_trend(
        baseline, [{"id": "trend.hamed_rao", "ok": True, "significant": True, "trend": "increasing", "slope": 1.1}]
    )
    assert holds["grade"] == "holds"
    shifts = grade_trend(
        baseline, [{"id": "trend.hamed_rao", "ok": True, "significant": True, "trend": "increasing", "slope": 1.5}]
    )
    assert shifts["grade"] == "shifts"
    flips = grade_trend(
        baseline, [{"id": "trend.post_pettitt", "ok": True, "significant": False, "trend": "no trend", "slope": 0.2}]
    )
    assert flips["grade"] == "flips" and flips["run_ids"] == ["trend.post_pettitt"]


def test_frequency_runner_links_the_grade_to_the_fork_runs():
    series = _daily_discharge()
    result = assess_frequency(series, return_period=50, estimator="gev_lmoments")
    assert result["claim"] == "return_level"
    assert result["grade"] in {"holds", "shifts", "flips"}
    finished = [row["id"] for row in result["runs"] if row.get("ok")]
    assert result["run_ids"] == finished
    assert result["baseline"]["ok"] and result["baseline"]["value"] > 0
    json.dumps(result)
    assert "ffa.lp3" in {row["id"] for row in result["runs"]}
    assert "ffa.gev_mle" in {row["id"] for row in result["runs"]}


def test_frequency_run_cap_and_time_budget_stop_further_forks():
    series = _daily_discharge()
    capped = assess_frequency(series, max_runs=1, time_budget_s=30)
    assert capped["cap"]["ran"] == 1
    assert capped["cap"]["stopped"] == "run_cap"
    skipped = [row for row in capped["runs"] if row.get("skipped")]
    assert skipped and all("run cap" in row["reason"] for row in skipped)

    timed = assess_frequency(series, max_runs=8, time_budget_s=0.0)
    assert timed["cap"]["ran"] == 0
    assert timed["cap"]["stopped"] == "time_budget"
    assert timed["grade"] is None


def test_post_pettitt_runs_only_after_a_significant_change():
    steady = assess_frequency(_daily_discharge(jump_year=None), return_period=25)
    post = next(row for row in steady["runs"] if row["id"] == "ffa.post_pettitt")
    if not steady["change_point"]["significant"]:
        assert post["skipped"] and "no significant change" in post["reason"]

    shifted = assess_frequency(_daily_discharge(years=40, jump_year=2005), return_period=25)
    post = next(row for row in shifted["runs"] if row["id"] == "ffa.post_pettitt")
    if shifted["change_point"]["significant"] and shifted["change_point"]["change_year"]:
        assert post.get("ok") or "only" in str(post.get("reason"))
        if post.get("ok"):
            assert post["n_years"] >= 10
            assert post["change_year"] == shifted["change_point"]["change_year"]


def test_trend_runner_skips_hamed_rao_without_pymannkendall(monkeypatch):
    monkeypatch.setattr("aquascope.robustness._hamed_rao_available", lambda: False)
    idx = pd.date_range("1980-01-01", periods=30, freq="YS")
    series = pd.Series(np.linspace(10, 20, len(idx)), index=idx)
    result = assess_trend(series)
    hamed = next(row for row in result["runs"] if row["id"] == "trend.hamed_rao")
    assert hamed["skipped"] and "pymannkendall" in hamed["reason"]
    json.dumps(result)


def test_trend_runner_grades_a_clear_upward_series():
    pytest.importorskip("pymannkendall")
    idx = pd.date_range("1970-01-01", periods=40, freq="YS")
    series = pd.Series(np.linspace(5, 25, len(idx)), index=idx)
    result = assess_trend(series)
    assert result["baseline"]["significant"] is True
    assert result["baseline"]["trend"] == "increasing"
    assert result["grade"] in {"holds", "shifts", "flips"}
    assert result["run_ids"] == [row["id"] for row in result["runs"] if row.get("ok")]


def test_caveats_name_a_flipped_claim():
    assert caveats({"grade": "holds", "claim": "trend", "run_ids": ["trend.hamed_rao"]}) == []
    lines = caveats(
        {
            "grade": "flips",
            "claim": "trend",
            "run_ids": ["trend.post_pettitt"],
            "reason": "an alternative changes whether the trend is significant, or its direction",
        }
    )
    assert lines and "trend.post_pettitt" in lines[0]


def test_cli_lists_forks_and_grades_a_file(monkeypatch, capsys, tmp_path):
    import sys

    from aquascope import cli

    monkeypatch.setattr(sys, "argv", ["aquascope", "robustness", "--list-forks"])
    cli.main()
    listed = json.loads(capsys.readouterr().out)
    assert {row["id"] for row in listed} >= {"ffa.lp3", "trend.hamed_rao"}

    series = _daily_discharge(years=20)
    path = tmp_path / "daily.csv"
    pd.DataFrame({"date": series.index, "discharge_cms": series.values}).to_csv(path, index=False)
    monkeypatch.setattr(
        sys,
        "argv",
        ["aquascope", "robustness", "--file", str(path), "--claim", "frequency", "--return-period", "25", "--json"],
    )
    cli.main()
    result = json.loads(capsys.readouterr().out)
    assert result["grade"] in {"holds", "shifts", "flips"}
    assert result["run_ids"] == [row["id"] for row in result["runs"] if row.get("ok")]


def test_workbench_robustness_is_json():
    from aquascope.workbench import robustness

    series = _daily_discharge(years=20)
    frame = pd.DataFrame({"date": series.index, "discharge_cms": series.values})
    result = robustness(frame, claim="frequency", return_period=25)
    json.dumps(result)
    assert result["column"] == "discharge_cms"
    assert result["grade"] in {"holds", "shifts", "flips", None}
