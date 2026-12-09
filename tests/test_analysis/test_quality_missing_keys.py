"""An unknown observation key must not turn distinct readings into duplicates."""

from __future__ import annotations

import pandas as pd
import pytest

from aquascope import workbench
from aquascope.analysis.quality import assess_quality, preprocess


def _observations(date_column, missing_column):
    frame = pd.DataFrame(
        {
            "station_id": ["S"] * 5,
            "parameter": ["DO"] * 5,
            date_column: ["2020-01-01"] * 4 + ["2020-01-02"],
            "value": [10.0, 10.0, 20.0, 30.0, 40.0],
        }
    )
    frame.loc[2:3, missing_column] = None
    return frame


@pytest.mark.parametrize("date_column", ["sample_datetime", "reading_datetime"])
@pytest.mark.parametrize("missing_key", ["station_id", "parameter", "datetime"])
@pytest.mark.parametrize("steps", [None, ["remove_duplicates"]], ids=["default", "dedup-only"])
def test_workbench_keeps_readings_with_an_unknown_observation_key(date_column, missing_key, steps):
    missing_column = date_column if missing_key == "datetime" else missing_key
    frame = _observations(date_column, missing_column)
    original = frame.copy(deep=True)

    report = workbench.run("quality", frame)
    result = workbench.run("preprocess", frame, steps=steps)

    assert report["n_duplicates"] == 1
    pd.testing.assert_frame_equal(result["frame"], original.iloc[[0, 2, 3, 4]])
    assert result["n_after"] == 4
    pd.testing.assert_frame_equal(frame, original)


@pytest.mark.parametrize("index_kind", ["integer", "named", "multi"])
def test_unknown_key_mask_preserves_row_positions_and_index_labels(index_kind):
    frame = _observations("reading_datetime", "reading_datetime")
    if index_kind == "integer":
        frame.index = pd.Index([0, 0, 0, 1, 1])
    else:
        frame.index = pd.Index(["a", "a", "b", "a", "b"], name="sample")
    if index_kind == "multi":
        frame.index = pd.MultiIndex.from_arrays([["batch"] * 5, frame.index], names=["batch", "sample"])
    original = frame.copy(deep=True)

    result = preprocess(frame, steps=["remove_duplicates"])

    assert assess_quality(frame).n_duplicates == 1
    pd.testing.assert_frame_equal(result, original.iloc[[0, 2, 3, 4]])
    pd.testing.assert_frame_equal(frame, original)


def test_no_observation_key_columns_keeps_existing_no_deduplication_behavior():
    frame = pd.DataFrame({"value": [1.0, 1.0, 2.0]})

    assert assess_quality(frame).n_duplicates == 0
    pd.testing.assert_frame_equal(preprocess(frame, steps=["remove_duplicates"]), frame)


def test_complete_available_keys_keep_existing_duplicate_policy():
    frame = pd.DataFrame({"reading_datetime": ["2020-01-01", "2020-01-01", "2020-01-02"], "value": [1.0, 2.0, 3.0]})

    assert assess_quality(frame).n_duplicates == 1
    pd.testing.assert_frame_equal(preprocess(frame, steps=["remove_duplicates"]), frame.iloc[[0, 2]])
