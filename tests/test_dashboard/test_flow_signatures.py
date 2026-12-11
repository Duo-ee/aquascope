"""Flow signatures use statistical percentiles, the FDC uses exceedance."""

from unittest.mock import MagicMock

import pandas as pd
import pytest

from aquascope import workbench


@pytest.fixture
def daily_flows() -> pd.DataFrame:
    # The 5th and 95th percentiles of 1 through 401 are exactly 21 and 381.
    return pd.DataFrame({"date": pd.date_range("2020-01-01", periods=401), "discharge": range(1, 402)})


def test_signature_percentiles_and_exceedances_have_opposite_order(daily_flows):
    report = workbench.signatures(daily_flows)
    sig = report["signatures"]
    assert (sig["q5"], sig["q95"]) == (21, 381)
    assert sig["q5_q95_ratio"] == pytest.approx(21 / 381)
    fdc = workbench.flow_duration(daily_flows)["percentiles"]
    assert fdc["5"] > fdc["95"]
    assert "5th and 95th percentiles" in report["methods"][0]["text"]


def test_dashboard_labels_low_and_high_flow_percentiles(daily_flows, monkeypatch):
    pytest.importorskip("streamlit")
    pytest.importorskip("plotly")
    from aquascope.dashboard.views import hydrology

    ui = MagicMock()
    ui.selectbox.return_value = "discharge"
    columns = [MagicMock() for _ in range(8)]
    ui.columns.side_effect = [columns[:4], columns[4:]]
    monkeypatch.setattr(hydrology, "st", ui)
    hydrology._signatures(daily_flows, workbench.profile(daily_flows))

    metrics = dict(column.metric.call_args.args for column in columns)
    assert metrics["5th percentile (low flow)"] == "21.00"
    assert metrics["95th percentile (high flow)"] == "381.00"
