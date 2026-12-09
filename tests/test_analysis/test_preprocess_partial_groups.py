"""Median filling must not borrow observations from another known station or parameter."""

from __future__ import annotations

import os
import subprocess
import sys
from io import StringIO
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from aquascope import workbench
from aquascope.analysis.quality import preprocess


def grouped_csv(column):
    return pd.read_csv(
        StringIO(
            f"{column},reading_datetime,value\nA,2020-01-01,1\nA,2020-01-02,\nB,2020-01-01,100\nB,2020-01-02,100\n"
        )
    )


@pytest.mark.parametrize("column", ["station_id", "parameter"])
@pytest.mark.parametrize("steps", [None, ["fill_missing"]], ids=["default", "fill-only"])
def test_workbench_fills_within_the_available_group_column(column, steps):
    frame = grouped_csv(column)
    original = frame.copy()

    result = workbench.run("preprocess", frame, steps=steps)

    pd.testing.assert_frame_equal(result["frame"], original.assign(value=[1.0, 1.0, 100.0, 100.0]))
    pd.testing.assert_frame_equal(frame, original)


@pytest.mark.parametrize("column", ["station_id", "parameter"])
@pytest.mark.parametrize("multi_index", [False, True])
def test_filling_a_partial_group_preserves_repeated_index_labels_and_order(column, multi_index):
    frame = grouped_csv(column)
    frame.index = pd.Index(["b", "a", "a", "b"], name="row")
    if multi_index:
        frame.index = pd.MultiIndex.from_arrays([["batch"] * 4, frame.index], names=["batch", "row"])
    original = frame.copy()

    result = preprocess(frame, steps=["fill_missing"])

    pd.testing.assert_frame_equal(result, original.assign(value=[1.0, 1.0, 100.0, 100.0]))
    pd.testing.assert_frame_equal(frame, original)


@pytest.mark.parametrize("column", ["station_id", "parameter"])
def test_all_missing_groups_do_not_acquire_another_groups_median(column):
    frame = grouped_csv(column)
    frame.loc[:1, "value"] = np.nan

    result = preprocess(frame, steps=["fill_missing"])

    pd.testing.assert_frame_equal(result, frame)


@pytest.mark.parametrize("column", ["station_id", "parameter"])
def test_unknown_group_keys_keep_valid_values_and_do_not_impute_missing_values(column):
    frame = pd.DataFrame(
        {column: ["A", "A", None, None, "B", "B"], "value": pd.array([1, pd.NA, 7, pd.NA, 100, 100], dtype="Float64")}
    )
    original = frame.copy()
    expected = original.copy()
    expected.loc[1, "value"] = 1

    result = preprocess(frame, steps=["fill_missing"])

    pd.testing.assert_frame_equal(result, expected)
    pd.testing.assert_frame_equal(frame, original)


def test_no_group_column_keeps_the_existing_global_median_rule():
    frame = pd.DataFrame({"value": [1.0, np.nan, 100.0]})

    result = preprocess(frame, steps=["fill_missing"])

    assert result["value"].tolist() == [1.0, 50.5, 100.0]


def test_both_group_columns_keep_the_existing_station_parameter_medians():
    frame = pd.DataFrame(
        {
            "station_id": ["A", "A", "A", "A", "B", "B"],
            "parameter": ["DO", "DO", "BOD5", "BOD5", "DO", "DO"],
            "value": [1.0, np.nan, 5.0, np.nan, 100.0, np.nan],
        }
    )

    result = preprocess(frame, steps=["fill_missing"])

    assert result["value"].tolist() == [1.0, 1.0, 5.0, 5.0, 100.0, 100.0]


@pytest.mark.parametrize("column", ["station_id", "parameter"])
def test_quality_fix_cli_uses_the_available_preprocess_group(column, tmp_path):
    path = tmp_path / "readings.csv"
    grouped_csv(column).to_csv(path, index=False)
    environment = {**os.environ, "PYTHONUTF8": "1"}

    completed = subprocess.run(
        [sys.executable, "-m", "aquascope", "quality", "--file", str(path), "--fix"],
        cwd=Path(__file__).resolve().parents[2],
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    cleaned = pd.read_csv(path.with_stem("readings_cleaned"))
    assert cleaned["value"].tolist() == [1.0, 1.0, 100.0, 100.0]
