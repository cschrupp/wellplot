"""Provider-free rehearsal of the authority-bound single-case CBL D5 route."""

from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from scripts import nlp_d4_live_acceptance as d4
from scripts import nlp_d5_live_semantic_qualification as d5
from scripts.verify_cbl_packet import _EXPECTED_CURVES, _EXPECTED_TRACKS
from tests.test_nlp_d5_live_semantic_qualification import (
    REPO_ROOT,
    _authorization,
)

from wellplot.agent.code_mode.obligations import OwnerKind, compile_request_contract
from wellplot.authoring import load_authoring_document
from wellplot.model import WellDataset


def _cbl_authorization(campaign_id: str) -> d5.D5Authorization:
    """Build a provider-free descriptor with the frozen CBL runtime contract."""
    artifact_root = f"workspace/evaluations/{campaign_id}"
    return replace(
        _authorization(campaign_id=campaign_id, artifact_root=artifact_root),
        implementation_checkpoint=d5._git(REPO_ROOT, "rev-parse", "HEAD"),
        authorization_id="HA-CBL-CONSTRUCT-QWEN4-SCIENTIFIC-PROVIDER-FREE-TEST",
        project_config_fingerprint_sha256=d5.CBL_SCIENTIFIC_PROJECT_CONFIG_SHA256,
        provider=d5.EXPECTED_PROVIDER,
        model=d5.CBL_SCIENTIFIC_MODEL,
        endpoint_identity=dict(d5.CBL_SCIENTIFIC_ENDPOINT_IDENTITY),
        source_sha256=dict(d5.FROZEN_SOURCE_SHA256),
        cases_sha256=d4.FROZEN_CASES_SHA256,
        gold_sha256=d4.FROZEN_GOLD_SHA256,
        uv_lock_sha256=d4.FROZEN_UV_LOCK_SHA256,
        production_component_sha256=dict(d4.FROZEN_PRODUCTION_COMPONENT_SHA256),
        minimum_context_size=d5.CBL_SCIENTIFIC_CONTEXT_TOKENS,
        runtime_defaults_sha256=d5.CBL_SCIENTIFIC_RUNTIME_DEFAULTS_SHA256,
        thinking_off=True,
        thinking_control_options=dict(d5.CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS),
        thinking_control_options_sha256=d5._sha256_json(d5.CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS),
        structured_output_contract=d5.EXPECTED_STRUCTURED_OUTPUT,
        sdk_max_retries=0,
        expected_worktree_porcelain=d5._git_porcelain_raw(REPO_ROOT),
        cbl_scientific_mode=d5.CBL_SCIENTIFIC_MODE,
        cbl_scientific_turn_id=d5.CBL_SCIENTIFIC_TURN_ID,
        cbl_scientific_request_sha256=d5.CBL_SCIENTIFIC_REQUEST_SHA256,
        cbl_scientific_scaffold_sha256=d5.CBL_SCIENTIFIC_SCAFFOLD_SHA256,
        cbl_scientific_clarification_answer=d5.CBL_SCIENTIFIC_CLARIFICATION_ANSWER,
        cbl_scientific_base_url=d5.CBL_SCIENTIFIC_BASE_URL,
        cbl_scientific_timeout_seconds=d5.CBL_SCIENTIFIC_TIMEOUT_SECONDS,
        cbl_scientific_temperature=d5.CBL_SCIENTIFIC_TEMPERATURE,
        cbl_scientific_max_output_tokens=d5.CBL_SCIENTIFIC_OUTPUT_TOKENS,
        cbl_scientific_logical_call_ceiling=d5.CBL_SCIENTIFIC_LOGICAL_CALL_CEILING,
        cbl_scientific_physical_attempt_ceiling=d5.CBL_SCIENTIFIC_PHYSICAL_ATTEMPT_CEILING,
        cbl_scientific_role_call_limits=dict(d5.CBL_SCIENTIFIC_ROLE_CALL_LIMITS),
        cbl_scientific_proposal_sha256=d5._sha256_file(REPO_ROOT / d5.CBL_SCIENTIFIC_PROPOSAL_PATH),
        cbl_scientific_harness_sha256=d5._cbl_scientific_harness_sha256(REPO_ROOT),
    )


def _campaign_test_suffix(tmp_path: Path) -> str:
    """Make independent pytest invocations use distinct synthetic namespaces."""
    return hashlib.sha256(str(tmp_path.resolve()).encode("utf-8")).hexdigest()[:12]


def test_cbl_scientific_adapter_factory_accepts_frozen_thinking_controls(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Construct the real CBL adapter path without endpoint or generation I/O."""
    from openai import _base_client

    monkeypatch.setattr(_base_client, "get_platform", lambda: "Linux")
    campaign_id = "wellplot-cbl-construct-qwen4-scientific-adapter-test"
    authorization = _cbl_authorization(campaign_id)
    artifact_root = REPO_ROOT / authorization.artifact_root
    adapters: list[d5._ObservedLiveAdapter] = []
    clients: list[httpx.AsyncClient] = []
    requests: list[httpx.Request] = []

    class AdapterCaptured(Exception):
        """Stop after the canonical campaign factory builds its adapter."""

    async def reject_transport(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        raise AssertionError("adapter construction must not send HTTP requests")

    def client_factory(observer: d5._PhysicalAttemptObserver) -> httpx.AsyncClient:
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(reject_transport),
            event_hooks={"request": [observer.on_request], "response": [observer.on_response]},
        )
        client._platform = "Linux"
        clients.append(client)
        return client

    original_factory = d5.create_live_adapter

    def capture_factory(**kwargs: object) -> d5._ObservedLiveAdapter:
        adapter = original_factory(**kwargs, http_client_factory=client_factory)
        adapters.append(adapter)
        return adapter

    monkeypatch.setattr(d5, "create_live_adapter", capture_factory)
    monkeypatch.setattr(d5, "provider_free_preflight", lambda *_args, **_kwargs: {"status": "PASS"})

    def construct_adapter_without_readiness(
        *, provider_factory: Callable[[str], object], **kwargs: object
    ) -> None:
        del kwargs
        provider_factory("provider-free-adapter-test-token")
        raise AdapterCaptured

    monkeypatch.setattr(d5, "prepare_readiness", construct_adapter_without_readiness)

    with pytest.raises(AdapterCaptured):
        d5.execute_live_campaign(
            repo_root=REPO_ROOT,
            authorization=authorization,
            artifact_root=artifact_root,
            endpoint_get=lambda *_args: pytest.fail(
                "no endpoint access in adapter construction test"
            ),
            api_key_loader=lambda: pytest.fail("no credential access in adapter construction test"),
            turn_ids=(d5.CBL_SCIENTIFIC_TURN_ID,),
        )

    assert len(adapters) == len(clients) == 1
    adapter = adapters[0]
    counted_backend = adapter.inner.call_source.backends[0]
    backend = counted_backend.delegate
    session_config = adapter.inner.session.session.config
    client = backend.client
    assert adapter.inner.session.provider == d5.EXPECTED_PROVIDER
    assert adapter.inner.session.model == d5.CBL_SCIENTIFIC_MODEL
    assert dict(backend.request_options) == d5.CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS
    assert counted_backend.mixed_role_observation is True
    assert counted_backend.mixed_role_max_output_tokens == d5.CBL_SCIENTIFIC_OUTPUT_TOKENS
    assert backend.max_tokens_parameter == "max_completion_tokens"
    assert client.max_retries == 0
    assert session_config.timeout_seconds == d5.CBL_SCIENTIFIC_TIMEOUT_SECONDS
    assert session_config.planner_temperature == d5.CBL_SCIENTIFIC_TEMPERATURE
    assert session_config.temperature == d5.CBL_SCIENTIFIC_TEMPERATURE
    assert session_config.max_output_tokens == d5.CBL_SCIENTIFIC_OUTPUT_TOKENS
    assert requests == []
    assert not artifact_root.exists()
    asyncio.run(client.close())
    assert clients[0].is_closed


def _valid_grouped_tens_clarification() -> SimpleNamespace:
    """Build safe two-pass ambiguity metadata for host projection tests."""
    slots = []
    for section, source in (
        ("main_pass", "CBL_Main.dlis"),
        ("repeat_pass", "CBL_Repeat.dlis"),
    ):
        slots.append(
            {
                "section": section,
                "source": f"/authorized/assets/{source}",
                "track": f"track.{section}",
                "binding": f"binding.{section}.tens",
                "channel": "TENS",
                "candidates": [
                    {
                        "handle": f"selection.{section}.10b",
                        "frame": "T.FRAME-I.10B-O.0",
                    },
                    {
                        "handle": f"selection.{section}.60b",
                        "frame": "T.FRAME-I.60B-O.0",
                    },
                ],
            }
        )
    return SimpleNamespace(needs_clarification=({"slots": slots},))


def _cbl_wire_fixtures() -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Return request plan, report decision, and canonical section actions."""
    captured = json.loads(
        (REPO_ROOT / "tests/fixtures/d5_5j_qwen_smoke_003_report_sections.json").read_text(
            encoding="utf-8"
        )
    )
    report = captured["report"]
    report["detail_fields"] = [
        field for field in report["general_fields"] if field["slot_id"].startswith("detail.")
    ]
    report["general_fields"] = [
        field
        for field in report["general_fields"]
        if field["slot_id"].startswith("general.") and field["slot_id"] != "general.location"
    ] + [
        {"slot_id": "general.state", "value": "Utah"},
        {"slot_id": "general.measured_from", "value": "Kelly Bushing"},
    ]
    del report["depth_unit"], report["depth_scale"]
    report = copy.deepcopy(report)

    section_capabilities = [
        "section.log_plot",
        "track.normal",
        "track.reference",
        "track.array",
        "binding.curve",
        "binding.raster",
    ]
    plan = {
        "version": "wellplot.semantic-plan.v2",
        "summary": "Construct the Main and Repeat CBL passes and populate the report.",
        "report_task": {
            "goal": "Set report metadata, service titles and remarks.",
            "capability_ids": ["report.standard"],
            "delegation": "compiled_obligations",
            "operations": [],
        },
        "section_tasks": [
            {
                "goal": f"Construct the {name} pass.",
                "existing_section_hint": f"{name} Pass",
                "source_hints": [f"CBL_{name}.dlis"],
                "capability_ids": section_capabilities,
                "scope_ref": name.lower(),
                "operations": [
                    {
                        "local_ref": f"ensure-{name}",
                        "scope_ref": name.lower(),
                        "verb": "ENSURE",
                        "object_kind": "section",
                        "semantic_ref": f"{name}-section",
                    }
                ],
            }
            for name in ("Main", "Repeat")
        ],
    }
    return plan, report, captured["sections"]


def _section_action(
    captured: dict[str, Any],
    context: dict[str, Any],
) -> dict[str, Any]:
    """Adapt the existing packet fixture to legitimate request-local handles."""
    task = context["section_task"]
    is_repeat = "repeat" in str(task["goal"]).casefold()
    response = copy.deepcopy(captured[int(is_repeat)])
    section = response["section"]
    section["title"] = "Repeat Pass" if is_repeat else "Main Pass"
    contract = context["section_work_contract"]
    section["source_candidate"] = contract["source_handle"]
    for track, target in zip(section["tracks"], contract["required_tracks"], strict=True):
        track["semantic_id"] = target["handle"]
        track_name = str(track["title"]).lower()
        track["width_mm"] = next(
            width for name, _kind, width in _EXPECTED_TRACKS if name == track_name
        )
        required = [
            binding
            for binding in contract["required_bindings"]
            if binding["track_handle"] == target["handle"]
        ]
        for binding, slot in zip(track["bindings"], required, strict=True):
            assert binding["channel"] == slot["channel"]
            binding["semantic_id"] = slot["handle"]
        if track_name == "vdl":
            track["x_scale"] = {"kind": "linear", "minimum": 200, "maximum": 1200}
            track["grid"] = {
                "vertical_main_visible": False,
                "vertical_secondary_visible": False,
            }
            track["bindings"][0].update(
                label="VDL VariableDensity (VDL) QSLT-B",
                profile="vdl",
                colormap="gray_r",
                colorbar_enabled=True,
                colorbar_label="Amplitude",
                colorbar_position="header",
                sample_axis={
                    "unit": "us",
                    "minimum": 200,
                    "maximum": 1200,
                    "tick_count": 7,
                    "source_origin": 40,
                    "source_step": 10,
                },
            )
            continue
        for binding, expected in zip(track["bindings"], _EXPECTED_CURVES[track_name], strict=True):
            _, label, minimum, maximum, reverse, color, line_style, line_width = expected
            binding.update(
                label=label,
                scale={
                    "kind": "linear",
                    "minimum": minimum,
                    "maximum": maximum,
                    "reverse": reverse,
                },
                style={
                    "color": color,
                    "line_style": {"-": "solid", "--": "dashed", ":": "dotted"}[line_style],
                    "line_width": line_width,
                },
            )
    return response


def _response_transport(
    requests: list[dict[str, Any]],
    role_schemas: list[str],
    request_captures: list[dict[str, Any]],
    *,
    captured_responses: list[dict[str, Any]] | None = None,
) -> Callable[[object], httpx.AsyncClient]:
    """Mock only provider HTTP; keep canonical planning and authoring real."""
    plan, report, sections = _cbl_wire_fixtures()
    captured_response_index = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal captured_response_index
        raw_body = await request.aread()
        body = json.loads(raw_body)
        requests.append(body)
        schema = body["response_format"]["json_schema"]["name"]
        role_schemas.append(schema)
        request_captures.append(
            {
                "request_body_bytes": len(raw_body),
                "messages": body["messages"],
                "response_schema_name": schema,
                "response_schema": body["response_format"]["json_schema"]["schema"],
                "temperature": body["temperature"],
                "max_completion_tokens": body["max_completion_tokens"],
                "reasoning_effort": body["reasoning_effort"],
                "chat_template_kwargs": body["chat_template_kwargs"],
            }
        )
        if captured_responses is not None:
            if captured_response_index >= len(captured_responses):
                raise AssertionError("captured campaign response sequence was exhausted")
            captured = captured_responses[captured_response_index]
            captured_response_index += 1
            response_body = base64.b64decode(
                captured["response_body_base64"],
                validate=True,
            )
            assert hashlib.sha256(response_body).hexdigest() == captured["response_sha256"]
            return httpx.Response(
                int(captured["http_status"]),
                request=request,
                headers={"content-type": "application/json"},
                content=response_body,
            )
        if schema in {"PlannerWirePlan", "_PlannerWirePlan"}:
            response: Any = plan
        elif schema == "ReportSemanticResponse":
            response = report
        elif schema == "ReportSpecialistObservation":
            response = {"decision": report, "rationale": "Provider-free report fixture."}
        elif schema in {"ReconstructSectionAction", "SectionSpecialistObservation"}:
            user_context = json.loads(body["messages"][1]["content"])
            action = _section_action(sections, user_context)
            response = (
                action
                if schema == "ReconstructSectionAction"
                else {"decision": action, "rationale": "Provider-free section fixture."}
            )
        else:
            raise AssertionError(f"unexpected model-facing schema: {schema}")
        request_captures[-1]["mocked_response"] = response
        return httpx.Response(
            200,
            request=request,
            json={
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": json.dumps(response)},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 30, "total_tokens": 1030},
            },
        )

    def factory(observer: object) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.MockTransport(respond),
            event_hooks={"request": [observer.on_request], "response": [observer.on_response]},
        )

    return factory


def _campaign_003_captured_responses() -> list[dict[str, Any]]:
    """Load the seven immutable HTTP response bodies from Campaign 003 custody."""
    evidence = json.loads(
        (REPO_ROOT / "tests/fixtures/cbl_campaign_003_captured_http_responses.json").read_text(
            encoding="utf-8"
        )
    )
    assert evidence["source_archive_sha256"] == (
        "67e1cb9ba132eb356170d5203897a7c6ff0a637a22feb2cebb5a37c9a4bf254f"
    )
    responses = evidence["responses"]
    assert [item["logical_call_index"] for item in responses] == list(range(1, 8))
    assert [item["role"] for item in responses] == [
        "planner",
        "planner",
        "report_worker",
        "section_worker",
        "section_worker",
        "planner",
        "planner",
    ]
    return responses


@pytest.mark.parametrize(
    "replay_campaign_003",
    [False, True],
    ids=["successful", "captured-failure"],
)
def test_authorized_single_case_cbl_campaign_runs_canonical_cli_and_seals(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    replay_campaign_003: bool,
) -> None:
    """Run the actual D5 CLI path with HTTP mocked and the canonical D4 transaction."""
    test_suffix = _campaign_test_suffix(tmp_path)
    campaign_id = f"wellplot-cbl-construct-qwen4-scientific-test-{test_suffix}"
    authorization = _cbl_authorization(campaign_id)
    artifact_root = REPO_ROOT / authorization.artifact_root
    assert not artifact_root.exists()
    descriptor = tmp_path / "authorization.json"
    descriptor.write_text(json.dumps(asdict(authorization)), encoding="utf-8")

    project_props = {
        "model_path": f"/srv/models/{d5.CBL_SCIENTIFIC_MODEL_PATH_BASENAME}",
        "default_generation_settings": {
            "n_ctx": d5.CBL_SCIENTIFIC_CONTEXT_TOKENS,
            "params": {
                "n_predict": -1,
                "temperature": 1.0,
                "top_k": 20,
                "top_p": 0.95,
            },
        },
        "build_info": d5.CBL_SCIENTIFIC_BUILD_INFO,
        "total_slots": 1,
        "chat_template": "opaque accepted Qwen4 template identity",
        "gguf_byte_identity": "NOT_AVAILABLE",
    }
    original_props_projection = d5._project_props

    def project_accepted_identity(payload: object, contract: str) -> dict[str, object]:
        projected = original_props_projection(payload, contract)
        projected["model_path_basename"] = d5.CBL_SCIENTIFIC_MODEL_PATH_BASENAME
        projected["model_path_fingerprint_sha256"] = d5.CBL_SCIENTIFIC_MODEL_PATH_SHA256
        projected["chat_template_sha256"] = d5.CBL_SCIENTIFIC_CHAT_TEMPLATE_SHA256
        return projected

    monkeypatch.setattr(d5, "_project_props", project_accepted_identity)
    readiness_urls: list[str] = []

    def endpoint_get(url: str, token: str) -> object:
        assert token == "provider-free-synthetic-token"
        readiness_urls.append(url)
        if url.endswith("/v1/models"):
            return {"data": [{"id": d5.CBL_SCIENTIFIC_MODEL}]}
        if url.endswith("/props"):
            return project_props
        raise AssertionError(f"unexpected readiness URL: {url}")

    monkeypatch.setattr(d4, "load_d4_api_key", lambda _root: "provider-free-synthetic-token")
    requests: list[dict[str, Any]] = []
    schemas: list[str] = []
    request_captures: list[dict[str, Any]] = []
    captured_responses = _campaign_003_captured_responses() if replay_campaign_003 else None
    original_factory = d5.create_live_adapter

    def create_mocked_adapter(**kwargs: object) -> object:
        assert kwargs["base_url"] == d5.CBL_SCIENTIFIC_BASE_URL
        assert kwargs["model"] == d5.CBL_SCIENTIFIC_MODEL
        assert kwargs["provider_name"] == d5.EXPECTED_PROVIDER
        assert kwargs["max_retries_override"] == 0
        assert kwargs["logical_call_ceiling"] == 16
        assert kwargs["mixed_role_observation"] is True
        assert kwargs["mixed_role_max_output_tokens"] == 16384
        assert kwargs["session_config"].temperature == 0.0
        assert kwargs["session_config"].planner_temperature == 0.0
        assert kwargs["session_config"].timeout_seconds == 900.0
        assert kwargs["session_config"].max_output_tokens == 16384
        kwargs["http_client_factory"] = _response_transport(
            requests,
            schemas,
            request_captures,
            captured_responses=captured_responses,
        )
        return original_factory(**kwargs)

    monkeypatch.setattr(d5, "create_live_adapter", create_mocked_adapter)
    original_execute = d5.execute_live_campaign

    def execute_with_mocked_http(**kwargs: object) -> dict[str, Any]:
        return original_execute(**kwargs, endpoint_get=endpoint_get)

    monkeypatch.setattr(
        d5,
        "execute_live_campaign",
        execute_with_mocked_http,
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "nlp_d5",
            "--execute-live",
            "--population",
            "d4",
            "--authorization-json",
            str(descriptor),
        ],
    )

    try:
        assert d5.main() == 0
        result = json.loads(capsys.readouterr().out)
        assert readiness_urls == [
            f"{d5.CBL_SCIENTIFIC_BASE_URL}/models",
            "http://192.168.2.140:8080/props",
        ]
        if replay_campaign_003:
            assert result["decision"] != "PASS"
            assert result["completed_turns"] == 1
            assert result["logical_generation_calls"] == 7
            assert result["physical_generation_attempts"] == 7
            assert result["terminal"]["logical_calls_by_role"] == {
                "planner": 4,
                "report_worker": 1,
                "section_worker": 2,
                "response_agent": 0,
            }
            assert result["terminal"]["client_cleanup"] == {"status": "CLOSED"}
            assert len(requests) == len(request_captures) == 7
            assert schemas == [
                "PlannerWirePlan",
                "PlannerWirePlan",
                "ReportSemanticResponse",
                "ReconstructSectionAction",
                "ReconstructSectionAction",
                "PlannerWirePlan",
                "PlannerWirePlan",
            ]
            (row,) = result["rows"]
            assert row["outcome"] == "INCONCLUSIVE"
            assert row["attribution"] == "PROVIDER_BOUNDARY / STRUCTURED_OUTPUT"
            assert row["logical_generation_calls"] == 7
            assert row["physical_attempts"] == 7
            assert row["logical_calls_by_role"] == {
                "planner": 4,
                "report_worker": 1,
                "section_worker": 2,
                "response_agent": 0,
            }
            assert row["publication_count"] == 0
            assert row["notebook_continuation_invocations"] == 1
            assert result["terminal"]["logical_calls_by_compilation"] == {
                "initial": {
                    "planner": 2,
                    "report_worker": 1,
                    "section_worker": 2,
                    "response_agent": 0,
                },
                "continuation": {
                    "planner": 2,
                    "report_worker": 0,
                    "section_worker": 0,
                    "response_agent": 0,
                },
            }
            model_io_path = artifact_root / f"{campaign_id}.model-io.jsonl"
            model_io = [json.loads(line) for line in model_io_path.read_text().splitlines()]
            logical_results = {
                item["logical_call_index"]: item
                for item in model_io
                if item["event"] == "logical_call_result"
            }
            failed_planner = logical_results[7]
            assert failed_planner["response_reason"] == "schema_validation"
            issues = failed_planner["validation_shape"]["issues"]
            assert issues and all(
                issue["reason"] == "A section task requires a complete operation inventory."
                for issue in issues
            )
            observed_failure = d5._classify_logical_call_failure(
                [
                    {
                        "outcome": failed_planner["engine_outcome"],
                        "failure_category": failed_planner["failure_category"],
                    }
                ]
            )
            assert observed_failure is not None
            assert result["attribution"] == observed_failure[0]
            assert result["first_divergence"] == d5._first_divergence({}, {}, observed_failure)
            assert row["attribution"] == observed_failure[0]
            assert row["failure_category"] == observed_failure[1]
            assert row["outcome"] != "PASS"
            assert all(
                record["physical_attempt"] == 1
                for record in model_io
                if record["event"] == "physical_request"
            )
            assert all(
                "task-level scope_ref" in message["content"]
                for capture in request_captures
                if capture["response_schema_name"] == "PlannerWirePlan"
                for message in capture["messages"]
                if message["role"] == "system"
            )
            turn_root = artifact_root / "turns" / "D4-C01-C01"
            unchanged_draft = load_authoring_document(turn_root / "generated-cbl.log.yaml")
            from wellplot.mcp.service import create_logfile_draft

            canonical_seed_path = turn_root / "captured-replay-canonical-seed.log.yaml"
            try:
                create_logfile_draft(
                    str(canonical_seed_path),
                    source_logfile_path=str(turn_root / "cbl-scaffold.log.yaml"),
                    overwrite=True,
                    root=REPO_ROOT,
                )
                canonical_seed = load_authoring_document(canonical_seed_path)
            finally:
                canonical_seed_path.unlink()
            assert canonical_seed == unchanged_draft
            assert d5.verify_custody_artifacts(d5.EvidencePaths(artifact_root, campaign_id))
            return
        assert result["decision"] == "PASS", {
            "decision": result.get("decision"),
            "attribution": result.get("attribution"),
            "rows": result.get("rows"),
        }
        assert result["completed_turns"] == 1
        assert result["logical_generation_calls"] == 8
        assert result["physical_generation_attempts"] == 8
        assert result["campaign_consumed"] is True
        assert result["terminal"]["logical_calls_by_role"] == {
            "planner": 2,
            "report_worker": 2,
            "section_worker": 4,
            "response_agent": 0,
        }
        compilation_counts = result["terminal"]["logical_calls_by_compilation"]
        expected_phase_counts = {
            "planner": 1,
            "report_worker": 1,
            "section_worker": 2,
            "response_agent": 0,
        }
        assert compilation_counts == {
            "initial": expected_phase_counts,
            "continuation": expected_phase_counts,
        }
        assert result["terminal"]["client_cleanup"] == {"status": "CLOSED"}
        assert len(requests) == 8
        assert len(request_captures) == 8
        assert schemas.count("PlannerWirePlan") == 2
        assert (
            schemas.count("ReportSemanticResponse") + schemas.count("ReportSpecialistObservation")
            == 2
        )
        assert len(schemas) == 8
        planner_captures = [
            capture
            for capture in request_captures
            if capture["response_schema_name"] == "PlannerWirePlan"
        ]
        assert len(planner_captures) == 2
        for capture in planner_captures:
            delegated_task = capture["mocked_response"]["report_task"]
            assert delegated_task["delegation"] == "compiled_obligations"
            assert delegated_task["operations"] == []
            report_schema = capture["response_schema"]["$defs"]["_PlannerWireReportTask"]
            assert report_schema["allOf"]

        frozen_case = next(
            case
            for case in d4.load_cases(REPO_ROOT)
            if case["turn_id"] == d5.CBL_SCIENTIFIC_TURN_ID
        )
        compiled_facts = compile_request_contract(frozen_case["request"]).requirements.requirements
        expected_report_facts = {
            item.requirement_id: (item.field, item.value)
            for item in compiled_facts
            if item.owner_kind is OwnerKind.REPORT and item.state.value == "SET"
        }
        report_captures = [
            capture
            for capture in request_captures
            if capture["response_schema_name"]
            in {"ReportSemanticResponse", "ReportSpecialistObservation"}
        ]
        assert len(report_captures) == 2
        for capture in report_captures:
            worker_payload = json.loads(capture["messages"][1]["content"])
            delegated_task = worker_payload["report_task"]
            assert "delegation" not in delegated_task
            assert 0 < len(delegated_task["operations"]) <= 20
            assert len(delegated_task["operations"]) == 8
            contract_entries = worker_payload["operation_contract"]["entries"]
            assert len(contract_entries) == len(expected_report_facts) == 33
            actual_report_facts = {
                entry["requirement_id"]: (entry["field"], entry["value"])
                for entry in contract_entries
            }
            assert actual_report_facts == expected_report_facts
            captured_remarks = [
                entry["value"] for entry in contract_entries if entry["field"] == "remark"
            ]
            expected_remarks = [
                item.value
                for item in compiled_facts
                if item.owner_kind is OwnerKind.REPORT and item.field == "remark"
            ]
            assert captured_remarks == expected_remarks
        for body in requests:
            assert set(body) == {
                "model",
                "messages",
                "temperature",
                "max_completion_tokens",
                "reasoning_effort",
                "chat_template_kwargs",
                "response_format",
            }
            assert body["model"] == d5.CBL_SCIENTIFIC_MODEL
            assert body["temperature"] == 0.0
            assert body["max_completion_tokens"] == 16384
            assert body["chat_template_kwargs"] == {"enable_thinking": False}
            assert body["reasoning_effort"] == "off"
            assert body["response_format"]["type"] == "json_schema"

        planner_indices = [
            index
            for index, capture in enumerate(request_captures)
            if capture["response_schema_name"] == "PlannerWirePlan"
        ]
        assert len(planner_indices) == 2
        continuation_start = planner_indices[1]
        role_for_schema = {
            "PlannerWirePlan": "planner",
            "ReportSemanticResponse": "report_worker",
            "ReportSpecialistObservation": "report_worker",
            "ReconstructSectionAction": "section_worker",
            "SectionSpecialistObservation": "section_worker",
            "ResponseAgentObservation": "response_agent",
        }
        request_size_evidence: list[dict[str, Any]] = []
        for index, capture in enumerate(request_captures):
            phase = "initial" if index < continuation_start else "continuation"
            role = role_for_schema[capture["response_schema_name"]]
            phase_counts = compilation_counts[phase]
            observed_count = sum(
                role_for_schema[item["response_schema_name"]] == role
                for item_index, item in enumerate(request_captures)
                if (item_index < continuation_start) == (phase == "initial")
            )
            assert observed_count == phase_counts[role]
            messages = capture["messages"]
            response_schema_json = json.dumps(
                capture["response_schema"],
                separators=(",", ":"),
                ensure_ascii=False,
            )
            request_size_evidence.append(
                {
                    "request_index": index + 1,
                    "compilation_phase": phase,
                    "role": role,
                    "schema_name": capture["response_schema_name"],
                    "request_body_bytes": capture["request_body_bytes"],
                    "message_content_bytes": sum(
                        len(message["content"].encode("utf-8")) for message in messages
                    ),
                    "messages": messages,
                    "response_schema_bytes": len(response_schema_json.encode("utf-8")),
                    "response_schema": capture["response_schema"],
                    "max_completion_tokens": capture["max_completion_tokens"],
                    "temperature": capture["temperature"],
                    "reasoning_effort": capture["reasoning_effort"],
                    "chat_template_kwargs": capture["chat_template_kwargs"],
                }
            )
        (tmp_path / "cbl-request-size-evidence.json").write_text(
            json.dumps(request_size_evidence, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (row,) = result["rows"]
        assert row["turn_id"] == d5.CBL_SCIENTIFIC_TURN_ID
        assert row["grader_status"] == "PASS", row["diagnostics"]
        assert row["verifier_requirements"]
        assert all(item["status"] == "PASS" for item in row["verifier_requirements"])
        assert row["logical_calls_by_role"] == result["terminal"]["logical_calls_by_role"]
        assert row["logical_calls_by_compilation"] == compilation_counts
        assert set(compilation_counts) == {"initial", "continuation"}
        for _phase, role_counts in compilation_counts.items():
            assert set(role_counts) == set(d5.CBL_SCIENTIFIC_ROLE_CALL_LIMITS)
            for role, count in role_counts.items():
                assert count <= d5.CBL_SCIENTIFIC_COMPILATION_ROLE_CALL_LIMITS[role]
        for role, total in result["terminal"]["logical_calls_by_role"].items():
            assert sum(phase_counts[role] for phase_counts in compilation_counts.values()) == total
        assert row["publication_count"] == 1
        assert row["notebook_run_invocations"] == 1
        assert row["notebook_continuation_invocations"] == 1
        clarification = row["cbl_clarification_evidence"]
        assert clarification["frozen_answer"] == "Use 60B for both passes."
        assert clarification["initial_grouped_ambiguity"]["accepted"] is True
        assert clarification["initial_grouped_ambiguity"]["group_count"] == 1
        slots = clarification["initial_grouped_ambiguity"]["slots"]
        assert {slot["section"] for slot in slots} == {"main_pass", "repeat_pass"}
        assert {Path(slot["source"]).name for slot in slots} == {"CBL_Main.dlis", "CBL_Repeat.dlis"}
        assert sum(len(slot["candidates"]) for slot in slots) == 4
        assert len({candidate["handle"] for slot in slots for candidate in slot["candidates"]}) == 4
        assert clarification["initial_output_matches_canonical_draft"] is True
        assert clarification["frozen_scaffold_sha256"] == d5.CBL_SCIENTIFIC_SCAFFOLD_SHA256
        assert clarification["continuation_invocations"] == 1

        turn_evidence = artifact_root / "turns" / d5.CBL_SCIENTIFIC_TURN_ID.replace(":", "-")
        saved_path = turn_evidence / "generated-cbl.log.yaml"
        saved = load_authoring_document(saved_path)
        assert len(saved.sections) == 2
        for section, source_name in zip(
            saved.sections, ("CBL_Main.dlis", "CBL_Repeat.dlis"), strict=True
        ):
            tens = [
                binding
                for track in section.tracks
                for binding in track.bindings
                if binding.channel == "TENS"
            ]
            assert len(tens) == 1
            assert Path(tens[0].physical_ref.source_id).name == source_name
            assert "60B" in tens[0].physical_ref.address.frame_fingerprint
            dataset = WellDataset(
                "reloaded",
                provenance={
                    "source_path": tens[0].physical_ref.source_id,
                    "format": "DLIS",
                },
            )
            assert dataset.get_channel(tens[0].physical_ref).values.size > 0
        assert (turn_evidence / "cbl-render.pdf").is_file()
        assert (turn_evidence / "report-preview.png").is_file()
        assert (turn_evidence / "section-preview.png").is_file()
        assert result["custody_digests"]
        assert d5.verify_custody_artifacts(d5.EvidencePaths(artifact_root, campaign_id))
    finally:
        if artifact_root.exists():
            shutil.rmtree(artifact_root)


def test_cbl_scientific_authority_rejects_population_and_role_budget_drift(
    tmp_path: Path,
) -> None:
    """The scoped descriptor cannot select other D4 cases or relax role ceilings."""
    test_suffix = _campaign_test_suffix(tmp_path)
    campaign_id = f"wellplot-cbl-construct-qwen4-scientific-test-{test_suffix}"
    authorization = _cbl_authorization(campaign_id)
    with pytest.raises(d5.D5StaticPreflightError, match="requires the D4 scientific campaign"):
        d5._select_first_pass_turns(authorization, "final", "scientific", None)
    with pytest.raises(d5.D5StaticPreflightError, match="differs from CBL authority"):
        d5._select_first_pass_turns(
            authorization,
            "d4",
            "scientific",
            ("D4-C01:C01", "D4-C02:C01"),
        )
    with pytest.raises(d5.D5StaticPreflightError, match="incomplete CBL scientific authority"):
        replace(
            authorization,
            cbl_scientific_role_call_limits={
                **d5.CBL_SCIENTIFIC_ROLE_CALL_LIMITS,
                "section_worker": 9,
            },
        )

    ledger = d5.D5LogicalCallLedger(
        max_logical_calls=16,
        max_physical_attempts=16,
        role_call_limits=d5.CBL_SCIENTIFIC_ROLE_CALL_LIMITS,
    )
    ledger.begin_turn(d5.CBL_SCIENTIFIC_TURN_ID)
    for role, limit in d5.CBL_SCIENTIFIC_ROLE_CALL_LIMITS.items():
        for _ in range(limit):
            ledger.reserve(role)
        with pytest.raises(d5.D5CallCapExceeded):
            ledger.reserve(role)

    initial_phase_ledger = d5.D5LogicalCallLedger(
        max_logical_calls=16,
        max_physical_attempts=16,
        role_call_limits=d5.CBL_SCIENTIFIC_ROLE_CALL_LIMITS,
        compilation_role_call_limits=d5.CBL_SCIENTIFIC_COMPILATION_ROLE_CALL_LIMITS,
    )
    initial_phase_ledger.begin_turn(d5.CBL_SCIENTIFIC_TURN_ID)
    for role, limit in d5.CBL_SCIENTIFIC_COMPILATION_ROLE_CALL_LIMITS.items():
        for _ in range(limit):
            initial_phase_ledger.reserve(role, compilation_phase="initial")
        with pytest.raises(d5.D5CallCapExceeded, match="initial compilation"):
            initial_phase_ledger.reserve(role, compilation_phase="initial")

    continuation_phase_ledger = d5.D5LogicalCallLedger(
        max_logical_calls=16,
        max_physical_attempts=16,
        role_call_limits=d5.CBL_SCIENTIFIC_ROLE_CALL_LIMITS,
        compilation_role_call_limits=d5.CBL_SCIENTIFIC_COMPILATION_ROLE_CALL_LIMITS,
    )
    continuation_phase_ledger.begin_turn(d5.CBL_SCIENTIFIC_TURN_ID)
    continuation_phase_ledger.reserve("planner", compilation_phase="initial")
    for role, limit in d5.CBL_SCIENTIFIC_COMPILATION_ROLE_CALL_LIMITS.items():
        for _ in range(limit):
            continuation_phase_ledger.reserve(role, compilation_phase="continuation")
        with pytest.raises(d5.D5CallCapExceeded, match="continuation compilation"):
            continuation_phase_ledger.reserve(role, compilation_phase="continuation")

    complete_phase_ledger = d5.D5LogicalCallLedger(
        max_logical_calls=16,
        max_physical_attempts=16,
        role_call_limits=d5.CBL_SCIENTIFIC_ROLE_CALL_LIMITS,
        compilation_role_call_limits=d5.CBL_SCIENTIFIC_COMPILATION_ROLE_CALL_LIMITS,
    )
    complete_phase_ledger.begin_turn(d5.CBL_SCIENTIFIC_TURN_ID)
    for phase in ("initial", "continuation"):
        for role, limit in d5.CBL_SCIENTIFIC_COMPILATION_ROLE_CALL_LIMITS.items():
            for _ in range(limit):
                complete_phase_ledger.reserve(role, compilation_phase=phase)
    assert [call["logical_call_index"] for call in complete_phase_ledger.calls] == list(
        range(1, 17)
    )
    assert complete_phase_ledger.logical_calls_by_compilation == {
        phase: dict(d5.CBL_SCIENTIFIC_COMPILATION_ROLE_CALL_LIMITS)
        for phase in ("initial", "continuation")
    }
    with pytest.raises(d5.D5HarnessError, match="phase order drifted"):
        complete_phase_ledger.reserve("planner", compilation_phase="initial")

    aggregate_ledger = d5.D5LogicalCallLedger(
        max_logical_calls=16,
        max_physical_attempts=16,
        role_call_limits={
            "planner": 17,
            "report_worker": 17,
            "section_worker": 17,
            "response_agent": 17,
        },
    )
    aggregate_ledger.begin_turn(d5.CBL_SCIENTIFIC_TURN_ID)
    logical_indices = [aggregate_ledger.reserve("planner") for _ in range(16)]
    with pytest.raises(d5.D5CallCapExceeded, match="logical call 17"):
        aggregate_ledger.reserve("planner")
    for logical_index in logical_indices:
        aggregate_ledger.physical_attempt(logical_index)
    with pytest.raises(d5.D5CallCapExceeded, match="physical attempt 17"):
        aggregate_ledger.physical_attempt(logical_indices[0])


@pytest.mark.parametrize(
    "fingerprint_field,error_match",
    (
        ("cbl_scientific_proposal_sha256", "CBL scientific proposal"),
        ("cbl_scientific_harness_sha256", "CBL scientific harness digest mismatch"),
    ),
)
def test_cbl_scientific_fingerprint_drift_fails_before_credential_access(
    tmp_path: Path,
    fingerprint_field: str,
    error_match: str,
) -> None:
    """Proposal and harness custody pins fail in static preflight before secrets."""
    test_suffix = _campaign_test_suffix(tmp_path)
    campaign_id = f"wellplot-cbl-construct-qwen4-scientific-fingerprint-{test_suffix}"
    authorization = replace(
        _cbl_authorization(campaign_id),
        **{fingerprint_field: "0" * 64},
    )
    artifact_root = REPO_ROOT / authorization.artifact_root
    assert not artifact_root.exists()

    with pytest.raises(d5.D5StaticPreflightError, match=error_match):
        d5.execute_live_campaign(
            repo_root=REPO_ROOT,
            authorization=authorization,
            artifact_root=artifact_root,
            api_key_loader=lambda: pytest.fail("credential access preceded fingerprint check"),
            endpoint_get=lambda *_args: pytest.fail("endpoint access preceded fingerprint check"),
        )

    assert not artifact_root.exists()


def test_cbl_continuation_rejects_second_publication_before_delegate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A second continuation publication attempt never reaches persistence."""
    from wellplot.mcp import service as mcp_service

    campaign_id = f"wellplot-cbl-publication-guard-{_campaign_test_suffix(tmp_path)}"
    artifact_root = REPO_ROOT / "workspace/evaluations" / campaign_id
    delegate_documents: list[object] = []

    def persistence_delegate(document: object, *_args: object, **_kwargs: object) -> str:
        delegate_documents.append(document)
        return "persisted"

    monkeypatch.setattr(
        mcp_service,
        "persist_authoring_document",
        persistence_delegate,
    )

    class DuplicatePublishingSession:
        provider = d5.EXPECTED_PROVIDER
        model = d5.CBL_SCIENTIFIC_MODEL

        async def run(
            self,
            *,
            goal: str,
            output_logfile: Path,
            source_logfile_path: Path,
        ) -> SimpleNamespace:
            del goal
            mcp_service.create_logfile_draft(
                str(output_logfile),
                source_logfile_path=str(source_logfile_path),
                overwrite=True,
                root=REPO_ROOT,
            )
            clarification = _valid_grouped_tens_clarification()
            return SimpleNamespace(
                report_facts={"success": False, "changed": False},
                submitted_intent=None,
                needs_clarification=clarification.needs_clarification,
            )

        async def continue_clarification(
            self,
            *,
            logfile_path: Path,
            selections: str,
        ) -> SimpleNamespace:
            del logfile_path, selections
            mcp_service.persist_authoring_document({"publication": 1})
            mcp_service.persist_authoring_document({"publication": 2})
            raise AssertionError("second publication should have been rejected")

    source_paths = {
        "CBL_Main.dlis": REPO_ROOT
        / "workspace/tutorials/agent_cbl_log_example_from_prompt/CBL_Main.dlis",
        "CBL_Repeat.dlis": REPO_ROOT
        / "workspace/tutorials/agent_cbl_log_example_from_prompt/CBL_Repeat.dlis",
    }
    adapter = d4.D4CampaignAdapter(
        repo_root=REPO_ROOT,
        artifact_root=artifact_root,
        session=DuplicatePublishingSession(),
        call_source=d4.CampaignCallSource(backends=(), calls=[]),
        cbl_clarification_answer=d5.CBL_SCIENTIFIC_CLARIFICATION_ANSWER,
        cbl_scaffold_source_path=REPO_ROOT / d5.CBL_NOTEBOOK_SMOKE_SEED_PATH,
        cbl_scaffold_source_sha256=d5.CBL_SCIENTIFIC_SCAFFOLD_SHA256,
        cbl_source_paths=source_paths,
    )
    case = {
        "turn_id": d5.CBL_SCIENTIFIC_TURN_ID,
        "case_id": "D4-C01",
        "workflow": "CBL-CONSTRUCT",
        "request": "frozen request fixture",
    }

    try:
        with pytest.raises(d4.PreflightError, match="publication limit exceeded"):
            asyncio.run(adapter.execute_turn(case, expected={}))
        assert len(delegate_documents) == 1
    finally:
        shutil.rmtree(artifact_root, ignore_errors=True)


@pytest.mark.parametrize(
    "invalid_projection", ("missing", "incomplete", "wrong_source", "duplicate_handle")
)
def test_d4_campaign_rejects_incomplete_or_misbound_grouped_clarification(
    invalid_projection: str,
) -> None:
    """A CBL continuation requires both source-owned, distinct candidate sets."""
    projected = _valid_grouped_tens_clarification()
    if invalid_projection == "missing":
        projected.needs_clarification = ()
    elif invalid_projection == "incomplete":
        projected.needs_clarification[0]["slots"].pop()
    elif invalid_projection == "wrong_source":
        projected.needs_clarification[0]["slots"][0]["source"] = (
            "/authorized/assets/CBL_Repeat.dlis"
        )
    else:
        projected.needs_clarification[0]["slots"][1]["candidates"][0]["handle"] = (
            "selection.main_pass.10b"
        )

    result = d4.D4CampaignAdapter._cbl_clarification_projection(projected)

    assert result["accepted"] is False


def test_d5_execute_launcher_dispatches_to_the_scoped_scientific_cli(
    tmp_path: Path,
) -> None:
    """The canonical shell launcher keeps execute/d4 on the D5 live CLI path."""
    descriptor = tmp_path / "invalid.json"
    descriptor.write_text("{}", encoding="utf-8")
    completed = subprocess.run(
        [
            "bash",
            "-x",
            str(REPO_ROOT / "scripts/run_d5_live_campaign.sh"),
            "execute",
            "d4",
            str(descriptor),
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert completed.returncode == 1
    assert "--execute-live --population d4" in completed.stderr
    assert "authorization is missing" in completed.stderr
