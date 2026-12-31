"""CM-40 tests for the static semantic planner contract."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import inspect
import json
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ValidationError

from wellplot.agent.code_mode import planner as planner_module
from wellplot.agent.code_mode.planner import (
    PlannerSemanticError,
    PlannerSemanticFailure,
    ReportTask,
    SectionTask,
    SemanticOperation,
    SemanticPlan,
    SemanticPlanner,
    _attach_request_obligations,
    _canonical_plan_from_wire,
    _correction_request,
    _PlannerWirePlan,
    _safe_plan_for_correction,
    _safe_source_summary,
    _safe_task_for_correction,
    _schema_correction_request,
    validate_semantic_plan,
)
from wellplot.agent.direct_notebook import _load_document_context
from wellplot.agent.inspection import AuthoringInspectionFacade
from wellplot.agent.providers.base import (
    ProviderFailureCategory,
    ProviderMetrics,
    ProviderRequestError,
    StructuredGenerationRequest,
    StructuredGenerationResult,
)
from wellplot.agent.providers.openai_compat_v2 import OpenAICompatibleBackendV2
from wellplot.agent.providers.response_diagnostics import (
    SECTION_OPERATION_INVENTORY_REASON,
    ProviderResponseFailureReason,
    ProviderSchemaValidationIssue,
    ProviderSchemaValidationShape,
    StructuredResponseProviderError,
    schema_validation_shape,
)
from wellplot.capabilities import CapabilityRegistry, CapabilitySpec, create_builtin_registry


def test_slice4_qwen4_replies_remain_locally_invalid() -> None:
    """Preserve advertised-schema parity separately from lost scientific intent."""
    evidence = json.loads(
        (
            Path(__file__).parent / "fixtures/slice4_qwen4_engineering_planner_replies.json"
        ).read_text()
    )
    initial, correction = map(json.loads, evidence["responses"])
    for reply in (initial, correction):
        Draft202012Validator(_PlannerWirePlan.model_json_schema()).validate(reply)
        with pytest.raises(ValidationError):
            _PlannerWirePlan.model_validate(reply)
        (section,) = reply["section_tasks"]
        assert section["existing_section_hint"] == "Main Log"
        assert section["source_hints"] == ["fixture.las"]
        assert section["operations"]
    assert initial.get("report_task") is None
    assert not initial["section_tasks"][0].get("capability_ids")
    corrected_section = correction["section_tasks"][0]
    assert not corrected_section.get("scope_ref")
    assert not corrected_section.get("capability_ids")
    (scale_operation,) = corrected_section["operations"]
    assert {field["field"]: field["value"] for field in scale_operation["field_values"]} == {
        "scale_kind": "linear",
        "scale_minimum": 8.0,
        "scale_maximum": 122.0,
    }
    (report_operation,) = correction["report_task"]["operations"]
    assert "target_clue" not in report_operation
    assert report_operation["field_values"] == [
        {"field": "title", "state": "SET", "value": "LAS Engineering Check"}
    ]


@dataclass
class _RecordedBackend:
    """Fake structured backend that records the single planner request."""

    payload: object
    requests: list[StructuredGenerationRequest] = field(default_factory=list)
    response_models: list[type[BaseModel]] = field(default_factory=list)

    async def generate_structured(
        self,
        request: StructuredGenerationRequest,
        *,
        response_model: type[BaseModel],
    ) -> StructuredGenerationResult[BaseModel]:
        """Validate the recorded response through the supplied static model."""
        self.requests.append(request)
        self.response_models.append(response_model)
        return StructuredGenerationResult(
            value=response_model.model_validate(self.payload),
            metrics=ProviderMetrics(),
        )

    async def generate_program(self, request: object) -> object:
        """Keep the fake explicit if the planner accidentally uses program generation."""
        raise AssertionError(f"Unexpected program generation request: {request!r}")


@dataclass
class _SequenceBackend:
    """Fake structured backend returning one configured response per call."""

    responses: list[object]
    requests: list[StructuredGenerationRequest] = field(default_factory=list)
    response_models: list[type[BaseModel]] = field(default_factory=list)

    async def generate_structured(
        self,
        request: StructuredGenerationRequest,
        *,
        response_model: type[BaseModel],
    ) -> StructuredGenerationResult[BaseModel]:
        """Return the next response or raise its configured exception."""
        self.requests.append(request)
        self.response_models.append(response_model)
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return StructuredGenerationResult(
            value=response_model.model_validate(response),
            metrics=ProviderMetrics(),
        )

    async def generate_program(self, request: object) -> object:
        """Keep the fake explicit if the planner accidentally uses programs."""
        raise AssertionError(f"Unexpected program generation request: {request!r}")


def _plan_payload() -> dict[str, object]:
    """Return a semantic plan without canonical document identities."""
    return {
        "version": "wellplot.semantic-plan.v2",
        "summary": "Add a CBL presentation section.",
        "report_task": {
            "goal": "Preserve the existing report heading.",
            "capability_ids": ("report.standard",),
            "requirements": ("Keep the current heading layout.",),
            "operations": (
                {
                    "local_ref": "preserve_report_heading",
                    "scope_ref": "report",
                    "verb": "ENSURE",
                    "object_kind": "report_field",
                    "semantic_ref": "report_heading",
                },
            ),
        },
        "section_tasks": (
            {
                "goal": "Show the main CBL and VDL interpretation.",
                "scientific_outcomes": [],
                "capability_ids": ("section.log_plot", "track.normal", "binding.curve"),
                "existing_section_hint": "Main Pass",
                "scope_ref": "main_pass",
                "source_hints": ("use the staged CBL DLIS",),
                "requirements": ("Include depth and cement-bond measurements.",),
                "constraints": ("Keep the section readable.",),
                "operations": (
                    {
                        "local_ref": "ensure_main_pass",
                        "scope_ref": "main_pass",
                        "verb": "ENSURE",
                        "object_kind": "section",
                        "semantic_ref": "main_pass_section",
                    },
                ),
            },
        ),
        "unresolved_requirements": (),
    }


def _scale_scope_plan_payload(*scope_names: str) -> dict[str, object]:
    """Return one complete scale operation for each named planner scope."""
    return {
        "version": "wellplot.semantic-plan.v2",
        "summary": "Apply the requested CBL scale changes.",
        "section_tasks": [
            {
                "goal": f"Set the CBL scale in {scope_name}.",
                "capability_ids": ["section.log_plot", "track.normal", "binding.curve"],
                "existing_section_hint": scope_name,
                "requirements": [],
                "constraints": [],
                "scope_ref": scope_name.casefold().replace(" ", "_"),
                "operations": [
                    {
                        "local_ref": f"set_cbl_{field}_{index}",
                        "scope_ref": scope_name.casefold().replace(" ", "_"),
                        "verb": "SET",
                        "object_kind": "binding",
                        "target_clue": "CBL",
                        "field_values": [{"field": field, "state": "SET", "value": value}],
                    }
                    for field, value in (
                        ("scale_kind", "linear"),
                        ("scale_minimum", 0.0),
                        ("scale_maximum", 100.0),
                    )
                ],
            }
            for index, scope_name in enumerate(scope_names)
        ],
    }


def _cbl_smoke_001_planner_responses() -> tuple[str, dict[str, object], dict[str, object]]:
    """Load the exact initial and corrective planner bodies from smoke 001."""
    evidence = json.loads(
        (
            Path(__file__).parent / "fixtures/cbl_engineering_smoke_001_planner_responses.json"
        ).read_text()
    )
    exchanges = evidence["exchanges"]
    for exchange in exchanges:
        assert (
            hashlib.sha256(exchange["response_content"].encode()).hexdigest()
            == (exchange["response_content_sha256"])
        )
    initial, correction = (json.loads(exchange["response_content"]) for exchange in exchanges)
    return evidence["stimulus"], initial, correction


def test_cbl_smoke_001_compiled_mixed_facts_are_in_planner_request() -> None:
    """The planner receives established report and section ownership before generation."""
    request, initial, captured_correction = _cbl_smoke_001_planner_responses()
    backend = _SequenceBackend(responses=[initial, captured_correction])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(PlannerSemanticFailure):
        asyncio.run(planner.plan(request=request, mode="reconstruct", timeout_seconds=5))

    prompt = backend.requests[0].user_prompt
    compiled_block = prompt.split("COMPILED REQUEST FACTS (authoritative):\n", 1)[1]
    compiled = json.loads(compiled_block)
    facts = compiled["facts"]
    report_fact = next(
        fact for fact in facts if fact["owner_kind"] == "report" and fact["field"] == "metadata"
    )
    assert report_fact == {
        "planner_task": "report_task",
        "owner_kind": "report",
        "owner_ref": "well",
        "field": "metadata",
        "state": "SET",
        "value": "CBL Engineering Smoke",
        "scope": "task",
    }
    assert any(
        fact["owner_kind"] == "section" and fact["owner_ref"] == "Main Pass" for fact in facts
    )
    assert any(fact["owner_kind"] == "track" and fact["owner_ref"] == "Combo" for fact in facts)
    assert any(fact["owner_kind"] == "binding" and fact["value"] == "CBL" for fact in facts)
    assert "include both report_task and the matching section_tasks" in compiled["guidance"]
    assert not {"requirement_id", "request_sha256", "provenance", "scope_key"}.intersection(
        set().union(*(fact.keys() for fact in facts))
    )


def test_cbl_smoke_001_captured_correction_cannot_change_section_plan() -> None:
    """The actual out-of-scope response stays rejected under task-creation scope."""
    request, initial, captured_correction = _cbl_smoke_001_planner_responses()
    backend = _SequenceBackend(responses=[initial, captured_correction])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(PlannerSemanticFailure) as caught:
        asyncio.run(planner.plan(request=request, mode="reconstruct", timeout_seconds=5))

    assert caught.value.code == "unauthorized_correction_change"
    correction_context = json.loads(
        backend.requests[1].user_prompt.split("Correction context:\n", 1)[1]
    )
    diagnostic = correction_context["diagnostic"]
    assert diagnostic["repair_contract"] == "create_missing_report_task"
    assert diagnostic["authorized_repair_scope"] == ["/report_task"]
    assert diagnostic["missing_compiled_requirements"] == [
        {
            "planner_task": "report_task",
            "owner_kind": "report",
            "owner_ref": "well",
            "field": "metadata",
            "state": "SET",
            "value": "CBL Engineering Smoke",
            "scope": "task",
        }
    ]
    assert "Preserve summary, section_tasks, and unresolved_semantics exactly" in (
        backend.requests[1].user_prompt
    )


def test_cbl_smoke_001_valid_report_repair_preserves_section_plan() -> None:
    """One missing report task can be added without changing its valid section sibling."""
    request, initial, _ = _cbl_smoke_001_planner_responses()
    corrected = json.loads(json.dumps(initial))
    corrected["report_task"] = {
        "goal": "Set the well metadata to CBL Engineering Smoke.",
        "capability_ids": ["report.standard"],
        "operations": [
            {
                "local_ref": "set-well-metadata",
                "scope_ref": "report",
                "verb": "SET",
                "object_kind": "report_field",
                "target_clue": "well",
                "field_values": [
                    {
                        "field": "metadata",
                        "state": "SET",
                        "value": "CBL Engineering Smoke",
                    }
                ],
            }
        ],
    }
    backend = _SequenceBackend(responses=[initial, corrected])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    plan = asyncio.run(planner.plan(request=request, mode="reconstruct", timeout_seconds=5))

    assert len(backend.requests) == 2
    assert plan.report_task is not None
    assert plan.report_task.obligations
    assert plan.requirement_compilation is not None
    assert [item.model_dump(mode="json") for item in plan.report_task.obligations] == [
        item.model_dump(mode="json")
        for item in plan.requirement_compilation.requirements.requirements
        if item.owner_kind is planner_module.OwnerKind.REPORT
    ]
    assert len(plan.section_tasks) == 1
    section = plan.section_tasks[0]
    assert section.goal == initial["section_tasks"][0]["goal"]
    assert any(operation.target_clue == "Combo" for operation in section.operations)
    assert any(fact.field == "channel" and fact.value == "CBL" for fact in section.obligations)


def _captured_duplicate_scope_plan() -> dict[str, object]:
    """Return the safe validated planner projection captured by binding smoke 001."""
    return {
        "version": "wellplot.semantic-plan.v2",
        "summary": "Add the requested tracks to Main Log.",
        "section_tasks": (
            {
                "goal": (
                    "Add a new normal track titled 'Bond Index' with width 34 mm. "
                    "Bind the scalar source channel 'BI' to this track using a "
                    "linear scale from 0 to 1, color #111111, and line width 0.8."
                ),
                "capability_ids": ("track.normal", "binding.curve"),
                "existing_section_hint": "Main Log",
                "scope_ref": "main_log",
                "source_hints": ("CBL_Main_REV1.las",),
                "requirements": (
                    "Track Title: Bond Index",
                    "Track Kind: normal",
                    "Track Width: 34 mm",
                    "Binding Source Mnemonic: BI",
                    "Binding Scale Type: linear",
                    "Binding Scale Min: 0",
                    "Binding Scale Max: 1",
                    "Binding Color: #111111",
                    "Binding Line Width: 0.8",
                ),
                "constraints": (),
                "operations": (
                    {
                        "local_ref": "create_bond_index_track",
                        "scope_ref": "main_log",
                        "verb": "CREATE",
                        "object_kind": "track",
                        "semantic_ref": "bond_index_track",
                        "field_values": (
                            {"field": "title", "state": "SET", "value": "Bond Index"},
                            {"field": "kind", "state": "SET", "value": "normal"},
                            {"field": "width_mm", "state": "SET", "value": 34},
                        ),
                    },
                ),
            },
            {
                "goal": (
                    "Add a new normal track titled 'Gamma Ray' with width 26 mm. "
                    "Bind the scalar source channel 'GR_STGC' to this track using "
                    "a linear scale from 0 to 150, color #16a34a, and line width 0.8."
                ),
                "capability_ids": ("track.normal", "binding.curve"),
                "existing_section_hint": "Main Log",
                "scope_ref": "main_log",
                "source_hints": ("CBL_Main_REV1.las",),
                "requirements": (
                    "Track Title: Gamma Ray",
                    "Track Kind: normal",
                    "Track Width: 26 mm",
                    "Binding Source Mnemonic: GR_STGC",
                    "Binding Scale Type: linear",
                    "Binding Scale Min: 0",
                    "Binding Scale Max: 150",
                    "Binding Color: #16a34a",
                    "Binding Line Width: 0.8",
                ),
                "constraints": (),
                "operations": (
                    {
                        "local_ref": "create_gamma_ray_track",
                        "scope_ref": "main_log",
                        "verb": "CREATE",
                        "object_kind": "track",
                        "semantic_ref": "gamma_ray_track",
                        "field_values": (
                            {"field": "title", "state": "SET", "value": "Gamma Ray"},
                            {"field": "kind", "state": "SET", "value": "normal"},
                            {"field": "width_mm", "state": "SET", "value": 26},
                        ),
                    },
                ),
            },
        ),
    }


def _consolidated_duplicate_scope_plan() -> dict[str, object]:
    """Return the exact content-preserving one-task correction for smoke 001."""
    original = _captured_duplicate_scope_plan()
    tasks = original["section_tasks"]
    return {
        "version": original["version"],
        "summary": original["summary"],
        "section_tasks": (
            {
                "goal": "\n".join(task["goal"] for task in tasks),
                "capability_ids": ("track.normal", "binding.curve"),
                "existing_section_hint": "Main Log",
                "scope_ref": tasks[0]["scope_ref"],
                "source_hints": ("CBL_Main_REV1.las",),
                "requirements": tuple(item for task in tasks for item in task["requirements"]),
                "constraints": (),
                "operations": tuple(item for task in tasks for item in task["operations"]),
            },
        ),
    }


def _captured_duplicate_scope_request() -> str:
    """Return the exact non-scientific request used by the binding smoke."""
    return (
        "In the Main Log section, add two normal tracks while preserving the existing tracks.\n"
        "Track Bond Index: normal, width 34 mm.\n"
        "Track Gamma Ray: normal, width 26 mm.\n"
        "On Bond Index: BI -> Bond Index, linear 0..1, #111111, width 0.8.\n"
        "On Gamma Ray: GR_STGC -> Gamma Ray, linear 0..150, #16a34a, width 0.8."
    )


def test_semantic_schema_contains_no_document_identity_fields() -> None:
    """The static v2 schema cannot ask the provider for canonical object IDs."""
    schema_text = json.dumps(_PlannerWirePlan.model_json_schema(), sort_keys=True)
    forbidden = {
        "component_id",
        "target_id",
        "parent_component_id",
        "binding_id",
        "section_id",
        "source_path",
        "source_format",
        "slot_id",
        "data_source",
        "components",
    }

    assert not forbidden.intersection(schema_text)
    assert "existing_section_hint" in schema_text
    assert "capability_ids" in schema_text
    assert "RequestObligation" not in schema_text
    assert "request_sha256" not in schema_text
    assert "span_sha256" not in schema_text
    assert "start_byte" not in schema_text
    assert "end_byte" not in schema_text


@pytest.mark.parametrize("scope", ["report", "section"])
@pytest.mark.parametrize(
    ("verb", "states", "accepted"),
    [
        pytest.param("SET", ("SET",), True, id="set-one"),
        pytest.param("SET", None, False, id="set-missing"),
        pytest.param("SET", (), False, id="set-empty"),
        pytest.param("SET", ("SET", "SET"), False, id="set-multiple"),
        pytest.param("SET", ("CLEAR",), True, id="set-clear"),
        pytest.param("CREATE", ("SET", "SET"), True, id="create-multiple"),
    ],
)
def test_provider_advertises_set_cardinality_in_both_task_paths(
    scope: str, verb: str, states: tuple[str, ...] | None, accepted: bool
) -> None:
    """Check the actual adapter schema and the unchanged local validation path."""
    operation: dict[str, object] = {
        "local_ref": "set-heading",
        "scope_ref": scope,
        "verb": verb,
        "object_kind": "report_field" if scope == "report" else "section",
    }
    if verb == "SET":
        operation["target_clue"] = "the current heading"
    else:
        operation["semantic_ref"] = "new-heading"
    if states is not None:
        operation["field_values"] = [
            {"field": name, "state": state, "value": None if state == "CLEAR" else "Heading"}
            for name, state in zip(("title", "subtitle"), states, strict=False)
        ]
    task = {"goal": "Set a heading.", "operations": [operation]}
    payload: dict[str, object] = {"version": "wellplot.semantic-plan.v2", "summary": "Heading."}
    if scope == "report":
        payload["report_task"] = task
    else:
        payload["section_tasks"] = [
            {
                **task,
                "scope_ref": scope,
                "capability_ids": ["section.log_plot"],
                "existing_section_hint": "Main Log",
            }
        ]

    calls: list[dict[str, object]] = []

    async def create(**arguments: object) -> object:
        calls.append(arguments)
        choice = SimpleNamespace(
            message=SimpleNamespace(role="assistant", content=json.dumps(payload)),
            finish_reason="stop",
        )
        return SimpleNamespace(choices=[choice], usage=None)

    backend = OpenAICompatibleBackendV2(
        model="local-test",
        client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))),
        structured_output="json_schema",
    )
    request = StructuredGenerationRequest(
        system_prompt="System", user_prompt="User", timeout_seconds=5
    )
    result = backend.generate_structured(request, response_model=_PlannerWirePlan)
    if accepted:
        assert isinstance(asyncio.run(result).value, _PlannerWirePlan)
    else:
        with pytest.raises(StructuredResponseProviderError) as caught:
            asyncio.run(result)
        assert caught.value.response_reason == ProviderResponseFailureReason.SCHEMA_VALIDATION
    (call,) = calls
    response_format = call["response_format"]
    assert response_format["type"] == "json_schema"
    assert response_format["json_schema"]["strict"] is True
    schema = response_format["json_schema"]["schema"]
    assert schema == _PlannerWirePlan.model_json_schema()
    assert Draft202012Validator(schema).is_valid(payload) is accepted
    assert Draft202012Validator(SemanticOperation.model_json_schema()).is_valid(operation)


def test_provider_schema_requires_work_unit_and_revision_hint_key() -> None:
    """The emitted schema carries settled structural requirements."""
    schema = _PlannerWirePlan.model_json_schema()
    section_schema = schema["$defs"]["_PlannerWireSectionTask"]
    assert set(section_schema["required"]) == {"goal", "existing_section_hint"}
    assert "anyOf" not in section_schema
    assert section_schema["additionalProperties"] is False
    assert "version" in schema["required"]
    assert list(Draft202012Validator(schema).iter_errors({"summary": "No work"}))
    assert list(
        Draft202012Validator(schema).iter_errors({"summary": "No work", "report_task": None})
    )
    assert list(
        Draft202012Validator(schema).iter_errors({"summary": "No work", "section_tasks": []})
    )
    assert list(
        Draft202012Validator(schema).iter_errors(
            {"summary": "No work", "report_task": None, "section_tasks": []}
        )
    )
    report_only = {
        "version": "wellplot.semantic-plan.v2",
        "summary": "Update the report.",
        "report_task": {
            "goal": "Update the report.",
            "operations": [
                {
                    "local_ref": "set_report_title",
                    "scope_ref": "report",
                    "verb": "SET",
                    "object_kind": "report_field",
                    "target_clue": "report title",
                    "field_values": [{"field": "title", "state": "SET", "value": "New report"}],
                }
            ],
        },
    }
    assert not list(Draft202012Validator(schema).iter_errors(report_only))
    section_only = {
        "version": "wellplot.semantic-plan.v2",
        "summary": "Build a section.",
        "section_tasks": [
            {
                "goal": "Build the section.",
                "capability_ids": ["section.log_plot"],
                "existing_section_hint": None,
                "scope_ref": "main_scope",
                "operations": [
                    {
                        "local_ref": "create_section",
                        "scope_ref": "main_scope",
                        "verb": "CREATE",
                        "object_kind": "section",
                        "semantic_ref": "main_section",
                    }
                ],
            }
        ],
    }
    assert not list(Draft202012Validator(schema).iter_errors(section_only))
    missing_operations = json.loads(json.dumps(section_only))
    del missing_operations["section_tasks"][0]["operations"]
    assert Draft202012Validator(schema).is_valid(missing_operations)
    with pytest.raises(ValidationError, match="complete operation inventory"):
        _PlannerWirePlan.model_validate(missing_operations)
    assert _PlannerWirePlan.model_validate(
        {
            "version": "wellplot.semantic-plan.v2",
            "summary": "Reconstruct a section.",
            "section_tasks": [
                {
                    "goal": "Build the section.",
                    "capability_ids": ["section.log_plot"],
                    "existing_section_hint": None,
                    "scope_ref": "main_scope",
                    "operations": [
                        {
                            "local_ref": "create_section",
                            "scope_ref": "main_scope",
                            "verb": "CREATE",
                            "object_kind": "section",
                            "semantic_ref": "main_section",
                        }
                    ],
                }
            ],
        }
    )
    with pytest.raises(ValidationError):
        _PlannerWirePlan.model_validate(
            {
                "version": "wellplot.semantic-plan.v2",
                "summary": "Reconstruct a section.",
                "section_tasks": [
                    {"goal": "Build the section.", "capability_ids": ["section.log_plot"]}
                ],
            }
        )


def test_report_wire_schema_requires_explicit_operation_or_delegation_form() -> None:
    """Advertise and validate the two exclusive report-task representations."""
    schema = _PlannerWirePlan.model_json_schema()
    delegation = {
        "version": "wellplot.semantic-plan.v2",
        "summary": "Update compiled report fields.",
        "report_task": {
            "goal": "Update compiled report fields.",
            "capability_ids": ["report.standard"],
            "delegation": "compiled_obligations",
            "operations": [],
        },
    }
    explicit_operation = {
        "version": "wellplot.semantic-plan.v2",
        "summary": "Update the report title.",
        "report_task": {
            "goal": "Update the report title.",
            "operations": [
                {
                    "local_ref": "set-title",
                    "scope_ref": "report",
                    "verb": "SET",
                    "object_kind": "report_field",
                    "target_clue": "title",
                    "field_values": [{"field": "title", "state": "SET", "value": "Review"}],
                }
            ],
        },
    }
    invalid_forms = []
    unmarked_empty = json.loads(json.dumps(delegation))
    del unmarked_empty["report_task"]["delegation"]
    invalid_forms.append(unmarked_empty)
    delegated_with_operations = json.loads(json.dumps(delegation))
    delegated_with_operations["report_task"]["operations"] = explicit_operation["report_task"][
        "operations"
    ]
    invalid_forms.append(delegated_with_operations)
    delegated_with_presentation = json.loads(json.dumps(delegation))
    delegated_with_presentation["report_task"]["presentation_constraints"] = [
        {
            "scope_ref": "report",
            "item_ref": "set-title",
            "relation": "before",
            "anchor_ref": "set-title",
        }
    ]
    invalid_forms.append(delegated_with_presentation)
    delegated_unknown = json.loads(json.dumps(delegation))
    delegated_unknown["report_task"]["delegation"] = "all_report_facts"
    invalid_forms.append(delegated_unknown)
    delegated_extra_field = json.loads(json.dumps(delegation))
    delegated_extra_field["report_task"]["operation_mode"] = "host"
    invalid_forms.append(delegated_extra_field)

    assert Draft202012Validator(schema).is_valid(delegation)
    assert _PlannerWirePlan.model_validate(delegation).report_task is not None
    assert Draft202012Validator(schema).is_valid(explicit_operation)
    assert _PlannerWirePlan.model_validate(explicit_operation).report_task is not None
    for payload in invalid_forms:
        assert not Draft202012Validator(schema).is_valid(payload)
        with pytest.raises(ValidationError):
            _PlannerWirePlan.model_validate(payload)


_CAPTURED_D4_L01_T2_RESPONSES = (
    json.loads(
        r"""{
          "summary": "Revise the 'Main Log' section to update the Gamma Ray curve """
        r"""binding scale from 0–100 to 5–125.",
          "unresolved_requirements": [],
          "obligations": [
            {
              "kind": "preservation",
              "owner_kind": "binding",
              "owner_ref": "Gamma Ray curve in Main Log",
              "field": "label",
              "request_sha256": "7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b",
              "start_byte": 0,
              "end_byte": 10,
              "span_sha256": "1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b"
            },
            {
              "kind": "preservation",
              "owner_kind": "binding",
              "owner_ref": "Gamma Ray curve in Main Log",
              "field": "color",
              "request_sha256": "2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b3c",
              "start_byte": 0,
              "end_byte": 10,
              "span_sha256": "2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b3c"
            },
            {
              "kind": "preservation",
              "owner_kind": "binding",
              "owner_ref": "Gamma Ray curve in Main Log",
              "field": "width_mm",
              "request_sha256": "3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b3c4d",
              "start_byte": 0,
              "end_byte": 10,
              "span_sha256": "3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b3c4d"
            }
          ]
        }"""
    ),
    json.loads(
        r"""{
          "summary": "Revise the 'Main Log' section to update the Gamma Ray curve """
        r"""scale to a linear 5–125 range.",
          "unresolved_requirements": [],
          "obligations": [
            {
              "kind": "preservation",
              "owner_kind": "section",
              "owner_ref": "existing_section_hint",
              "field": "title",
              "request_sha256": "0000000000000000000000000000000000000000000000000000000000000000",
              "start_byte": 0,
              "end_byte": 100,
              "span_sha256": "0000000000000000000000000000000000000000000000000000000000000000"
            },
            {
              "kind": "preservation",
              "owner_kind": "section",
              "owner_ref": "existing_section_hint",
              "field": "subtitle",
              "request_sha256": "0000000000000000000000000000000000000000000000000000000000000000",
              "start_byte": 0,
              "end_byte": 100,
              "span_sha256": "0000000000000000000000000000000000000000000000000000000000000000"
            }
          ]
        }"""
    ),
)


@pytest.mark.parametrize("captured_response", _CAPTURED_D4_L01_T2_RESPONSES)
def test_captured_planner_responses_are_rejected_at_wire_boundary(
    captured_response: dict[str, object],
) -> None:
    """The exact captured responses remain rejected at the wire boundary."""
    with pytest.raises(ValidationError):
        _PlannerWirePlan.model_validate(captured_response)


def _campaign_003_captured_planner_payload(call_index: int) -> dict[str, object]:
    """Load one exact planner JSON payload from the immutable campaign capture."""
    evidence = json.loads(
        (
            Path(__file__).parent / "fixtures/cbl_campaign_003_captured_http_responses.json"
        ).read_text(encoding="utf-8")
    )
    response = next(
        item for item in evidence["responses"] if item["logical_call_index"] == call_index
    )
    body = base64.b64decode(response["response_body_base64"], validate=True)
    assert hashlib.sha256(body).hexdigest() == response["response_sha256"]
    envelope = json.loads(body)
    return json.loads(envelope["choices"][0]["message"]["content"])


@pytest.mark.parametrize("call_index", [1, 6])
def test_campaign_003_captured_task_semantic_ref_remains_rejected(call_index: int) -> None:
    """Both captured task-level semantic refs remain forbidden, not repaired."""
    payload = _campaign_003_captured_planner_payload(call_index)

    with pytest.raises(ValidationError) as caught:
        _PlannerWirePlan.model_validate(payload)

    assert any(
        issue["type"] == "extra_forbidden" and issue["loc"][-1:] == ("semantic_ref",)
        for issue in caught.value.errors()
    )


def test_campaign_003_valid_correction_and_compact_form_remain_admitted() -> None:
    """The valid captured repair and independent compact representation remain valid."""
    captured = _PlannerWirePlan.model_validate(_campaign_003_captured_planner_payload(2))
    assert all(
        task.operations and task.capability_ids and task.scope_ref
        for task in captured.section_tasks
    )
    assert all(task.scalar_intent is None for task in captured.section_tasks)

    compact = _PlannerWirePlan.model_validate(
        {
            "version": "wellplot.semantic-plan.v2",
            "summary": "Plot the requested physical channel.",
            "section_tasks": [
                {
                    "goal": "Plot GR on the requested track.",
                    "existing_section_hint": None,
                    "scalar_intent": {
                        "action": "plot_curve",
                        "channel_kind": "physical",
                        "channel_clue": "GR",
                        "target_clue": "Main",
                    },
                }
            ],
        }
    )
    assert compact.section_tasks[0].scalar_intent is not None
    assert not compact.section_tasks[0].operations


def test_campaign_003_missing_task_scope_has_specific_safe_feedback() -> None:
    """The exact captured missing-scope failure yields bounded actionable guidance."""
    payload = _campaign_003_captured_planner_payload(7)
    with pytest.raises(ValidationError) as caught:
        _PlannerWirePlan.model_validate(payload)

    shape = schema_validation_shape(caught.value, _PlannerWirePlan.model_json_schema())
    assert shape is not None
    inventory_issues = [
        issue for issue in shape.issues if issue.reason == SECTION_OPERATION_INVENTORY_REASON
    ]
    assert inventory_issues

    failure = StructuredResponseProviderError(
        "Planner returned invalid structured output.",
        response_reason=ProviderResponseFailureReason.SCHEMA_VALIDATION,
        validation_shape=shape,
    )
    diagnostic = planner_module._schema_failure_diagnostic(failure)
    guidance = (
        "For an operation-form section task, provide task-level scope_ref, "
        "nonempty capability_ids, and a nonempty operations inventory; keep "
        "nested operation scope_ref and semantic_ref on their operations. "
        "Do not apply these fields to scalar_intent compact tasks."
    )
    assert all(issue.reason == SECTION_OPERATION_INVENTORY_REASON for issue in inventory_issues)
    assert all(
        issue["reason"] == SECTION_OPERATION_INVENTORY_REASON for issue in diagnostic["issues"]
    )
    assert all(issue["constraint"] == guidance for issue in diagnostic["issues"])


def test_wire_plan_converts_once_then_receives_host_provenance() -> None:
    """Semantic DTO conversion precedes the existing deterministic attachment."""
    request = (
        'Append a 30 mm normal track named "Resistivity QC" to Main Log. '
        'Plot ILD on it as "Resistivity QC" with a logarithmic 0.2-2000 scale.'
    )
    wire = _PlannerWirePlan.model_validate(
        {
            "version": "wellplot.semantic-plan.v2",
            "summary": "Add the requested resistivity track.",
            "section_tasks": [
                {
                    "goal": "Add the resistivity quality-control track.",
                    "capability_ids": [
                        "section.log_plot",
                        "track.normal",
                        "binding.curve",
                    ],
                    "existing_section_hint": "Main Log",
                    "scope_ref": "main_log",
                    "operations": [
                        {
                            "local_ref": "create_resistivity_track",
                            "scope_ref": "main_log",
                            "verb": "CREATE",
                            "object_kind": "track",
                            "semantic_ref": "resistivity_qc",
                        }
                    ],
                    "requirements": [request],
                }
            ],
        }
    )
    canonical = _canonical_plan_from_wire(wire)
    attached = _attach_request_obligations(canonical, request)

    assert isinstance(canonical, SemanticPlan)
    assert attached.obligations
    assert all(task.obligations for task in attached.section_tasks)
    assert {item.field for item in attached.obligations} >= {"title", "kind", "width_mm"}


def test_versioned_plan_carries_scoped_semantic_operations_without_host_identity() -> None:
    """Convert the versioned proposal once while retaining the existing plan boundary."""
    payload = {
        "version": "wellplot.semantic-plan.v2",
        "summary": "Add Bond Index to Main Log.",
        "section_tasks": [
            {
                "goal": "Add the requested curve to Main Log.",
                "capability_ids": ["section.log_plot", "track.normal", "binding.curve"],
                "existing_section_hint": "Main Log",
                "scope_ref": "main_scope",
                "operations": [
                    {
                        "local_ref": "create_bi_track",
                        "scope_ref": "main_scope",
                        "verb": "CREATE",
                        "object_kind": "track",
                        "semantic_ref": "bond_index",
                        "field_values": [
                            {"field": "title", "state": "SET", "value": "Bond Index"},
                            {"field": "kind", "state": "SET", "value": "normal"},
                            {"field": "width_mm", "state": "SET", "value": 34},
                        ],
                    },
                    {
                        "local_ref": "create_bi_binding",
                        "scope_ref": "main_scope",
                        "verb": "CREATE",
                        "object_kind": "binding",
                        "semantic_ref": "bond_index_curve",
                        "parent_ref": "bond_index",
                        "condition": {
                            "predicate": "source_channel_available",
                            "evidence_kind": "inspected_source",
                            "evidence_ref": "source_main",
                            "channel_clue": "BI",
                        },
                        "field_values": [
                            {"field": "channel", "state": "SET", "value": "BI"},
                            {"field": "scale_minimum", "state": "SET", "value": 0},
                            {"field": "scale_maximum", "state": "SET", "value": 1},
                        ],
                    },
                ],
                "presentation_constraints": [],
            }
        ],
    }

    wire = _PlannerWirePlan.model_validate(payload)
    canonical = _canonical_plan_from_wire(wire)
    serialized_schema = json.dumps(_PlannerWirePlan.model_json_schema(), sort_keys=True)
    assert canonical.version == "wellplot.semantic-plan.v2"
    assert [operation.local_ref for operation in canonical.section_tasks[0].operations] == [
        "create_bi_track",
        "create_bi_binding",
    ]
    assert "RequestObligation" not in serialized_schema
    assert "request_sha256" not in serialized_schema
    assert "canonical_path" not in serialized_schema
    assert "section_id" not in serialized_schema


def test_operation_schema_accepts_large_batch_without_invented_numeric_cap() -> None:
    """Represent twenty requested objects without applying an unstated cap."""
    operations = [
        {
            "local_ref": f"create_track_{index}",
            "scope_ref": "main_scope",
            "verb": "CREATE",
            "object_kind": "track",
            "semantic_ref": f"track_{index}",
            "field_values": [
                {"field": "title", "state": "SET", "value": f"Track {index}"},
                {"field": "kind", "state": "SET", "value": "normal"},
            ],
        }
        for index in range(20)
    ]
    payload = _plan_payload()
    task = dict(payload["section_tasks"][0])
    task.update({"scope_ref": "main_scope", "operations": operations})
    payload["section_tasks"] = (task,)

    plan = _PlannerWirePlan.model_validate(payload)
    assert len(plan.section_tasks[0].operations) == 20


def test_operations_support_report_and_multiple_independent_section_scopes() -> None:
    """A plan may combine report work with one task per distinct section scope."""
    payload = _plan_payload()
    original = dict(payload["section_tasks"][0])
    second_scope = {
        **original,
        "existing_section_hint": "Repeat Pass",
        "scope_ref": "repeat_pass",
        "operations": [
            {
                **original["operations"][0],
                "local_ref": "ensure_repeat_pass",
                "scope_ref": "repeat_pass",
                "semantic_ref": "repeat_pass_section",
            }
        ],
    }
    payload["section_tasks"] = (original, second_scope)

    plan = _PlannerWirePlan.model_validate(payload)

    assert plan.report_task is not None and plan.report_task.operations
    assert [task.scope_ref for task in plan.section_tasks] == ["main_pass", "repeat_pass"]


@pytest.mark.parametrize("preserved_scope", ["Repeat Pass", "Gamma Ray"])
def test_preservation_only_section_scope_does_not_require_planner_task(
    preserved_scope: str,
) -> None:
    """Keep preserved sections in host provenance, not the planner task bijection."""
    preservation_clause = (
        f"Keep the existing {preserved_scope} section unchanged."
        if preserved_scope == "Gamma Ray"
        else "Leave the Repeat Pass and all other content unchanged."
    )
    request = (
        f"In the Main Pass, set CBL curve scale to a linear 0 to 100 scale. {preservation_clause}"
    )
    compilation = planner_module.compile_request_contract(request)

    assert compilation.status.value == "EXTRACTION_COMPLETE"
    scopes = {item.selector_text: item for item in compilation.requirements.scopes.scopes}
    assert scopes["Main Pass"].provenance[0].derivation == "DIRECT"
    preserved = scopes[preserved_scope]
    assert preserved.kind == "EXISTING_SECTION"
    assert all(item.derivation == "PRESERVATION" for item in preserved.provenance)

    wire = _PlannerWirePlan.model_validate(_scale_scope_plan_payload("Main Pass"))
    attached = _attach_request_obligations(_canonical_plan_from_wire(wire), request)
    planner_module._validate_extraction_coverage(attached)

    assert attached.scope_binding is not None
    assert attached.scope_binding.expected_scope_ids == ("existing:main_pass",)
    assert attached.scope_binding.assigned_scope_ids == ("existing:main_pass",)
    assert {item.field for item in attached.section_tasks[0].obligations} >= {
        "target",
        "scale_kind",
        "scale_minimum",
        "scale_maximum",
    }


def test_preservation_only_scope_cannot_authorize_an_extra_planner_task() -> None:
    """A task for a named preserved section is still an unauthorized mutation path."""
    request = (
        "In the Main Pass, set CBL curve scale to a linear 0 to 100 scale. "
        "Leave the Repeat Pass and all other content unchanged."
    )
    wire = _PlannerWirePlan.model_validate(_scale_scope_plan_payload("Main Pass", "Repeat Pass"))

    with pytest.raises(PlannerSemanticError) as caught:
        _attach_request_obligations(_canonical_plan_from_wire(wire), request)

    assert caught.value.code == "unexpected_scope_assignment"


@pytest.mark.parametrize(
    "repeat_clause",
    [
        "Retain the Repeat Pass and add a VDL track to it.",
        "Keep the Repeat Pass but change its CBL scale, leaving its depth range unchanged.",
    ],
)
def test_section_retention_does_not_suppress_actionable_repeat_scope(
    repeat_clause: str,
) -> None:
    """Retention or property-only preservation cannot make a requested pass inert."""
    request = f"In the Main Pass, set CBL curve scale to a linear 0 to 100 scale. {repeat_clause}"
    compilation = planner_module.compile_request_contract(request)
    scopes = {item.selector_text: item for item in compilation.requirements.scopes.scopes}

    assert compilation.status.value == "EXTRACTION_COMPLETE"
    assert all(provenance.derivation == "DIRECT" for provenance in scopes["Repeat Pass"].provenance)

    wire = _PlannerWirePlan.model_validate(_scale_scope_plan_payload("Main Pass", "Repeat Pass"))
    attached = _attach_request_obligations(_canonical_plan_from_wire(wire), request)
    planner_module._validate_extraction_coverage(attached)

    assert attached.scope_binding is not None
    assert attached.scope_binding.expected_scope_ids == (
        "existing:main_pass",
        "existing:repeat_pass",
    )


def test_coordinated_whole_pass_preservation_marks_both_scopes_preserved() -> None:
    """One explicit unchanged assertion applies to both coordinated pass names."""
    compilation = planner_module.compile_request_contract(
        "Keep the Main Pass and the Repeat Pass unchanged."
    )
    scopes = {item.selector_text: item for item in compilation.requirements.scopes.scopes}

    assert set(scopes) == {"Main Pass", "Repeat Pass"}
    assert all(
        provenance.derivation == "PRESERVATION"
        for scope in scopes.values()
        for provenance in scope.provenance
    )


def test_preservation_reference_does_not_suppress_named_section_objective() -> None:
    """A Repeat Pass preservation clause does not hide a supported named target."""
    request = (
        "In Main Log, set the Gamma Ray curve to a linear 5-125 scale. "
        "Leave the Repeat Pass and all other content unchanged."
    )
    compilation = planner_module.compile_request_contract(request)
    scopes = {item.selector_text: item for item in compilation.requirements.scopes.scopes}

    assert compilation.status.value == "EXTRACTION_COMPLETE"
    assert scopes["Main Log"].provenance[0].derivation == "DIRECT"
    assert scopes["Repeat Pass"].provenance[0].derivation == "PRESERVATION"

    plan = SemanticPlan(
        summary="Update the Gamma Ray scale in Main Log.",
        section_tasks=(
            SectionTask(
                goal="Set the Gamma Ray scale.",
                capability_ids=("section.log_plot",),
                existing_section_hint="Main Log",
                requirements=("Gamma Ray scale",),
            ),
        ),
    )
    attached = _attach_request_obligations(plan, request)
    planner_module._validate_extraction_coverage(attached)

    assert attached.scope_binding is not None
    assert attached.scope_binding.expected_scope_ids == ("existing:main_log",)
    assert attached.scope_binding.assigned_scope_ids == ("existing:main_log",)


def test_each_genuine_section_objective_requires_its_own_planner_task() -> None:
    """Preservation filtering cannot omit a second actionable pass objective."""
    request = (
        "In the Main Pass, set CBL curve scale to a linear 0 to 100 scale. "
        "In the Repeat Pass, set CBL curve scale to a linear 0 to 100 scale."
    )
    compilation = planner_module.compile_request_contract(request)
    scopes = {item.selector_text: item for item in compilation.requirements.scopes.scopes}
    assert all(
        provenance.derivation == "DIRECT"
        for name in ("Main Pass", "Repeat Pass")
        for provenance in scopes[name].provenance
    )

    one_task = _canonical_plan_from_wire(
        _PlannerWirePlan.model_validate(_scale_scope_plan_payload("Main Pass"))
    )
    with pytest.raises(PlannerSemanticError) as caught:
        _attach_request_obligations(one_task, request)
    assert caught.value.code == "missing_requested_scope"

    both_tasks = _canonical_plan_from_wire(
        _PlannerWirePlan.model_validate(_scale_scope_plan_payload("Main Pass", "Repeat Pass"))
    )
    attached = _attach_request_obligations(both_tasks, request)
    planner_module._validate_extraction_coverage(attached)
    assert attached.scope_binding is not None
    assert attached.scope_binding.expected_scope_ids == (
        "existing:main_pass",
        "existing:repeat_pass",
    )


def test_whole_section_modification_and_preservation_conflict_before_generation() -> None:
    """Conflicting whole-section intent fails compilation without a provider call."""
    request = (
        "In the Main Pass, set CBL curve scale to a linear 0 to 100 scale. "
        "Leave the Main Pass unchanged."
    )
    backend = _RecordedBackend(None)
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(PlannerSemanticFailure, match="authoritative request") as caught:
        asyncio.run(planner.plan(request=request, mode="revise", timeout_seconds=5.0))

    assert caught.value.code == "request_compilation_conflicting"
    assert not backend.requests


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        ("duplicate_ref", "local_ref values must be unique"),
        ("cross_scope", "remain within their task scope_ref"),
        ("unsupported_verb", "Input should be 'CREATE'"),
    ],
)
def test_operation_inventory_rejects_duplicate_cross_scope_and_unknown_verbs(
    mutation: str,
    message: str,
) -> None:
    """Reject malformed local references before obligation attachment."""
    payload = _plan_payload()
    task = dict(payload["section_tasks"][0])
    operation = {
        "local_ref": "operation_one",
        "scope_ref": "main_scope",
        "verb": "CREATE",
        "object_kind": "track",
        "semantic_ref": "track_one",
        "field_values": [{"field": "title", "state": "SET", "value": "Track One"}],
    }
    if mutation == "duplicate_ref":
        second = {**operation, "semantic_ref": "track_two"}
        task.update({"scope_ref": "main_scope", "operations": [operation, second]})
    elif mutation == "cross_scope":
        task.update(
            {
                "scope_ref": "main_scope",
                "operations": [{**operation, "scope_ref": "other_scope"}],
            }
        )
    else:
        task.update({"scope_ref": "main_scope", "operations": [{**operation, "verb": "EXECUTE"}]})
    payload["section_tasks"] = (task,)

    with pytest.raises(ValidationError, match=message):
        _PlannerWirePlan.model_validate(payload)


def test_semantic_field_values_distinguish_set_from_clear() -> None:
    """A nullable field is not confused with an explicit clear operation."""
    payload = _plan_payload()
    task = dict(payload["section_tasks"][0])
    operation = {
        "local_ref": "clear_optional_label",
        "scope_ref": "main_scope",
        "verb": "SET",
        "object_kind": "binding",
        "target_clue": "the gamma-ray binding",
        "field_values": [{"field": "label", "state": "CLEAR", "value": None}],
    }
    task.update({"scope_ref": "main_scope", "operations": [operation]})
    payload["section_tasks"] = (task,)
    parsed = _PlannerWirePlan.model_validate(payload)
    assert parsed.section_tasks[0].operations[0].field_values[0].state == "CLEAR"

    operation["field_values"] = [{"field": "label", "state": "CLEAR", "value": "Gamma"}]
    with pytest.raises(ValidationError, match="CLEAR field values"):
        _PlannerWirePlan.model_validate(payload)

    operation["field_values"] = [{"field": "label", "state": "SET", "value": None}]
    with pytest.raises(ValidationError, match="SET field values"):
        _PlannerWirePlan.model_validate(payload)


def test_conditions_and_presentation_constraints_require_scoped_refs() -> None:
    """Inspection conditions and user ordering refer only to declared local objects."""
    payload = _plan_payload()
    task = dict(payload["section_tasks"][0])
    task.update(
        {
            "scope_ref": "main_scope",
            "operations": [
                {
                    "local_ref": "create_bi",
                    "scope_ref": "main_scope",
                    "verb": "CREATE",
                    "object_kind": "track",
                    "semantic_ref": "bond_index",
                },
                {
                    "local_ref": "create_bi_binding",
                    "scope_ref": "main_scope",
                    "verb": "CREATE",
                    "object_kind": "binding",
                    "semantic_ref": "bi_curve",
                    "parent_ref": "bond_index",
                    "condition": {
                        "predicate": "source_channel_available",
                        "evidence_kind": "inspected_source",
                        "evidence_ref": "source_main",
                        "channel_clue": "BI",
                    },
                },
            ],
            "presentation_constraints": [
                {
                    "scope_ref": "main_scope",
                    "item_ref": "bi_curve",
                    "relation": "after",
                    "anchor_ref": "bond_index",
                }
            ],
        }
    )
    payload["section_tasks"] = (task,)
    parsed = _PlannerWirePlan.model_validate(payload)
    assert parsed.section_tasks[0].operations[1].condition.evidence_kind == "inspected_source"

    task["presentation_constraints"] = [
        {
            "scope_ref": "other_scope",
            "item_ref": "bi_curve",
            "relation": "after",
            "anchor_ref": "bond_index",
        }
    ]
    with pytest.raises(ValidationError, match="remain within their task scope"):
        _PlannerWirePlan.model_validate(payload)

    task["presentation_constraints"] = []
    task["operations"][1]["condition"]["evidence_kind"] = "document_snapshot"
    with pytest.raises(ValidationError, match="evidence kind"):
        _PlannerWirePlan.model_validate(payload)


def test_unresolved_semantics_are_scoped_and_correction_text_is_redacted() -> None:
    """Unresolved questions remain explicit without echoing filesystem paths."""
    payload = _plan_payload()
    payload["unresolved_semantics"] = [
        {
            "local_ref": "ambiguous_curve",
            "scope_ref": "main_scope",
            "question": "Which source should supply this curve?",
            "candidate_clues": ["the survey GR channel"],
        }
    ]
    task = dict(payload["section_tasks"][0])
    task.update(
        {
            "scope_ref": "main_scope",
            "operations": [
                {
                    "local_ref": "set_curve_label",
                    "scope_ref": "main_scope",
                    "verb": "SET",
                    "object_kind": "binding",
                    "target_clue": "the gamma-ray curve",
                    "field_values": [
                        {
                            "field": "label",
                            "state": "SET",
                            "value": "Gamma Ray",
                        }
                    ],
                }
            ],
        }
    )
    payload["section_tasks"] = (task,)
    unsafe_payload = json.loads(json.dumps(payload))
    unsafe_payload["unresolved_semantics"][0]["question"] = (
        "Which source at /private/survey.las should supply this curve?"
    )
    unsafe_payload["unresolved_semantics"][0]["candidate_clues"] = ["/private/survey.las:GR"]
    unsafe_payload["section_tasks"][0]["operations"][0]["target_clue"] = (
        "curve at /private/source.las"
    )
    unsafe_payload["section_tasks"][0]["operations"][0]["field_values"][0]["value"] = (
        "/private/source.las:Gamma Ray"
    )
    plan = SemanticPlan.model_validate(unsafe_payload)
    safe = json.dumps(_safe_plan_for_correction(plan), sort_keys=True)

    assert "/private/" not in safe
    assert "[redacted-path]" in safe

    payload["unresolved_semantics"][0]["scope_ref"] = "missing_scope"
    with pytest.raises(ValidationError, match="declared work-unit scope"):
        _PlannerWirePlan.model_validate(payload)


def test_wire_plan_rejects_path_text_in_model_generated_semantics() -> None:
    """Provider-facing clues cannot smuggle machine-local paths into the plan."""
    payload = _plan_payload()
    task = dict(payload["section_tasks"][0])
    operation = dict(task["operations"][0])
    operation["field_values"] = [{"field": "title", "state": "SET", "value": "/private/survey.las"}]
    task["operations"] = [operation]
    payload["section_tasks"] = (task,)

    with pytest.raises(ValidationError, match="filesystem paths"):
        _PlannerWirePlan.model_validate(payload)


def test_source_inventory_distinguishes_inspection_states() -> None:
    """Inspected-empty, unavailable, and not-inspected remain distinct facts."""
    summary = _safe_source_summary(
        {
            "sources": [
                {"labels": ["empty"], "channels": [], "inspection_state": "inspected"},
                {"labels": ["pending"], "channels": [], "inspection_state": "not_inspected"},
                {"labels": ["missing"], "channels": [], "inspection_state": "unavailable"},
            ]
        }
    )
    assert [item["inspection_state"] for item in summary["sources"]] == [
        "inspected",
        "not_inspected",
        "unavailable",
    ]


def test_semantic_models_are_strict_and_frozen() -> None:
    """Planner contracts reject extras and mutation rather than repairing them."""
    with pytest.raises(ValidationError):
        SectionTask.model_validate(
            {
                "goal": "Show CBL.",
                "capability_ids": ("section.log_plot",),
                "section_id": "main_pass",
            }
        )

    task = ReportTask(goal="Preserve the report.")
    with pytest.raises(ValidationError):
        task.goal = "Mutate the plan"  # type: ignore[misc]


def test_semantic_plan_allows_report_only_work() -> None:
    """Report workers can be planned without inventing a section task."""
    plan = SemanticPlan(
        summary="Update the report heading.",
        report_task=ReportTask(goal="Update the report heading."),
    )

    assert plan.section_tasks == ()


def test_semantic_plan_rejects_empty_work() -> None:
    """A plan without report or section work is not executable."""
    with pytest.raises(ValidationError, match="report task or section tasks"):
        SemanticPlan(summary="No work")


def test_bounded_sparse_revision_uses_compiled_source_and_no_inference() -> None:
    """Keep exact source provenance and skip generation for a complete mixed request."""
    request = (
        "Well: Mañana\nIn Main Log, set the GR curve to a linear 8-122 scale using fixture.las."
    )
    compilation = planner_module.compile_request_contract(request)
    assert compilation.sparse_revision_production
    (source,) = [fact for fact in compilation.requirements.requirements if fact.field == "source"]
    assert source.value == "fixture.las"
    assert request.encode()[source.start_byte : source.end_byte] == b"using fixture.las"
    assert any(
        anchor.field == "source"
        and (anchor.start_byte, anchor.end_byte) == (source.start_byte, source.end_byte)
        for anchor in compilation.anchors
    )
    backend = _RecordedBackend(None)
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())
    plan = asyncio.run(planner.plan(request=request, mode="revise", timeout_seconds=5))
    assert not backend.requests
    assert plan.report_task is not None
    assert plan.report_task.operations[0].target_clue == "well"
    (section,) = plan.section_tasks
    assert section.source_hints == ("fixture.las",)
    assert section.operations[0].verb == "SET"
    assert section.operations[0].target_clue == "GR"
    assert {fact.field for fact in section.obligations} == {
        "target",
        "source",
        "scale_kind",
        "scale_minimum",
        "scale_maximum",
    }


@pytest.mark.parametrize(
    "request_text",
    [
        "In Main Log, set the GR curve to a linear 8-122 scale.",
        "In Main Log, set the GR curve to a linear 8-122 scale using fixture.las. Add a track.",
        "In Main Log, set the GR curve to a linear 8-122 scale using ../fixture.las.",
        "Well: LAS Review\nIn Main Log, set the GR curve to a linear 8-122 scale "
        "using fixture.las.\nKeep the CALI scale.",
        "Well: LAS Review and set the title",
    ],
)
def test_sparse_revision_projection_requires_full_input(request_text: str) -> None:
    """A recognized fragment cannot authorize direct projection of a longer request."""
    assert not planner_module.compile_request_contract(request_text).sparse_revision_production


def test_sparse_revision_projection_failure_cannot_fall_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A damaged projection candidate fails closed even if the provider is available."""
    request = "In Main Log, set the GR curve to a linear 8-122 scale using fixture.las."
    compilation = planner_module.compile_request_contract(request)
    missing = compilation.requirements.model_copy(
        update={
            "requirements": tuple(
                fact for fact in compilation.requirements.requirements if fact.field != "source"
            )
        }
    )
    monkeypatch.setattr(
        planner_module,
        "compile_request_contract",
        lambda _: compilation.model_copy(update={"requirements": missing}),
    )
    backend = _RecordedBackend(None)
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())
    with pytest.raises(PlannerSemanticFailure) as failure:
        asyncio.run(planner.plan(request=request, mode="revise", timeout_seconds=5))
    assert failure.value.code == "sparse_revision_projection_incomplete"
    assert not backend.requests


def test_scientific_t3_wire_failures_and_projected_baseline_split() -> None:
    """Keep the captured schema discrepancy while removing redundant planning."""
    evidence = json.loads(
        (
            Path(__file__).parent / "fixtures/slice4_qwen4_scientific_t3_planner_replies.json"
        ).read_text()
    )
    first, corrected = map(json.loads, evidence["responses"])
    for wire, error in (
        (first, "SET requires a natural-language target_clue"),
        (corrected, "complete operation inventory"),
    ):
        Draft202012Validator(_PlannerWirePlan.model_json_schema()).validate(wire)
        with pytest.raises(ValidationError, match=error):
            _PlannerWirePlan.model_validate(wire)
    assert "scope_ref" not in corrected["section_tasks"][0]

    backend = _RecordedBackend(None)
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())
    for request, channel, baseline in (
        (evidence["request"], "GR", 0.0),
        ("Split the NPHI curve fill at baseline -0.125.", "NPHI", -0.125),
    ):
        plan = asyncio.run(planner.plan(request=request, mode="revise", timeout_seconds=5))
        (task,) = plan.section_tasks
        (operation,) = task.operations
        assert task.existing_section_hint is None and not task.source_hints
        assert set(task.capability_ids) == {"section.log_plot", "track.normal", "fill.curve"}
        assert (operation.verb, operation.object_kind, operation.target_clue) == (
            "CREATE",
            "fill",
            channel,
        )
        assert {fact.field: fact.value for fact in task.obligations} == {
            "target": channel,
            "kind": "baseline_split",
            "baseline": baseline,
        }
    assert not backend.requests


def test_baseline_split_projection_missing_compiled_fact_never_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject damaged fill authority before worker or planner dispatch."""
    request = "Split the GR curve fill at baseline 0."
    compiled = planner_module.compile_request_contract(request)
    incomplete = compiled.requirements.model_copy(
        update={"requirements": compiled.requirements.requirements[:-1]}
    )
    monkeypatch.setattr(
        planner_module,
        "compile_request_contract",
        lambda _: compiled.model_copy(update={"requirements": incomplete}),
    )
    backend = _RecordedBackend(None)
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())
    with pytest.raises(PlannerSemanticFailure) as failure:
        asyncio.run(planner.plan(request=request, mode="revise", timeout_seconds=5))
    assert failure.value.code == "baseline_split_projection_incomplete"
    assert not backend.requests


@pytest.mark.parametrize("stripped", [False, True])
def test_c2_planner_stops_before_provider(monkeypatch: pytest.MonkeyPatch, stripped: bool) -> None:
    """Block generation even when the compiled dependency has been stripped."""
    from wellplot.agent.code_mode import planner as planner_module

    request = "Plot physical GR. Then split the GR curve fill at baseline 0."
    compilation = planner_module.compile_request_contract(request)
    assert compilation.requirements.dependencies
    if stripped:
        missing = compilation.requirements.model_copy(update={"dependencies": ()})
        monkeypatch.setattr(
            planner_module,
            "compile_request_contract",
            lambda _: compilation.model_copy(update={"requirements": missing}),
        )
    backend = _RecordedBackend(None)
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())
    with pytest.raises(planner_module.PlannerSemanticFailure) as failure:
        asyncio.run(planner.plan(request=request, mode="revise", timeout_seconds=5))
    assert failure.value.code == "dependency_execution_not_authorized"
    assert not backend.requests


def test_planner_makes_one_static_structured_call() -> None:
    """Normal planning uses one fixed response model and no source discovery."""
    backend = _RecordedBackend(_plan_payload())
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    result = asyncio.run(
        planner.plan(
            request="Build the CBL quicklook.",
            mode="reconstruct",
            current_document_summary={"sections": ["existing CBL presentation section"]},
            timeout_seconds=5.0,
            temperature=0.0,
        )
    )

    assert result.section_tasks[0].existing_section_hint is None
    assert len(backend.requests) == 1
    assert backend.response_models == [_PlannerWirePlan]
    prompt = backend.requests[0].user_prompt
    assert "source_manifest" not in prompt
    assert "source_path" not in prompt
    assert "main_pass" not in prompt
    assert "binding_id" not in prompt


def test_planner_trace_replays_validated_wire_dto_deterministically() -> None:
    """The validated wire DTO and host context are sufficient for provider-free replay."""
    events: list[dict[str, object]] = []
    first_backend = _SequenceBackend(responses=[_plan_payload()])
    first_planner = SemanticPlanner(
        backend=first_backend,
        registry=create_builtin_registry(),
        trace_callback=events.append,
    )
    kwargs = {
        "request": "Build the CBL quicklook.",
        "mode": "reconstruct",
        "current_document_summary": {"sections": ["existing CBL presentation section"]},
        "source_summary": None,
        "timeout_seconds": 5.0,
        "temperature": 0.0,
        "max_output_tokens": None,
    }

    first_plan = asyncio.run(first_planner.plan(**kwargs))
    captured_dto = next(
        event["validated_response"]
        for event in events
        if event["event"] == "PLANNER_GENERATION_PASS"
    )
    replay_backend = _SequenceBackend(responses=[captured_dto])
    replay_planner = SemanticPlanner(
        backend=replay_backend,
        registry=create_builtin_registry(),
    )
    replay_plan = asyncio.run(replay_planner.plan(**kwargs))

    assert replay_plan.model_dump(mode="json") == first_plan.model_dump(mode="json")
    assert [event["event"] for event in events] == [
        "REQUEST_COMPILATION_ENTER",
        "REQUEST_COMPILATION_PASS",
        "PLANNER_CONTEXT",
        "PLANNER_GENERATION_ENTER",
        "PLANNER_GENERATION_PASS",
        "WIRE_TO_CANONICAL_ENTER",
        "WIRE_TO_CANONICAL_PASS",
        "COMPILED_REQUIREMENT_ATTACHMENT_ENTER",
        "COMPILED_REQUIREMENT_ATTACHMENT_PASS",
        "EXTRACTION_COVERAGE_ENTER",
        "EXTRACTION_COVERAGE_PASS",
        "SEMANTIC_PLAN_VALIDATION_ENTER",
        "SEMANTIC_PLAN_VALIDATION_PASS",
    ]
    assert len(first_backend.requests) == 1
    assert len(replay_backend.requests) == 1


def test_request_compilation_failure_is_traced_before_provider_delegation() -> None:
    """The pre-provider request-contract rejection has a bounded trace record."""
    events: list[dict[str, object]] = []
    backend = _SequenceBackend(responses=[])
    planner = SemanticPlanner(
        backend=backend,
        registry=create_builtin_registry(),
        trace_callback=events.append,
    )

    with pytest.raises(PlannerSemanticFailure) as caught:
        asyncio.run(
            planner.plan(
                request="Add a reference track, but do not add a reference track.",
                mode="reconstruct",
                timeout_seconds=5.0,
            )
        )

    assert caught.value.code == "request_compilation_coverage_failure"
    assert backend.requests == []
    assert [event["event"] for event in events] == [
        "REQUEST_COMPILATION_ENTER",
        "REQUEST_COMPILATION_PASS",
        "REQUEST_COMPILATION_FAIL",
    ]


def test_semantic_validation_failure_is_traced_before_bounded_correction() -> None:
    """A rejected planner DTO and its correction remain distinguishable in trace."""
    invalid = _plan_payload()
    invalid["section_tasks"] = ({**invalid["section_tasks"][0], "capability_ids": ("unknown",)},)
    events: list[dict[str, object]] = []
    backend = _SequenceBackend(responses=[invalid, _plan_payload()])
    planner = SemanticPlanner(
        backend=backend,
        registry=create_builtin_registry(),
        trace_callback=events.append,
    )

    result = asyncio.run(
        planner.plan(
            request="Build the CBL quicklook.",
            mode="reconstruct",
            timeout_seconds=5.0,
        )
    )

    failed = next(event for event in events if event["event"] == "SEMANTIC_PLAN_VALIDATION_FAIL")
    assert failed["code"] == "unknown_capability"
    assert sum(event["event"] == "PLANNER_GENERATION_PASS" for event in events) == 2
    assert (
        result.section_tasks[0].capability_ids
        == _plan_payload()["section_tasks"][0]["capability_ids"]
    )


def test_extraction_coverage_failure_is_traced_and_corrected_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The extraction-coverage stage is separately visible from later validation."""
    original = planner_module._validate_extraction_coverage
    calls = 0

    def fail_once(plan: SemanticPlan) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise PlannerSemanticError(
                "planner_extraction_coverage",
                "Synthetic extraction coverage failure.",
            )
        original(plan)

    monkeypatch.setattr(planner_module, "_validate_extraction_coverage", fail_once)
    monkeypatch.setattr(planner_module, "_assert_correction_scope", lambda *args: None)
    events: list[dict[str, object]] = []
    backend = _SequenceBackend(responses=[_plan_payload(), _plan_payload()])
    planner = SemanticPlanner(
        backend=backend,
        registry=create_builtin_registry(),
        trace_callback=events.append,
    )

    asyncio.run(
        planner.plan(
            request="Build the CBL quicklook.",
            mode="reconstruct",
            timeout_seconds=5.0,
        )
    )

    extraction_events = [
        event["event"] for event in events if str(event["event"]).startswith("EXTRACTION_COVERAGE_")
    ]
    assert extraction_events == [
        "EXTRACTION_COVERAGE_ENTER",
        "EXTRACTION_COVERAGE_FAIL",
        "EXTRACTION_COVERAGE_ENTER",
        "EXTRACTION_COVERAGE_PASS",
    ]
    assert len(backend.requests) == 2


def test_duplicate_scope_plan_gets_one_preservation_checked_correction() -> None:
    """Captured per-track tasks consolidate once and retain host-owned associations."""
    request = (
        "In the Main Log section, add two normal tracks while preserving the existing tracks.\n"
        "Track Bond Index: normal, width 34 mm.\n"
        "Track Gamma Ray: normal, width 26 mm.\n"
        "On Bond Index: BI -> Bond Index, linear 0..1, #111111, width 0.8.\n"
        "On Gamma Ray: GR_STGC -> Gamma Ray, linear 0..150, #16a34a, width 0.8."
    )
    captured = _captured_duplicate_scope_plan()
    corrected = _consolidated_duplicate_scope_plan()
    events: list[dict[str, object]] = []
    backend = _SequenceBackend(responses=[captured, corrected])
    planner = SemanticPlanner(
        backend=backend,
        registry=create_builtin_registry(),
        trace_callback=events.append,
    )

    result = asyncio.run(planner.plan(request=request, mode="reconstruct", timeout_seconds=5.0))

    assert len(backend.requests) == 2
    assert len(result.section_tasks) == 1
    assert result.scope_binding is not None
    assert result.scope_binding.expected_scope_ids == result.scope_binding.assigned_scope_ids
    assert result.section_tasks[0].goal == corrected["section_tasks"][0]["goal"]
    assert "one SectionTask per requested section scope" in backend.requests[1].user_prompt
    correction_context = json.loads(
        backend.requests[1].user_prompt.split("Correction context:\n", 1)[1]
    )
    assert (
        correction_context["diagnostic"]["repair_contract"]
        == "duplicate_section_scope_consolidation"
    )

    obligations_by_owner = {
        owner: {
            item.field: item.value
            for item in result.section_tasks[0].obligations
            if item.owner_ref == owner
        }
        for owner in ("bond_index", "gamma_ray")
    }
    assert obligations_by_owner["bond_index"]["title"] == "Bond Index"
    assert obligations_by_owner["bond_index"]["channel"] == "BI"
    assert obligations_by_owner["bond_index"]["scale_minimum"] == 0.0
    assert obligations_by_owner["bond_index"]["scale_maximum"] == 1.0
    assert obligations_by_owner["bond_index"]["color"] == "#111111"
    assert obligations_by_owner["bond_index"]["width_mm"] == 34.0
    assert obligations_by_owner["gamma_ray"]["title"] == "Gamma Ray"
    assert obligations_by_owner["gamma_ray"]["channel"] == "GR_STGC"
    assert obligations_by_owner["gamma_ray"]["scale_minimum"] == 0.0
    assert obligations_by_owner["gamma_ray"]["scale_maximum"] == 150.0
    assert obligations_by_owner["gamma_ray"]["color"] == "#16a34a"
    assert obligations_by_owner["gamma_ray"]["width_mm"] == 26.0
    assert [event["event"] for event in events].count("COMPILED_REQUIREMENT_ATTACHMENT_FAIL") == 1
    assert [event["event"] for event in events].count("CORRECTION_SCOPE_PASS") == 1


def test_duplicate_scope_correction_in_revise_mode_uses_main_log_fixture() -> None:
    """The corrected planner contract works in revise mode with the real smoke document."""
    repo_root = Path(__file__).resolve().parents[1]
    context = _load_document_context(repo_root / "examples/cbl_main.log.yaml", root=repo_root)
    inspection = AuthoringInspectionFacade(context.document)
    summary = inspection.document_summary().model_dump(mode="json")
    summary["existing_section_hints"] = [
        {"title": section.title, "subtitle": section.subtitle} for section in inspection.sections()
    ]
    assert summary["existing_section_hints"] == [
        {"title": "Main Log", "subtitle": "CBL Main Configuration"}
    ]

    backend = _SequenceBackend(
        responses=[
            _captured_duplicate_scope_plan(),
            _consolidated_duplicate_scope_plan(),
        ]
    )
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    result = asyncio.run(
        planner.plan(
            request=_captured_duplicate_scope_request(),
            mode="revise",
            current_document_summary=summary,
            source_summary={
                "sources": [source.model_dump(mode="json") for source in context.source_candidates]
            },
            timeout_seconds=5.0,
        )
    )

    assert len(backend.requests) == 2
    assert "TASK INSTRUCTIONS:\nMode: revise." in backend.requests[0].user_prompt
    assert result.section_tasks[0].existing_section_hint == "Main Log"
    assert len(result.section_tasks) == 1
    assert result.scope_binding is not None
    assert result.scope_binding.expected_scope_ids == result.scope_binding.assigned_scope_ids


def test_duplicate_scope_correction_rejects_reassigned_track_facts() -> None:
    """A correction cannot rewrite the goal that binds each track to its values."""
    corrected = _consolidated_duplicate_scope_plan()
    task = corrected["section_tasks"][0]
    corrected["section_tasks"] = ({**task, "goal": task["goal"].replace("'BI'", "'GR_STGC'", 1)},)
    backend = _SequenceBackend(responses=[_captured_duplicate_scope_plan(), corrected])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(PlannerSemanticFailure) as caught:
        asyncio.run(
            planner.plan(
                request=_captured_duplicate_scope_request(),
                mode="reconstruct",
                timeout_seconds=5.0,
            )
        )

    assert caught.value.code == "scope_consolidation_preservation_violation"
    assert len(backend.requests) == 2


def test_duplicate_scope_correction_rejects_different_source_hints_before_retry() -> None:
    """Task-level source ownership cannot be merged into an ambiguous section task."""
    captured = _captured_duplicate_scope_plan()
    tasks = list(captured["section_tasks"])
    tasks[1] = {**tasks[1], "source_hints": ("alternate-source.las",)}
    captured["section_tasks"] = tuple(tasks)
    backend = _SequenceBackend(responses=[captured])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(PlannerSemanticFailure) as caught:
        asyncio.run(
            planner.plan(
                request=_captured_duplicate_scope_request(),
                mode="reconstruct",
                timeout_seconds=5.0,
            )
        )

    assert caught.value.code == "scope_consolidation_source_ambiguity"
    assert len(backend.requests) == 1


@pytest.mark.parametrize("unrelated_change", ["report", "extra_section", "unresolved"])
def test_duplicate_scope_correction_rejects_unrelated_work_changes(
    unrelated_change: str,
) -> None:
    """Consolidation cannot alter report, other sections, or unresolved semantics."""
    corrected = _consolidated_duplicate_scope_plan()
    if unrelated_change == "report":
        corrected["report_task"] = {
            "goal": "Replace the report heading.",
            "capability_ids": ("report.standard",),
            "operations": (
                {
                    "local_ref": "replace_report_heading",
                    "scope_ref": "report",
                    "verb": "SET",
                    "object_kind": "report_field",
                    "target_clue": "report heading",
                    "field_values": ({"field": "title", "state": "SET", "value": "New heading"},),
                },
            ),
        }
    elif unrelated_change == "extra_section":
        corrected["section_tasks"] = (
            *corrected["section_tasks"],
            {
                **corrected["section_tasks"][0],
                "existing_section_hint": "Repeat Log",
                "scope_ref": "repeat_log",
                "operations": (
                    {
                        **corrected["section_tasks"][0]["operations"][0],
                        "local_ref": "repeat_log_extra_operation",
                        "scope_ref": "repeat_log",
                        "semantic_ref": "repeat_log_extra_section",
                    },
                ),
            },
        )
    else:
        corrected["unresolved_semantics"] = (
            {
                "local_ref": "new_ambiguity",
                "scope_ref": "main_log",
                "question": "Which additional curve should be included?",
            },
        )
    backend = _SequenceBackend(responses=[_captured_duplicate_scope_plan(), corrected])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(PlannerSemanticFailure) as caught:
        asyncio.run(
            planner.plan(
                request=_captured_duplicate_scope_request(),
                mode="reconstruct",
                timeout_seconds=5.0,
            )
        )

    assert caught.value.code in {
        "unauthorized_correction_change",
        "unexpected_scope_assignment",
    }
    assert len(backend.requests) == 2


def test_duplicate_scope_correction_exhaustion_is_structured_and_bounded() -> None:
    """A repeated duplicate assignment fails as a planner error after two calls."""
    captured = _captured_duplicate_scope_plan()
    backend = _SequenceBackend(responses=[captured, captured])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(PlannerSemanticFailure) as caught:
        asyncio.run(
            planner.plan(
                request=_captured_duplicate_scope_request(),
                mode="reconstruct",
                timeout_seconds=5.0,
            )
        )

    assert caught.value.code == "duplicate_scope_assignment"
    assert len(backend.requests) == 2


def test_duplicate_scope_after_schema_retry_does_not_exceed_two_calls() -> None:
    """The schema retry consumes the sole retry slot before attachment runs."""
    schema_failure = StructuredResponseProviderError(
        "Planner returned invalid structured output.",
        response_reason=ProviderResponseFailureReason.SCHEMA_VALIDATION,
    )
    backend = _SequenceBackend(responses=[schema_failure, _captured_duplicate_scope_plan()])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(PlannerSemanticFailure) as caught:
        asyncio.run(
            planner.plan(
                request=_captured_duplicate_scope_request(),
                mode="reconstruct",
                timeout_seconds=5.0,
            )
        )

    assert caught.value.code == "duplicate_scope_assignment"
    assert len(backend.requests) == 2


def test_nonduplicate_attachment_error_is_structured_without_correction() -> None:
    """Expected non-recoverable attachment errors do not escape or trigger retry."""
    payload = _plan_payload()
    payload["section_tasks"] = (
        {
            **payload["section_tasks"][0],
            "existing_section_hint": "Unrequested Section",
        },
    )
    events: list[dict[str, object]] = []
    backend = _SequenceBackend(responses=[payload])
    planner = SemanticPlanner(
        backend=backend,
        registry=create_builtin_registry(),
        trace_callback=events.append,
    )

    with pytest.raises(PlannerSemanticFailure) as caught:
        asyncio.run(
            planner.plan(
                request="In the Main Log section, plot GR.",
                mode="reconstruct",
                timeout_seconds=5.0,
            )
        )

    assert caught.value.code == "unexpected_scope_assignment"
    assert len(backend.requests) == 1
    assert sum(event["event"] == "PLANNER_GENERATION_ENTER" for event in events) == 1
    failure = next(
        event for event in events if event["event"] == "COMPILED_REQUIREMENT_ATTACHMENT_FAIL"
    )
    assert failure["exception_type"] == "PlannerSemanticError"
    assert failure["code"] == "unexpected_scope_assignment"
    assert failure["safe_message"] == caught.value.safe_message


def test_planner_receives_path_free_source_summary_as_separate_context() -> None:
    """Source labels and channel facts are separate from the natural request."""
    backend = _RecordedBackend(_plan_payload())
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    asyncio.run(
        planner.plan(
            request="Build the main pass.",
            mode="reconstruct",
            source_summary={
                "version": "test.v1",
                "sources": [
                    {
                        "candidate_id": "secret-source-id",
                        "path": "/secret/CBL.dlis",
                        "labels": ["main pass"],
                        "channels": [{"mnemonic": "CBL", "kind": "scalar"}],
                    }
                ],
            },
            timeout_seconds=5.0,
        )
    )

    prompt = backend.requests[0].user_prompt
    assert '"labels":["main pass"]' in prompt
    assert '"mnemonic":"CBL"' in prompt
    assert "secret-source-id" not in prompt
    assert "/secret/CBL.dlis" not in prompt


def test_planner_prompt_defines_source_and_scientific_preservation() -> None:
    """The planner contract requires worker-relevant semantics to survive planning."""
    backend = _RecordedBackend(_plan_payload())
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    asyncio.run(
        planner.plan(
            request="Build the CBL quicklook.",
            mode="reconstruct",
            timeout_seconds=5.0,
        )
    )

    prompt = backend.requests[0].system_prompt
    assert "SectionTask.source_hints" in prompt
    assert "numeric bounds" in prompt
    assert "repeated binding requests" in prompt
    assert "sample-axis" in prompt


def test_planner_catalog_exposes_only_structural_parent_metadata() -> None:
    """The planner sees registry relationships but not worker implementation data."""
    backend = _RecordedBackend(_plan_payload())
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    asyncio.run(
        planner.plan(
            request="Build the CBL quicklook.",
            mode="reconstruct",
            timeout_seconds=5.0,
        )
    )

    raw_catalog = backend.requests[0].user_prompt.split("\n\nPERMITTED CAPABILITIES:\n", 1)[1]
    catalog = {entry["id"]: entry for entry in json.loads(raw_catalog)}
    assert catalog["binding.raster"]["allowed_parents"] == ["track.array"]
    assert catalog["binding.curve"]["allowed_parents"] == [
        "track.normal",
        "track.reference",
    ]
    forbidden_fields = {
        "semantic_metadata",
        "worker_hints",
        "arguments_schema",
        "artifact_schema",
        "examples",
        "handler",
        "compiler",
    }
    assert not forbidden_fields.intersection(key for entry in catalog.values() for key in entry)


def test_planner_prompt_defines_complete_unique_capability_types() -> None:
    """The generic prompt explains closure without benchmark-specific examples."""
    backend = _RecordedBackend(_plan_payload())
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    asyncio.run(
        planner.plan(
            request="Build a section.",
            mode="reconstruct",
            timeout_seconds=5.0,
        )
    )

    prompt = backend.requests[0].system_prompt
    assert "complete set of capability types" in prompt
    assert "not requested object instances" in prompt
    assert "at most once" in prompt
    assert "allowed parent capabilities" in prompt
    assert "Do not add capabilities for semantics that were not requested" in prompt
    assert not any(value in prompt for value in ("CM-57C", "curve_linear_new_values", "CBL", "VDL"))


def test_initial_and_correction_catalogs_include_the_same_structural_metadata() -> None:
    """Semantic correction uses the same planner-safe catalog as initial planning."""
    invalid = _plan_payload()
    invalid["section_tasks"] = (
        {
            **invalid["section_tasks"][0],
            "capability_ids": (
                "section.log_plot",
                "binding.curve",
                "binding.curve",
            ),
        },
    )
    backend = _SequenceBackend(responses=[invalid, _plan_payload()])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    asyncio.run(
        planner.plan(
            request="Build a section.",
            mode="reconstruct",
            timeout_seconds=5.0,
        )
    )

    raw_catalog = backend.requests[0].user_prompt.split("\n\nPERMITTED CAPABILITIES:\n", 1)[1]
    correction = json.loads(backend.requests[1].user_prompt.split("Correction context:\n", 1)[1])
    assert correction["capabilities"] == json.loads(raw_catalog)
    assert correction["previous_plan"]["section_tasks"][0]["capability_ids"] == [
        "section.log_plot",
        "binding.curve",
        "binding.curve",
    ]


def test_planner_preserves_revise_mode_as_semantic_context() -> None:
    """Revision mode is sent to the provider without identity-bearing state."""
    backend = _RecordedBackend(_plan_payload())
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    asyncio.run(
        planner.plan(
            request="In the Main Pass section, change the CBL display.",
            mode="revise",
            timeout_seconds=5.0,
        )
    )

    assert "TASK INSTRUCTIONS:\nMode: revise." in backend.requests[0].user_prompt


def test_revise_plan_correction_receives_existing_section_hints() -> None:
    """Missing revision targets get one bounded correction with safe context."""
    invalid = _plan_payload()
    invalid["section_tasks"] = (
        {
            **invalid["section_tasks"][0],
            "existing_section_hint": None,
        },
    )
    backend = _SequenceBackend(responses=[invalid, _plan_payload()])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    result = asyncio.run(
        planner.plan(
            request="In the Main Pass section, change the CBL display.",
            mode="revise",
            current_document_summary={
                "existing_section_hints": [{"title": "Main Pass", "subtitle": "CBL presentation"}]
            },
            timeout_seconds=5.0,
        )
    )

    assert result.section_tasks[0].existing_section_hint == "Main Pass"
    correction = json.loads(backend.requests[1].user_prompt.split("Correction context:\n", 1)[1])
    assert correction["diagnostic"]["code"] == "missing_existing_section_hint"
    assert correction["current_document_summary"] == {
        "existing_section_hints": [{"title": "Main Pass", "subtitle": "CBL presentation"}]
    }
    assert correction["diagnostic"]["authorized_repair_scope"] == [
        "/section_tasks/*/existing_section_hint"
    ]


def test_correction_rejects_out_of_scope_plan_mutation() -> None:
    """A semantic correction cannot rewrite unrelated request meaning."""
    invalid = _plan_payload()
    invalid["section_tasks"] = ({**invalid["section_tasks"][0], "existing_section_hint": None},)
    corrected = {**_plan_payload(), "summary": "Unrelated rewritten request meaning."}
    backend = _SequenceBackend(responses=[invalid, corrected])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(PlannerSemanticFailure) as caught:
        asyncio.run(
            planner.plan(
                request="In the Main Pass section, revise the section.",
                mode="revise",
                timeout_seconds=5.0,
            )
        )
    assert caught.value.code == "unauthorized_correction_change"


def _invalid_plan_payload(kind: str) -> dict[str, object]:
    """Return one structurally valid plan with one semantic error."""
    payload = _plan_payload()
    if kind == "unknown_capability":
        payload["section_tasks"] = (
            {
                **payload["section_tasks"][0],
                "capability_ids": ("missing",),
            },
        )
    elif kind == "noncanonical_capability":
        payload["section_tasks"] = (
            {
                **payload["section_tasks"][0],
                "capability_ids": ("normal track",),
            },
        )
    elif kind == "wrong_task_category":
        payload["section_tasks"] = (
            {
                **payload["section_tasks"][0],
                "capability_ids": ("track.normal", "report.standard"),
            },
        )
    elif kind == "missing_section_capability":
        payload["section_tasks"] = (
            {
                **payload["section_tasks"][0],
                "capability_ids": ("track.normal",),
            },
        )
    else:
        raise AssertionError(f"Unknown fixture kind: {kind}")
    return payload


@pytest.mark.parametrize(
    "kind",
    (
        "unknown_capability",
        "noncanonical_capability",
        "wrong_task_category",
    ),
)
def test_planner_corrects_each_typed_semantic_error_once(kind: str) -> None:
    """Each expected provider semantic error gets exactly one correction call."""
    backend = _SequenceBackend(responses=[_invalid_plan_payload(kind), _plan_payload()])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    result = asyncio.run(
        planner.plan(
            request="Build the CBL quicklook.",
            mode="reconstruct",
            timeout_seconds=5.0,
        )
    )

    assert result == _attach_request_obligations(
        SemanticPlan.model_validate(_plan_payload()), "Build the CBL quicklook."
    )
    assert len(backend.requests) == 2
    correction_prompt = backend.requests[1].user_prompt
    assert "capabilities" in correction_prompt
    assert "Add a CBL presentation section." in correction_prompt
    assert "Show the main CBL and VDL interpretation." in correction_prompt
    assert "Include depth and cement-bond measurements." in correction_prompt
    assert "Keep the section readable." in correction_prompt
    assert "source_hints" in correction_prompt
    assert "use the staged CBL DLIS" in correction_prompt
    assert "existing_section_hint" in correction_prompt


def test_section_correction_projection_preserves_source_and_scientific_requirements() -> None:
    """Section correction context retains semantic clues without host identities."""
    task = SectionTask(
        goal="Build the secondary section.",
        capability_ids=("section.log_plot",),
        existing_section_hint=None,
        source_hints=("secondary source", "/secret/well/repeat.dlis"),
        requirements=(
            "Bind CBL twice with scales 0 to 100 and 0 to 10.",
            "Use source origin 40, source step 10, and 7 ticks.",
        ),
        constraints=("Keep the 200-400 scale reversed.",),
    )

    projected = _safe_task_for_correction(task)

    assert projected["source_hints"] == ["secondary source", "[redacted-path]"]
    assert projected["requirements"] == [
        "Bind CBL twice with scales 0 to 100 and 0 to 10.",
        "Use source origin 40, source step 10, and 7 ticks.",
    ]
    assert projected["constraints"] == ["Keep the 200-400 scale reversed."]


def test_section_correction_projection_preserves_existing_section_hint() -> None:
    """Planner correction retains the safe clue needed to target a revision."""
    projected = _safe_task_for_correction(
        SectionTask(
            goal="Update the existing section.",
            capability_ids=("section.log_plot",),
            existing_section_hint="Main Log – Upper",
        )
    )

    assert projected["existing_section_hint"] == "Main Log – Upper"


def test_report_correction_projection_does_not_add_source_hints() -> None:
    """Report correction context remains free of section-only source hints."""
    projected = _safe_task_for_correction(
        ReportTask(
            goal="Update the report.",
            requirements=("Keep the 0 to 100 scale.",),
        )
    )

    assert "source_hints" not in projected


def test_correction_request_preserves_redacted_original_semantics() -> None:
    """Semantic correction sees safe original evidence without exposing paths."""
    request = "Use C:\\logs\\well.las, GR 0 to 150, TT 200-400 reverse, 7 ticks."
    plan = SemanticPlan(
        summary="Build a section.",
        section_tasks=(
            SectionTask(
                goal="Build the section.",
                capability_ids=("section.log_plot",),
                existing_section_hint=None,
                source_hints=("main source",),
                requirements=("Preserve 0 to 150.",),
            ),
        ),
    )

    correction = _correction_request(
        mode="reconstruct",
        request=request,
        previous_plan=plan,
        diagnostic=PlannerSemanticError("unknown_capability", "Unknown capability id."),
        registry=create_builtin_registry(),
        timeout_seconds=5.0,
        temperature=0.0,
        max_output_tokens=1000,
    )

    assert "[redacted-path]" in correction.user_prompt
    assert "C:\\logs\\well.las" not in correction.user_prompt
    assert "GR 0 to 150" in correction.user_prompt
    assert "TT 200-400 reverse" in correction.user_prompt
    assert "7 ticks" in correction.user_prompt
    assert "main source" in correction.user_prompt


def test_correction_request_preserves_the_separate_source_summary() -> None:
    """Semantic correction receives the same bounded source facts."""
    plan = SemanticPlan(
        summary="Build a section.",
        section_tasks=(
            SectionTask(
                goal="Build the section.",
                capability_ids=("section.log_plot",),
                existing_section_hint=None,
            ),
        ),
    )
    correction = _correction_request(
        mode="reconstruct",
        request="Build the section.",
        source_summary={"sources": [{"labels": ["main pass"], "channels": []}]},
        previous_plan=plan,
        diagnostic=PlannerSemanticError("unknown_capability", "Unknown capability id."),
        registry=create_builtin_registry(),
        timeout_seconds=5.0,
        temperature=0.0,
        max_output_tokens=1000,
    )

    assert '"labels":["main pass"]' in correction.user_prompt


def test_planner_returns_bounded_failure_after_invalid_correction() -> None:
    """A second semantic failure stops planning without a third generation."""
    backend = _SequenceBackend(
        responses=[
            _invalid_plan_payload("unknown_capability"),
            _invalid_plan_payload("unknown_capability"),
        ]
    )
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(PlannerSemanticFailure) as caught:
        asyncio.run(
            planner.plan(
                request="Build the CBL quicklook.",
                mode="reconstruct",
                timeout_seconds=5.0,
            )
        )

    assert caught.value.code == "unknown_capability"
    assert len(backend.requests) == 2


def test_planner_provider_failure_does_not_trigger_correction() -> None:
    """Provider failures remain single-call failures without semantic retry."""
    failure = ProviderRequestError(
        ProviderFailureCategory.TIMEOUT,
        "Planner request timed out.",
    )
    backend = _SequenceBackend(responses=[failure])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(ProviderRequestError):
        asyncio.run(
            planner.plan(
                request="Build the CBL quicklook.",
                mode="reconstruct",
                timeout_seconds=5.0,
            )
        )

    assert len(backend.requests) == 1


def test_planner_retries_one_invalid_structured_response() -> None:
    """One provider invalid-response failure gets one normal planning retry."""
    backend = _SequenceBackend(
        responses=[
            ProviderRequestError(
                ProviderFailureCategory.INVALID_RESPONSE,
                "Planner returned invalid structured output.",
            ),
            _plan_payload(),
        ]
    )
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    result = asyncio.run(
        planner.plan(request="Build the CBL quicklook.", mode="reconstruct", timeout_seconds=5.0)
    )

    assert result == _attach_request_obligations(
        SemanticPlan.model_validate(_plan_payload()), "Build the CBL quicklook."
    )
    assert len(backend.requests) == 2
    assert backend.requests[0].user_prompt == backend.requests[1].user_prompt


def test_planner_stops_after_two_invalid_structured_responses() -> None:
    """Two invalid structured responses stop without a third provider call."""
    failure = ProviderRequestError(
        ProviderFailureCategory.INVALID_RESPONSE,
        "Planner returned invalid structured output.",
    )
    backend = _SequenceBackend(responses=[failure, failure])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(ProviderRequestError):
        asyncio.run(
            planner.plan(
                request="Build the CBL quicklook.", mode="reconstruct", timeout_seconds=5.0
            )
        )

    assert len(backend.requests) == 2


def test_planner_preserves_terminal_invalid_response_reason() -> None:
    """The bounded retry exposes only the terminal structured failure reason."""
    backend = _SequenceBackend(
        responses=[
            StructuredResponseProviderError(
                "Planner returned invalid structured output.",
                response_reason=ProviderResponseFailureReason.INVALID_JSON,
            ),
            StructuredResponseProviderError(
                "Planner returned invalid structured output.",
                response_reason=ProviderResponseFailureReason.SCHEMA_VALIDATION,
            ),
        ]
    )
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(ProviderRequestError) as caught:
        asyncio.run(
            planner.plan(
                request="Build the CBL quicklook.", mode="reconstruct", timeout_seconds=5.0
            )
        )

    assert isinstance(caught.value, StructuredResponseProviderError)
    assert caught.value.response_reason is ProviderResponseFailureReason.SCHEMA_VALIDATION
    assert len(backend.requests) == 2


def test_planner_recovers_after_invalid_json_reason() -> None:
    """A reason-bearing invalid response still uses the existing one retry."""
    backend = _SequenceBackend(
        responses=[
            StructuredResponseProviderError(
                "Planner returned invalid structured output.",
                response_reason=ProviderResponseFailureReason.INVALID_JSON,
            ),
            _plan_payload(),
        ]
    )
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    result = asyncio.run(
        planner.plan(request="Build the CBL quicklook.", mode="reconstruct", timeout_seconds=5.0)
    )

    assert result == _attach_request_obligations(
        SemanticPlan.model_validate(_plan_payload()), "Build the CBL quicklook."
    )
    assert len(backend.requests) == 2
    assert backend.requests[0].user_prompt == backend.requests[1].user_prompt


def test_schema_validation_uses_a_bounded_schema_correction_request() -> None:
    """Schema validation gets one distinct retry with the original context."""
    backend = _SequenceBackend(
        responses=[
            StructuredResponseProviderError(
                "SECRET_SCHEMA_VALIDATION_DETAILS",
                response_reason=ProviderResponseFailureReason.SCHEMA_VALIDATION,
            ),
            _plan_payload(),
        ]
    )
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    result = asyncio.run(
        planner.plan(
            request="In the Main Pass section, build the CBL quicklook.",
            mode="revise",
            current_document_summary={"sections": ["existing"]},
            source_summary={"sources": [{"labels": ["main pass"], "channels": []}]},
            timeout_seconds=7.0,
            temperature=0.0,
            max_output_tokens=2048,
        )
    )

    assert result == _attach_request_obligations(
        SemanticPlan.model_validate(_plan_payload()),
        "In the Main Pass section, build the CBL quicklook.",
    )
    assert len(backend.requests) == 2
    initial, retry = backend.requests
    assert initial.user_prompt != retry.user_prompt
    assert initial.user_prompt.startswith("USER REQUEST:\n")
    assert "Check these rules" not in initial.user_prompt
    assert "Schema correction context:\n" in retry.user_prompt
    assert "SECRET_SCHEMA_VALIDATION_DETAILS" not in retry.user_prompt
    assert "SECRET_SCHEMA_VALIDATION_DETAILS" not in retry.system_prompt
    assert initial.system_prompt == retry.system_prompt
    assert initial.timeout_seconds == retry.timeout_seconds == 7.0
    assert initial.temperature == retry.temperature == 0.0
    assert initial.max_output_tokens == retry.max_output_tokens == 2048
    blocks = initial.user_prompt.split("\n\n")
    request, instructions, document, sources, catalog = blocks[:5]
    assert instructions.startswith("TASK INSTRUCTIONS:\nMode: revise.")
    compiled_block = json.loads(blocks[5].removeprefix("COMPILED REQUEST FACTS (authoritative):\n"))
    initial_context = {
        "request": json.loads(request.removeprefix("USER REQUEST:\n")),
        "mode": "revise",
        "current_document_summary": json.loads(document.removeprefix("DOCUMENT CONTEXT:\n")),
        "source_summary": json.loads(
            sources.removeprefix("SOURCE CONTEXT (see inspection_state):\n")
        ),
        "capabilities": json.loads(catalog.removeprefix("PERMITTED CAPABILITIES:\n")),
        "compiled_request_facts": compiled_block["facts"],
        "compiled_request_guidance": compiled_block["guidance"],
    }
    retry_context = json.loads(retry.user_prompt.split("Schema correction context:\n", 1)[1])
    assert retry_context["context"] == initial_context
    assert retry_context["diagnostic"] == {
        "code": "schema_validation",
        "issues": [],
        "issue_count": 0,
        "truncated": False,
        "constraint": "return one object that satisfies the structured response model",
        "previous_invalid_candidate": "unavailable_at_existing_provider_error_boundary",
    }
    assert backend.response_models == [_PlannerWirePlan, _PlannerWirePlan]


def test_schema_correction_describes_replacement_and_operation_rules() -> None:
    """Correction guidance matches the evidence available at the retry boundary."""
    request = _schema_correction_request(
        context={"request": "Plot Gamma Ray."},
        diagnostic={"code": "schema_validation", "issues": []},
        timeout_seconds=5.0,
        temperature=0.0,
        max_output_tokens=2048,
    )

    assert "Generate one complete replacement SemanticPlan" in request.user_prompt
    assert "No previous candidate is supplied" in request.user_prompt
    assert "Repair the supplied SemanticPlan candidate" not in request.user_prompt
    for guidance in (
        "Field-value state=SET requires a non-null value",
        "field-value state=CLEAR requires a null value",
        "Operation verb=SET requires a target_clue and exactly one field_values entry",
        "may contain a field-value state=CLEAR",
        "CREATE and ENSURE require semantic_ref",
        "UPDATE and REMOVE require target_clue",
        "Preserve established verb meanings",
        "retain the required task-level existing_section_hint key",
        "task scope_ref distinct from each nested operation scope_ref",
        "never on the section task",
        "do not apply to scalar_intent compact tasks",
    ):
        assert guidance in request.user_prompt


def test_schema_correction_passes_only_allowlisted_validator_reason() -> None:
    """The existing correction request receives the sanitized local reason."""
    failure = StructuredResponseProviderError(
        "Planner returned invalid structured output.",
        response_reason=ProviderResponseFailureReason.SCHEMA_VALIDATION,
        validation_shape=ProviderSchemaValidationShape(
            issue_count=2,
            issues=(
                ProviderSchemaValidationIssue("too_short", ("section_tasks", "*", "operations")),
                ProviderSchemaValidationIssue(
                    "value_error",
                    ("section_tasks", "*", "operations", "*"),
                    "ENSURE requires a request-local semantic_ref.",
                ),
            ),
            truncated=False,
        ),
    )
    backend = _SequenceBackend(responses=[failure, _plan_payload()])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    asyncio.run(
        planner.plan(
            request="In the Main Pass section, build the CBL quicklook.",
            mode="revise",
            current_document_summary={"sections": ["existing"]},
            source_summary={"sources": [{"labels": ["main pass"], "channels": []}]},
            timeout_seconds=5.0,
        )
    )

    correction_request = backend.requests[1]
    correction_context = json.loads(
        correction_request.user_prompt.split("Schema correction context:\n", 1)[1]
    )
    diagnostic = correction_context["diagnostic"]
    assert diagnostic["issues"] == [
        {
            "location": ["section_tasks", "*", "operations"],
            "error_type": "too_short",
            "constraint": (
                "return 1 to 20 valid operations; fix invalid entries first. "
                "The minimum may count only valid entries, not raw items."
            ),
        },
        {
            "location": ["section_tasks", "*", "operations", "*"],
            "error_type": "value_error",
            "constraint": "satisfy the model's cross-field constraint",
            "reason": "ENSURE requires a request-local semantic_ref.",
        },
    ]
    assert diagnostic["previous_invalid_candidate"] == (
        "unavailable_at_existing_provider_error_boundary"
    )
    assert "ENSURE requires a request-local semantic_ref." in correction_request.user_prompt
    assert "unavailable_at_existing_provider_error_boundary" in correction_request.user_prompt
    assert "candidate_body" not in correction_request.user_prompt
    assert len(backend.requests) == 2


def test_schema_correction_reports_missing_work_unit_without_answer_injection() -> None:
    """Known root work-unit failures get structural, bounded retry feedback."""
    failure = StructuredResponseProviderError(
        "Planner returned invalid structured output.",
        response_reason=ProviderResponseFailureReason.SCHEMA_VALIDATION,
        validation_shape=ProviderSchemaValidationShape(
            issue_count=1,
            issues=(
                ProviderSchemaValidationIssue(
                    "value_error", ("$root",), planner_module.MISSING_WORK_UNIT_REASON
                ),
            ),
            truncated=False,
        ),
    )
    backend = _SequenceBackend(responses=[failure, _plan_payload()])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    asyncio.run(
        planner.plan(
            request="In the Main Pass section, set Gamma Ray to linear 5-125.",
            mode="revise",
            timeout_seconds=5.0,
        )
    )

    retry_prompt = backend.requests[1].user_prompt
    assert "missing_executable_work_unit" in retry_prompt
    assert "report_task" in retry_prompt
    assert "section_tasks" in retry_prompt
    assert '"scale_minimum"' not in retry_prompt


def test_schema_correction_preserves_unknown_local_reference_reason() -> None:
    """Do not diagnose a bad relationship as a missing work unit."""
    reason = "Semantic operation references an unknown local object ref."
    failure = StructuredResponseProviderError(
        "Invalid structured output.",
        response_reason=ProviderResponseFailureReason.SCHEMA_VALIDATION,
        validation_shape=ProviderSchemaValidationShape(
            issue_count=1,
            issues=(ProviderSchemaValidationIssue("value_error", ("$root",), reason),),
            truncated=False,
        ),
    )
    diagnostic = planner_module._schema_failure_diagnostic(failure)
    assert diagnostic["code"] == "schema_validation"
    assert diagnostic["issues"][0]["reason"] == reason


def test_schema_correction_contains_bounded_validation_location_and_type() -> None:
    """Schema feedback carries sanitized field paths and bounded constraints."""
    failure = StructuredResponseProviderError(
        "Invalid structured output.",
        response_reason=ProviderResponseFailureReason.SCHEMA_VALIDATION,
        validation_shape=ProviderSchemaValidationShape(
            issue_count=1,
            issues=(ProviderSchemaValidationIssue("too_short", ("report_task", "operations")),),
            truncated=False,
        ),
    )

    diagnostic = planner_module._schema_failure_diagnostic(failure)

    assert diagnostic["issues"] == [
        {
            "location": ["report_task", "operations"],
            "error_type": "too_short",
            "constraint": (
                "return 1 to 20 valid operations; fix invalid entries first. "
                "The minimum may count only valid entries, not raw items."
            ),
        }
    ]


def test_schema_failure_does_not_infer_reason_from_location_and_type() -> None:
    """A generic value error remains generic when no safe reason was projected."""
    failure = StructuredResponseProviderError(
        "Invalid structured output.",
        response_reason=ProviderResponseFailureReason.SCHEMA_VALIDATION,
        validation_shape=ProviderSchemaValidationShape(
            issue_count=1,
            issues=(
                ProviderSchemaValidationIssue(
                    "value_error", ("section_tasks", "*", "operations", "*")
                ),
            ),
            truncated=False,
        ),
    )

    diagnostic = planner_module._schema_failure_diagnostic(failure)

    assert diagnostic["issues"] == [
        {
            "location": ["section_tasks", "*", "operations", "*"],
            "error_type": "value_error",
            "constraint": "satisfy the model's cross-field constraint",
        }
    ]


def test_planner_prompt_states_exclusive_work_ownership() -> None:
    """The system contract distinguishes report-only, section-only, and mixed work."""
    prompt = planner_module._PLANNER_SYSTEM_PROMPT

    assert "Report-only requests use" in prompt
    assert "Section-only requests use" in prompt
    assert "Mixed requests use both only when" in prompt
    assert "placeholder work units" in prompt
    assert "inside the existing report_task" not in prompt
    assert "a task-level scope_ref, nonempty capability_ids" in prompt
    assert "Do not put semantic_ref on a\n  section task" in prompt
    assert "A section task's scope_ref is task-level bookkeeping" in prompt
    assert prompt.count("Report-only requests") == 1


def test_planner_prompt_examples_match_wire_and_local_validators() -> None:
    """Check every complete response, including intent preservation and abstention."""
    prompt = planner_module._PLANNER_SYSTEM_PROMPT
    responses = prompt.split("\nRequest: ")[1:]
    validator = Draft202012Validator(_PlannerWirePlan.model_json_schema())
    plans = []
    permitted = {
        entry["id"] for entry in planner_module._planning_catalog(create_builtin_registry())
    }
    for response in responses:
        payload = json.loads("{" + response.split("\n{", 1)[1])
        validator.validate(payload)
        plan = _PlannerWirePlan.model_validate_json(json.dumps(payload))
        for task in payload.get("section_tasks", []):
            assert task["goal"]
            assert "existing_section_hint" in task
        assert all(set(task.capability_ids) <= permitted for task in plan.section_tasks)
        if plan.report_task:
            assert set(plan.report_task.capability_ids) <= permitted
        plans.append(plan)

    physical, semantic, add_track, abstain, revision = plans
    physical_intent = physical.section_tasks[0].scalar_intent
    assert physical_intent is not None
    assert physical.section_tasks[0].source_hints == ("sonic.las",)
    assert physical_intent.target_clue == "Transit"
    assert (physical_intent.channel_kind, physical_intent.channel_clue) == ("physical", "DTCX")
    semantic_intent = semantic.section_tasks[0].scalar_intent
    assert semantic_intent is not None
    assert (semantic_intent.channel_kind, semantic_intent.channel_clue) == ("semantic", "Gamma Ray")
    assert semantic.section_tasks[0].existing_section_hint == "Survey"
    track_intent = add_track.section_tasks[0].scalar_intent
    assert track_intent is not None and track_intent.scale is not None
    assert track_intent.action == "add_track"
    assert (track_intent.scale.minimum, track_intent.scale.maximum, track_intent.scale.unit) == (
        2,
        3,
        "g/cm3",
    )
    assert abstain.abstention is not None and abstain.abstention.reason == "ambiguous"
    assert abstain.report_task is None and not abstain.section_tasks

    report = revision.report_task
    assert report is not None
    (clear,) = report.operations
    assert clear.verb == "SET"
    assert clear.target_clue
    assert len(clear.field_values) == 1
    assert clear.field_values[0].state == "CLEAR"
    assert clear.field_values[0].value is None
    (section,) = revision.section_tasks
    assert section.scalar_intent is None
    track, binding = section.operations
    assert track.object_kind == "track" and binding.object_kind == "binding"
    assert binding.parent_ref == track.semantic_ref
    assert binding.field_values[0].value == "RHOB"


def test_schema_correction_helper_has_no_previous_response_arguments() -> None:
    """The schema retry helper accepts only the original context and controls."""
    parameters = set(inspect.signature(_schema_correction_request).parameters)

    assert parameters == {
        "context",
        "diagnostic",
        "timeout_seconds",
        "temperature",
        "max_output_tokens",
    }


def test_schema_validation_failure_stops_after_two_calls() -> None:
    """A repeated schema failure remains terminal without a third request."""
    failure = StructuredResponseProviderError(
        "Planner returned invalid structured output.",
        response_reason=ProviderResponseFailureReason.SCHEMA_VALIDATION,
    )
    backend = _SequenceBackend(responses=[failure, failure])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(StructuredResponseProviderError) as caught:
        asyncio.run(
            planner.plan(
                request="Build the CBL quicklook.",
                mode="reconstruct",
                timeout_seconds=5.0,
            )
        )

    assert caught.value.response_reason is ProviderResponseFailureReason.SCHEMA_VALIDATION
    assert len(backend.requests) == 2
    assert "Schema correction context:\n" in backend.requests[1].user_prompt


def test_schema_validation_then_invalid_json_is_terminal_after_two_calls() -> None:
    """A different second failure is terminal and does not open another retry."""
    backend = _SequenceBackend(
        responses=[
            StructuredResponseProviderError(
                "Planner returned invalid structured output.",
                response_reason=ProviderResponseFailureReason.SCHEMA_VALIDATION,
            ),
            StructuredResponseProviderError(
                "Planner returned invalid structured output.",
                response_reason=ProviderResponseFailureReason.INVALID_JSON,
            ),
        ]
    )
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(StructuredResponseProviderError) as caught:
        asyncio.run(
            planner.plan(
                request="Build the CBL quicklook.",
                mode="reconstruct",
                timeout_seconds=5.0,
            )
        )

    assert caught.value.response_reason is ProviderResponseFailureReason.INVALID_JSON
    assert len(backend.requests) == 2


def test_schema_correction_then_semantic_failure_stays_bounded() -> None:
    """A valid but semantically invalid correction cannot open semantic repair."""
    backend = _SequenceBackend(
        responses=[
            StructuredResponseProviderError(
                "Planner returned invalid structured output.",
                response_reason=ProviderResponseFailureReason.SCHEMA_VALIDATION,
            ),
            _invalid_plan_payload("unknown_capability"),
        ]
    )
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(PlannerSemanticFailure) as caught:
        asyncio.run(
            planner.plan(
                request="Build the CBL quicklook.",
                mode="reconstruct",
                timeout_seconds=5.0,
            )
        )

    assert caught.value.code == "unknown_capability"
    assert len(backend.requests) == 2


def test_semantic_correction_then_schema_failure_stays_on_existing_path() -> None:
    """A schema failure during semantic correction remains terminal and unchanged."""
    backend = _SequenceBackend(
        responses=[
            _invalid_plan_payload("unknown_capability"),
            StructuredResponseProviderError(
                "Planner returned invalid structured output.",
                response_reason=ProviderResponseFailureReason.SCHEMA_VALIDATION,
            ),
        ]
    )
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(StructuredResponseProviderError) as caught:
        asyncio.run(
            planner.plan(
                request="Build the CBL quicklook.",
                mode="reconstruct",
                timeout_seconds=5.0,
            )
        )

    assert caught.value.response_reason is ProviderResponseFailureReason.SCHEMA_VALIDATION
    assert len(backend.requests) == 2
    assert "Correction context:\n" in backend.requests[1].user_prompt
    assert "Schema correction context:\n" not in backend.requests[1].user_prompt


def test_planner_invalid_response_then_semantic_failure_stays_bounded() -> None:
    """A retried plan with semantic errors cannot open a third correction call."""
    failure = ProviderRequestError(
        ProviderFailureCategory.INVALID_RESPONSE,
        "Planner returned invalid structured output.",
    )
    backend = _SequenceBackend(responses=[failure, _invalid_plan_payload("unknown_capability")])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(PlannerSemanticFailure):
        asyncio.run(
            planner.plan(
                request="Build the CBL quicklook.", mode="reconstruct", timeout_seconds=5.0
            )
        )

    assert len(backend.requests) == 2


def test_planner_semantic_failure_then_invalid_response_stays_bounded() -> None:
    """A semantic correction that fails provider validation remains provider-owned."""
    failure = ProviderRequestError(
        ProviderFailureCategory.INVALID_RESPONSE,
        "Planner returned invalid structured output.",
    )
    backend = _SequenceBackend(responses=[_invalid_plan_payload("unknown_capability"), failure])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(ProviderRequestError):
        asyncio.run(
            planner.plan(
                request="Build the CBL quicklook.", mode="reconstruct", timeout_seconds=5.0
            )
        )

    assert len(backend.requests) == 2


@pytest.mark.parametrize(
    "category",
    (
        ProviderFailureCategory.AUTHENTICATION,
        ProviderFailureCategory.TIMEOUT,
        ProviderFailureCategory.RATE_LIMIT,
        ProviderFailureCategory.TRANSPORT,
        ProviderFailureCategory.CONFIGURATION,
        ProviderFailureCategory.PROVIDER_REJECTED,
    ),
)
def test_planner_does_not_retry_non_invalid_provider_failures(
    category: ProviderFailureCategory,
) -> None:
    """Only invalid structured output receives planner-level recovery."""
    backend = _SequenceBackend(
        responses=[ProviderRequestError(category, "Planner provider failure.")]
    )
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(ProviderRequestError):
        asyncio.run(
            planner.plan(
                request="Build the CBL quicklook.", mode="reconstruct", timeout_seconds=5.0
            )
        )

    assert len(backend.requests) == 1


def test_planner_unexpected_backend_failure_propagates() -> None:
    """Unexpected backend defects are not classified as semantic corrections."""
    backend = _SequenceBackend(responses=[RuntimeError("programming defect")])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(RuntimeError, match="programming defect"):
        asyncio.run(
            planner.plan(
                request="Build the CBL quicklook.",
                mode="reconstruct",
                timeout_seconds=5.0,
            )
        )

    assert len(backend.requests) == 1


def test_semantic_plan_rejects_unknown_and_wrong_category_capabilities() -> None:
    """Capability failures are deterministic and do not trigger another model call."""
    registry = create_builtin_registry()
    section_task = SectionTask(
        goal="Show a log section.",
        capability_ids=("section.log_plot",),
        existing_section_hint=None,
    )

    with pytest.raises(ValueError, match="Unknown capability id"):
        validate_semantic_plan(
            SemanticPlan(
                summary="Invalid plan",
                section_tasks=(section_task.model_copy(update={"capability_ids": ("missing",)}),),
            ),
            registry,
        )

    with pytest.raises(ValueError, match="only report capabilities"):
        validate_semantic_plan(
            SemanticPlan(
                summary="Invalid report plan",
                report_task=ReportTask(
                    goal="Change the report.",
                    capability_ids=("track.normal",),
                ),
                section_tasks=(section_task,),
            ),
            registry,
        )

    closed = validate_semantic_plan(
        SemanticPlan(
            summary="Closed section plan",
            section_tasks=(
                SectionTask(
                    goal="Show a track.",
                    capability_ids=("track.normal",),
                    existing_section_hint=None,
                ),
            ),
        ),
        registry,
    )
    assert closed.section_tasks[0].capability_ids == ("track.normal", "section.log_plot")


def test_revision_plan_requires_existing_section_hint() -> None:
    """Revision work fails closed before enrichment when the target is omitted."""
    plan = _section_plan(("section.log_plot",))

    with pytest.raises(PlannerSemanticError) as caught:
        validate_semantic_plan(plan, create_builtin_registry(), mode="revise")

    assert caught.value.code == "missing_existing_section_hint"


def test_revision_plan_accepts_existing_section_hint() -> None:
    """A revision plan with a natural-language target remains valid."""
    task = (
        _section_plan(("section.log_plot",))
        .section_tasks[0]
        .model_copy(update={"existing_section_hint": "Main Log – Upper"})
    )
    plan = SemanticPlan(summary="Validate a revision target.", section_tasks=(task,))

    assert validate_semantic_plan(plan, create_builtin_registry(), mode="revise") == plan


def _section_plan(capability_ids: tuple[str, ...]) -> SemanticPlan:
    """Build a minimal section plan for structural capability validation tests."""
    return SemanticPlan(
        summary="Validate a section capability set.",
        section_tasks=(
            SectionTask(
                goal="Represent the requested section.",
                capability_ids=capability_ids,
                existing_section_hint=None,
            ),
        ),
    )


@pytest.mark.parametrize(
    "capability_ids",
    (
        ("section.log_plot",),
        ("section.log_plot", "track.normal", "binding.curve"),
        ("section.log_plot", "track.reference", "binding.curve"),
        ("section.log_plot", "track.array", "binding.raster"),
        (
            "binding.raster",
            "section.log_plot",
            "track.array",
            "track.normal",
            "binding.curve",
        ),
    ),
)
def test_selected_capability_parent_closure_accepts_valid_sets(
    capability_ids: tuple[str, ...],
) -> None:
    """Parent validation is generic and independent of capability ordering."""
    registry = create_builtin_registry()

    assert validate_semantic_plan(_section_plan(capability_ids), registry)


def test_selected_capability_parent_closure_adds_unique_parent() -> None:
    """A uniquely determined parent is added without another model call."""
    plan = validate_semantic_plan(
        _section_plan(("section.log_plot", "binding.raster")),
        create_builtin_registry(),
    )
    assert plan.section_tasks[0].capability_ids == (
        "section.log_plot",
        "binding.raster",
        "track.array",
    )


def test_selected_capability_parent_closure_rejects_ambiguity() -> None:
    """Multiple legal parents remain a bounded machine-readable failure."""
    with pytest.raises(PlannerSemanticError) as caught:
        validate_semantic_plan(
            _section_plan(("section.log_plot", "binding.curve")),
            create_builtin_registry(),
        )

    assert caught.value.code == "ambiguous_capability_parent"
    for parent in ("track.normal", "track.reference"):
        assert parent in caught.value.safe_message


def test_duplicate_section_capability_is_not_silently_deduplicated() -> None:
    """Repeated capability types remain planner evidence and fail validation."""
    plan = _section_plan(("section.log_plot", "track.normal", "binding.curve", "binding.curve"))

    with pytest.raises(PlannerSemanticError) as caught:
        validate_semantic_plan(plan, create_builtin_registry())

    assert caught.value.code == "duplicate_capability"


def test_duplicate_report_capability_is_rejected() -> None:
    """The unique-type rule applies to report work as well as section work."""
    plan = SemanticPlan(
        summary="Duplicate report capability.",
        report_task=ReportTask(
            goal="Update the report.",
            capability_ids=("report.standard", "report.standard"),
        ),
    )

    with pytest.raises(PlannerSemanticError) as caught:
        validate_semantic_plan(plan, create_builtin_registry())

    assert caught.value.code == "duplicate_capability"


def test_duplicate_plan_enters_correction_without_host_normalization() -> None:
    """A duplicate is corrected by the bounded planner path, not by the host."""
    invalid = _plan_payload()
    invalid["section_tasks"] = (
        {
            **invalid["section_tasks"][0],
            "capability_ids": (
                "section.log_plot",
                "track.normal",
                "binding.curve",
                "binding.curve",
            ),
        },
    )
    backend = _SequenceBackend(responses=[invalid, _plan_payload()])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    result = asyncio.run(
        planner.plan(request="Build a section.", mode="reconstruct", timeout_seconds=5.0)
    )

    assert result == _attach_request_obligations(
        SemanticPlan.model_validate(_plan_payload()), "Build a section."
    )
    assert len(backend.requests) == 2
    correction = json.loads(backend.requests[1].user_prompt.split("Correction context:\n", 1)[1])
    assert correction["diagnostic"]["code"] == "duplicate_capability"
    assert correction["previous_plan"]["section_tasks"][0]["capability_ids"][-2:] == [
        "binding.curve",
        "binding.curve",
    ]


def test_missing_unique_parent_is_closed_without_correction() -> None:
    """A unique parent is host-owned and does not consume a correction call."""
    invalid = _plan_payload()
    invalid["section_tasks"] = (
        {
            **invalid["section_tasks"][0],
            "capability_ids": ("section.log_plot", "binding.raster"),
        },
    )
    backend = _SequenceBackend(responses=[invalid])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    result = asyncio.run(
        planner.plan(request="Build a section.", mode="reconstruct", timeout_seconds=5.0)
    )

    assert result.section_tasks[0].capability_ids == (
        "section.log_plot",
        "binding.raster",
        "track.array",
    )
    assert len(backend.requests) == 1


def test_invalid_duplicate_correction_stays_bounded() -> None:
    """A duplicate surviving correction becomes a bounded typed failure."""
    invalid = _plan_payload()
    invalid["section_tasks"] = (
        {
            **invalid["section_tasks"][0],
            "capability_ids": ("section.log_plot", "binding.curve", "binding.curve"),
        },
    )
    backend = _SequenceBackend(responses=[invalid, invalid])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    with pytest.raises(PlannerSemanticFailure) as caught:
        asyncio.run(
            planner.plan(request="Build a section.", mode="reconstruct", timeout_seconds=5.0)
        )

    assert caught.value.code == "duplicate_capability"
    assert len(backend.requests) == 2


def test_unique_parent_closure_is_recursive_and_bounded() -> None:
    """Nested unique parents are added without planner recursion."""
    invalid = _plan_payload()
    invalid["section_tasks"] = (
        {
            **invalid["section_tasks"][0],
            "capability_ids": ("section.log_plot", "binding.raster"),
        },
    )
    backend = _SequenceBackend(responses=[invalid])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())

    result = asyncio.run(
        planner.plan(request="Build a section.", mode="reconstruct", timeout_seconds=5.0)
    )
    assert result.section_tasks[0].capability_ids[-1] == "track.array"
    assert len(backend.requests) == 1


def _synthetic_registry() -> CapabilityRegistry:
    """Return a test-only capability graph for plugin-style closure checks."""
    return CapabilityRegistry(
        (
            CapabilitySpec(
                capability_id="section.synthetic",
                category="section",
                description="Synthetic section capability.",
                artifact_model=BaseModel,
                compiler=lambda _artifact: None,
            ),
            CapabilitySpec(
                capability_id="track.synthetic",
                category="track",
                description="Synthetic track capability.",
                artifact_model=BaseModel,
                compiler=lambda _artifact: None,
                allowed_parents=("section.synthetic",),
            ),
            CapabilitySpec(
                capability_id="binding.synthetic",
                category="binding",
                description="Synthetic binding capability.",
                artifact_model=BaseModel,
                compiler=lambda _artifact: None,
                allowed_parents=("track.synthetic",),
            ),
        )
    )


def test_parent_closure_uses_registry_metadata_for_synthetic_capabilities() -> None:
    """Plugin-style parent relationships need no built-in capability branches."""
    registry = _synthetic_registry()
    incomplete = _section_plan(("section.synthetic", "binding.synthetic"))
    complete = _section_plan(("section.synthetic", "track.synthetic", "binding.synthetic"))

    closed = validate_semantic_plan(incomplete, registry)
    assert closed.section_tasks[0].capability_ids == (
        "section.synthetic",
        "binding.synthetic",
        "track.synthetic",
    )
    assert validate_semantic_plan(complete, registry) == complete


def test_mixed_report_and_section_work_remains_valid() -> None:
    """Planner capability validation does not impose report/section exclusivity."""
    plan = SemanticPlan(
        summary="Update the report and add one section.",
        report_task=ReportTask(
            goal="Update the report.",
            capability_ids=("report.standard",),
        ),
        section_tasks=(
            SectionTask(
                goal="Add a curve section.",
                capability_ids=("section.log_plot", "track.normal", "binding.curve"),
                existing_section_hint=None,
            ),
        ),
    )

    assert validate_semantic_plan(plan, create_builtin_registry()) == plan


def test_unresolved_requirements_remain_legal() -> None:
    """Planner remediation does not redefine unresolved semantic requirements."""
    plan = SemanticPlan(
        summary="Keep one unsupported request visible.",
        section_tasks=(
            SectionTask(
                goal="Add a curve section.",
                capability_ids=("section.log_plot", "track.normal", "binding.curve"),
                existing_section_hint=None,
            ),
        ),
        unresolved_requirements=("Keep the unsupported detail visible.",),
    )

    assert validate_semantic_plan(plan, create_builtin_registry()) == plan


def test_semantic_planner_does_not_require_a_specific_registry_implementation() -> None:
    """Host validation works with any registry containing the static capability IDs."""
    registry = CapabilityRegistry(tuple(create_builtin_registry()))
    plan = SemanticPlan.model_validate(_plan_payload())

    assert validate_semantic_plan(plan, registry) == plan


def test_correction_context_retains_scalar_explicit_and_delegated_wire_forms() -> None:
    """The model sees its own form, not host materializations."""
    payload = _plan_payload()
    explicit = _PlannerWirePlan.model_validate(payload)
    assert _PlannerWirePlan.model_validate(_safe_plan_for_correction(explicit)) == explicit
    payload["report_task"] = {
        "goal": "Use compiled facts.",
        "delegation": "compiled_obligations",
        "operations": [],
    }
    payload["section_tasks"] = [
        {
            "goal": "Add GR.",
            "existing_section_hint": "Main",
            "scalar_intent": {
                "action": "plot_curve",
                "channel_kind": "physical",
                "channel_clue": "GR",
            },
        }
    ]
    compact = _PlannerWirePlan.model_validate(payload)
    projected = _safe_plan_for_correction(compact)
    assert _PlannerWirePlan.model_validate(projected) == compact
    assert "operations" not in projected["section_tasks"][0]
    assert "capability_ids" not in projected["section_tasks"][0]


@pytest.mark.parametrize(
    "mutation",
    [None, "source", "target", "channel", "quote", "presentation", "preservation", "erase", "add"],
)
def test_compact_outcome_repair_keeps_request_authority(mutation: str | None) -> None:
    """An earlier inclusion shifts indices; only the rejected item may change."""
    request = (
        "Create a section named Main Pass from well.las with a GR curve. "
        "Use the RHOB channel. Keep all other content unchanged."
    )
    inclusion = {"kind": "include_channel", "channel": "RHOB", "evidence": "Use the RHOB channel"}
    curve = {"kind": "scalar_curve", "channel": "GR", "evidence": "GR curve"}
    initial = {
        "version": "wellplot.semantic-plan.v2",
        "summary": "Add raster.",
        "section_tasks": [
            {
                "goal": "Add raster.",
                "existing_section_hint": None,
                "composition_intent": {
                    "objectives": [inclusion, curve, {**inclusion, "kind": "raster"}]
                },
            }
        ],
    }
    corrected = json.loads(json.dumps(initial))
    task = corrected["section_tasks"][0]
    task["goal"] = corrected["summary"] = "Delete unrelated content."
    objectives = task["composition_intent"]["objectives"]
    objectives.pop()
    if mutation == "source":
        task["source_hints"] = ["other.las"]
    elif mutation == "target":
        task["existing_section_hint"] = "Other"
    elif mutation == "channel":
        objectives[0]["channel"] = "DT"
    elif mutation == "quote":
        objectives.append({**inclusion, "evidence": "RHOB channel"})
    elif mutation == "presentation":
        objectives[1]["kind"] = "raster"
    elif mutation == "preservation":
        task["constraints"] = ["Delete existing sections."]
    elif mutation == "erase":
        objectives.pop(0)
    elif mutation == "add":
        objectives.append(curve)
    backend = _SequenceBackend(responses=[initial, corrected])
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())
    call = planner.plan(request=request, mode="reconstruct", timeout_seconds=5)
    if mutation is None:
        result = asyncio.run(call)
        assert result.summary == result.section_tasks[0].goal == request
        assert "binding.raster" not in result.section_tasks[0].capability_ids
        assert any(item.value == "RHOB" for item in result.section_tasks[0].obligations)
    elif mutation in {"source", "target", "preservation"}:
        with pytest.raises(ValidationError):
            asyncio.run(call)
    else:
        with pytest.raises(PlannerSemanticFailure) as error:
            asyncio.run(call)
        assert error.value.code in {
            "composition_intent_not_authorized",
            "unauthorized_correction_change",
        }
    assert len(backend.requests) == 2
    context = json.loads(backend.requests[1].user_prompt.split("Correction context:\n")[1])
    diagnostic = context["diagnostic"]
    assert diagnostic["affected_paths"] == ["/section_tasks/0/composition_intent/objectives/2"]
    issue = diagnostic["rejected_outcomes"][0]
    assert issue["outcome_index"] == 2
    assert issue["rejected_outcome"] == {**inclusion, "kind": "raster"}


def test_compact_composition_schema_and_host_binding() -> None:
    """The provider does not choose source identities, operations, or capabilities."""
    request = (
        "Create a cement-bond logging section named Main Pass from CBL_Main.dlis "
        "with a depth reference track and a CBL amplitude curve. Use the VDL channel."
    )
    payload = {
        "version": "wellplot.semantic-plan.v2",
        "summary": "Create the requested section.",
        "section_tasks": [
            {
                "goal": "Create the requested section.",
                "existing_section_hint": None,
                "composition_intent": {
                    "objectives": [
                        {"kind": "reference_track", "evidence": "depth reference track"},
                        {
                            "kind": "scalar_curve",
                            "channel": "CBL",
                            "evidence": "CBL amplitude curve",
                        },
                        {
                            "kind": "include_channel",
                            "channel": "VDL",
                            "evidence": "Use the VDL channel.",
                        },
                    ]
                },
            }
        ],
    }
    schema = _PlannerWirePlan.model_json_schema()
    Draft202012Validator(schema).validate(payload)
    wire = _PlannerWirePlan.model_validate(payload)
    compilation = planner_module.compile_request_contract(request)
    plan = _canonical_plan_from_wire(wire, compilation, request=request)
    task = plan.section_tasks[0]
    assert task.existing_section_hint == "Main Pass"
    assert task.source_hints == ("CBL_Main.dlis",)
    assert task.host_composition_intent
    assert task.operations[0].scope_ref == task.scope_ref
    assert "binding.raster" not in task.capability_ids
    assert {item.kind for item in task.scientific_outcomes} == {"reference_track", "scalar_curve"}

    for key, value in (
        ("scope_ref", "invented"),
        ("capability_ids", ["track.array"]),
        ("source_hints", ["other.dlis"]),
        ("scientific_outcomes", []),
        ("requirements", ["unscoped requirement"]),
        (
            "operations",
            [{"local_ref": "x", "scope_ref": "x", "verb": "CREATE", "object_kind": "section"}],
        ),
    ):
        invalid = json.loads(json.dumps(payload))
        invalid["section_tasks"][0][key] = value
        assert list(Draft202012Validator(schema).iter_errors(invalid))
        with pytest.raises(ValidationError):
            _PlannerWirePlan.model_validate(invalid)

    conditional = json.loads(json.dumps(payload))
    conditional["section_tasks"][0]["composition_intent"]["objectives"][0]["when"] = (
        "if a channel is available"
    )
    assert list(Draft202012Validator(schema).iter_errors(conditional))
    with pytest.raises(ValidationError):
        _PlannerWirePlan.model_validate(conditional)


def test_compact_composition_rejects_legacy_fallback_and_foreign_channel() -> None:
    """A failed new-section form cannot fall back to model-owned operations."""
    request = "Create a section named Main Pass from CBL_Main.dlis. Use the VDL channel."
    compilation = planner_module.compile_request_contract(request)
    legacy = _plan_payload()
    legacy["report_task"] = None
    with pytest.raises(PlannerSemanticFailure, match="compact composition"):
        _canonical_plan_from_wire(
            _PlannerWirePlan.model_validate(legacy), compilation, request=request
        )
    compact = {
        "version": "wellplot.semantic-plan.v2",
        "summary": "Create a section.",
        "section_tasks": [
            {
                "goal": "Create a section.",
                "existing_section_hint": None,
                "composition_intent": {
                    "objectives": [
                        {
                            "kind": "include_channel",
                            "channel": "OTHER",
                            "evidence": "Use the VDL channel.",
                        }
                    ]
                },
            }
        ],
    }
    with pytest.raises(PlannerSemanticFailure, match="request-owned new section"):
        _canonical_plan_from_wire(
            _PlannerWirePlan.model_validate(compact), compilation, request=request
        )
