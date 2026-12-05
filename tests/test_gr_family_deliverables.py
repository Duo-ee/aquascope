"""Rendered catchment figures and table artifacts identify the selected GR model."""

import csv
import io

import pytest

from aquascope.studio.deliverables import figures, tables


def _payload(hydro_model):
    params = {"X1": 280.0, "X2": 1.2, "X3": 85.0, "X4": 2.2}
    if hydro_model in ("gr5j", "gr6j"):
        params["X5"] = 0.4
    if hydro_model == "gr6j":
        params["X6"] = 4.5
    payload = {
        "source": "synthetic",
        "station_id": "example",
        "params": params,
        "monthly": {
            "month": ["2020-01-01", "2020-02-01", "2020-03-01", "2020-04-01"],
            "observed": [2.0, 4.0, 3.0, 5.0],
            "simulated": [2.1, 3.9, 3.1, 4.9],
        },
        "calibration": {"start": "2020-01-01", "end": "2020-02-29", "kge": 0.95, "nse": 0.96},
        "validation": {"start": "2020-03-01", "end": "2020-04-30", "kge": 0.9, "nse": 0.92},
        "scenarios": [
            {
                "label": "wetter",
                "dp_pct": 10,
                "dpet_pct": 0,
                "dt_c": 0,
                "mean_flow_change_pct": 12,
                "q95_change_pct": 8,
                "amax_median_change_pct": 14,
            }
        ],
    }
    if hydro_model is not None:
        payload["hydro_model"] = hydro_model
    return payload


@pytest.mark.parametrize("hydro_model,label", [("gr5j", "GR5J"), ("gr6j", "GR6J"), (None, "GR4J")])
def test_rendered_model_legend_and_captions_follow_the_payload(hydro_model, label):
    payload = _payload(hydro_model)
    drawn = figures.make("model_fit", payload)
    assert drawn is not None
    figure, caption = drawn
    try:
        labels = figure.axes[0].get_legend_handles_labels()[1]
        assert label in labels
        assert set(labels).isdisjoint({"GR4J", "GR5J", "GR6J"} - {label})
        assert f"simulated by {label}" in caption
        # Exercise actual vector and raster rendering, including the legend.
        assert label in figures.svg_bytes(figure).decode("utf-8")
        assert figures.png_bytes(figure).startswith(b"\x89PNG\r\n\x1a\n")
    finally:
        figures.close(figure)

    drawn = figures.make("scenario_bars", payload)
    assert drawn is not None
    figure, caption = drawn
    try:
        assert f"calibrated {label}" in caption
        assert figures.png_bytes(figure).startswith(b"\x89PNG\r\n\x1a\n")
    finally:
        figures.close(figure)


@pytest.mark.parametrize("hydro_model,label", [("gr5j", "GR5J"), ("gr6j", "GR6J"), (None, "GR4J")])
def test_model_table_artifact_captions_follow_the_payload(hydro_model, label):
    payload = _payload(hydro_model)
    artifacts = tables.tables_for(
        "fit",
        "catchment_model",
        payload,
        names=["model_skill", "scenarios"],
    )
    assert len(artifacts) == 2
    for artifact in artifacts:
        assert label in artifact.caption
        assert not any(other in artifact.caption for other in {"GR4J", "GR5J", "GR6J"} - {label})
        rows = list(csv.DictReader(io.StringIO(artifact.data.decode("utf-8"))))
        assert rows
        if artifact.meta["name"] == "model_skill":
            assert any(row["item"] == "parameter X1" and float(row["value"]) == 280.0 for row in rows)
        else:
            assert rows[0]["label"] == "wetter"
