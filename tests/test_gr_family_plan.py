"""Studio plan validation and deterministic repair preserve the selected GR model."""

import pytest

from aquascope.studio import catalogue
from aquascope.studio.roles import methodologist


def _catchment(model: str | None, method: str, sid: str = "s1") -> dict:
    args = {"source": "usgs", "station_id": "fixture", "lat": 45.0, "lon": 5.0, "area_km2": 500.0}
    if model is not None:
        args["hydro_model"] = model
    return {"id": sid, "tool": "catchment_model", "arguments": args, "method": method}


@pytest.mark.parametrize("model", ["gr5j", "gr6j"])
def test_explicit_gr_model_survives_real_plan_validation_and_method_repair(model: str) -> None:
    steps = [_catchment(model, f"{model}_calibration")]
    assert catalogue.validate_plan(steps) == []
    assert methodologist._fix_methods(steps, "catchment_response") == []
    assert steps[0]["method"] == f"{model}_calibration"
    assert steps[0]["arguments"]["hydro_model"] == model


def test_catalogue_lists_all_models_with_legacy_default_first() -> None:
    entry = catalogue.get("catchment_model")
    assert entry is not None
    assert entry.methods == ["gr4j_calibration", "gr5j_calibration", "gr6j_calibration"]


def test_old_plan_without_a_model_remains_gr4j() -> None:
    steps = [_catchment(None, "gr4j_calibration")]
    assert catalogue.validate_plan(steps) == []
    assert methodologist._fix_methods(steps, "catchment_response") == []
    assert "hydro_model" not in steps[0]["arguments"]
    assert steps[0]["method"] == "gr4j_calibration"


@pytest.mark.parametrize(
    "model,method,expected",
    [
        ("gr6j", "gr4j_calibration", "gr6j_calibration"),
        ("gr5j", "gr6j_calibration", "gr5j_calibration"),
        (None, "gr6j_calibration", "gr4j_calibration"),
    ],
)
def test_static_contradictions_are_reported_then_repaired_with_a_note(
    model: str | None, method: str, expected: str
) -> None:
    steps = [_catchment(model, method)]
    errors = catalogue.validate_plan(steps, repair=False)
    assert len(errors) == 1 and "hydro_model" in errors[0] and expected in errors[0]
    notes = methodologist._fix_methods(steps, "catchment_response")
    assert len(notes) == 1 and "hydro_model" in notes[0] and expected in notes[0]
    assert steps[0]["method"] == expected
    assert steps[0]["arguments"].get("hydro_model") == model
    assert catalogue.validate_plan(steps) == []


def test_model_result_reference_is_not_treated_as_a_literal_or_default() -> None:
    reference = "{{ result.s1.hydro_model }}"
    steps = [_catchment("gr6j", "gr6j_calibration"), _catchment(reference, "gr6j_calibration", sid="s2")]
    assert catalogue.validate_plan(steps) == []
    assert methodologist._fix_methods(steps, "catchment_response") == []
    assert steps[1]["arguments"]["hydro_model"] == reference
    assert steps[1]["method"] == "gr6j_calibration"


def test_reference_to_unknown_step_still_fails_reference_validation() -> None:
    step = _catchment("{{ result.missing.hydro_model }}", "gr6j_calibration")
    errors = catalogue.validate_plan([step])
    assert len(errors) == 1 and "refers to step 'missing'" in errors[0]


def test_invalid_literal_model_is_not_silently_repaired() -> None:
    steps = [_catchment("gr7j", "gr6j_calibration")]
    assert methodologist._fix_methods(steps, "catchment_response") == []
    errors = catalogue.validate_plan(steps)
    assert len(errors) == 1 and "hydro_model" in errors[0] and "not one of" in errors[0]


def test_selected_model_is_checked_against_its_own_sufficiency_verdict() -> None:
    steps = [_catchment("gr6j", "gr6j_calibration")]
    errors = catalogue.validate_plan(
        steps,
        sufficiency=[
            {"method": "gr4j_calibration", "status": "defensible"},
            {"method": "gr6j_calibration", "status": "not_defensible", "reason": "record too short"},
        ],
    )
    assert len(errors) == 1 and "'gr6j_calibration' not defensible" in errors[0]
