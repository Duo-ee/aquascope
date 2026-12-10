"""Daily recession lengths and fitted decay times must respect calendar gaps."""

from __future__ import annotations

from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest

from aquascope import workbench
from aquascope.hydrology import identify_recessions, recession_analysis


@pytest.mark.parametrize("omit_missing_row", [False, True])
def test_gap_splits_decay_without_shortening_its_time_constant(omit_missing_row):
    dates = pd.date_range("2024-02-24", periods=11)
    q = pd.Series(100 * np.exp(-np.arange(11) / 5), index=dates)
    q.iloc[5] = np.nan  # Leap day separates two five-day recessions.
    if omit_missing_row:
        q = q.dropna()

    result = recession_analysis(q)

    assert [(s.start, s.end) for s in result.segments] == [
        (dates[0], dates[4]),
        (dates[6], dates[10]),
    ]
    np.testing.assert_array_equal(result.segments[0].discharge, q.iloc[:5])
    np.testing.assert_array_equal(result.segments[1].discharge, q.iloc[-5:])
    assert result.recession_constant == pytest.approx(5)
    assert result.half_life_days == pytest.approx(5 * np.log(2))
    assert result.r_squared == pytest.approx(1)


@pytest.mark.parametrize("index", [None, [0, 1, 2, 0, 1, 2]])
def test_workbench_cannot_join_short_runs_across_new_year_gap(index):
    dates = pd.date_range("2025-12-28", periods=7).delete(3)
    frame = pd.DataFrame({"date": dates, "discharge": [6, 5, 4, 3, 2, 1]}, index=index)
    result = workbench.run("recession", frame, min_length=5)
    assert result["n_segments"] == 0
    assert result["segments"] == []


def test_first_observation_after_gap_can_start_a_segment():
    dates = pd.date_range("2025-01-01", periods=7).delete(1)
    q = pd.Series([6, 5, 4, 3, 2, 1], index=dates)
    (segment,) = identify_recessions(q)
    assert segment.start == dates[1]
    assert segment.end == dates[-1]
    np.testing.assert_array_equal(segment.discharge, q.iloc[1:])


@pytest.mark.parametrize("start", ["2024-03-08 12:00", "2024-11-01 12:00"])
def test_local_days_survive_dst_and_keep_original_timestamps(start):
    dates = pd.date_range(start, periods=5, tz="America/New_York")
    q = pd.Series([5, 4, 3, 2, 1], index=dates).iloc[::-1]
    original = q.copy()
    (segment,) = identify_recessions(q)
    assert segment.start == dates[0]
    assert segment.end == dates[-1]
    np.testing.assert_array_equal(segment.discharge, [5, 4, 3, 2, 1])
    pd.testing.assert_series_equal(q, original)


@pytest.mark.parametrize("offset", [0, 12])
def test_multiple_observations_on_one_day_do_not_count_as_days(offset):
    dates = pd.date_range("2024-01-01", periods=4)
    index = dates.insert(1, dates[0] + pd.Timedelta(hours=offset))
    with pytest.raises(ValueError, match="calendar day"):
        identify_recessions(pd.Series([5, 4, 3, 2, 1], index=index))


def test_observation_with_no_date_is_ambiguous():
    dates = pd.date_range("2024-01-01", periods=4).insert(1, pd.NaT)
    with pytest.raises(ValueError, match="missing dates"):
        identify_recessions(pd.Series([5, 4, 3, 2, 1], index=dates))


def test_workbench_keeps_row_order_for_undated_tables():
    frame = pd.DataFrame({"discharge": [5, 4, 3, 2, 1]})
    result = workbench.run("recession", frame)
    assert result["n_segments"] == 1
    assert result["segments"][0]["n_days"] == 5


def test_dashboard_uses_dates_from_the_selected_table(monkeypatch):
    pytest.importorskip("streamlit")
    pytest.importorskip("plotly")
    from aquascope.dashboard.views import hydrology

    dates = pd.date_range("2024-01-01", periods=7).delete(3)
    frame = pd.DataFrame({"date": dates, "discharge": [6, 5, 4, 3, 2, 1]})
    ui = Mock()
    ui.selectbox.return_value = "discharge"
    ui.slider.return_value = 5
    ui.columns.return_value = [Mock(), Mock(), Mock()]
    monkeypatch.setattr(hydrology, "st", ui)
    hydrology._recession(frame, workbench.profile(frame))
    ui.columns.return_value[1].metric.assert_called_once_with("Segments found", "0")
