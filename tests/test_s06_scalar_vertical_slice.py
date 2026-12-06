"""Provider-free end-to-end qualification for the bounded S06 scalar turn."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import pytest
import yaml
from openai import AsyncOpenAI
from pydantic import BaseModel, ValidationError
from tests._mcp_fixtures import REPO_ROOT, create_mcp_fixture_paths

from wellplot.agent.code_mode.canonical_workers import SectionSpecialistObservation
from wellplot.agent.code_mode.facade import CodeModeCompileResult
from wellplot.agent.code_mode.obligations import (
    RequestCompilationResult,
    RequestCompilationStatus,
    ValidationIssue,
    ValidationIssueSet,
    compile_request_contract,
)
from wellplot.agent.code_mode.source_loader import LogfileSourceLoader
from wellplot.agent.composition import create_canonical_compile_facade
from wellplot.agent.direct_notebook import DirectNotebookSession, create_direct_notebook_session
from wellplot.agent.providers.base import (
    ProviderFailureCategory,
    ProviderMetrics,
    ProviderRequestError,
    StructuredGenerationRequest,
    StructuredGenerationResult,
)
from wellplot.agent.response_agent import ResponseAgentObservation
from wellplot.agent.results import AuthoringResult
from wellplot.agent.session import AgentSession, AgentSessionConfig
from wellplot.api.serialize import report_to_dict
from wellplot.authoring_service import AuthoringService
from wellplot.logfile import load_logfile_text
from wellplot.model.authoring import AuthoringDocumentSpec

FIXTURE_PATH = REPO_ROOT / "tests/fixtures/s06_scalar_vertical_slice.json"
EXPECTED_SOURCE_SHA256 = "7e6c69c65713dc33303362ab91b767eb06371fd24a31856add8650e6d3bee1a9"
EXPECTED_MANUAL_SHA256 = "d971d6a8fcfdbfe891b9c0073da95ba0709a6ef9aa390cd3c22209575e5c585c"
EXPECTED_RESPONSE_MANUAL_SHA256 = "782a1cf6b463b57211d3231aeb62214b50a681d5e4e69b68e6781c2555d33bcd"
EXPECTED_RESPONSE_SCHEMA_SHA256 = "7cfe35615916d50c78f293870b72d72538b8e71b91d54c6ada4dc14a469f74ea"
EXPECTED_SECTION_SCHEMA_SHA256 = "ac2928f97643f08becb002a5229a950ecbfa6adae62140bb40d39c5ae1e401a1"
EXPECTED_PLANNER_SCHEMA_SHA256 = "04c2111a29acd3914a47ce809e738798ca9fe0e7f473a0bc5447ba2e9d3e35b4"
EVALUATIONS_ROOT = REPO_ROOT / "workspace/evaluations"
S06_REQUEST_OPTIONS = {"chat_template_kwargs": {"enable_thinking": False}}


def _fixture() -> dict[str, Any]:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "request_text",
    [
        "On the first track add the GR curve in standard green.",
        "On the second track add the GR curve in red.",
        "ON THE FIRST TRACK ADD THE gr CURVE IN STANDARD GREEN.",
        "ON THE SECOND TRACK ADD THE gr CURVE IN RED.",
    ],
)
def test_bounded_ordinal_scalar_requests_compile_without_extra_work(request_text: str) -> None:
    """Resolve ordinal color phrases case-insensitively to canonical requirements."""
    result = compile_request_contract(request_text)

    assert result.status is RequestCompilationStatus.EXTRACTION_COMPLETE
    assert result.ordinal_scalar_production
    normalized = request_text.casefold()
    assert [
        (item.owner_kind.value, item.field, item.value) for item in result.requirements.requirements
    ] == [
        ("track", "target", "first" if "first track" in normalized else "second"),
        ("binding", "channel", "GR"),
        *(
            [("binding", "color", "red")]
            if " in red" in normalized
            else [("binding", "color", "standard green")]
            if "standard green" in normalized
            else []
        ),
    ]


def test_standard_green_requires_the_approved_catalog_convention(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Do not admit standard green when the catalog cannot supply its convention."""
    from wellplot.agent.code_mode import worker_contracts
    from wellplot.agent.code_mode.worker_contracts import (
        SectionWorkContractError,
        _resolve_scalar_binding_color,
    )

    monkeypatch.setattr(
        worker_contracts,
        "inspect_curve_family_defaults",
        lambda **_kwargs: {"status": "unknown", "defaults": {}},
    )

    with pytest.raises(SectionWorkContractError) as error:
        _resolve_scalar_binding_color("standard green", mnemonic="GR", unit="gAPI")
    assert error.value.code == "binding_color_convention_unavailable"


@pytest.mark.parametrize(
    "request_text",
    [
        "On the first track add the GR curve in blue.",
        "On the first track add the GR curve and preserve CALI.",
        "On the second track add the GR curve then change the report title.",
    ],
)
def test_bounded_ordinal_scalar_grammar_rejects_unmodeled_trailing_instructions(
    request_text: str,
) -> None:
    """Do not absorb unsupported follow-on instructions into an ordinal selector."""
    result = compile_request_contract(request_text)

    assert result.status is RequestCompilationStatus.COVERAGE_FAILURE


def _planner_response(
    *,
    section_hint: str = "Main",
    source_hint: str = "30-23a-3 8117_d.las",
    channel: str = "GR",
    target: str = "Main",
    extra_report_task: bool = False,
    extra_section_task: bool = False,
    omit_scalar_intent: bool = False,
) -> dict[str, object]:
    """Return a compact planner observation, not a host-selected assignment."""
    section_task: dict[str, object] = {
        "goal": "Plot the requested physical channel on the named track.",
        "existing_section_hint": section_hint,
        "source_hints": [source_hint],
    }
    if not omit_scalar_intent:
        section_task["scalar_intent"] = {
            "action": "plot_curve",
            "channel_kind": "physical",
            "channel_clue": channel,
            "target_clue": target,
        }
    section_tasks = [section_task]
    if extra_section_task:
        section_tasks.append(copy.deepcopy(section_task))
    response: dict[str, object] = {
        "version": "wellplot.semantic-plan.v2",
        "summary": "Plot the requested physical channel.",
        "section_tasks": section_tasks,
    }
    if extra_report_task:
        response["report_task"] = {
            "goal": "Change the report title.",
            "operations": [
                {
                    "local_ref": "extra-report-title",
                    "scope_ref": "report",
                    "verb": "SET",
                    "object_kind": "report_field",
                    "target_clue": "report title",
                    "field_values": [{"field": "title", "state": "SET", "value": "Unauthorized"}],
                }
            ],
        }
    return response


def _specialist_response(
    *,
    action: str = "add_binding",
    channel: str = "GR",
    target: str = "track-1",
    binding_id: str = "request.binding.1",
    finding_disposition: str = "clarification",
    scale: dict[str, object] | None = None,
    style: dict[str, object] | None = None,
) -> dict[str, object]:
    if action == "finding":
        decision: dict[str, object] = {
            "disposition": finding_disposition,
            "explanation": "Which inspected source should supply the requested curve?",
        }
    elif action == "add_track":
        decision = {
            "action": "add_track",
            "track": {
                "semantic_id": "unrequested-track",
                "kind": "normal",
                "title": "Extra",
                "bindings": [{"semantic_id": "extra-gr", "channel": "GR"}],
            },
        }
    elif action == "reconstruct":
        decision = {
            "action": "reconstruct",
            "section": {
                "title": "Main",
                "source_candidate": "source-1",
                "tracks": [
                    {
                        "semantic_id": "main-track",
                        "kind": "normal",
                        "title": "Main",
                        "width_mm": 30,
                        "bindings": [
                            {"semantic_id": binding_id, "channel": channel},
                            {"semantic_id": "unrequested-cgr", "channel": "CGR"},
                        ],
                    }
                ],
            },
        }
    else:
        binding: dict[str, object] = {"semantic_id": binding_id, "channel": channel}
        if scale is not None:
            binding["scale"] = scale
        if style is not None:
            binding["style"] = style
        decision = {
            "action": action,
            "target": {"handle": target},
            "binding": binding,
        }
    return {
        "decision": decision,
        "rationale": "Use the inspected physical channel on the existing Main track.",
    }


def _operation_plan(
    *, extra_operation: bool = False, extra_report: bool = False, extra_section: bool = False
) -> dict[str, Any]:
    plan = _planner_response(extra_report_task=extra_report)
    task = plan["section_tasks"][0]
    task.pop("scalar_intent")
    task["scope_ref"] = "section-main"
    task["capability_ids"] = ["section.log_plot", "track.normal", "binding.curve"]
    binding = {
        "local_ref": "add-gr",
        "scope_ref": "section-main",
        "verb": "CREATE",
        "object_kind": "binding",
        "semantic_ref": "gr",
        "target_clue": "Main",
        "field_values": [{"field": "channel", "state": "SET", "value": "GR"}],
    }
    task["operations"] = [binding]
    if extra_operation:
        task["operations"].append(
            {**binding, "local_ref": "extra-op", "semantic_ref": "extra-binding"}
        )
    if extra_section:
        other = copy.deepcopy(task)
        other["scope_ref"] = "section-other"
        other["operations"][0].update(
            scope_ref="section-other", local_ref="other-op", semantic_ref="other-binding"
        )
        plan["section_tasks"].append(other)
    return plan


@pytest.mark.parametrize(
    ("scenario", "schemas"),
    [
        (
            "compact",
            ["PlannerWirePlan", "SectionSpecialistObservation", "ResponseAgentObservation"],
        ),
        (
            "operation",
            ["PlannerWirePlan", "SectionSpecialistObservation", "ResponseAgentObservation"],
        ),
        ("captured_handle", ["PlannerWirePlan", "SectionSpecialistObservation"]),
        (
            "authorized_handle",
            ["PlannerWirePlan", "SectionSpecialistObservation", "ResponseAgentObservation"],
        ),
        ("extra_operation", ["PlannerWirePlan"]),
        (
            "track_valid",
            ["PlannerWirePlan", "SectionSpecialistObservation", "ResponseAgentObservation"],
        ),
        (
            "track_named",
            ["PlannerWirePlan", "SectionSpecialistObservation", "ResponseAgentObservation"],
        ),
        (
            "track_default_title",
            ["PlannerWirePlan", "SectionSpecialistObservation", "ResponseAgentObservation"],
        ),
        ("track_named_wrong_title", ["PlannerWirePlan", "SectionSpecialistObservation"]),
        (
            "binding_main",
            ["PlannerWirePlan", "SectionSpecialistObservation", "ResponseAgentObservation"],
        ),
        (
            "plot_context",
            ["PlannerWirePlan", "SectionSpecialistObservation", "ResponseAgentObservation"],
        ),
        (
            "ordinal_first_empty",
            ["PlannerWirePlan", "SectionSpecialistObservation", "ResponseAgentObservation"],
        ),
        (
            "ordinal_first_cali",
            ["PlannerWirePlan", "SectionSpecialistObservation", "ResponseAgentObservation"],
        ),
        (
            "ordinal_second_existing",
            ["PlannerWirePlan", "SectionSpecialistObservation", "ResponseAgentObservation"],
        ),
        (
            "ordinal_second_create",
            ["PlannerWirePlan", "SectionSpecialistObservation", "ResponseAgentObservation"],
        ),
        (
            "ordinal_red",
            ["PlannerWirePlan", "SectionSpecialistObservation", "ResponseAgentObservation"],
        ),
        (
            "ordinal_red_case",
            ["PlannerWirePlan", "SectionSpecialistObservation", "ResponseAgentObservation"],
        ),
        (
            "ordinal_first_repeat",
            [
                "PlannerWirePlan",
                "SectionSpecialistObservation",
                "ResponseAgentObservation",
                "PlannerWirePlan",
                "SectionSpecialistObservation",
            ],
        ),
        (
            "ordinal_second_repeat",
            [
                "PlannerWirePlan",
                "SectionSpecialistObservation",
                "ResponseAgentObservation",
                "PlannerWirePlan",
                "SectionSpecialistObservation",
            ],
        ),
        (
            "ordinal_red_repeat",
            [
                "PlannerWirePlan",
                "SectionSpecialistObservation",
                "ResponseAgentObservation",
                "PlannerWirePlan",
                "SectionSpecialistObservation",
            ],
        ),
        (
            "ordinal_four_turn_sequence",
            [
                "SectionSpecialistObservation",
                "ResponseAgentObservation",
                "SectionSpecialistObservation",
                "SectionSpecialistObservation",
                "ResponseAgentObservation",
                "SectionSpecialistObservation",
            ],
        ),
        ("ordinal_wrong_destination", ["PlannerWirePlan", "SectionSpecialistObservation"]),
        ("ordinal_false_already_satisfied", ["PlannerWirePlan", "SectionSpecialistObservation"]),
        ("ordinal_extra_style", ["PlannerWirePlan", "SectionSpecialistObservation"]),
        ("ordinal_extra_scale", ["PlannerWirePlan", "SectionSpecialistObservation"]),
        ("ordinal_wrong_color", ["PlannerWirePlan", "SectionSpecialistObservation"]),
        (
            "ordinal_incompatible_first",
            [],
        ),
        ("plot_ambiguous", ["PlannerWirePlan"]),
        ("track_wrong_action", ["PlannerWirePlan", "SectionSpecialistObservation"]),
        ("track_wrong_source", ["PlannerWirePlan"]),
        ("track_captured_selectors", ["PlannerWirePlan", "PlannerWirePlan"]),
        (
            "track_both_corrections",
            [
                "PlannerWirePlan",
                "PlannerWirePlan",
                "SectionSpecialistObservation",
                "AddTrackAction",
                "ResponseAgentObservation",
            ],
        ),
        ("track_scale_request", ["PlannerWirePlan"]),
        ("track_extra_binding", ["PlannerWirePlan", "SectionSpecialistObservation"]),
        ("track_wrong_channel", ["PlannerWirePlan", "SectionSpecialistObservation"]),
        ("track_invented_binding", ["PlannerWirePlan", "SectionSpecialistObservation"]),
        ("track_invented_track", ["PlannerWirePlan", "SectionSpecialistObservation"]),
        ("track_width", ["PlannerWirePlan", "SectionSpecialistObservation"]),
        ("track_reconstruct", ["PlannerWirePlan", "SectionSpecialistObservation"]),
        ("track_batch", ["PlannerWirePlan", "SectionSpecialistObservation"]),
        ("track_extra_task", ["PlannerWirePlan"]),
        ("extra_report", ["PlannerWirePlan"]),
        ("extra_section", ["PlannerWirePlan"]),
        ("corrected_extra", ["PlannerWirePlan", "PlannerWirePlan"]),
        ("semantic_corrected_extra", ["PlannerWirePlan", "PlannerWirePlan"]),
        (
            "corrected_valid",
            [
                "PlannerWirePlan",
                "PlannerWirePlan",
                "SectionSpecialistObservation",
                "ResponseAgentObservation",
            ],
        ),
        ("transport_503", ["PlannerWirePlan"]),
        (
            "both_corrections",
            [
                "PlannerWirePlan",
                "PlannerWirePlan",
                "SectionSpecialistObservation",
                "AddBindingAction",
                "ResponseAgentObservation",
            ],
        ),
    ],
)
def test_direct_factory_scalar_composition_over_mock_http(
    scenario: str, schemas: list[str]
) -> None:
    """Exercise the opt-in factory, admission firewall and both native corrections."""
    fixture = _fixture()
    if scenario in {"compact", "captured_handle", "authorized_handle"}:
        plan = _planner_response()
    else:
        plan = _operation_plan(
            extra_operation=scenario
            in {"extra_operation", "corrected_extra", "semantic_corrected_extra"},
            extra_report=scenario == "extra_report",
            extra_section=scenario == "extra_section",
        )
    responses = [plan, _specialist_response(), {"response": "GR is plotted."}]
    if scenario in {"binding_main", "plot_context"}:
        fixture["request"] = "Add GR to Main." if scenario == "binding_main" else "Plot GR."
        wire = _planner_response(
            section_hint=None,
            source_hint="",
            target="Main" if scenario == "binding_main" else None,
        )
        wire["section_tasks"][0]["goal"] = fixture["request"]
        wire["section_tasks"][0]["source_hints"] = []
        responses = [wire, None, {"response": "Saved and verified GR on Main."}]
    ordinal_scenarios = {
        "ordinal_first_empty",
        "ordinal_first_cali",
        "ordinal_second_existing",
        "ordinal_second_create",
        "ordinal_red",
        "ordinal_red_case",
        "ordinal_first_repeat",
        "ordinal_second_repeat",
        "ordinal_red_repeat",
        "ordinal_four_turn_sequence",
        "ordinal_wrong_destination",
        "ordinal_false_already_satisfied",
        "ordinal_extra_style",
        "ordinal_extra_scale",
        "ordinal_wrong_color",
    }
    if scenario in ordinal_scenarios:
        ordinal = (
            "second"
            if scenario.startswith("ordinal_second") or scenario == "ordinal_wrong_destination"
            else "first"
        )
        color_clause = (
            " in red"
            if scenario
            in {"ordinal_red", "ordinal_red_case", "ordinal_red_repeat", "ordinal_wrong_color"}
            else " in standard green"
        )
        fixture["request"] = (
            "ON THE FIRST TRACK ADD THE GR CURVE IN RED."
            if scenario == "ordinal_red_case"
            else f"On the {ordinal} track add the GR curve{color_clause}."
        )
        wire = _planner_response(section_hint=None, source_hint="", target=ordinal)
        wire["section_tasks"][0]["goal"] = fixture["request"]
        wire["section_tasks"][0]["source_hints"] = []
        wire["section_tasks"][0]["scalar_intent"]["action"] = "plot_curve"
        responses = [wire, None, {"response": "Added the requested GR curve."}]
        if scenario in {"ordinal_first_repeat", "ordinal_second_repeat", "ordinal_red_repeat"}:
            responses.extend([copy.deepcopy(wire), None])
    sequence_requests = (
        (
            "On the first track add the GR curve in standard green.",
            "On the first track add the GR curve in standard green.",
            "On the second track add the GR curve in red.",
            "On the second track add the GR curve in red.",
        )
        if scenario == "ordinal_four_turn_sequence"
        else ()
    )
    if sequence_requests:
        verified = {"response": "The requested physical GR objective is verified."}
        responses = [None, verified, None, None, verified, None]
    if scenario == "ordinal_incompatible_first":
        fixture["request"] = "On the first track add the GR curve in standard green."
        wire = _planner_response(section_hint=None, source_hint="", target="first")
        wire["section_tasks"][0]["goal"] = fixture["request"]
        wire["section_tasks"][0]["source_hints"] = []
        responses = [wire]
    if scenario == "plot_ambiguous":
        fixture["request"] = "Plot GR."
        wire = _planner_response(section_hint=None, source_hint="", target=None)
        wire["section_tasks"][0]["goal"] = fixture["request"]
        wire["section_tasks"][0]["source_hints"] = []
        responses = [wire]
    if scenario.startswith("track_"):
        fixture["request"] = (
            "Create a new track named Lithology and plot GR."
            if scenario in {"track_named", "track_named_wrong_title"}
            else "Add an exact physical GR track."
        )
        wire = _planner_response(
            section_hint=None,
            source_hint="",
            extra_section_task=scenario == "track_extra_task",
        )
        for task in wire["section_tasks"]:
            task["source_hints"] = ["other.las"] if scenario == "track_wrong_source" else []
            task["scalar_intent"].update(action="add_track", target_clue=None)
            if scenario == "track_scale_request":
                fixture["request"] = "Add a GR track and set its scale to linear 0\u2013150 gAPI."
                task["scalar_intent"]["scale"] = {
                    "kind": "linear",
                    "minimum": 0,
                    "maximum": 150,
                    "unit": "gAPI",
                }
        track_title = (
            "Lithology"
            if scenario == "track_named"
            else "Gamma Ray"
            if scenario in {"track_default_title", "track_named_wrong_title"}
            else "GR"
        )
        track_handle = (
            "lithology" if scenario in {"track_named", "track_named_wrong_title"} else "gr"
        )
        binding = {
            "semantic_id": (
                "fabricated"
                if scenario == "track_invented_binding"
                else f"{track_handle}.binding.1"
            ),
            "channel": "CGR" if scenario == "track_wrong_channel" else "GR",
        }
        track = {
            "semantic_id": "fabricated" if scenario == "track_invented_track" else track_handle,
            "kind": "normal",
            "title": track_title,
            "bindings": [binding],
        }
        if scenario == "track_extra_binding":
            track["bindings"].append({"semantic_id": "extra", "channel": "GRD"})
        if scenario == "track_width":
            track["width_mm"] = 41
        worker_response = {
            "decision": {"action": "add_track", "track": track},
            "rationale": "Add the requested scalar in a new track.",
        }
        if scenario == "track_wrong_action":
            worker_response = (
                '{"decision":{"action":"add_binding","target":{"handle":"track-1"},'
                '"binding":{"semantic_id":"gr.binding.1","channel":"GR"}},'
                '"rationale":"The objective is to add a GR track. The existing Main '
                "track (track-1) is a normal track suitable for this data. The source "
                "source-1 contains an addressable scalar GR. The request_local_handles "
                "assigns gr.binding.1 to this new binding. Adding this binding to the "
                'existing track satisfies the objective without creating a redundant track."}'
            )
        if scenario == "track_reconstruct":
            worker_response = _specialist_response(action="reconstruct")
        if scenario == "track_batch":
            worker_response["decision"] = {
                "action": "add_tracks",
                "operations": [
                    {"operation_ref": "first", "track": track},
                    {"operation_ref": "extra", "track": {**track, "semantic_id": "extra"}},
                ],
            }
        responses = [wire, worker_response, {"response": "Saved and verified the new GR track."}]
        if scenario == "track_named":
            responses[-1] = {"response": "Saved and verified the new Lithology track."}
        elif scenario == "track_default_title":
            responses[-1] = {"response": "Saved and verified the new Gamma Ray track."}
        if scenario == "track_captured_selectors":
            # Exact assistant content from the sealed live smoke.
            responses = [
                """{
  "version": "wellplot.semantic-plan.v2",
  "summary": "Add an exact physical GR track to the Main section.",
  "section_tasks": [
    {
      "goal": "Add an exact physical GR track.",
      "existing_section_hint": "Main",
      "scope_ref": "main-section",
      "scalar_intent": {
        "action": "add_track",
        "channel_kind": "physical",
        "channel_clue": "GR"
      }
    }
  ]
}""",
                """{
  "version": "wellplot.semantic-plan.v2",
  "summary": "Add an exact physical GR track.",
  "section_tasks": [
    {
      "goal": "Add an exact physical GR track.",
      "existing_section_hint": "Main",
      "source_hints": [
        "main",
        "30-23a-3 8117_d.las"
      ],
      "scalar_intent": {
        "action": "add_track",
        "channel_kind": "physical",
        "channel_clue": "GR"
      }
    }
  ]
}""",
            ]
        if scenario == "track_both_corrections":
            responses.insert(0, {})
            responses.insert(-1, worker_response["decision"])
    if scenario in {"captured_handle", "authorized_handle"}:
        # Exact assistant content from smoke 004, then change only the binding identity.
        captured = json.loads(
            '{"decision":{"action":"add_binding","target":{"handle":"track-1"},"binding":{"se'
            'mantic_id":"gr","channel":"GR"}},"rationale":"The assigned source contains an ad'
            "dressable GR channel, and the Main track exists and is empty, making it the appr"
            'opriate target for the requested binding."}'
        )
        if scenario == "authorized_handle":
            captured["decision"]["binding"]["semantic_id"] = "request.binding.1"
        responses[1] = captured
    if scenario.startswith("corrected_") or scenario == "both_corrections":
        responses.insert(0, {})
    elif scenario == "semantic_corrected_extra":
        first = _operation_plan()
        first["section_tasks"][0]["capability_ids"].append("unsupported.capability")
        responses.insert(0, first)
    if scenario == "both_corrections":
        responses.insert(-1, _specialist_response()["decision"])
    requests: list[str] = []
    request_bodies: list[dict[str, Any]] = []
    clients: list[AsyncOpenAI] = []
    sequence_results: list[AuthoringResult] = []
    sequence_states: list[bytes] = []
    planner_events: list[dict[str, object]] = []
    section_events: list[dict[str, object]] = []

    def http_response(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        request_bodies.append(payload)
        requests.append(payload["response_format"]["json_schema"]["name"])
        assert len(requests) <= len(schemas)
        assert payload["temperature"] == 0.0
        assert payload["max_completion_tokens"] == 4096
        assert payload["chat_template_kwargs"] == {"enable_thinking": False}
        if scenario == "transport_503":
            return httpx.Response(503, json={"error": {"message": "synthetic unavailable"}})
        if scenario in {
            "track_named",
            "binding_main",
            "plot_context",
            "ordinal_incompatible_first",
            "plot_ambiguous",
        } | ordinal_scenarios and requests[-1] == ("SectionSpecialistObservation"):
            responses.pop(0)
            decision_context = json.loads(payload["messages"][-1]["content"])
            handles = decision_context["request_local_handles"]
            specialist_calls = requests.count("SectionSpecialistObservation")
            repeat_finding = (
                scenario
                in {
                    "ordinal_first_repeat",
                    "ordinal_second_repeat",
                    "ordinal_red_repeat",
                }
                and specialist_calls == 2
            )
            false_finding = scenario == "ordinal_false_already_satisfied"
            if repeat_finding or false_finding:
                reply = {
                    "decision": {
                        "disposition": "already_satisfied",
                        "explanation": "The inspected binding already meets the request.",
                    },
                    "rationale": "The exact requested binding is present in the assigned track.",
                }
            elif scenario == "ordinal_four_turn_sequence" and specialist_calls in {2, 4}:
                # Replay the sealed L2/L4 specialist decisions, not an already-satisfied DTO.
                rationale = {
                    2: (
                        "The action is fixed to add_binding. The target track 'track-1' is "
                        "inspected and available. The channel 'GR' is addressable in the source "
                        "inventory. The binding handle 'request.binding.1' is assigned in "
                        "request_local_handles and resolved_binding_constraints, so it is used "
                        "verbatim."
                    ),
                    4: (
                        "The action is fixed to add a binding. The target track 'track-2' is "
                        "inspected and exists. The channel 'GR' is addressable in the source "
                        "inventory. The resolved binding constraints explicitly assign the "
                        "handle 'request.binding.1' to this binding and specify the color "
                        "'red', which matches the explicit requirement. The binding is added to "
                        "the existing track without modifying other curves."
                    ),
                }[specialist_calls]
                reply = {
                    "decision": {
                        "action": "add_binding",
                        "target": {"handle": "track-1" if specialist_calls == 2 else "track-2"},
                        "binding": {"semantic_id": "request.binding.1", "channel": "GR"},
                    },
                    "rationale": rationale,
                }
            elif scenario == "ordinal_four_turn_sequence" and specialist_calls == 1:
                # Verbatim first response from the sealed 2026-12-05 L1 exchange.
                reply = (
                    """{
  "decision": {
    "action": "add_binding",
    "target": {
      "handle": "track-1"
    },
    "binding": {
      "semantic_id": "request.binding.1",
      "channel": "GR"
    }
  },
  "rationale": """
                    "\"The action is fixed to add_binding. The target track is 'track-1' "
                    "(the first track). The channel is 'GR', which is addressable in the "
                    "inspected source 'source-1'. The binding handle 'request.binding.1' is "
                    'assigned by the host and must be used verbatim."\n}'
                )
                assert hashlib.sha256(reply.encode()).hexdigest() == (
                    "b4de840654508260d05f4dbee1d1134bc1f6fe0d89e77c89394a5468532bd893"
                )
            elif scenario == "ordinal_four_turn_sequence" and specialist_calls == 3:
                track_handle = handles["new_tracks"][0]
                binding_handle = handles["bindings"][0]
                reply = {
                    "decision": {
                        "action": "add_track",
                        "track": {
                            "semantic_id": track_handle,
                            "kind": "normal",
                            "title": "Gamma Ray",
                            "bindings": [
                                {
                                    "semantic_id": binding_handle,
                                    "channel": "GR",
                                }
                            ],
                        },
                    },
                    "rationale": "Create only the authorized second-track binding.",
                }
            elif scenario in ordinal_scenarios:
                if handles.get("new_tracks"):
                    track_handle = handles["new_tracks"][0]
                    binding_handle = handles["bindings"][0]
                    binding: dict[str, object] = {
                        "semantic_id": binding_handle,
                        "channel": "GR",
                    }
                    if scenario == "ordinal_wrong_color":
                        binding["style"] = {"color": "blue"}
                    elif scenario in {"ordinal_red", "ordinal_red_case", "ordinal_red_repeat"}:
                        binding["style"] = {"color": "red"}
                    else:
                        binding["style"] = {"color": "#008000"}
                    reply = {
                        "decision": {
                            "action": "add_track",
                            "track": {
                                "semantic_id": track_handle,
                                "kind": "normal",
                                "title": "Gamma Ray",
                                "bindings": [binding],
                            },
                        },
                        "rationale": "Create the one authorized second track for GR.",
                    }
                else:
                    tracks = handles["tracks"]
                    ordinal = (
                        "second" if "second track" in fixture["request"].casefold() else "first"
                    )
                    target_handle = tracks[0] if ordinal == "first" else tracks[1]
                    if scenario == "ordinal_wrong_destination":
                        target_handle = tracks[0]
                    binding = {"semantic_id": handles["bindings"][0], "channel": "GR"}
                    if scenario in {"ordinal_red", "ordinal_red_case", "ordinal_red_repeat"}:
                        binding["style"] = {"color": "red"}
                    elif scenario == "ordinal_wrong_color":
                        binding["style"] = {"color": "blue"}
                    elif scenario == "ordinal_extra_style":
                        binding["style"] = {"color": "#008000", "line_width": 2.0}
                    elif scenario == "ordinal_extra_scale":
                        binding["scale"] = {"kind": "linear", "minimum": 0, "maximum": 200}
                    else:
                        binding["style"] = {"color": "#008000"}
                    reply = {
                        "decision": {
                            "action": "add_binding",
                            "target": {"handle": target_handle},
                            "binding": binding,
                        },
                        "rationale": "Use the assigned track and preserve its other contents.",
                    }
            elif scenario in {"ordinal_incompatible_first", "plot_ambiguous"}:
                track_handle = handles["tracks"][0]
                binding_handle = handles["bindings"][0]
                reply = {
                    "decision": {
                        "action": "add_binding",
                        "target": {"handle": track_handle},
                        "binding": {"semantic_id": binding_handle, "channel": "GR"},
                    },
                    "rationale": "Attempt the proposed track selection.",
                }
            elif scenario == "track_named":
                track_handle = handles["new_tracks"][0]
                binding_handle = handles["bindings"][0]
                reply = {
                    "decision": {
                        "action": "add_track",
                        "track": {
                            "semantic_id": track_handle,
                            "kind": "normal",
                            "title": "Lithology",
                            "bindings": [{"semantic_id": binding_handle, "channel": "GR"}],
                        },
                    },
                    "rationale": "Create the requested named track with its assigned binding.",
                }
            else:
                track_handle = handles["tracks"][0]
                binding_handle = handles["bindings"][0]
                reply = {
                    "decision": {
                        "action": "add_binding",
                        "target": {"handle": track_handle},
                        "binding": {"semantic_id": binding_handle, "channel": "GR"},
                    },
                    "rationale": "Add the requested curve to the named existing track.",
                }
        else:
            reply = responses.pop(0)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": reply if isinstance(reply, str) else json.dumps(reply),
                        },
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    def make_client(**kwargs: object) -> AsyncOpenAI:
        assert kwargs["max_retries"] == 0
        client = AsyncOpenAI(
            **kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(http_response))
        )
        clients.append(client)
        return client

    async def run(
        logfile_path: Path,
    ) -> tuple[AuthoringResult, AuthoringResult | None, bytes | None]:
        with patch("openai.AsyncOpenAI", side_effect=make_client):
            adapter = create_direct_notebook_session(
                provider="openai_compat",
                model="synthetic-s06",
                server_root=REPO_ROOT,
                api_key="synthetic",
                base_url="http://mock.invalid/v1",
                timeout=30,
                independent_scalar_section_decision=True,
                planner_temperature=0.0,
                temperature=0.0,
                max_output_tokens=4096,
                request_options=S06_REQUEST_OPTIONS,
            )
        try:
            if sequence_requests:
                planner = adapter.session.compiler.dependencies.planner
                object.__setattr__(
                    planner, "trace_callback", lambda event: planner_events.append(dict(event))
                )
                object.__setattr__(
                    adapter.session.compiler.dependencies.section_compiler,
                    "action_observer",
                    lambda event: section_events.append(dict(event)),
                )
                for request_text in sequence_requests:
                    sequence_results.append(
                        await adapter.revise(
                            feedback=request_text,
                            logfile_path=logfile_path,
                            response_agent=True,
                        )
                    )
                    sequence_states.append(logfile_path.read_bytes())
                result = sequence_results[0]
                repeat_result = sequence_results[-1]
                after_first_turn = sequence_states[0]
                return result, repeat_result, after_first_turn
            result = await adapter.revise(
                feedback=fixture["request"], logfile_path=logfile_path, response_agent=True
            )
            repeat_result = None
            after_first_turn = None
            if scenario in {
                "ordinal_first_repeat",
                "ordinal_second_repeat",
                "ordinal_red_repeat",
            }:
                after_first_turn = logfile_path.read_bytes()
                repeat_result = await adapter.revise(
                    feedback=fixture["request"], logfile_path=logfile_path, response_agent=True
                )
            return result, repeat_result, after_first_turn
        finally:
            await clients[0].close()

    with tempfile.TemporaryDirectory(dir=EVALUATIONS_ROOT) as temporary_root:
        logfile_path = _write_starting_document(Path(temporary_root))
        ordinal_fixture_scenarios = ordinal_scenarios | {
            "ordinal_incompatible_first",
            "plot_ambiguous",
        }
        if scenario in ordinal_fixture_scenarios:
            starting_mapping = yaml.safe_load(logfile_path.read_text(encoding="utf-8"))
            section = starting_mapping["document"]["layout"]["log_sections"][0]
            if scenario in {
                "ordinal_first_cali",
                "ordinal_first_repeat",
                "ordinal_second_existing",
                "ordinal_second_create",
                "ordinal_second_repeat",
                "ordinal_four_turn_sequence",
            }:
                starting_mapping["document"]["bindings"]["channels"] = [
                    {
                        "kind": "curve",
                        "id": "existing-cali",
                        "channel": "CALI",
                        "label": "Preserved caliper",
                        "track_id": "main-track",
                        "section": "main",
                    }
                ]
            if scenario in {"ordinal_second_existing", "ordinal_wrong_destination"}:
                second_track = copy.deepcopy(section["tracks"][0])
                second_track["id"] = "second-track"
                second_track["title"] = "Second"
                section["tracks"].append(second_track)
            if scenario == "ordinal_incompatible_first":
                section["tracks"][0]["kind"] = "annotation"
                section["tracks"][0]["annotations"] = []
            if scenario == "plot_ambiguous":
                second_track = copy.deepcopy(section["tracks"][0])
                second_track["id"] = "second-track"
                second_track["title"] = "Second"
                section["tracks"].append(second_track)
            logfile_path.write_text(yaml.safe_dump(starting_mapping), encoding="utf-8")
        if scenario.startswith("track_"):
            starting_mapping = yaml.safe_load(logfile_path.read_text(encoding="utf-8"))
            starting_mapping["document"]["bindings"]["channels"] = [
                {
                    "kind": "curve",
                    "id": "existing-cali",
                    "channel": "CALI",
                    "label": "Preserved caliper",
                    "track_id": "main-track",
                    "section": "main",
                },
            ]
            logfile_path.write_text(yaml.safe_dump(starting_mapping), encoding="utf-8")
            starting_canonical = _saved_document(logfile_path).model_dump(mode="json")
        original = logfile_path.read_bytes()
        if scenario in {"both_corrections", "track_both_corrections"}:
            from wellplot.agent.code_mode import typed_section_worker as worker

            collect = worker._collect_validation_issues

            def inject_transient_issue(*args: object, **kwargs: object) -> ValidationIssueSet:
                actual = collect(*args, **kwargs)
                assert not actual.issues
                if len(requests) != 3:
                    return actual
                # Exercise the existing correction branch, not a new scalar repair policy.
                requirement = next(item for item in args[1] if item.field == "channel")
                return ValidationIssueSet(
                    issues=(
                        ValidationIssue(
                            requirement_id=requirement.requirement_id,
                            owner_kind=requirement.owner_kind,
                            owner_ref=requirement.owner_ref,
                            field=requirement.field,
                            slot_key=requirement.slot_key,
                            code="injected_transient_verification_issue",
                            expected_value=requirement.value,
                        ),
                    ),
                )

            with patch.object(worker, "_collect_validation_issues", inject_transient_issue):
                result, repeat_result, after_first_turn = asyncio.run(run(logfile_path))
        else:
            if scenario in ordinal_scenarios and not sequence_requests:
                # Preserve the historical model-driven ordinal regressions.
                def compile_for_model(request: str) -> RequestCompilationResult:
                    return compile_request_contract(request).model_copy(
                        update={"ordinal_scalar_production": False}
                    )

                with patch(
                    "wellplot.agent.code_mode.planner.compile_request_contract",
                    side_effect=compile_for_model,
                ):
                    result, repeat_result, after_first_turn = asyncio.run(run(logfile_path))
            else:
                result, repeat_result, after_first_turn = asyncio.run(run(logfile_path))
        if scenario == "ordinal_four_turn_sequence":
            if requests != schemas:
                pytest.fail(
                    json.dumps(
                        {
                            "requests": requests,
                            "results": [
                                {
                                    "success": item.report_facts.get("success"),
                                    "diagnostics": item.report_facts.get("compilation", {}).get(
                                        "diagnostics"
                                    ),
                                    "response_agent_status": item.response_agent_status,
                                    "stages": item.report_facts.get("host_stage_evidence"),
                                }
                                for item in sequence_results
                            ],
                        },
                        indent=2,
                        default=str,
                    )
                )
        elif repeat_result is None:
            assert requests == schemas, {
                "actual_schemas": requests,
                "expected_schemas": schemas,
                "diagnostics": result.report_facts.get("compilation", {}).get("diagnostics", []),
            }
        else:
            assert requests == schemas
        assert len(request_bodies) == len(requests)
        assert all(body["temperature"] == 0.0 for body in request_bodies)
        assert all(body["max_completion_tokens"] == 4096 for body in request_bodies)
        assert all(
            body["chat_template_kwargs"] == {"enable_thinking": False} for body in request_bodies
        )
        assert clients[0].max_retries == 0
        if repeat_result is not None and scenario != "ordinal_four_turn_sequence":
            assert repeat_result.report_facts["success"] is True, {
                "apply_status": repeat_result.report_facts.get("apply_status"),
                "changed": repeat_result.report_facts.get("changed"),
                "operation_outcomes": repeat_result.operation_outcomes,
                "diagnostics": repeat_result.report_facts.get("compilation", {}).get("diagnostics"),
                "response_agent_status": repeat_result.response_agent_status,
                "response_agent": repeat_result.report_facts.get("response_agent"),
                "publication_readback": repeat_result.report_facts.get("publication_readback"),
                "stages": repeat_result.report_facts.get("host_stage_evidence"),
            }
            assert repeat_result.response_agent_status == "not_run"
            assert after_first_turn is not None
            assert logfile_path.read_bytes() == after_first_turn
            assert len(requests) == 5
            assert (
                len(
                    [
                        binding
                        for track in _saved_document(logfile_path).sections[0].tracks
                        for binding in track.bindings
                        if binding.channel == "GR"
                    ]
                )
                == 1
            )
        if scenario == "ordinal_four_turn_sequence":
            assert requests == schemas
            assert [event["event"] for event in section_events] == [
                "SECTION_ACTION_VALIDATED",
                "SECTION_ACTION_HOST_COMPLETED",
            ] * 4
            first, completed_first, _, _, second, completed_second, _, _ = [
                event["action"] for event in section_events
            ]
            assert "style" not in first["binding"]
            assert completed_first["binding"]["style"]["color"] == "#008000"
            assert "style" not in second["track"]["bindings"][0]
            assert completed_second["track"]["bindings"][0]["style"]["color"] == "red"
            assert [event["event"] for event in planner_events].count(
                "HOST_SCALAR_PROJECTION_PASS"
            ) == 4
            assert not any(
                str(event["event"]).startswith(("PLANNER_GENERATION_", "WIRE_TO_CANONICAL_"))
                for event in planner_events
            )
            assert len(sequence_results) == 4
            assert all(item.report_facts["success"] for item in sequence_results)
            assert [item.response_agent_status for item in sequence_results] == [
                "succeeded",
                "not_run",
                "succeeded",
                "not_run",
            ]
            for item in (sequence_results[1], sequence_results[3]):
                assert item.report_facts["response_agent"]["reason"] == "verified_no_op"
                assert item.response_agent_text is None
                assert "already satisfies the request" in item.final_text
                assert "no changes were made or saved" in item.final_text
            assert sequence_states[0] == sequence_states[1]
            assert sequence_states[2] == sequence_states[3]
            assert sequence_states[1] != original
            assert sequence_states[2] != sequence_states[1]
            assert all(
                not item.operation_outcomes for item in (sequence_results[1], sequence_results[3])
            )

            final_document = _saved_document(logfile_path)
            final_tracks = final_document.sections[0].tracks
            assert len(final_tracks) == 2
            assert final_tracks[0].title == "Main"
            (preserved_cali,) = [
                item for item in final_tracks[0].bindings if item.channel == "CALI"
            ]
            assert preserved_cali.binding_id == "existing-cali"
            assert preserved_cali.label == "Preserved caliper"
            first_gr = [item for item in final_tracks[0].bindings if item.channel == "GR"]
            second_gr = [item for item in final_tracks[1].bindings if item.channel == "GR"]
            assert len(first_gr) == len(second_gr) == 1
            assert first_gr[0].style.color == "#008000"
            assert second_gr[0].style.color == "red"
            assert first_gr[0].scale == second_gr[0].scale
            assert first_gr[0].scale is not None
            assert (first_gr[0].scale.minimum, first_gr[0].scale.maximum) == (0.0, 150.0)
            assert all(
                item.report_facts["publication_readback"]["matches_candidate"]
                for item in sequence_results
            )
            assert all(
                item.report_facts["host_stage_evidence"]["render"] == "PASS"
                for item in sequence_results
            )

            expected_colors = ("#008000", "#008000", "red", "red")
            for index, expected_color in zip((0, 2, 3, 5), expected_colors, strict=True):
                specialist_payload = json.loads(request_bodies[index]["messages"][-1]["content"])
                resolved = specialist_payload["assigned_objective"]["resolved_binding_constraints"]
                assert len(resolved) == 1
                assert resolved[0]["channel"] == "GR"
                assert resolved[0]["color"] == expected_color
                assert (
                    resolved[0]["binding_handle"]
                    in specialist_payload["request_local_handles"]["bindings"]
                )

            fourth_specialist = json.loads(request_bodies[5]["messages"][-1]["content"])
            existing_gr = [
                curve
                for curve in fourth_specialist["document_facts"]["section"]["curves"]
                if curve["channel"] == "GR"
            ]
            tracks_by_handle = {
                item["handle"]: item
                for item in fourth_specialist["document_facts"]["section"]["tracks"]
            }
            assert len(existing_gr) == 2
            assert {curve["track_handle"] for curve in existing_gr} == set(tracks_by_handle)
            assert {curve["style_color"] for curve in existing_gr} == {"#008000", "red"}
            assert all(
                curve["physical_identity"] == {"format": "LAS", "curve_index": 7}
                for curve in existing_gr
            )
        if scenario == "track_captured_selectors":
            assert (
                "For scalar_intent omit scope_ref" in request_bodies[1]["messages"][-1]["content"]
            )
            assert result.report_facts["compilation"]["diagnostics"][0]["code"] == (
                "planner.scalar_intent_not_authorized"
            )
        if scenario.startswith("track_") and "SectionSpecialistObservation" in schemas:
            index = schemas.index("SectionSpecialistObservation")
            context = json.loads(request_bodies[index]["messages"][-1]["content"])
            expected_track_handle = (
                "lithology" if scenario in {"track_named", "track_named_wrong_title"} else "gr"
            )
            assert context["request_local_handles"]["new_tracks"] == [expected_track_handle]
            assert context["request_local_handles"]["bindings"] == [
                f"{expected_track_handle}.binding.1"
            ]
            assert "required_action" not in context
            assert context["assigned_objective"]["action_authority"] == {
                "mode": "fixed",
                "action": "add_track",
                "basis": "compiled_request_obligations_and_inspected_state",
            }
            requirements = context["assigned_objective"]["compiled_requirements"]
            assert requirements
            assert all(item["authority"] == "compiled_request_obligation" for item in requirements)
            assert all(item["provenance"] for item in requirements)
            assert REPO_ROOT.as_posix() not in json.dumps(requirements)
            track_titles = [
                item["value"]
                for item in requirements
                if item["owner_kind"] == "track" and item["field"] == "title"
            ]
            assert track_titles == (
                ["Lithology"] if scenario in {"track_named", "track_named_wrong_title"} else []
            )
            assert any(
                item["owner_kind"] == "track"
                and item["field"] == "kind"
                and item["value"] == "normal"
                and item["kind"] == "structural_default"
                for item in requirements
            )
            assert any(
                item["owner_kind"] == "binding"
                and item["field"] == "channel"
                and item["value"] == "GR"
                for item in requirements
            )
            if scenario == "track_wrong_action":
                assert result.report_facts["compilation"]["diagnostics"][0]["code"] == (
                    "worker_contract_action_mismatch"
                )
        if scenario in {
            "track_valid",
            "track_both_corrections",
            "track_named",
            "track_default_title",
        }:
            saved = _saved_document(logfile_path).model_dump(mode="json")
            tracks = saved["sections"][0]["tracks"]
            assert len(tracks) == 2
            added = tracks.pop()
            expected_title = (
                "Lithology"
                if scenario == "track_named"
                else "Gamma Ray"
                if scenario == "track_default_title"
                else "GR"
            )
            assert added["title"] == expected_title and added["kind"] == "normal"
            (binding,) = added["bindings"]
            assert binding["channel"] == "GR"
            assert binding["scale"]["kind"] == "linear"
            assert binding["scale"]["minimum"] == 0.0
            assert binding["scale"]["maximum"] == 150.0
            assert _without_legacy_compatibility_metadata(saved) == (
                _without_legacy_compatibility_metadata(starting_canonical)
            )
            assert result.report_facts["publication_readback"]["matches_candidate"]
            assert result.report_facts["host_stage_evidence"]["render"] == "PASS"
            assert result.response_agent_text == (
                "Saved and verified the new Lithology track."
                if scenario == "track_named"
                else "Saved and verified the new Gamma Ray track."
                if scenario == "track_default_title"
                else "Saved and verified the new GR track."
            )
            verified = json.loads(request_bodies[-1]["messages"][-1]["content"])
            assert verified["verified_outcome"]["status"] == "published_and_verified"
            assert verified["verified_outcome"]["saved_state_readback_matches_candidate"]
            (source,) = context["inspected_sources"]
            assert source["content_sha256"] == EXPECTED_SOURCE_SHA256
            (gr,) = [curve for curve in source["channels"] if curve["mnemonic"] == "GR"]
            assert gr["physical_identity"] == {"format": "LAS", "curve_index": 7}
            assert gr["unit"] == "gAPI"
        if scenario == "track_named_wrong_title":
            assert logfile_path.read_bytes() == original
            assert result.report_facts["host_stage_evidence"]["private_execution"] == "NOT_REACHED"
            assert any(
                item["code"] == "worker_contract_track_mismatch"
                for item in result.report_facts["compilation"]["diagnostics"]
            )
        if scenario in {"binding_main", "plot_context"}:
            context = json.loads(request_bodies[1]["messages"][-1]["content"])
            assert context["assigned_objective"]["action_authority"]["action"] == ("add_binding")
            assert context["assigned_objective"]["compiled_requirements"]
            saved = _saved_document(logfile_path).model_dump(mode="json")
            (main_track,) = saved["sections"][0]["tracks"]
            assert main_track["title"] == "Main"
            assert [binding["channel"] for binding in main_track["bindings"]] == ["GR"]
            assert result.report_facts["publication_readback"]["matches_candidate"]
            assert result.report_facts["host_stage_evidence"]["render"] == "PASS"
        if scenario in ordinal_fixture_scenarios and scenario != "ordinal_four_turn_sequence":
            if scenario in {
                "ordinal_wrong_destination",
                "ordinal_extra_style",
                "ordinal_extra_scale",
                "ordinal_wrong_color",
                "ordinal_false_already_satisfied",
                "ordinal_incompatible_first",
                "plot_ambiguous",
            }:
                assert logfile_path.read_bytes() == original
                assert result.report_facts["host_stage_evidence"]["private_execution"] == (
                    "NOT_REACHED"
                )
                assert result.response_agent_status == "not_run"
            else:
                saved = _saved_document(logfile_path).model_dump(mode="json")
                tracks = saved["sections"][0]["tracks"]
                expected_count = (
                    2
                    if scenario
                    in {
                        "ordinal_second_existing",
                        "ordinal_second_create",
                        "ordinal_second_repeat",
                    }
                    else 1
                )
                assert len(tracks) == expected_count
                destination_index = 1 if scenario.startswith("ordinal_second") else 0
                destination = tracks[destination_index]
                (added_gr,) = [item for item in destination["bindings"] if item["channel"] == "GR"]
                assert destination["kind"] == "normal"
                assert destination["width_mm"] == (
                    28 if scenario in {"ordinal_second_create", "ordinal_second_repeat"} else 30
                )
                assert destination["title"] == (
                    "Gamma Ray"
                    if scenario in {"ordinal_second_create", "ordinal_second_repeat"}
                    else "Second"
                    if scenario == "ordinal_second_existing"
                    else "Main"
                )
                assert added_gr["style"]["color"] == (
                    "red"
                    if scenario in {"ordinal_red", "ordinal_red_case", "ordinal_red_repeat"}
                    else "#008000"
                )
                if scenario in {
                    "ordinal_first_cali",
                    "ordinal_first_repeat",
                    "ordinal_second_existing",
                    "ordinal_second_create",
                    "ordinal_second_repeat",
                }:
                    assert tracks[0]["bindings"][0]["channel"] == "CALI"
                    assert tracks[0]["bindings"][0]["label"] == "Preserved caliper"
                source_path = REPO_ROOT / _fixture()["source"]["path"]
                inspected = LogfileSourceLoader(runtime_root=REPO_ROOT).load(source_path, "las")
                actual_gr = next(item for item in inspected.channels if item.mnemonic == "GR")
                assert actual_gr.physical_identity == {"format": "LAS", "curve_index": 7}
                assert actual_gr.unit == "gAPI"
                assert result.report_facts["publication_readback"]["matches_candidate"]
                assert result.report_facts["host_stage_evidence"]["render"] == "PASS"
                assert result.response_agent_status == "succeeded"
                decision_context = json.loads(request_bodies[1]["messages"][-1]["content"])
                authority = decision_context["assigned_objective"]["action_authority"]
                assert authority["mode"] == "fixed"
                assert authority["action"] == (
                    "add_track"
                    if scenario in {"ordinal_second_create", "ordinal_second_repeat"}
                    else "add_binding"
                )
                if repeat_result is not None:
                    assert repeat_result.report_facts["success"] is True
                    assert repeat_result.response_agent_status == "not_run"
                    assert repeat_result.operation_outcomes == ()
        if scenario in {"captured_handle", "authorized_handle"}:
            messages = request_bodies[1]["messages"]
            assert messages[0]["content"] == (
                REPO_ROOT / "docs/research/WELLPLOT_V2_SPECIALIST_SECTION.md"
            ).read_text(encoding="utf-8")
            context = json.loads(messages[-1]["content"])
            assert context["request_local_handles"]["bindings"] == ["request.binding.1"]
        if scenario == "captured_handle":
            assert any(
                item["code"] == "worker_contract_binding_mismatch"
                for item in result.report_facts["compilation"]["diagnostics"]
            )
        if "ResponseAgentObservation" in schemas:
            assert result.response_agent_status == "succeeded"
        else:
            assert logfile_path.read_bytes() == original
            assert result.report_facts["host_stage_evidence"]["private_execution"] == "NOT_REACHED"
        if scenario in {
            "ordinal_incompatible_first",
            "plot_ambiguous",
            "ordinal_false_already_satisfied",
        }:
            expected_diagnostic = (
                "track_target_incompatible"
                if scenario == "ordinal_incompatible_first"
                else "track_target_ambiguous"
                if scenario == "plot_ambiguous"
                else "specialist_already_satisfied_slot_mismatch"
            )
            diagnostics = result.report_facts["compilation"]["diagnostics"]
            assert [item["code"] for item in diagnostics] == [expected_diagnostic]
            assert requests == (
                ["PlannerWirePlan", "SectionSpecialistObservation"]
                if scenario == "ordinal_false_already_satisfied"
                else []
                if scenario == "ordinal_incompatible_first"
                else ["PlannerWirePlan"]
            )
            assert result.response_agent_status == "not_run"


def test_direct_factory_preserves_generation_defaults_when_not_explicitly_configured() -> None:
    """Ordinary direct sessions retain the existing defaults without overrides."""
    session = create_direct_notebook_session(
        provider="openai_compat",
        model="synthetic-s06-defaults",
        server_root=REPO_ROOT,
        api_key="synthetic",
        base_url="http://mock.invalid/v1",
        timeout=30,
    )
    backend = session.session.compiler.dependencies.planner.backend
    try:
        assert session.session.config.planner_temperature == 0.0
        assert session.session.config.temperature is None
        assert session.session.config.max_output_tokens is None
        assert backend.request_options is None
        assert backend.client.max_retries == 2
    finally:
        asyncio.run(backend.client.close())


class _ScriptedBackend:
    """Inject typed role observations at the canonical provider boundary."""

    def __init__(self, responses: list[dict[str, object]]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[StructuredGenerationRequest, type[BaseModel]]] = []
        self.raw_responses: list[dict[str, object]] = []
        self.canonical_results: list[CodeModeCompileResult] = []
        self.after_generation: (
            Callable[[StructuredGenerationRequest, type[BaseModel], BaseModel], None] | None
        ) = None

    async def generate_structured(
        self,
        request: StructuredGenerationRequest,
        *,
        response_model: type[BaseModel],
    ) -> StructuredGenerationResult:
        self.calls.append((request, response_model))
        if not self.responses:
            raise AssertionError("The canonical path made an unexpected generation call.")
        raw = self.responses.pop(0)
        self.raw_responses.append(copy.deepcopy(raw))
        try:
            value = response_model.model_validate(raw)
        except ValidationError as error:
            raise ProviderRequestError(
                ProviderFailureCategory.VALIDATION,
                "Injected response failed local typed validation.",
            ) from error
        if self.after_generation is not None:
            self.after_generation(request, response_model, value)
        return StructuredGenerationResult(
            value=value,
            metrics=ProviderMetrics(input_tokens=10, output_tokens=10, total_tokens=20),
        )


def _write_starting_document(root: Path, *, source_path: Path | None = None) -> Path:
    fixture = _fixture()
    paths = create_mcp_fixture_paths(root / "fixture")
    mapping = yaml.safe_load(paths.single_logfile.read_text(encoding="utf-8"))
    mapping["name"] = fixture["starting_document"]["name"]
    layout = mapping["document"]["layout"]
    section = copy.deepcopy(layout["log_sections"][0])
    section["id"] = fixture["starting_document"]["section"]["id"]
    section["title"] = fixture["starting_document"]["section"]["title"]
    section["subtitle"] = fixture["starting_document"]["section"]["subtitle"]
    section["data"]["source_path"] = str(source_path or REPO_ROOT / fixture["source"]["path"])
    section["data"]["source_format"] = fixture["source"]["format"]
    track = copy.deepcopy(fixture["starting_document"]["track"])
    track.pop("bindings", None)
    section["tracks"] = [track]
    layout["log_sections"] = [section]
    mapping["document"]["bindings"]["channels"] = []
    paths.single_logfile.write_text(yaml.safe_dump(mapping, sort_keys=False), encoding="utf-8")
    return paths.single_logfile


def _adapter(responses: list[dict[str, object]]) -> tuple[DirectNotebookSession, _ScriptedBackend]:
    backend = _ScriptedBackend(responses)
    facade = create_canonical_compile_facade(
        backend=backend,
        server_root=REPO_ROOT,
        independent_scalar_section_decision=True,
        result_callback=backend.canonical_results.append,
    )
    session = AgentSession(
        compiler=facade,
        config=AgentSessionConfig(
            timeout_seconds=30.0,
            temperature=0.0,
            max_output_tokens=4096,
        ),
    )
    return (
        DirectNotebookSession(
            session=session,
            provider="provider-free-test-double",
            model="provider-free-test-double",
            credential_source=None,
            server_root=REPO_ROOT,
        ),
        backend,
    )


def _saved_document(path: Path) -> AuthoringDocumentSpec:
    spec = load_logfile_text(
        path.read_text(encoding="utf-8"),
        base_dir=path.parent,
        allowed_root=REPO_ROOT,
    )
    return AuthoringService.from_mapping(report_to_dict(spec)).document


def _without_legacy_compatibility_metadata(value: object) -> object:
    """Compare user-authored state apart from serializer-maintained legacy mirrors."""
    if isinstance(value, dict):
        normalized: dict[str, object] = {}
        for key, item in value.items():
            if key == "extensions" and isinstance(item, dict):
                remaining = {
                    name: _without_legacy_compatibility_metadata(nested)
                    for name, nested in item.items()
                    if name != "compatibility"
                }
                if remaining:
                    normalized[key] = remaining
            else:
                normalized[key] = _without_legacy_compatibility_metadata(item)
        return normalized
    if isinstance(value, list):
        return [_without_legacy_compatibility_metadata(item) for item in value]
    return value


def _schema_sha256(model: type[BaseModel]) -> str:
    payload = json.dumps(
        model.model_json_schema(),
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


@pytest.mark.parametrize("color", ["red", "standard green"])
def test_ordinal_projection_matches_model_driven_authority(color: str) -> None:
    """Both planning origins carry the same compiled color and attached facts."""
    request = f"On the first track add the GR curve in {color}."
    wire = _planner_response(section_hint=None, source_hint="", target="first")
    wire["section_tasks"][0]["source_hints"] = []
    host_adapter, host_backend = _adapter([])
    model_adapter, model_backend = _adapter([wire])
    compiled = compile_request_contract(request)
    assert compiled.ordinal_scalar_production

    kwargs = {"request": request, "mode": "revise", "timeout_seconds": 30}
    host_plan = asyncio.run(host_adapter.session.compiler.dependencies.planner.plan(**kwargs))
    with patch(
        "wellplot.agent.code_mode.planner.compile_request_contract",
        return_value=compiled.model_copy(update={"ordinal_scalar_production": False}),
    ):
        model_plan = asyncio.run(model_adapter.session.compiler.dependencies.planner.plan(**kwargs))

    (host_task,) = host_plan.section_tasks
    (model_task,) = model_plan.section_tasks
    assert host_task.operations == model_task.operations
    assert [
        (field.field, field.state, field.value) for field in host_task.operations[0].field_values
    ] == [
        ("channel", "SET", "GR"),
        ("color", "SET", color),
    ]
    assert host_task.obligations == model_task.obligations
    assert host_task.requirement_refs == model_task.requirement_refs
    assert len(host_task.obligations) == 3
    assert not host_backend.calls
    assert len(model_backend.calls) == 1


def test_ordinal_projection_validation_failure_does_not_generate() -> None:
    """A rejected host plan must not enter the model path."""
    from wellplot.agent.code_mode.planner import PlannerHostRejection

    adapter, backend = _adapter([])
    planner = adapter.session.compiler.dependencies.planner
    with (
        patch(
            "wellplot.agent.code_mode.planner.validate_semantic_plan",
            side_effect=PlannerHostRejection("test_rejection", "Injected host rejection."),
        ),
        pytest.raises(PlannerHostRejection, match="Injected host rejection"),
    ):
        asyncio.run(
            planner.plan(
                request="On the first track add the GR curve in standard green.",
                mode="revise",
                timeout_seconds=30,
            )
        )
    assert not backend.calls


def test_ordinal_projection_missing_channel_does_not_generate() -> None:
    """Keep physical-channel admission downstream of deterministic planning."""
    with tempfile.TemporaryDirectory(dir=REPO_ROOT / "workspace") as directory:
        logfile = _write_starting_document(Path(directory))
        before = logfile.read_bytes()
        adapter, backend = _adapter([])
        result = asyncio.run(
            adapter.revise(
                feedback="On the first track add the ZZABSENT curve in red.",
                logfile_path=logfile,
                response_agent=True,
            )
        )
        assert result.report_facts["success"] is False
        assert result.report_facts["host_stage_evidence"]["private_execution"] == "NOT_REACHED"
        assert not backend.calls
        assert logfile.read_bytes() == before


def test_s06_scalar_turn_uses_canonical_planner_worker_transaction_and_response_agent() -> None:
    """Run the exact request through the real compiler, worker, private apply and reload."""
    fixture = _fixture()
    source_path = REPO_ROOT / fixture["source"]["path"]
    assert source_path.stat().st_size == fixture["source"]["size_bytes"]
    assert hashlib.sha256(source_path.read_bytes()).hexdigest() == EXPECTED_SOURCE_SHA256
    assert (
        hashlib.sha256(
            (REPO_ROOT / "docs/research/WELLPLOT_V2_SPECIALIST_SECTION.md").read_bytes()
        ).hexdigest()
        == EXPECTED_MANUAL_SHA256
    )
    assert (
        hashlib.sha256(
            (REPO_ROOT / "docs/research/WELLPLOT_V2_RESPONSE_AGENT_INSTRUCTIONS.md").read_bytes()
        ).hexdigest()
        == EXPECTED_RESPONSE_MANUAL_SHA256
    )
    schema_bytes = json.dumps(
        ResponseAgentObservation.model_json_schema(),
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    assert hashlib.sha256(schema_bytes).hexdigest() == EXPECTED_RESPONSE_SCHEMA_SHA256

    backend_responses = [
        _planner_response(),
        _specialist_response(),
        {"response": "Physical GR is now plotted on the Main track from the named LAS."},
    ]
    with tempfile.TemporaryDirectory(
        dir=EVALUATIONS_ROOT,
        prefix="s06-scalar-transaction-",
    ) as temporary_root:
        logfile_path = _write_starting_document(Path(temporary_root))
        from wellplot.agent.direct_notebook import _load_document_context

        original = _load_document_context(logfile_path, root=REPO_ROOT).document
        original_saved_state = _saved_document(logfile_path)
        adapter, backend = _adapter(backend_responses)
        result = asyncio.run(
            adapter.revise(
                feedback=fixture["request"],
                logfile_path=logfile_path,
                response_agent=True,
            )
        )

        assert result.report_facts["success"] is True
        assert result.response_agent_status == "succeeded"
        assert result.response_agent_text == result.final_text
        assert len(backend.canonical_results) == 1
        canonical_result = backend.canonical_results[0]
        assert canonical_result.success is True
        assert canonical_result.requirement_compilation is not None
        assert canonical_result.scope_binding is not None
        assert canonical_result.requirement_compilation.requirements.request_sha256 == (
            hashlib.sha256(fixture["request"].encode("utf-8")).hexdigest()
        )
        assert len(backend.calls) == 3
        assert backend.raw_responses == backend_responses
        assert [model.__name__ for _, model in backend.calls] == [
            "_PlannerWirePlan",
            "SectionSpecialistObservation",
            "ResponseAgentObservation",
        ]
        assert _schema_sha256(backend.calls[0][1]) == EXPECTED_PLANNER_SCHEMA_SHA256
        assert _schema_sha256(backend.calls[1][1]) == EXPECTED_SECTION_SCHEMA_SHA256
        assert _schema_sha256(backend.calls[2][1]) == EXPECTED_RESPONSE_SCHEMA_SHA256
        assert all(REPO_ROOT.as_posix() not in request.user_prompt for request, _ in backend.calls)
        planner_prompt = backend.calls[0][0].user_prompt
        source_json = planner_prompt.split("SOURCE CONTEXT (see inspection_state):\n", 1)[1]
        sources = json.loads(source_json.split("\n\n", 1)[0])["sources"]
        assert sources == [
            {
                "labels": ["main", "30-23a-3 8117_d.las"],
                "inspection_state": "not_inspected",
                "channels": [],
            }
        ]

        specialist_request, specialist_model = backend.calls[1]
        assert specialist_model is SectionSpecialistObservation
        specialist_payload = json.loads(specialist_request.user_prompt)
        assert specialist_request.system_prompt == (
            REPO_ROOT / "docs/research/WELLPLOT_V2_SPECIALIST_SECTION.md"
        ).read_text(encoding="utf-8")
        assert specialist_payload["original_request"] == fixture["request"]
        assert specialist_payload["assigned_objective"]["goal"]
        assert specialist_payload["assigned_objective"]["source_hints"] == ["30-23a-3 8117_d.las"]
        assert specialist_payload["request_constraints"] == []
        assert specialist_payload["inspected_sources"][0]["content_sha256"] == (
            EXPECTED_SOURCE_SHA256
        )
        assert specialist_payload["inspected_sources"][0]["basename"] == ("30-23a-3 8117_d.las")
        source_channel = next(
            item
            for item in specialist_payload["inspected_sources"][0]["channels"]
            if item["mnemonic"] == "GR"
        )
        assert source_channel["kind"] == fixture["source"]["channel"]["kind"]
        assert source_channel["unit"] == "gAPI"
        assert source_channel["physical_identity"] == {
            "format": "LAS",
            "curve_index": 7,
        }
        assert specialist_payload["document_facts"]["section"]["title"] == "Main"
        assert specialist_payload["document_facts"]["section"]["tracks"] == [
            {"handle": "track-1", "title": "Main", "kind": "normal"}
        ]
        assert specialist_payload["available_capabilities"]["capability_ids"]
        assert specialist_payload["available_capabilities"]["object_kinds"]
        assert specialist_payload["request_local_handles"]["tracks"] == ["track-1"]
        assert specialist_payload["request_local_handles"]["bindings"] == ["request.binding.1"]
        assert REPO_ROOT.as_posix() not in specialist_request.user_prompt
        for forbidden in (
            "section_work_contract",
            "operation_contract",
            "required_action",
            "action_example",
            "ADD_BINDING",
        ):
            assert forbidden not in specialist_request.user_prompt
        assert specialist_payload["assigned_objective"]["action_authority"] == {
            "mode": "fixed",
            "action": "add_binding",
            "basis": "compiled_request_obligations_and_inspected_state",
        }

        response_request, response_model = backend.calls[2]
        assert response_model is ResponseAgentObservation
        response_payload = json.loads(response_request.user_prompt)
        assert response_payload["original_request"] == fixture["request"]
        assert response_payload["verified_outcome"]["status"] == "published_and_verified"
        assert response_payload["verified_outcome"]["saved_state_readback_matches_candidate"]
        assert (
            response_payload["verified_outcome"]["private_candidate_sha256"]
            == (result.report_facts["private_candidate_sha256"])
        )
        assert response_payload["verified_outcome"]["serialized_candidate_sha256"] == (
            hashlib.sha256(logfile_path.read_bytes()).hexdigest()
        )
        assert response_payload["verified_outcome"]["saved_document_content_sha256"] == (
            hashlib.sha256(logfile_path.read_bytes()).hexdigest()
        )
        assert (
            response_payload["verified_outcome"]["serialized_candidate_canonical_sha256"]
            == (response_payload["saved_document"]["canonical_document_sha256"])
        )
        outcomes = response_payload["verified_outcome"]["operation_outcomes"]
        assert len(outcomes) == 1
        assert outcomes[0]["action"] == "create"
        assert outcomes[0]["object_kind"] == "curve_binding"
        assert outcomes[0]["status"] == "completed"
        assert outcomes[0]["postcondition_verified"] is True
        assert outcomes[0]["after_document_sha256"]
        assert response_payload["saved_document"]["title"] == original.title
        assert response_payload["inspected_facts"]["status"] == "verified"
        assert REPO_ROOT.as_posix() not in response_request.user_prompt

        persisted = _saved_document(logfile_path)
        assert persisted.name == fixture["starting_document"]["name"]
        assert len(persisted.sections) == 1
        section = persisted.sections[0]
        assert section.id == "main"
        assert section.title == "Main"
        assert Path(section.data_source.source_path).resolve() == source_path.resolve()
        assert len(section.tracks) == 1
        track = section.tracks[0]
        assert track.id == "main-track"
        assert track.title == "Main"
        assert track.kind == "normal"
        assert track.width_mm == 30
        assert len(track.bindings) == 1
        binding = track.bindings[0]
        assert binding.channel == "GR"
        assert binding.scale is not None
        assert binding.scale.kind.value == "linear"
        assert binding.scale.minimum == 0.0
        assert binding.scale.maximum == 150.0
        assert binding.label == "Gamma Ray"
        assert binding.style.color == "#008000"
        assert binding.style.line_width == 1.2

        final_without_new_binding = persisted.model_dump(mode="json")
        final_without_new_binding["sections"][0]["tracks"][0]["bindings"] = []
        assert _without_legacy_compatibility_metadata(final_without_new_binding) == (
            _without_legacy_compatibility_metadata(original_saved_state.model_dump(mode="json"))
        )

        inspected_source = LogfileSourceLoader(runtime_root=REPO_ROOT).load(
            source_path,
            "las",
        )
        actual_gr = next(
            channel for channel in inspected_source.channels if channel.mnemonic == "GR"
        )
        assert actual_gr.physical_identity == {"format": "LAS", "curve_index": 7}
        assert actual_gr.unit == "gAPI"
        assert hashlib.sha256(source_path.read_bytes()).hexdigest() == EXPECTED_SOURCE_SHA256
        assert result.operation_outcomes[0]["postcondition_verified"] is True
        assert result.report_facts["private_candidate_sha256"]
        assert result.report_facts["host_stage_evidence"]["private_execution"] == "PASS"
        for stage in (
            "reconciliation",
            "private_execution",
            "source_snapshot_recheck",
            "canonical_validation",
            "post_lowering_obligation",
            "preservation",
            "semantic_postcondition",
            "persistence",
            "reload",
        ):
            assert result.report_facts["host_stage_evidence"][stage] == "PASS"


@pytest.mark.parametrize("stale_readback", [False, True])
def test_repeated_scalar_request_does_not_duplicate_a_satisfied_binding(
    stale_readback: bool,
) -> None:
    """A repeated conversational request preserves the already verified GR binding."""
    fixture = _fixture()
    responses = [
        _planner_response(),
        _specialist_response(),
        {"response": "GR is plotted on Main."},
        _planner_response(),
        _specialist_response(),
    ]
    with tempfile.TemporaryDirectory(
        dir=EVALUATIONS_ROOT,
        prefix="s06-scalar-repeated-request-",
    ) as temporary_root:
        logfile_path = _write_starting_document(Path(temporary_root))
        adapter, backend = _adapter(responses)

        first = asyncio.run(
            adapter.revise(
                feedback=fixture["request"], logfile_path=logfile_path, response_agent=True
            )
        )
        before_repeat = logfile_path.read_bytes()
        from wellplot.agent import direct_notebook

        inspect_facts = direct_notebook._response_inspected_facts

        def inspect_then_modify(**kwargs: object) -> dict[str, object]:
            facts = inspect_facts(**kwargs)
            if stale_readback:
                logfile_path.write_bytes(before_repeat + b"\n# Concurrent edit\n")
            return facts

        with patch.object(
            direct_notebook, "_response_inspected_facts", side_effect=inspect_then_modify
        ):
            second = asyncio.run(
                adapter.revise(
                    feedback=fixture["request"], logfile_path=logfile_path, response_agent=True
                )
            )

        assert first.report_facts["success"] is True
        assert second.report_facts["success"] is True, {
            "report": repr(second.user_report),
            "stages": second.report_facts.get("host_stage_evidence"),
            "diagnostics": second.report_facts.get("compilation", {}).get("diagnostics"),
        }
        if stale_readback:
            assert second.response_agent_status == "failed"
            assert second.response_agent_failure_code == "saved_document_changed_during_response"
            assert "already satisfies" not in second.final_text
        else:
            assert second.response_agent_status == "not_run"
            assert second.report_facts["response_agent"]["reason"] == "verified_no_op"
            assert logfile_path.read_bytes() == before_repeat
        assert len(backend.calls) == 5
        persisted = _saved_document(logfile_path)
        gr_bindings = [
            binding
            for track in persisted.sections[0].tracks
            for binding in track.bindings
            if binding.channel == "GR"
        ]
        assert len(gr_bindings) == 1
        assert gr_bindings[0].style.color == "#008000"


def test_response_agent_failure_does_not_replay_or_invalidate_saved_transaction() -> None:
    """An invalid response-agent output cannot undo verified canonical authoring."""
    fixture = _fixture()
    with tempfile.TemporaryDirectory(
        dir=EVALUATIONS_ROOT,
        prefix="s06-scalar-response-failure-",
    ) as temporary_root:
        logfile_path = _write_starting_document(Path(temporary_root))
        adapter, backend = _adapter(
            [
                _planner_response(),
                _specialist_response(),
                {"response": "   "},
            ]
        )

        result = asyncio.run(
            adapter.revise(
                feedback=fixture["request"],
                logfile_path=logfile_path,
                response_agent=True,
            )
        )

        assert len(backend.calls) == 3
        assert backend.raw_responses == [
            _planner_response(),
            _specialist_response(),
            {"response": "   "},
        ]
        assert [model.__name__ for _, model in backend.calls] == [
            "_PlannerWirePlan",
            "SectionSpecialistObservation",
            "ResponseAgentObservation",
        ]
        assert result.report_facts["success"] is True
        assert result.report_facts["host_stage_evidence"]["persistence"] == "PASS"
        assert result.operation_outcomes[0]["postcondition_verified"] is True
        assert result.response_agent_status == "failed"
        assert result.response_agent_failure_code == "response_provider_validation"
        saved = _saved_document(logfile_path)
        assert saved.sections[0].tracks[0].bindings[0].channel == "GR"


@pytest.mark.parametrize("changed_component", ["document", "source"])
def test_response_agent_suppresses_text_when_state_changes_during_generation(
    changed_component: str,
) -> None:
    """Suppress stale text without changing the completed transaction."""
    fixture = _fixture()
    with tempfile.TemporaryDirectory(
        dir=EVALUATIONS_ROOT,
        prefix="s06-scalar-response-race-",
    ) as temporary_root:
        root = Path(temporary_root)
        source_copy = root / Path(fixture["source"]["path"]).name
        shutil.copyfile(REPO_ROOT / fixture["source"]["path"], source_copy)
        logfile_path = _write_starting_document(root, source_path=source_copy)
        adapter, backend = _adapter(
            [_planner_response(), _specialist_response(), {"response": "GR is plotted."}]
        )

        def mutate_after_response(
            request: StructuredGenerationRequest, model: type[BaseModel], value: BaseModel
        ) -> None:
            if model is not ResponseAgentObservation:
                return
            if changed_component == "document":
                mapping = yaml.safe_load(logfile_path.read_text(encoding="utf-8"))
                mapping["name"] = "Concurrent edit"
                logfile_path.write_text(
                    yaml.safe_dump(mapping, sort_keys=False),
                    encoding="utf-8",
                )
            else:
                with source_copy.open("ab") as source_file:
                    source_file.write(b"\n# concurrent source update\n")

        backend.after_generation = mutate_after_response
        result = asyncio.run(
            adapter.revise(
                feedback=fixture["request"], logfile_path=logfile_path, response_agent=True
            )
        )

        assert result.report_facts["success"] is True
        assert result.response_agent_status == "failed"
        assert result.response_agent_text is None
        assert len(backend.calls) == 3
        if changed_component == "document":
            assert result.response_agent_failure_code == "saved_document_changed_during_response"
            assert _saved_document(logfile_path).name == "Concurrent edit"
        else:
            assert result.response_agent_failure_code == "inspected_source_changed_during_response"
            assert _saved_document(logfile_path).sections[0].tracks[0].bindings[0].channel == "GR"


@pytest.mark.parametrize("semantic_edit", [True, False])
def test_persisted_edit_before_projection_uses_canonical_candidate_identity(
    semantic_edit: bool,
) -> None:
    """Separate changed canonical state from harmless serialization differences."""
    fixture = _fixture()
    with tempfile.TemporaryDirectory(
        dir=EVALUATIONS_ROOT,
        prefix="s06-scalar-projection-race-",
    ) as temporary_root:
        logfile_path = _write_starting_document(Path(temporary_root))
        adapter, backend = _adapter(
            [_planner_response(), _specialist_response(), {"response": "GR is plotted."}]
        )
        from wellplot.agent import direct_notebook

        persist = direct_notebook.mcp_service.persist_authoring_document

        def persist_then_edit(document: AuthoringDocumentSpec, **kwargs: object) -> object:
            result = persist(document, **kwargs)
            if semantic_edit:
                mapping = yaml.safe_load(logfile_path.read_text(encoding="utf-8"))
                mapping["name"] = "Concurrent valid edit"
                logfile_path.write_text(yaml.safe_dump(mapping, sort_keys=False), encoding="utf-8")
            else:
                with logfile_path.open("a", encoding="utf-8") as saved:
                    saved.write("# Non-semantic formatting change\n")
            return result

        with patch.object(
            direct_notebook.mcp_service,
            "persist_authoring_document",
            side_effect=persist_then_edit,
        ):
            result = asyncio.run(
                adapter.revise(
                    feedback=fixture["request"],
                    logfile_path=logfile_path,
                    response_agent=True,
                )
            )

        readback = result.report_facts["publication_readback"]
        assert readback["expected_content_sha256"] != readback["observed_content_sha256"]
        assert readback["matches_candidate"] is not semantic_edit
        if semantic_edit:
            assert readback["expected_canonical_sha256"] != readback["observed_canonical_sha256"]
            assert result.response_agent_status == "not_run"
            assert result.response_agent_text is None
            assert len(backend.calls) == 2
            assert _saved_document(logfile_path).name == "Concurrent valid edit"
        else:
            assert readback["expected_canonical_sha256"] == readback["observed_canonical_sha256"]
            assert result.response_agent_status == "succeeded"
            assert len(backend.calls) == 3


@pytest.mark.parametrize(
    ("planner_options", "expected_code"),
    [
        ({"omit_scalar_intent": True}, "provider.validation"),
        ({"section_hint": "Other"}, "scalar_intent_not_authorized"),
        ({"target": "Other"}, "scalar_intent_not_authorized"),
        ({"source_hint": "other.las"}, "scalar_intent_not_authorized"),
        ({"channel": "CGR"}, "scalar_intent_not_authorized"),
        ({"extra_section_task": True}, "scalar_intent_extra_work_not_authorized"),
        ({"extra_report_task": True}, "scalar_intent_extra_work_not_authorized"),
    ],
)
def test_planner_scope_source_channel_and_extra_objectives_fail_before_apply(
    planner_options: dict[str, object],
    expected_code: str,
) -> None:
    """Do not let planner proposals escape original scalar scope or add work."""
    with tempfile.TemporaryDirectory(
        dir=EVALUATIONS_ROOT,
        prefix="s06-scalar-planner-negative-",
    ) as temporary_root:
        logfile_path = _write_starting_document(Path(temporary_root))
        before = logfile_path.read_bytes()
        adapter, backend = _adapter([_planner_response(**planner_options)])
        with (
            patch("wellplot.agent._private_apply.execute_authoring_plan") as execute,
            patch(
                "wellplot.agent.direct_notebook.mcp_service.persist_authoring_document"
            ) as persist,
        ):
            result = asyncio.run(
                adapter.revise(feedback=_fixture()["request"], logfile_path=logfile_path)
            )
        execute.assert_not_called()
        persist.assert_not_called()
        assert len(backend.calls) == 1
        assert logfile_path.read_bytes() == before
        diagnostics = result.report_facts["compilation"]["diagnostics"]
        assert any(expected_code in item["code"] for item in diagnostics)


@pytest.mark.parametrize(
    ("specialist_options", "expected_code"),
    [
        ({"action": "add_track"}, "worker_contract_action_mismatch"),
        ({"action": "reconstruct"}, "worker_contract_action_mismatch"),
        ({"binding_id": "invented-binding"}, "worker_contract_binding_mismatch"),
        ({"channel": "CGR"}, "worker_contract_binding_mismatch"),
        ({"target": "unknown-track"}, "worker_contract_binding_mismatch"),
        (
            {"scale": {"kind": "linear", "minimum": 0, "maximum": 150, "unit": "gAPI"}},
            "worker_contract_binding_mismatch",
        ),
        ({"style": {"color": "red"}}, "worker_contract_binding_mismatch"),
        ({"action": "finding"}, "specialist_finding_clarification"),
        (
            {"action": "finding", "finding_disposition": "unavailable"},
            "specialist_finding_unavailable",
        ),
    ],
)
def test_incorrect_or_non_executable_specialist_decisions_never_mutate(
    specialist_options: dict[str, object],
    expected_code: str,
) -> None:
    """Reject wrong action, source clue, track, display changes and findings."""
    with tempfile.TemporaryDirectory(
        dir=EVALUATIONS_ROOT,
        prefix="s06-scalar-specialist-negative-",
    ) as temporary_root:
        logfile_path = _write_starting_document(Path(temporary_root))
        before = logfile_path.read_bytes()
        adapter, backend = _adapter(
            [_planner_response(), _specialist_response(**specialist_options)]
        )
        with (
            patch("wellplot.agent._private_apply.execute_authoring_plan") as execute,
            patch(
                "wellplot.agent.direct_notebook.mcp_service.persist_authoring_document"
            ) as persist,
        ):
            result = asyncio.run(
                adapter.revise(
                    feedback=_fixture()["request"],
                    logfile_path=logfile_path,
                    response_agent=True,
                )
            )
        execute.assert_not_called()
        persist.assert_not_called()
        assert len(backend.calls) == 2
        assert backend.raw_responses == [
            _planner_response(),
            _specialist_response(**specialist_options),
        ]
        assert result.response_agent_status == "not_run"
        assert "cannot confirm completion" in result.final_text
        assert logfile_path.read_bytes() == before
        diagnostics = result.report_facts["compilation"]["diagnostics"]
        assert any(expected_code in item["code"] for item in diagnostics)


def test_changed_source_digest_after_private_execution_blocks_persistence() -> None:
    """A source changed during private execution invalidates the candidate."""
    fixture = _fixture()
    original_source = REPO_ROOT / fixture["source"]["path"]
    with tempfile.TemporaryDirectory(
        dir=EVALUATIONS_ROOT,
        prefix="s06-scalar-stale-source-",
    ) as temporary_root:
        root = Path(temporary_root)
        copied_source = root / "source" / original_source.name
        copied_source.parent.mkdir()
        shutil.copyfile(original_source, copied_source)
        logfile_path = _write_starting_document(root, source_path=copied_source)
        before_document = logfile_path.read_bytes()
        adapter, backend = _adapter([_planner_response(), _specialist_response()])
        from wellplot.agent import _private_apply

        execute_authoring_plan = _private_apply.execute_authoring_plan

        def execute_then_change_source(*args: object, **kwargs: object) -> object:
            execution = execute_authoring_plan(*args, **kwargs)
            with copied_source.open("ab") as source_file:
                source_file.write(b"\\n")
            return execution

        with (
            patch(
                "wellplot.agent._private_apply.execute_authoring_plan",
                side_effect=execute_then_change_source,
            ) as execute,
            patch(
                "wellplot.agent.direct_notebook.mcp_service.persist_authoring_document"
            ) as persist,
        ):
            result = asyncio.run(
                adapter.revise(
                    feedback=fixture["request"],
                    logfile_path=logfile_path,
                    response_agent=True,
                )
            )

        execute.assert_called_once()
        persist.assert_not_called()
        assert len(backend.calls) == 2
        assert result.report_facts["apply_status"] == "stale_snapshot_conflict"
        assert result.report_facts["host_stage_evidence"]["private_execution"] == "PASS"
        assert result.report_facts["host_stage_evidence"]["source_snapshot_recheck"] == "FAIL"
        assert result.report_facts["host_stage_evidence"]["persistence"] == "NOT_REACHED"
        assert result.response_agent_status == "not_run"
        assert logfile_path.read_bytes() == before_document
        assert hashlib.sha256(original_source.read_bytes()).hexdigest() == EXPECTED_SOURCE_SHA256


def test_changed_document_prevents_response_agent_success_claim() -> None:
    """A stale saved document is not overwritten or described as completed."""
    fixture = _fixture()
    with tempfile.TemporaryDirectory(
        dir=EVALUATIONS_ROOT,
        prefix="s06-scalar-stale-document-",
    ) as temporary_root:
        logfile_path = _write_starting_document(Path(temporary_root))
        adapter, backend = _adapter([_planner_response(), _specialist_response()])
        external_state: dict[str, bytes] = {}

        def alter_document_during_compilation(
            _request: StructuredGenerationRequest,
            response_model: type[BaseModel],
            _value: BaseModel,
        ) -> None:
            if response_model is SectionSpecialistObservation:
                mapping = yaml.safe_load(logfile_path.read_text(encoding="utf-8"))
                mapping["name"] = "External concurrent edit"
                external_state["bytes"] = yaml.safe_dump(
                    mapping,
                    sort_keys=False,
                ).encode("utf-8")
                logfile_path.write_bytes(external_state["bytes"])

        backend.after_generation = alter_document_during_compilation
        result = asyncio.run(
            adapter.revise(
                feedback=fixture["request"],
                logfile_path=logfile_path,
                response_agent=True,
            )
        )
        assert len(backend.calls) == 2
        assert result.report_facts["host_stage_evidence"]["private_execution"] == "PASS"
        assert result.report_facts["apply_status"] == "stale_snapshot_conflict"
        assert result.report_facts["host_stage_evidence"]["persistence"] == "FAIL"
        assert result.response_agent_status == "not_run"
        assert "cannot confirm completion" in result.final_text
        assert logfile_path.read_bytes() == external_state["bytes"]


def test_source_changed_after_persistence_prevents_response_generation() -> None:
    """A stale inspected source cannot support a response-agent success claim."""
    fixture = _fixture()
    original_source = REPO_ROOT / fixture["source"]["path"]
    with tempfile.TemporaryDirectory(
        dir=EVALUATIONS_ROOT,
        prefix="s06-scalar-post-persist-source-change-",
    ) as temporary_root:
        root = Path(temporary_root)
        copied_source = root / "source" / original_source.name
        copied_source.parent.mkdir()
        shutil.copyfile(original_source, copied_source)
        logfile_path = _write_starting_document(root, source_path=copied_source)
        adapter, backend = _adapter([_planner_response(), _specialist_response()])
        from wellplot.agent.direct_notebook import mcp_service

        persist_authoring_document = mcp_service.persist_authoring_document

        def persist_then_change_source(*args: object, **kwargs: object) -> object:
            publication = persist_authoring_document(*args, **kwargs)
            with copied_source.open("ab") as source_file:
                source_file.write(b"\n# Changed after persistence\n")
            return publication

        with patch(
            "wellplot.agent.direct_notebook.mcp_service.persist_authoring_document",
            side_effect=persist_then_change_source,
        ) as persist:
            result = asyncio.run(
                adapter.revise(
                    feedback=fixture["request"],
                    logfile_path=logfile_path,
                    response_agent=True,
                )
            )

        persist.assert_called_once()
        assert len(backend.calls) == 2
        assert result.report_facts["success"] is True
        assert result.report_facts["host_stage_evidence"]["persistence"] == "PASS"
        assert result.response_agent_status == "not_run"
        assert "source changed after verification" in result.final_text
        saved = _saved_document(logfile_path)
        assert saved.sections[0].tracks[0].bindings[0].channel == "GR"
