"""Provider-free tests for the D5-4 live qualification boundary."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import subprocess
import sys
import urllib.error
from collections.abc import Callable
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from pydantic import BaseModel, ValidationError
from scripts import nlp_d4_live_acceptance as d4
from scripts import nlp_d5_live_semantic_qualification as d5

from wellplot.agent.code_mode.canonical_workers import (
    ReportSpecialistObservation,
    SectionSpecialistObservation,
)
from wellplot.agent.code_mode.facade import (
    CodeModeCompileResult,
    CompileDiagnostic,
    CompileMetrics,
    CompileWorkerEvidence,
)
from wellplot.agent.code_mode.planner import SemanticPlanner, _PlannerWirePlan
from wellplot.agent.composition import create_canonical_compile_facade
from wellplot.agent.direct_notebook import _load_document_context
from wellplot.agent.providers.base import (
    ProviderMetrics,
    ProviderRequestError,
    StructuredGenerationRequest,
    StructuredGenerationResult,
)
from wellplot.agent.response_agent import ResponseAgentObservation
from wellplot.agent.session import AgentSession
from wellplot.capabilities import create_builtin_registry
from wellplot.model.authoring import AuthoringDocumentSpec
from wellplot.model.intent import AuthoringDocumentIntent

REPO_ROOT = Path(__file__).resolve().parents[1]
PROJECT_CONFIG = d5.load_project_config(REPO_ROOT)


def test_mixed_role_counting_backend_captures_canonical_provider_requests(
    tmp_path: Path,
) -> None:
    """Exercise role transitions, controls, retries and caps through SDK HTTP mock."""
    requests: list[httpx.Request] = []
    schemas = {
        "_PlannerWirePlan": {
            "version": "wellplot.semantic-plan.v2",
            "summary": "Provider-free mixed-role capture.",
            "report_task": {
                "goal": "Preserve the report heading.",
                "capability_ids": ["report.standard"],
                "operations": [
                    {
                        "local_ref": "heading",
                        "scope_ref": "report",
                        "verb": "ENSURE",
                        "object_kind": "report_field",
                        "semantic_ref": "report_heading",
                    }
                ],
            },
            "section_tasks": [
                {
                    "goal": "Inspect a bounded test task.",
                    "existing_section_hint": "Main",
                    "scope_ref": "main",
                    "capability_ids": ["section.log_plot"],
                    "operations": [
                        {
                            "local_ref": "main_section",
                            "scope_ref": "main",
                            "verb": "ENSURE",
                            "object_kind": "section",
                            "semantic_ref": "main_section",
                        }
                    ],
                }
            ],
        },
        "ReportSpecialistObservation": {
            "decision": {
                "disposition": "clarification",
                "explanation": "Synthetic report observation.",
            },
            "rationale": "Provider-free test response.",
        },
        "SectionSpecialistObservation": {
            "decision": {
                "disposition": "clarification",
                "explanation": "Synthetic section observation.",
            },
            "rationale": "Provider-free test response.",
        },
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        response_index = len(requests) - 1
        return httpx.Response(
            200,
            request=request,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(tuple(schemas.values())[response_index]),
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 11, "completion_tokens": 5, "total_tokens": 16},
            },
        )

    def client_factory(observer: object) -> httpx.AsyncClient:
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            event_hooks={"request": [observer.on_request], "response": [observer.on_response]},
        )
        client._platform = "Linux"
        return client

    adapter = d5.create_live_adapter(
        repo_root=REPO_ROOT,
        artifact_root=tmp_path,
        api_key="provider-free-test-token",
        project_config=PROJECT_CONFIG,
        base_url="http://mock.invalid/v1",
        model="qwen4-test-model",
        provider_name="openai_compat",
        request_options={
            "chat_template_kwargs": {"enable_thinking": False},
            "reasoning_effort": "off",
        },
        max_retries_override=0,
        logical_call_ceiling=3,
        mixed_role_observation=True,
        http_client_factory=client_factory,
    )
    backend = adapter.inner.call_source.backends[0]
    d5_ledger = d5.D5LogicalCallLedger(max_logical_calls=3, max_physical_attempts=3)
    d5_ledger.begin_turn("mixed-smoke")
    adapter.set_active_turn("mixed-smoke")
    adapter.bind_call_started(d5_ledger.record_d4_event)
    adapter.bind_call_completed(d5_ledger.record_d4_event)
    adapter.bind_call_aborted(d5_ledger.record_d4_event)
    adapter.bind_physical_attempt(d5_ledger.physical_attempt)

    async def generate_roles() -> None:
        for response_model in (
            _PlannerWirePlan,
            ReportSpecialistObservation,
            SectionSpecialistObservation,
        ):
            result = await backend.generate_structured(
                StructuredGenerationRequest(
                    system_prompt="synthetic system",
                    user_prompt="synthetic request",
                    timeout_seconds=5,
                    temperature=0.0,
                    max_output_tokens=4096,
                ),
                response_model=response_model,
            )
            assert result.value is not None

    asyncio.run(generate_roles())

    assert len(requests) == 3
    assert [call["role"] for call in d5_ledger.calls] == [
        "planner",
        "report_worker",
        "section_worker",
    ]
    assert [call["physical_attempt_count"] for call in d5_ledger.calls] == [1, 1, 1]
    assert all(call["outcome"] == "completed" for call in d5_ledger.calls)
    for request, expected_name in zip(
        requests,
        ("PlannerWirePlan", "ReportSpecialistObservation", "SectionSpecialistObservation"),
        strict=True,
    ):
        body = json.loads(request.content)
        assert body["response_format"]["json_schema"]["name"] == expected_name
        assert body["temperature"] == 0
        assert body["max_completion_tokens"] == 4096
        assert body["chat_template_kwargs"]["enable_thinking"] is False
        assert body["reasoning_effort"] == "off"

    with pytest.raises(d4.PreflightError):
        asyncio.run(
            backend.generate_structured(
                StructuredGenerationRequest(
                    system_prompt="synthetic system",
                    user_prompt="synthetic request",
                    timeout_seconds=5,
                    temperature=0.0,
                    max_output_tokens=4096,
                ),
                response_model=ResponseAgentObservation,
            )
        )
    assert len(requests) == 3
    with pytest.raises(d4.CallCapExceeded):
        asyncio.run(
            backend.generate_structured(
                StructuredGenerationRequest(
                    system_prompt="synthetic system",
                    user_prompt="synthetic request",
                    timeout_seconds=5,
                    temperature=0.0,
                    max_output_tokens=4096,
                ),
                response_model=_PlannerWirePlan,
            )
        )
    assert d5_ledger.logical_calls == 3
    assert d5_ledger.physical_attempts == 3
    assert adapter.inner.call_source.backends[0].delegate.client.max_retries == 0


def test_native_planner_correction_reuses_shared_transport_with_fresh_authority(
    tmp_path: Path,
) -> None:
    """Corrected planner calls reserve new logical authority before HTTP delivery."""
    from tests.test_code_mode_planner import _plan_payload

    valid_plan = _plan_payload()
    invalid_plan = json.loads(json.dumps(valid_plan))
    invalid_plan["section_tasks"][0]["capability_ids"].append("binding.curve")
    wire_responses = [invalid_plan, valid_plan]
    http_exchanges: list[dict[str, str]] = []
    model_io: list[dict[str, Any]] = []
    lifecycle: list[dict[str, object]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        request_body = request.content
        payload = wire_responses[len(http_exchanges)]
        response_body = json.dumps(
            {
                "choices": [
                    {
                        "message": {"role": "assistant", "content": json.dumps(payload)},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 17, "completion_tokens": 9, "total_tokens": 26},
            }
        )
        http_exchanges.append(
            {
                "request_body": request_body.decode("utf-8"),
                "request_sha256": hashlib.sha256(request_body).hexdigest(),
                "response_body": response_body,
                "response_sha256": hashlib.sha256(response_body.encode("utf-8")).hexdigest(),
            }
        )
        return httpx.Response(200, content=response_body, request=request)

    def client_factory(observer: d5._PhysicalAttemptObserver) -> httpx.AsyncClient:
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(respond),
            event_hooks={"request": [observer.on_request], "response": [observer.on_response]},
        )
        client._platform = "Linux"
        return client

    adapter = d5.create_live_adapter(
        repo_root=REPO_ROOT,
        artifact_root=tmp_path,
        api_key="provider-free-test-token",
        project_config=PROJECT_CONFIG,
        base_url="http://mock.invalid/v1",
        model="qwen4-test-model",
        provider_name="openai_compat",
        request_options={
            "chat_template_kwargs": {"enable_thinking": False},
            "reasoning_effort": "off",
        },
        max_retries_override=0,
        logical_call_ceiling=2,
        mixed_role_observation=True,
        mixed_role_max_output_tokens=4096,
        http_client_factory=client_factory,
    )
    ledger = d5.D5LogicalCallLedger(
        max_logical_calls=2,
        max_physical_attempts=2,
        role_call_limits={
            "planner": 2,
            "report_worker": 0,
            "section_worker": 0,
            "response_agent": 0,
        },
    )
    ledger.begin_turn("native-correction")
    adapter.set_active_turn("native-correction")

    def record_start(event: dict[str, Any]) -> None:
        lifecycle.append({"event": "logical_call_started", "index": event["index"]})
        ledger.record_d4_event(event)

    def record_completion(event: dict[str, Any]) -> None:
        lifecycle.append(
            {
                "event": "logical_call_completed",
                "index": event["index"],
                "outcome": event["outcome"],
            }
        )
        ledger.record_d4_event(event)

    adapter.bind_call_started(record_start)
    adapter.bind_call_completed(record_completion)
    adapter.bind_call_aborted(ledger.record_d4_event)
    adapter.bind_physical_attempt(ledger.physical_attempt)
    adapter.bind_model_io(model_io.append)
    planner = adapter.inner.session.session.compiler.dependencies.planner
    client = adapter.inner.call_source.backends[0].delegate.client
    rejected_attempts: list[dict[str, str]] = []
    trace_events: list[dict[str, Any]] = []

    async def run_correction() -> None:
        try:
            result = await planner.plan(
                request="Build a section.",
                mode="reconstruct",
                timeout_seconds=5,
                temperature=0.0,
                max_output_tokens=4096,
            )
            assert result.section_tasks[0].capability_ids == (
                "section.log_plot",
                "track.normal",
                "binding.curve",
            )
            trace_events.extend(adapter.consume_planner_trace_events())
            assert sum(event["event"] == "PLANNER_GENERATION_PASS" for event in trace_events) == 2
            assert any(
                event.get("event") == "SEMANTIC_PLAN_VALIDATION_FAIL"
                and event.get("code") == "duplicate_capability"
                for event in trace_events
            )
            assert len(http_exchanges) == 2
            assert [row["event"] for row in lifecycle] == [
                "logical_call_started",
                "logical_call_completed",
                "logical_call_started",
                "logical_call_completed",
            ]
            assert [row["index"] for row in lifecycle] == [1, 1, 2, 2]
            assert [row["outcome"] for row in ledger.calls] == ["completed", "completed"]
            assert [row["physical_attempt_count"] for row in ledger.calls] == [1, 1]
            assert [row["reserved_turn_id"] for row in ledger.calls] == [
                "native-correction",
                "native-correction",
            ]
            assert ledger.calls_by_role == {
                "planner": 2,
                "report_worker": 0,
                "section_worker": 0,
                "response_agent": 0,
            }
            assert ledger.logical_calls == ledger.physical_attempts == 2
            with pytest.raises(
                d5.D5CallCapExceeded, match="planner logical call limit 2"
            ) as cap_error:
                ledger.reserve("planner")
            rejected_attempts.append(
                {"kind": "third_planner_generation", "error": str(cap_error.value)}
            )
            assert adapter.observer.active_logical_index is None
            assert len([row for row in model_io if row["event"] == "physical_request"]) == 2
            assert len([row for row in model_io if row["event"] == "physical_response"]) == 2
            assert all(row["role"] == "planner" for row in model_io)
            requests = [json.loads(item["request_body"]) for item in http_exchanges]
            assert all(
                item["response_format"]["json_schema"]["name"] == "PlannerWirePlan"
                for item in requests
            )
            assert "duplicate_capability" in requests[1]["messages"][1]["content"]

            unowned_request = httpx.Request(
                "POST", "http://mock.invalid/v1/chat/completions", content=b"{}"
            )
            with pytest.raises(d5.D5HarnessError, match="no active logical call") as unowned_error:
                await adapter.observer.on_request(unowned_request)
            rejected_attempts.append(
                {
                    "kind": "no_active_logical_call",
                    "error": str(unowned_error.value),
                    "request_sha256": hashlib.sha256(unowned_request.content).hexdigest(),
                }
            )

            stale = d4._ACTIVE_LOGICAL_CALL.set(
                {
                    "index": 1,
                    "generation_role": "planner",
                    "provider": d5.EXPECTED_PROVIDER,
                    "model": "qwen4-test-model",
                }
            )
            stale_request = httpx.Request(
                "POST", "http://mock.invalid/v1/chat/completions", content=b"{}"
            )
            try:
                with pytest.raises(
                    d5.D5CallCapExceeded, match="closed logical call"
                ) as stale_error:
                    await adapter.observer.on_request(stale_request)
            finally:
                d4._ACTIVE_LOGICAL_CALL.reset(stale)
            rejected_attempts.append(
                {
                    "kind": "completed_logical_call_reuse",
                    "error": str(stale_error.value),
                    "request_sha256": hashlib.sha256(stale_request.content).hexdigest(),
                }
            )

            assert len(http_exchanges) == 2
            evidence = {
                "test": (
                    "test_native_planner_correction_reuses_shared_transport_with_fresh_authority"
                ),
                "http_exchanges": http_exchanges,
                "logical_lifecycle": lifecycle,
                "logical_ledger": ledger.calls,
                "model_io": model_io,
                "planner_trace": trace_events,
                "rejected_attempts": rejected_attempts,
                "counts": {
                    "logical_generations": ledger.logical_calls,
                    "physical_attempts": ledger.physical_attempts,
                    "transport_deliveries": len(http_exchanges),
                },
            }
            (tmp_path / "native-correction-transport-evidence.json").write_text(
                json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
        finally:
            await client.close()

    asyncio.run(run_correction())


def _require_local_d5_sources() -> None:
    """Skip canonical-source tests when the isolated checkout lacks frozen assets."""
    missing = [
        relative for relative in d5.FROZEN_SOURCE_SHA256 if not (REPO_ROOT / relative).is_file()
    ]
    if missing:
        pytest.skip("LOCAL_ASSET_NOT_PROVISIONED_IN_THIS_CHECKOUT")


def _props(*, chat_template: str = "qwen3") -> dict[str, object]:
    """Build a sanitized llama.cpp property double."""
    return {
        "model_path": "/srv/models/qwen3.6-35b-a3b.gguf",
        "default_generation_settings": {
            "n_ctx": 32768,
            "temperature": 0.0,
            "top_p": 1.0,
        },
        "build_info": "llama.cpp provider-free test build",
        "total_slots": 1,
        "chat_template": chat_template,
        "gguf_byte_identity": "NOT_AVAILABLE",
    }


def _authorization(
    *,
    thinking_off: bool = True,
    campaign_id: str = "campaign",
    artifact_root: str = "workspace/evaluations/d5-4-live-qualification",
) -> d5.D5Authorization:
    """Build an external-style authorization for injected readiness tests."""
    props = _props()
    defaults = props["default_generation_settings"]
    assert isinstance(defaults, dict)
    return d5.D5Authorization(
        implementation_checkpoint="synthetic-checkpoint",
        authorization_id="auth-test-001",
        campaign_id=campaign_id,
        project_config_fingerprint_sha256=PROJECT_CONFIG.fingerprint_sha256,
        endpoint_identity={
            "model_catalog": [d5.EXPECTED_MODEL],
            "model_path_basename": "qwen3.6-35b-a3b.gguf",
            "model_path_fingerprint_sha256": d4.sha256_text("/srv/models/qwen3.6-35b-a3b.gguf"),
            "context_size": 32768,
            "build_info": "llama.cpp provider-free test build",
            "total_slots": 1,
            "chat_template_sha256": d4.sha256_text("qwen3"),
            "runtime_defaults_sha256": d5._sha256_json(defaults),
            "structured_output_contract": "json_schema",
            "gguf_byte_identity": "NOT_AVAILABLE",
        },
        minimum_context_size=16384,
        runtime_defaults_sha256=d5._sha256_json(defaults),
        thinking_off=thinking_off,
        artifact_root=artifact_root,
    )


def _a10_authorization(*, campaign_id: str, artifact_root: str) -> d5.D5Authorization:
    """Build a provider-free authorization pinned to the frozen A10 population."""
    authorization = _authorization(campaign_id=campaign_id, artifact_root=artifact_root)
    return replace(
        authorization,
        sdk_max_retries=0,
        planner_population=d5.A10_SEM_53_POPULATION,
        planner_population_benchmark_sha256=d5.A10_SEM_53_BENCHMARK_SHA256,
        planner_population_source_inventory_sha256=d5.A10_SEM_53_SOURCE_INVENTORY_SHA256,
    )


def _authorization_payload() -> dict[str, object]:
    """Build the smallest JSON-shaped authorization payload for parser tests."""
    return {
        "implementation_checkpoint": "synthetic-checkpoint",
        "authorization_id": "auth-test-001",
        "campaign_id": "campaign",
        "project_config_fingerprint_sha256": PROJECT_CONFIG.fingerprint_sha256,
        "thinking_off": True,
        "thinking_control_options": d5._thinking_control_options(),
        "thinking_control_options_sha256": d5.THINKING_CONTROL_OPTIONS_SHA256,
    }


def _ready(*, live: bool = False) -> d5.D5OperationalReadiness:
    """Build already-qualified readiness without endpoint activity."""
    projection = d5.D5ReadinessProjection(
        model_catalog=(d5.EXPECTED_MODEL,),
        model_path_basename="qwen3.6-35b-a3b.gguf",
        model_path_fingerprint_sha256="a" * 64,
        context_size=32768,
        build_info="test build",
        total_slots=1,
        chat_template_sha256=d4.sha256_text("qwen3"),
        runtime_defaults_sha256="b" * 64,
        thinking_off=True,
        structured_output_contract="json_schema",
    )
    return d5.D5OperationalReadiness(
        projection=projection,
        endpoint_calls=("/v1/models", "/props"),
        live=live,
    )


def _paths(root: Path, name: str = "campaign") -> d5.EvidencePaths:
    """Build one fresh evidence namespace."""
    return d5.EvidencePaths(root / "evidence", name)


def _provenance() -> dict[str, object]:
    """Return bounded synthetic provenance for campaign-unit tests."""
    return {
        "implementation_checkpoint": "synthetic-checkpoint",
        "accepted_d5_engine_checkpoint": d5.D5_ENGINE_CHECKPOINT,
        "accepted_d5_design_checkpoint": d5.D5_DESIGN_CHECKPOINT,
    }


def test_authorization_requires_explicit_strict_thinking_control() -> None:
    """Missing or malformed external control fields fail before endpoint use."""
    cases: list[tuple[str, dict[str, object]]] = []
    for field in (
        "thinking_off",
        "thinking_control_options",
        "thinking_control_options_sha256",
    ):
        payload = _authorization_payload()
        payload.pop(field)
        cases.append((f"missing_{field}", payload))

    malformed = _authorization_payload()
    malformed["thinking_off"] = "false"
    cases.append(("string_false", malformed))
    malformed = _authorization_payload()
    malformed["thinking_off"] = None
    cases.append(("null_thinking_off", malformed))
    malformed = _authorization_payload()
    malformed["thinking_control_options_sha256"] = "0" * 64
    cases.append(("wrong_digest", malformed))
    malformed = _authorization_payload()
    malformed["thinking_control_options"] = {"chat_template_kwargs": {"enable_thinking": True}}
    cases.append(("changed_value", malformed))
    malformed = _authorization_payload()
    malformed["thinking_control_options"] = {
        "chat_template_kwargs": {"enable_thinking": False},
        "unexpected": True,
    }
    cases.append(("extra_option", malformed))

    for name, payload in cases:
        calls: list[str] = []
        with pytest.raises(d5.D5StaticPreflightError):
            authorization = d5.D5Authorization.from_mapping(payload)
            d5.prepare_readiness(
                authorization=authorization,
                project_config=PROJECT_CONFIG,
                api_key_loader=lambda: "secret-token",
                endpoint_get=lambda url, token, calls=calls: calls.append(url),
                static_preflight={"status": "PASS"},
            )
        assert calls == [], name


class _StructuredOutputRejectingAdapter:
    """Fail on the first measured generation without a retry."""

    logical_call_count = 0
    _call_started: Callable[[dict[str, object]], None] | None = None

    def bind_call_started(self, callback: Callable[[dict[str, object]], None]) -> None:
        """Expose the first measured logical call to campaign custody."""
        self._call_started = callback

    async def execute_turn(
        self,
        case: dict[str, object],
        expected: dict[str, object],
    ) -> object:
        del case, expected
        self.logical_call_count = 1
        if self._call_started is not None:
            self._call_started(
                {
                    "event": "logical_call_started",
                    "index": 1,
                    "generation_role": "planner",
                    "provider": d5.EXPECTED_PROVIDER,
                    "model": d5.EXPECTED_MODEL,
                }
            )
        raise d5.D5StructuredOutputRejected("response_format rejected")


class _WrongSemanticAdapter:
    """Return parsed but scientifically invalid output for every turn."""

    logical_call_count = 0
    _call_started: Callable[[dict[str, object]], None] | None = None

    def bind_call_started(self, callback: Callable[[dict[str, object]], None]) -> None:
        """Expose the canonical first-generation boundary to custody."""
        self._call_started = callback

    async def execute_turn(
        self,
        case: dict[str, object],
        expected: dict[str, object],
    ) -> dict[str, object]:
        del case, expected
        self.logical_call_count += 1
        if self._call_started is not None:
            self._call_started(
                {
                    "event": "logical_call_started",
                    "index": self.logical_call_count,
                    "generation_role": "planner",
                    "provider": d5.EXPECTED_PROVIDER,
                    "model": d5.EXPECTED_MODEL,
                }
            )
        return {
            "canonical_before": {},
            "canonical_after": {},
            "persisted": True,
            "rendered": True,
            "verifier": {"status": "PASS", "requirements": []},
        }


def test_population_and_decoder_policy_are_frozen() -> None:
    """The harness exposes exactly the accepted population and wire controls."""
    assert d5.FROZEN_TURN_IDS == (
        "D4-C01:C01",
        "D4-L01:T1",
        "D4-L01:T2",
        "D4-L01:T3",
        "D4-L01:T4",
        "D4-L02:T1",
        "D4-L02:T2",
        "D4-L03:C01",
        "D4-L04:C01",
    )
    assert d5.DECODER_POLICY["planner"] == {
        "temperature": 0.0,
        "max_output_tokens": None,
    }
    assert d5.DECODER_POLICY["all_roles"] == {
        "top_p": "ABSENT",
        "top_k": "ABSENT",
        "seed": "ABSENT",
        "max_tokens": "ABSENT",
        "max_completion_tokens": "ABSENT",
        "model_substitution": "FORBIDDEN",
    }


class _ProviderFreePlannerPopulationAdapter:
    """Simulate canonical planner observations without provider activity."""

    logical_call_count = 0

    def __init__(
        self,
        *,
        observation_status: str = "SCHEMA_VALID_WIRE_CAPTURED",
        calls_per_case: int = 1,
    ) -> None:
        self.observation_status = observation_status
        self.calls_per_case = calls_per_case
        self._call_started: Callable[[dict[str, object]], None] | None = None
        self._call_completed: Callable[[dict[str, object]], None] | None = None
        self._physical_attempt: Callable[[int], None] | None = None
        self._model_io: Callable[[dict[str, object]], None] | None = None
        self._trace_events: list[dict[str, object]] = []
        self._active_turn: str | None = None

    def bind_call_started(self, callback: Callable[[dict[str, object]], None]) -> None:
        self._call_started = callback

    def bind_call_completed(self, callback: Callable[[dict[str, object]], None]) -> None:
        self._call_completed = callback

    def bind_physical_attempt(self, callback: Callable[[int], None]) -> None:
        self._physical_attempt = callback

    def bind_model_io(self, callback: Callable[[dict[str, object]], None]) -> None:
        self._model_io = callback

    def set_active_turn(self, turn_id: str) -> None:
        self._active_turn = turn_id

    def consume_planner_trace_events(self) -> tuple[dict[str, object], ...]:
        events = tuple(self._trace_events)
        self._trace_events.clear()
        return events

    @property
    def observes_physical_attempts(self) -> bool:
        return True

    async def execute_planner_case(self, case: dict[str, object]) -> dict[str, object]:
        for attempt in range(1, self.calls_per_case + 1):
            self.logical_call_count += 1
            index = self.logical_call_count
            if self._call_started is not None:
                self._call_started(
                    {
                        "event": "logical_call_started",
                        "index": index,
                        "generation_role": "planner",
                        "provider": d5.EXPECTED_PROVIDER,
                        "model": d5.EXPECTED_MODEL,
                    }
                )
            if self._physical_attempt is not None:
                self._physical_attempt(index)
            if self._model_io is not None:
                self._model_io(
                    {
                        "event": "physical_request",
                        "logical_call_index": index,
                        "role": "planner",
                        "model": d5.EXPECTED_MODEL,
                        "physical_attempt": 1,
                        "request_sha256": "a" * 64,
                        "response_sha256": "b" * 64,
                    }
                )
            is_success = self.observation_status == "SCHEMA_VALID_WIRE_CAPTURED"
            if is_success:
                self._trace_events.append(
                    {
                        "event": "PLANNER_GENERATION_PASS",
                        "attempt": attempt,
                        "response_schema": "_PlannerWirePlan",
                        "validated_response": {},
                    }
                )
            if self._call_completed is not None:
                self._call_completed(
                    {
                        "event": "logical_call_completed",
                        "index": index,
                        "generation_role": "planner",
                        "provider": d5.EXPECTED_PROVIDER,
                        "model": d5.EXPECTED_MODEL,
                        "outcome": "success" if is_success else "failure",
                        "failure_category": None if is_success else "invalid_response",
                    }
                )
        return {
            "observation_status": self.observation_status,
            "schema_valid": self.observation_status == "SCHEMA_VALID_WIRE_CAPTURED",
            "source_asset_identity": {
                "asset_id": case["source_key"],
                "relative_path": case["source_path"],
                "path_basename": Path(str(case["source_path"])).name,
                "format": case["source_format"],
                "size_bytes": 1,
                "sha256": case["source_sha256"],
            },
            "source_channel_count": 1,
            "numeric_sample_apis_invoked": False,
        }


def test_a10_population_is_authenticated_and_provider_free(tmp_path: Path) -> None:
    """The frozen 53 cases and source inventory are checked before campaign setup."""
    authorization = _a10_authorization(
        campaign_id="a10-population-preflight",
        artifact_root=str(tmp_path / "evidence"),
    )
    result = d5.provider_free_preflight(
        REPO_ROOT,
        authorization,
        _paths(tmp_path, authorization.campaign_id),
        static_checker=lambda repo, checked, paths: {"status": "PASS"},
        population=d5.A10_SEM_53_POPULATION,
    )
    assert result["population"]["turns"] == 53
    assert result["population"]["turn_ids"][8] == "A10-SEM-53:B01"
    assert result["logical_call_ceiling"] == 106
    assert result["physical_attempt_upper_bound"] == 106
    assert result["provider_calls"] == 0
    assert result["model_calls"] == 0

    with pytest.raises(d5.D5StaticPreflightError, match="zero SDK retries"):
        d5.provider_free_preflight(
            REPO_ROOT,
            replace(authorization, sdk_max_retries=1),
            _paths(tmp_path, "a10-population-nonzero-retry"),
            static_checker=lambda repo, checked, paths: {"status": "PASS"},
            population=d5.A10_SEM_53_POPULATION,
        )


def test_a10_campaign_uses_shared_runner_without_semantic_scoring(tmp_path: Path) -> None:
    """The canonical runner records all cases while leaving semantic grading open."""
    campaign_id = "a10-observation-campaign"
    authorization = _a10_authorization(
        campaign_id=campaign_id,
        artifact_root=str(tmp_path / "evidence"),
    )
    adapter = _ProviderFreePlannerPopulationAdapter()
    runner = d5.D5CampaignRunner(
        repo_root=REPO_ROOT,
        authorization=authorization,
        paths=_paths(tmp_path, campaign_id),
        readiness=_ready(),
        provenance={"population": d5.A10_SEM_53_POPULATION},
    )
    result = asyncio.run(
        runner.run(
            adapter,
            mode="planner_only",
            population=d5.A10_SEM_53_POPULATION,
        )
    )
    assert result["decision"] == "PASS", (
        result["attribution"],
        result["rows"],
        result.get("terminal", {}).get("reason"),
        runner.paths.journal.read_text(encoding="utf-8"),
    )
    assert result["attribution"] == "OBSERVATION_COLLECTION"
    assert result["completed_turns"] == 53
    assert result["logical_generation_calls"] == 53
    assert result["physical_generation_attempts"] == 53
    assert result["terminal"]["scientific_terminal"] is None
    state = json.loads(
        _paths(tmp_path, authorization.campaign_id).state.read_text(encoding="utf-8")
    )
    assert state["physical_attempt_upper_bound"] == 106
    assert all(row["semantic_status"] == "NOT_ESTABLISHED" for row in result["rows"])
    b01 = next(row for row in result["rows"] if row["case_id"] == "B01")
    assert b01["diagnostic_case"] is True
    assert b01["first_divergence"] == "NONE"


@pytest.mark.parametrize("valid", [True, False])
@pytest.mark.parametrize("smoke_mode", (*d5.H1_SMOKE_MODES, *d5.SPECIALIST_SMOKE_ROLES))
def test_h1_operational_smoke_is_single_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, valid: bool, smoke_mode: str
) -> None:
    """Exercise H1 smoke through existing custody and SDK with local HTTP doubles."""
    from openai import _base_client

    monkeypatch.setattr(_base_client, "get_platform", lambda: "Linux")
    paths = _paths(tmp_path, "h1-smoke")
    role = d5.SPECIALIST_SMOKE_ROLES.get(smoke_mode)
    if role is not None:
        from wellplot.agent.code_mode.canonical_workers import CanonicalReportWorker
        from wellplot.agent.code_mode.planner import SemanticPlanner
        from wellplot.agent.code_mode.typed_section_worker import CanonicalSectionWorker

        async def forbidden(*args: object, **kwargs: object) -> None:
            pytest.fail("specialist smoke reached production planning or compilation")

        monkeypatch.setattr(SemanticPlanner, "plan", forbidden)
        monkeypatch.setattr(CanonicalReportWorker, "compile", forbidden)
        monkeypatch.setattr(CanonicalSectionWorker, "compile", forbidden)
        (fixture,) = (
            row
            for row in json.loads((REPO_ROOT / d5.SPECIALIST_SMOKE_FIXTURES).read_text())
            if row["role"] == role
        )
        fixture_sha = d5._sha256_json(fixture)
        prompt, user = d5._specialist_observation_input(REPO_ROOT, fixture)
        input_sha = d5._sha256_json((prompt, user))
        model = d5._specialist_smoke_model(role)
        fixture_id = fixture["id"]
        ledger = d5.D5SmokeCallLedger(mode=d5.SMOKE_PLANNER_KIND, specialist_role=role + "_worker")
        for wrong in {"planner", "report_worker", "section_worker"} - {role + "_worker"}:
            with pytest.raises(d5.D5CallCapExceeded):
                ledger.record_canonical_call_started(1, wrong)
        ledger.record_canonical_call_started(1, role + "_worker")
        with pytest.raises(d5.D5CallCapExceeded):
            ledger.record_canonical_call_started(2, role + "_worker")
        ledger.physical_attempt(1)
        with pytest.raises(d5.D5CallCapExceeded):
            ledger.physical_attempt(1)
    else:
        fixture, fixture_sha, population, _ = d5._OBSERVATION_SMOKE_PROFILES[smoke_mode]
        _, _, _, prompt, model = d5._h1_contract(population)
        input_sha = d4.sha256_text(prompt)
        fixture_id = fixture["turn_id"]
    is_s03 = smoke_mode == d5.S03_SMOKE_MODE
    is_h1b = smoke_mode == d5.H1B_SMOKE_MODE
    if is_s03 or role is not None:
        monkeypatch.setattr(
            d5, "_load_planner_population", lambda *_: pytest.fail("smoke loaded measured panel")
        )
    request_text = fixture["request"]
    authority = replace(
        _authorization(campaign_id=paths.campaign_id, artifact_root=str(paths.root)),
        planner_smoke_mode=smoke_mode,
        planner_smoke_case_id=fixture_id,
        planner_smoke_request_sha256=d4.sha256_text(request_text),
        planner_smoke_benchmark_sha256=input_sha,
        planner_smoke_source_inventory_sha256=fixture_sha,
        planner_smoke_harness_sha256=d5._sha256_file(Path(d5.__file__)),
        planner_smoke_wire_schema_sha256=d5._sha256_json(model.model_json_schema()),
        planner_smoke_sdk_max_retries=0,
        sdk_max_retries=0,
        expected_worktree_porcelain=d5.H1_EXPECTED_WORKTREE_PORCELAIN,
    )
    monkeypatch.setattr(d5, "_git_porcelain_raw", lambda _: d5.H1_EXPECTED_WORKTREE_PORCELAIN)
    requests = []
    clients = []

    async def respond(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        content = (
            {"outcomes": [{"disposition": "requested", "statement": "Display Gamma Ray"}]}
            if valid
            else {"outcomes": []}
        )
        if is_h1b or is_s03:
            content = {
                "tasks": [
                    {
                        "ref": "A",
                        "worker": "section",
                        "scope": "Thermal Panel",
                        "disposition": "requested",
                        "outcome": "Display temperature.",
                    }
                ]
                if valid
                else []
            }
            if is_s03 and valid:
                content["tasks"][0].update(
                    intent="informational",
                    worker="report",
                    scope=None,
                    outcome="Identify the current report title.",
                )
        if role is not None:
            decision = (
                {"title": "Alpine Check"}
                if role == "report"
                else {
                    "action": "add_binding",
                    "target": {"handle": "track-1"},
                    "binding": {"semantic_id": "flow", "channel": "FLOW"},
                }
            )
            content = {"decision": decision, "rationale": "Mock first response."} if valid else {}
        return httpx.Response(
            200,
            request=request,
            json={
                "choices": [
                    {
                        "message": {"role": "assistant", "content": json.dumps(content)},
                        "finish_reason": "stop",
                    }
                ],
            },
        )

    def client_factory(observer: d5._PhysicalAttemptObserver) -> httpx.AsyncClient:
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(respond),
            event_hooks={
                "request": [observer.on_request],
                "response": [observer.on_response],
            },
        )
        clients.append(client)
        return client

    create_adapter = d5.create_live_adapter

    def create_mock_adapter(**kwargs: object) -> d5._ObservedLiveAdapter:
        adapter = create_adapter(**kwargs, http_client_factory=client_factory)
        (backend,) = adapter.inner.call_source.backends
        backend.delegate.client._platform = "Linux"
        return adapter

    monkeypatch.setattr(
        d5,
        "create_live_adapter",
        create_mock_adapter,
    )
    with pytest.raises(d5.D5StaticPreflightError, match="fixture drifted"):
        d5._planner_smoke_case(REPO_ROOT, replace(authority, planner_smoke_request_sha256="0" * 64))
    result = d5.execute_live_planner_smoke(
        repo_root=REPO_ROOT,
        authorization=authority,
        artifact_root=paths.root,
        endpoint_get=lambda url, _token: (
            {"data": [{"id": d5.EXPECTED_MODEL}]}
            if url == PROJECT_CONFIG.model_catalog_url
            else _props()
        ),
        api_key_loader=lambda: "test-only-token",
        static_checker=lambda *_args: {"status": "PASS"},
    )
    assert result["status"] == ("SMOKE_PASS" if valid else "SMOKE_CONTRACT_FAIL")
    terminal = result["terminal"]
    assert terminal["logical_generation_calls"] == terminal["physical_generation_attempts"] == 1
    assert terminal["correction_generation_requests"] == 0
    assert terminal["transport_retries"] == 0
    assert not terminal["scientific_population_loaded"]
    assert terminal["first_pass_schema_valid"] is valid
    assert len(requests) == 1
    assert clients[0].is_closed
    payload = requests[0]
    assert payload["temperature"] == 0
    assert payload["max_tokens"] == 4096
    assert payload["messages"][0]["content"] == prompt
    if role is not None:
        assert payload["messages"][1]["content"] == user
        assert terminal["logical_planner_invocations"] == 0
        state = json.loads(paths.state.read_text())
        assert state["observation_role"] == role + "_worker"
    else:
        expected_prompts = {
            d5.H1_SMOKE_MODE: "ebc9aa1d1a01967e6088a6ec5b403192fa274fc9f19bba026ddf734f4035c013",
            d5.H1B_SMOKE_MODE: "6cb230f71729199521b52dd2d602553aad58f8c9827a3ec4209b17cdda9499bd",
            d5.S03_SMOKE_MODE: "807797c9e776c47cd980e7423686c0bec5e4b8dd194a50b8b2d9c4e9218fadca",
        }
        assert d4.sha256_text(payload["messages"][0]["content"]) == expected_prompts[smoke_mode]
    assert request_text in payload["messages"][1]["content"]
    assert payload["response_format"]["json_schema"]["schema"] == (model.model_json_schema())
    assert "WIRE_TO_CANONICAL_ENTER" not in paths.stage_trace.read_text()
    state = json.loads(paths.state.read_text())
    assert not any(state["downstream_stage_calls"].values())
    summary = json.loads(paths.summary.read_text())
    assert summary["terminal_sha256"] == d5._sha256_file(paths.terminal)
    for path in (paths.state, paths.journal, paths.model_io):
        key = {
            paths.state: "state_sha256",
            paths.journal: "journal_sha256",
            paths.model_io: "model_io_sha256",
        }[path]
        assert terminal[key] == d5._sha256_file(path)
    for relative, digest in terminal["observability_artifacts"].items():
        assert d5._sha256_file(paths.root / relative) == digest
    wire_io = [json.loads(line) for line in paths.planner_wire_diagnostics.read_text().splitlines()]
    assert sum("request_body_base64" in entry for entry in wire_io) == 1
    assert sum("response_body_base64" in entry for entry in wire_io) == 1


@pytest.mark.parametrize("valid", [True, False])
def test_response_agent_smoke_uses_role_bound_d5_custody(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, valid: bool
) -> None:
    """Capture one response-agent smoke response without loading the panel."""
    from openai import _base_client

    from wellplot.agent.code_mode.canonical_workers import CanonicalReportWorker
    from wellplot.agent.code_mode.planner import SemanticPlanner
    from wellplot.agent.code_mode.typed_section_worker import CanonicalSectionWorker

    monkeypatch.setattr(_base_client, "get_platform", lambda: "Linux")
    fixture = json.loads(
        (REPO_ROOT / d5.RESPONSE_AGENT_SMOKE_FIXTURE_PATH).read_text(encoding="utf-8")
    )
    system, user = d5._response_agent_observation_input(
        REPO_ROOT, fixture, allow_smoke_fixture=True
    )
    schema = d4.ResponseAgentObservation.model_json_schema()
    paths = _paths(tmp_path, "response-agent-smoke")
    authority = replace(
        _authorization(campaign_id=paths.campaign_id, artifact_root=str(paths.root)),
        sdk_max_retries=0,
        planner_smoke_mode=d5.RESPONSE_AGENT_SMOKE_MODE,
        planner_smoke_case_id=fixture["id"],
        planner_smoke_request_sha256=d4.sha256_text(fixture["request"]),
        planner_smoke_benchmark_sha256=d5._sha256_json((system, user)),
        planner_smoke_source_inventory_sha256=d5._sha256_json(fixture),
        planner_smoke_harness_sha256=d5._sha256_file(Path(d5.__file__)),
        planner_smoke_wire_schema_sha256=d5._sha256_json(schema),
        planner_smoke_sdk_max_retries=0,
        expected_worktree_porcelain=d5.H1_EXPECTED_WORKTREE_PORCELAIN,
    )
    with pytest.raises(d5.D5StaticPreflightError, match="authority or fixture drifted"):
        d5._planner_smoke_case(
            REPO_ROOT,
            replace(authority, planner_smoke_benchmark_sha256="0" * 64),
        )
    monkeypatch.setattr(
        d5,
        "_git",
        lambda _root, *_args: authority.implementation_checkpoint,
    )
    monkeypatch.setattr(
        d5,
        "_git_porcelain_raw",
        lambda _root: d5.H1_EXPECTED_WORKTREE_PORCELAIN,
    )
    monkeypatch.setattr(
        d5,
        "_inspect_openai_sdk",
        lambda: (d5.EXPECTED_OPENAI_VERSION, 0),
    )
    monkeypatch.setattr(d5, "_run_static_attestation", lambda _root: {"status": "PASS"})
    static = d5._default_smoke_static_checks(
        REPO_ROOT,
        authority,
        paths,
        expected_worktree_porcelain=d5.H1_EXPECTED_WORKTREE_PORCELAIN,
        expected_schema_sha256=d5._sha256_json(schema),
        mode=d5.RESPONSE_AGENT_SMOKE_MODE,
        expected_sdk_max_retries=0,
    )
    assert static["mode"] == d5.RESPONSE_AGENT_SMOKE_MODE
    assert static["smoke_schema_sha256"] == d5._sha256_json(schema)
    with pytest.raises(d5.D5StaticPreflightError, match="schema fingerprint drifted"):
        d5._default_smoke_static_checks(
            REPO_ROOT,
            authority,
            paths,
            expected_worktree_porcelain=d5.H1_EXPECTED_WORKTREE_PORCELAIN,
            expected_schema_sha256="0" * 64,
            mode=d5.RESPONSE_AGENT_SMOKE_MODE,
            expected_sdk_max_retries=0,
        )

    ledger = d5.D5SmokeCallLedger(
        mode=d5.SMOKE_PLANNER_KIND,
        specialist_role="response_agent",
    )
    for forbidden_role in ("planner", "report_worker", "section_worker"):
        with pytest.raises(d5.D5CallCapExceeded):
            ledger.record_canonical_call_started(1, forbidden_role)
    ledger.record_canonical_call_started(1, "response_agent")
    with pytest.raises(d5.D5CallCapExceeded):
        ledger.record_canonical_call_started(2, "response_agent")
    ledger.physical_attempt(1)
    with pytest.raises(d5.D5CallCapExceeded, match="forbids transport retries"):
        ledger.physical_attempt(1)

    async def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("response-agent smoke reached planner, worker, or publication path")

    monkeypatch.setattr(SemanticPlanner, "plan", forbidden)
    monkeypatch.setattr(CanonicalReportWorker, "compile", forbidden)
    monkeypatch.setattr(CanonicalSectionWorker, "compile", forbidden)
    monkeypatch.setattr(CanonicalReportWorker, "observe_first_response", forbidden)
    monkeypatch.setattr(CanonicalSectionWorker, "observe_first_response", forbidden)
    monkeypatch.setattr(d4.D4CampaignAdapter, "execute_turn", forbidden)
    monkeypatch.setattr(
        d5,
        "_load_planner_population",
        lambda *_args: pytest.fail("response-agent smoke loaded a measured population"),
    )
    requests: list[dict[str, Any]] = []
    request_bodies: list[bytes] = []
    clients: list[httpx.AsyncClient] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        request_bodies.append(request.content)
        requests.append(json.loads(request.content))
        content = (
            {
                "response": (
                    "The North Ridge title was privately verified but not published. "
                    "The saved report title remains Mesa Draft."
                )
            }
            if valid
            else {"response": "  "}
        )
        return httpx.Response(
            200,
            request=request,
            json={
                "choices": [
                    {
                        "message": {"role": "assistant", "content": json.dumps(content)},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 50, "completion_tokens": 17, "total_tokens": 67},
            },
        )

    def client_factory(observer: d5._PhysicalAttemptObserver) -> httpx.AsyncClient:
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(respond),
            event_hooks={"request": [observer.on_request], "response": [observer.on_response]},
        )
        clients.append(client)
        return client

    create_adapter = d5.create_live_adapter

    def create_mock_adapter(**kwargs: object) -> d5._ObservedLiveAdapter:
        adapter = create_adapter(**kwargs, http_client_factory=client_factory)
        (backend,) = adapter.inner.call_source.backends
        assert backend.response_observation is True
        backend.delegate.client._platform = "Linux"
        return adapter

    monkeypatch.setattr(d5, "create_live_adapter", create_mock_adapter)
    result = d5.execute_live_planner_smoke(
        repo_root=REPO_ROOT,
        authorization=authority,
        artifact_root=paths.root,
        endpoint_get=lambda url, _token: (
            {"data": [{"id": d5.EXPECTED_MODEL}]}
            if url == PROJECT_CONFIG.model_catalog_url
            else _props()
        ),
        api_key_loader=lambda: "provider-free-test-token",
        static_checker=lambda *_args: {"status": "PASS"},
    )

    assert result["status"] == ("SMOKE_PASS" if valid else "SMOKE_CONTRACT_FAIL")
    terminal = result["terminal"]
    assert terminal["logical_generation_calls"] == 1
    assert terminal["physical_generation_attempts"] == 1
    assert terminal["logical_calls_by_role"] == {"response_agent": 1}
    assert terminal["logical_planner_invocations"] == 0
    assert terminal["correction_generation_requests"] == 0
    assert terminal["transport_retries"] == 0
    assert terminal["scientific_population_loaded"] is False
    assert terminal["first_pass_schema_valid"] is valid
    assert len(requests) == len(request_bodies) == 1
    assert clients[0].is_closed
    state = json.loads(paths.state.read_text(encoding="utf-8"))
    assert state["observation_role"] == "response_agent"
    assert state["planner_entrypoint"] is None
    assert not any(state["downstream_stage_calls"].values())
    payload = requests[0]
    assert payload["temperature"] == 0
    assert payload["max_tokens"] == 4096
    assert payload["chat_template_kwargs"] == {"enable_thinking": False}
    assert payload["messages"] == [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    assert payload["response_format"]["json_schema"]["schema"] == schema
    assert "private_candidate_verified" in payload["messages"][1]["content"]
    assert "grading" not in payload["messages"][1]["content"].lower()
    assert "CR01" not in payload["messages"][1]["content"]
    assert "RESPONSE_AGENT_GENERATION_PASS" not in paths.stage_trace.read_text()
    assert "RESPONSE_AGENT_GENERATION_ENTER" in paths.stage_trace.read_text()
    assert d5.verify_smoke_observability(paths)["terminal_sha256"] == d5._sha256_file(
        paths.terminal
    )
    assert len(request_bodies) == 1
    if valid:
        assert hashlib.sha256(request_bodies[0]).hexdigest() == (
            "04d5eebc858897b7ba411c050e222ff94c830ff5065f181d1d425ce8816b8a81"
        )


@pytest.mark.parametrize("population", (d5.H1_POPULATION, d5.H1B_POPULATION, d5.S03_POPULATION))
def test_h1_planner_fails_closed_without_observation_callback(
    population: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Success without a callback must stop, and tampered inputs must never generate."""
    from types import SimpleNamespace

    from wellplot.agent.code_mode.planner import SemanticPlanner
    from wellplot.capabilities import create_builtin_registry

    is_h1b = population == d5.H1B_POPULATION
    is_s03 = population == d5.S03_POPULATION
    _, _, _, _, expected_model = d5._h1_contract(population)

    class Backend:
        calls = 0

        async def generate_structured(
            self, request: object, *, response_model: type[BaseModel]
        ) -> SimpleNamespace:
            self.calls += 1
            assert response_model is expected_model
            if is_h1b or is_s03:
                task = {
                    "ref": "A",
                    "worker": "report",
                    "scope": None,
                    "disposition": "requested",
                    "outcome": "Fixture",
                }
                if is_s03:
                    task["intent"] = "authoring"
                return SimpleNamespace(value=response_model.model_validate({"tasks": [task]}))
            return SimpleNamespace(
                value=response_model.model_validate(
                    {
                        "outcomes": [{"disposition": "requested", "statement": "Fixture"}],
                    }
                )
            )

    backend = Backend()
    planner = SemanticPlanner(backend=backend, registry=create_builtin_registry())
    cases = d5._load_planner_population(REPO_ROOT, population)
    case = cases[1 if is_h1b else 3]
    options = {
        "mode": "revise",
        "timeout_seconds": 5,
        "temperature": 0,
        "max_output_tokens": 4096,
    }
    for rejected in [] if is_s03 else cases[1:3] if is_h1b else [case]:
        with pytest.raises(d5.PlannerSemanticFailure) as failure:
            asyncio.run(planner.plan(request=rejected["request"], **options))
        assert failure.value.code == "request_compilation_coverage_failure"
    for request, fixture in (
        (case["request"], {**case, "context": {}}),
        (case["request"] + " ", case),
        ("Plot physical GR. Then split the GR curve fill at baseline 0.", case),
    ):
        with pytest.raises(d5.PlannerSemanticFailure):
            asyncio.run(planner.plan(request=request, _h1_case=fixture, **options))
    assert backend.calls == 0
    with pytest.raises(d5._H1ObservationComplete):
        asyncio.run(planner.plan(request=case["request"], _h1_case=case, **options))
    assert backend.calls == 1
    if is_h1b:
        from wellplot.agent.code_mode import planner as planner_module
        from wellplot.agent.code_mode.obligations import RequestCompilationStatus

        actual = planner_module.compile_request_contract(case["request"])
        assert actual.diagnostic_codes == ("supported_request_coverage_failure",)
        monkeypatch.setattr(
            planner_module,
            "compile_request_contract",
            lambda _: actual.model_copy(
                update={"status": RequestCompilationStatus.NO_SUPPORTED_SEMANTICS}
            ),
        )
        with pytest.raises(d5.PlannerSemanticFailure):
            asyncio.run(planner.plan(request=case["request"], _h1_case=case, **options))
        from wellplot.agent.code_mode.obligations import compile_request_contract

        dependent_set = compile_request_contract(
            "Plot physical GR. Then split the GR curve fill at baseline 0."
        ).requirements
        assert dependent_set.dependencies
        dependency = actual.requirements.model_copy(
            update={
                "dependencies": dependent_set.dependencies,
            }
        )
        monkeypatch.setattr(
            planner_module,
            "compile_request_contract",
            lambda _: actual.model_copy(update={"requirements": dependency}),
        )
        with pytest.raises(d5.PlannerSemanticFailure):
            asyncio.run(planner.plan(request=case["request"], _h1_case=case, **options))
        assert backend.calls == 1


def test_h1b_task_refs_and_scopes_are_not_wildcards() -> None:
    """Check the non-executable graph contract without assuming list order."""
    a = {
        "ref": "A",
        "worker": "section",
        "scope": "Panel",
        "disposition": "requested",
        "outcome": "Plot",
    }
    b = {**a, "ref": "B", "outcome": "Shade", "depends_on": ["A"]}
    model = d5._H1BObservationResponse
    assert model.model_validate({"tasks": [b, a]}).tasks[0].depends_on == ("A",)
    for tasks in (
        [a, a],
        [b],
        [b, {**a, "depends_on": ["B"]}],
        [{**a, "scope": None}],
        [{**a, "worker": "report"}],
        [{**a, "depends_on": ["A"]}],
        [a, {**b, "depends_on": ["A", "A"]}],
    ):
        with pytest.raises(ValueError):
            model.model_validate({"tasks": tasks})


def test_first_pass_authority_pins_panel_and_request_controls(tmp_path: Path) -> None:
    """Validate authorized ordered subsets and forbid wider live admission."""
    authorization = _a10_authorization(
        campaign_id="a10-first-pass-preflight",
        artifact_root=str(tmp_path / "evidence"),
    )
    authorization = replace(authorization, planner_first_pass_max_output_tokens=4096)
    preflight = d5.provider_free_preflight(
        REPO_ROOT,
        authorization,
        _paths(tmp_path, authorization.campaign_id),
        static_checker=lambda repo, checked, paths: {"status": "PASS"},
        population=d5.A10_SEM_53_POPULATION,
    )
    assert preflight["population"]["turn_ids"] == list(d5.A10_FIRST_PASS_TURN_IDS)
    assert preflight["logical_call_ceiling"] == preflight["physical_attempt_upper_bound"] == 10
    assert preflight["role_logical_call_limits"] == {
        "planner": 1,
        "report_worker": 0,
        "section_worker": 0,
    }
    assert preflight["static"]["planner_first_pass_max_output_tokens"] == 4096

    b01 = ("A10-SEM-53:B01",)
    remaining_nine = tuple(
        turn_id for turn_id in d5.A10_FIRST_PASS_TURN_IDS if turn_id != "A10-SEM-53:B01"
    )
    for selected, expected_ceiling in ((b01, 1), (remaining_nine, 9)):
        subset_authority = replace(
            authorization,
            planner_first_pass_turn_ids=selected,
            campaign_id=f"a10-first-pass-preflight-{expected_ceiling}",
        )
        subset_preflight = d5.provider_free_preflight(
            REPO_ROOT,
            subset_authority,
            _paths(tmp_path, subset_authority.campaign_id),
            static_checker=lambda repo, checked, paths: {"status": "PASS"},
            population=d5.A10_SEM_53_POPULATION,
            turn_ids=selected,
        )
        assert subset_preflight["population"]["turn_ids"] == list(selected)
        assert subset_preflight["population"]["turns"] == expected_ceiling
        assert subset_preflight["logical_call_ceiling"] == expected_ceiling
        assert subset_preflight["physical_attempt_upper_bound"] == expected_ceiling

        adapter = _ProviderFreePlannerPopulationAdapter()
        adapter.planner_first_pass_max_output_tokens = 4096
        runner = d5.D5CampaignRunner(
            repo_root=REPO_ROOT,
            authorization=subset_authority,
            paths=_paths(tmp_path, subset_authority.campaign_id),
            readiness=_ready(),
            provenance={"population": d5.A10_SEM_53_POPULATION},
        )
        result = asyncio.run(
            runner.run(
                adapter,
                mode="planner_only",
                population=d5.A10_SEM_53_POPULATION,
                turn_ids=selected,
            )
        )
        state = json.loads(
            _paths(tmp_path, subset_authority.campaign_id).state.read_text(encoding="utf-8")
        )
        assert tuple(row["turn_id"] for row in result["rows"]) == selected
        assert result["logical_generation_calls"] == expected_ceiling
        assert result["physical_generation_attempts"] == expected_ceiling
        assert state["logical_call_ceiling"] == expected_ceiling
        assert state["physical_attempt_upper_bound"] == expected_ceiling

    ledger = d5.D5LogicalCallLedger(
        max_logical_calls=10, max_physical_attempts=10, planner_first_pass=True
    )
    ledger.begin_turn(d5.A10_FIRST_PASS_TURN_IDS[0])
    first_call = ledger.reserve("planner")
    ledger.physical_attempt(first_call)
    with pytest.raises(d5.D5CallCapExceeded, match="SDK retries"):
        ledger.physical_attempt(first_call)
    with pytest.raises(d5.D5CallCapExceeded, match="planner logical call limit 1"):
        ledger.reserve("planner")
    with pytest.raises(d5.D5CallCapExceeded, match="section_worker logical call limit 0"):
        ledger.reserve("section_worker")

    for overrides in (
        {"planner_first_pass_max_output_tokens": "4096"},
        {"sdk_max_retries": 1},
        {"planner_population": ""},
    ):
        with pytest.raises(d5.D5StaticPreflightError, match="first-pass authority"):
            replace(authorization, **overrides)

    with pytest.raises(d5.D5StaticPreflightError, match="turn selection"):
        d5.execute_live_campaign(
            repo_root=REPO_ROOT,
            authorization=authorization,
            artifact_root=tmp_path / "evidence",
            population=d5.A10_SEM_53_POPULATION,
            mode="planner_only",
            turn_ids=("A10-SEM-53:A02",),
            api_key_loader=lambda: pytest.fail("credential access before selection rejection"),
        )

    b01_authority = replace(
        authorization,
        planner_first_pass_turn_ids=("A10-SEM-53:B01",),
    )
    with pytest.raises(d5.D5StaticPreflightError, match="turn selection"):
        d5.provider_free_preflight(
            REPO_ROOT,
            b01_authority,
            _paths(tmp_path, "a10-first-pass-unauthorized-preflight"),
            static_checker=lambda repo, checked, paths: {"status": "PASS"},
            population=d5.A10_SEM_53_POPULATION,
            turn_ids=("A10-SEM-53:A01",),
        )
    unauthorized_runner = d5.D5CampaignRunner(
        repo_root=REPO_ROOT,
        authorization=b01_authority,
        paths=_paths(tmp_path, "a10-first-pass-unauthorized-runner"),
        readiness=_ready(),
        provenance={"population": d5.A10_SEM_53_POPULATION},
    )
    unauthorized_adapter = _ProviderFreePlannerPopulationAdapter()
    unauthorized_adapter.planner_first_pass_max_output_tokens = 4096
    with pytest.raises(d5.D5StaticPreflightError, match="turn selection"):
        asyncio.run(
            unauthorized_runner.run(
                unauthorized_adapter,
                mode="planner_only",
                population=d5.A10_SEM_53_POPULATION,
                turn_ids=("A10-SEM-53:A01",),
            )
        )
    assert unauthorized_adapter.logical_call_count == 0


@pytest.mark.parametrize("interrupt", [False, True])
@pytest.mark.parametrize("population", (d5.A10_SEM_53_POPULATION, *d5.H1_POPULATIONS))
def test_first_pass_campaign_captures_one_response_per_case(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, interrupt: bool, population: str
) -> None:
    """Exercise SDK serialization, local validation and actual custody through the runner."""
    from openai import _base_client

    monkeypatch.setattr(_base_client, "get_platform", lambda: "Linux")
    authorization = replace(
        _a10_authorization(
            campaign_id="a10-first-pass-transport",
            artifact_root=str(tmp_path / "evidence"),
        ),
        planner_first_pass_max_output_tokens=4096,
    )
    is_h1b = population == d5.H1B_POPULATION
    is_s03 = population == d5.S03_POPULATION
    is_specialist = population == d5.SPECIALIST_POPULATION
    is_h1 = population in d5.H1_POPULATIONS
    if is_h1:
        _, digest, expected_ids, prompt, response_model = d5._h1_contract(population)
        accepted_prompt = (
            "6cb230f71729199521b52dd2d602553aad58f8c9827a3ec4209b17cdda9499bd"
            if is_h1b
            else "ebc9aa1d1a01967e6088a6ec5b403192fa274fc9f19bba026ddf734f4035c013"
        )
        if is_s03:
            accepted_prompt = "807797c9e776c47cd980e7423686c0bec5e4b8dd194a50b8b2d9c4e9218fadca"
        if is_specialist:
            accepted_prompt = prompt
            authorization = replace(
                authorization,
                planner_smoke_harness_sha256=d5._sha256_file(Path(d5.__file__)),
            )
        if population == d5.REASONING_MODE_POPULATION:
            accepted_prompt = d5.REASONING_MODE_PROMPT_BUNDLE_SHA256
            authorization = replace(
                authorization,
                planner_smoke_harness_sha256=d5._sha256_file(Path(d5.__file__)),
            )
        authorization = replace(
            authorization,
            planner_population=population,
            planner_population_benchmark_sha256=digest,
            planner_population_source_inventory_sha256=digest,
            planner_population_system_prompt_sha256=accepted_prompt,
            planner_first_pass_turn_ids=expected_ids,
            planner_smoke_wire_schema_sha256=d5._sha256_json(response_model.model_json_schema()),
        )
        for wrong in (
            "",
            "dc0f7ae0e431d1726241ad8a9df2a690091976cfb5c8551e3b615384dae55d1a",
            "0" * 64,
        ):
            with pytest.raises(d5.D5StaticPreflightError, match="system prompt authority"):
                replace(authorization, planner_population_system_prompt_sha256=wrong)
        with pytest.raises(d5.D5StaticPreflightError):
            d5._select_first_pass_turns(authorization, population, "planner_only", ("H04",))
    if is_specialist:
        from wellplot.agent.code_mode.canonical_workers import CanonicalReportWorker
        from wellplot.agent.code_mode.planner import SemanticPlanner
        from wellplot.agent.code_mode.typed_section_worker import CanonicalSectionWorker

        async def forbidden(*args: object, **kwargs: object) -> None:
            pytest.fail("specialist observation reached production planning or lowering")

        monkeypatch.setattr(SemanticPlanner, "plan", forbidden)
        monkeypatch.setattr(CanonicalReportWorker, "compile", forbidden)
        monkeypatch.setattr(CanonicalSectionWorker, "compile", forbidden)
        monkeypatch.setattr(d5._ObservedLiveAdapter, "execute_turn", forbidden)
        with pytest.raises(d5.D5StaticPreflightError):
            replace(authorization, sdk_max_retries=1)
        ledger = d5.D5LogicalCallLedger(
            max_logical_calls=8,
            max_physical_attempts=8,
            planner_first_pass=True,
            specialist_first_pass=True,
        )
        ledger.begin_turn("W01")
        with pytest.raises(d5.D5CallCapExceeded):
            ledger.reserve("planner")
        with pytest.raises(d5.D5CallCapExceeded):
            ledger.reserve("section_worker")
        index = ledger.reserve("report_worker")
        with pytest.raises(d5.D5CallCapExceeded):
            ledger.reserve("report_worker")
        ledger.physical_attempt(index)
        with pytest.raises(d5.D5CallCapExceeded):
            ledger.physical_attempt(index)
    paths = _paths(tmp_path, authorization.campaign_id)
    full_count = (
        12
        if population == d5.REASONING_MODE_POPULATION
        else 6
        if is_s03
        else 8
        if is_h1b or is_specialist
        else 10
    )
    clients = []
    requests = []

    async def respond(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        requests.append(payload)
        if interrupt and len(requests) == 2:
            raise httpx.ReadTimeout("provider-free interruption", request=request)
        response = _planner_wire_payload()
        if is_h1:
            response = {"outcomes": [{"disposition": "requested", "statement": "Test fixture"}]}
        if is_h1b or is_s03:
            response = {
                "tasks": [
                    {
                        "ref": "A",
                        "worker": "report",
                        "scope": None,
                        "disposition": "requested",
                        "outcome": "Test fixture",
                    }
                ]
            }
            if is_s03:
                response["tasks"][0]["intent"] = "authoring"
        if is_specialist:
            response = {
                "decision": {"disposition": "unsupported", "explanation": "Test fixture."},
                "rationale": "Mock first response.",
            }
        if population == d5.REASONING_MODE_POPULATION:
            if "tasks" in payload["response_format"]["json_schema"]["schema"]["properties"]:
                response = {
                    "tasks": [
                        {
                            "ref": "A",
                            "worker": "section",
                            "scope": "synthetic",
                            "disposition": "requested",
                            "outcome": "Mock observation task.",
                            "intent": "informational",
                        }
                    ]
                }
            else:
                response = {
                    "decision": {
                        "disposition": "clarification",
                        "explanation": "Mock section observation.",
                    },
                    "rationale": "Mock first response.",
                }
        if len(requests) == 1:
            response = {"version": "wellplot.semantic-plan.v2", "summary": "Invalid fixture."}
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"role": "assistant", "content": json.dumps(response)},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
            request=request,
        )

    def client_factory(observer: d5._PhysicalAttemptObserver) -> httpx.AsyncClient:
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(respond),
            event_hooks={"request": [observer.on_request], "response": [observer.on_response]},
        )
        clients.append(client)
        return client

    def source_context(_repo: Path, case: dict[str, Any]) -> dict[str, Any]:
        return {
            "document_summary": {},
            "source_summary": {"sources": []},
            "source_asset_identity": {"asset_id": case["source_key"]},
            "source_channel_count": 1,
            "numeric_sample_apis_invoked": False,
        }

    create_adapter = d5.create_live_adapter

    def create_mock_adapter(**kwargs: object) -> d5._ObservedLiveAdapter:
        adapter = create_adapter(**kwargs, http_client_factory=client_factory)
        (backend,) = adapter.inner.call_source.backends
        backend.delegate.client._platform = "Linux"
        return adapter

    monkeypatch.setattr(
        d5,
        "create_live_adapter",
        create_mock_adapter,
    )
    monkeypatch.setattr(d5, "_build_planner_smoke_inputs", source_context)
    try:
        result = d5.execute_live_campaign(
            repo_root=REPO_ROOT,
            authorization=authorization,
            artifact_root=paths.root,
            endpoint_get=lambda url, token: (
                {"data": [{"id": d5.EXPECTED_MODEL}]}
                if url == PROJECT_CONFIG.model_catalog_url
                else _props()
            ),
            api_key_loader=lambda: "provider-free-test-token",
            static_checker=lambda repo, auth, paths: {"status": "PASS"},
            population=population,
            mode="planner_only",
        )
    finally:
        for client in clients:
            asyncio.run(client.aclose())

    assert len(requests) == (2 if interrupt else full_count)
    assert (
        result["logical_generation_calls"]
        == result["physical_generation_attempts"]
        == len(requests)
    )
    assert all(payload["max_tokens"] == 4096 for payload in requests)
    assert all("max_completion_tokens" not in payload for payload in requests)
    if population == d5.REASONING_MODE_POPULATION:
        rendered_pairs = [
            d5._reasoning_mode_observation_input(REPO_ROOT, case)
            for case in d5._load_planner_population(REPO_ROOT, population)
        ]
        assert len(requests) <= len(rendered_pairs)
        for expected_pair, payload in zip(rendered_pairs[: len(requests)], requests, strict=True):
            assert [message["content"] for message in payload["messages"]] == list(expected_pair)
            assert "required_action" not in payload["messages"][1]["content"]
    else:
        assert all(
            "required_action" not in payload["messages"][1]["content"]
            if is_specialist
            else payload["messages"][1]["content"].startswith("AVAILABLE SOURCE INVENTORIES:\n")
            if is_s03
            else (
                payload["messages"][1]["content"].startswith("USER REQUEST:\n")
                and ("\n\nINSPECTED CONTEXT:\n" if is_h1 else "\n\nPERMITTED CAPABILITIES:\n")
                in payload["messages"][1]["content"]
            )
            for payload in requests
        )
    assert all(
        "Schema correction context:" not in payload["messages"][1]["content"]
        for payload in requests
    )
    rows = result["rows"]
    assert rows[0]["observation_status"] == "MODEL_STRUCTURAL_FAILURE"
    assert all(row["correction_usage"]["native_correction"] == 0 for row in rows)
    assert all(row["authoring_status"] == "NOT_REACHED" for row in rows)
    expected_ids = d5._h1_contract(population)[2] if is_h1 else d5.A10_FIRST_PASS_TURN_IDS
    assert [row["turn_id"] for row in rows] == list(expected_ids[: len(rows)])
    if interrupt:
        assert result["decision"] == "INCONCLUSIVE"
        assert result["attribution"] == "PROVIDER_OR_TRANSPORT_RUNTIME"
        assert len(rows) == 1
    else:
        assert result["decision"] == "PASS"
        assert len(rows) == full_count
        assert all(row["schema_valid"] for row in rows[1:])
        if is_specialist:
            from wellplot.agent.code_mode.canonical_workers import (
                ReportSpecialistObservation,
                SectionSpecialistObservation,
            )

            cases = d5._load_planner_population(REPO_ROOT, population)
            for payload, case in zip(requests, cases, strict=True):
                system, user = d5._specialist_observation_input(REPO_ROOT, case)
                assert payload["messages"] == [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ]
                expected_model = (
                    ReportSpecialistObservation
                    if case["role"] == "report"
                    else SectionSpecialistObservation
                )
                assert payload["response_format"]["json_schema"]["schema"] == (
                    expected_model.model_json_schema()
                )
                assert payload["temperature"] == 0
                assert payload["chat_template_kwargs"] == {"enable_thinking": False}
            wire = [json.loads(line) for line in paths.planner_wire.read_text().splitlines()]
            assert [row["generation_role"] for row in wire] == (
                ["report_worker"] * 2 + ["section_worker"] * 5
            )
        elif is_h1b or is_s03:
            cases = d5._load_planner_population(REPO_ROOT, population)
            compiler_events = {
                event["turn_id"]: event["result"]
                for line in paths.stage_trace.read_text().splitlines()
                if (event := json.loads(line))["event"] == "REQUEST_COMPILATION_PASS"
            }
            for payload, case, row in zip(requests, cases, rows, strict=True):
                system, user = payload["messages"]
                assert d4.sha256_text(system["content"]) == accepted_prompt
                assert system["content"] == prompt
                if is_s03:
                    source, document, dialogue, workflow, assignment = user["content"].split("\n\n")
                    context = case["context"]
                    assert json.loads(source.split("\n", 1)[1]) == context["sources"]
                    assert json.loads(document.split("\n", 1)[1]) == (
                        AuthoringDocumentSpec.model_validate(context["document"]).model_dump(
                            mode="json"
                        )
                    )
                    assert json.loads(dialogue.split("\n", 1)[1]) == context["dialogue"]
                    assert json.loads(workflow.split("\n", 1)[1]) == context["workflow"]
                    assert assignment == (
                        f"CURRENT REQUEST:\n{case['request']}\n"
                        "ASSIGNMENT:\nPropose scientific objectives only."
                    )
                    assert d5._sha256_json(response_model.model_json_schema()) == (
                        "8fe2dffed215069f2ec28672c218db45b405efa059b3c5aacf2356b515d582c0"
                    )
                else:
                    assert user["content"] == (
                        "USER REQUEST:\n"
                        + case["request"]
                        + "\n\nINSPECTED CONTEXT:\n"
                        + json.dumps(
                            case["context"],
                            sort_keys=True,
                            separators=(",", ":"),
                            ensure_ascii=False,
                        )
                    )
                assert (
                    payload["response_format"]["json_schema"]["schema"]
                    == response_model.model_json_schema()
                )
                assert payload["temperature"] == 0
                assert payload["chat_template_kwargs"] == {"enable_thinking": False}
                assert row["compiler_status"] == case["compiler_status"]
                compilation = compiler_events[case["turn_id"]]
                assert compilation["status"] == case["compiler_status"]
                assert compilation["requirements"]["dependencies"] == []
                assert compilation["diagnostic_codes"] == (
                    ["supported_request_coverage_failure"]
                    if case["turn_id"] in {"P02", "P03"}
                    else []
                )
        elif population == d5.REASONING_MODE_POPULATION:
            cases = d5._load_planner_population(REPO_ROOT, population)
            for payload, case, row in zip(requests, cases, rows, strict=True):
                expected_system, expected_user = d5._reasoning_mode_observation_input(
                    REPO_ROOT, case
                )
                assert payload["messages"] == [
                    {"role": "system", "content": expected_system},
                    {"role": "user", "content": expected_user},
                ]
                expected_response_model = (
                    d5._S03ObservationResponse
                    if case["role"] == "planner"
                    else d5._specialist_smoke_model("section")
                )
                assert payload["response_format"]["json_schema"]["schema"] == (
                    expected_response_model.model_json_schema()
                )
                assert payload["temperature"] == 0
                assert payload["chat_template_kwargs"] == {
                    "enable_thinking": case["condition"] == "thinking_enabled"
                }
                assert row["compiler_status"] == case["compiler_status"]
        elif is_h1:
            # Sealed H1-R1 HTTP JSON, canonicalized with only system content blanked.
            original_payloads = (
                "042aa662d4e31bdfadb1671ab17b7da539580fb6c21efea2db008008e73fec1a",
                "c0ff4178ca5285e76d79ee2952b95d49546c2b8236dcb578fe577a10460cad20",
                "b4fd277a054c71ff8400635ec34a1294243a698027d36e3c7e8286d56089770c",
                "813e01a6fa8968a90bd4ef1ba739e73cff0180b2bc9f1fff1e304a57df633ce0",
                "1f6e06df4a84b7d592bdc0d131115d8312b07b753cc9c017280135aea51ecbfa",
                "3415b811c63b6fee2c880754f783cc0cc8daa5dcb2870cfb1d44dbf3f7f9f496",
                "ef283f5679e607fa99a435f2edabdf69be0329b7e1b791b46f8e81366f0f43a1",
                "3060f0f3f89d5d33e34dc3ca68278cdbd12b84df92d1edef1c8a6560c0d471b4",
                "db8c69b7264707f23ec2d234653ae455d29767ef8614a0e48ebcdfc04281d2b1",
                "b3e1205d6e99be9ddc3c62046edeaaf59beb5abb4fc1693b8432d0032aca96af",
            )
            for payload, expected in zip(requests, original_payloads, strict=True):
                system, user = payload["messages"]
                assert d4.sha256_text(system["content"]) == accepted_prompt
                assert len(system["content"].encode()) == 3481
                normalized = {**payload, "messages": [{**system, "content": ""}, user]}
                assert d5._sha256_json(normalized) == expected
            contexts = [
                json.loads(payload["messages"][1]["content"].split("INSPECTED CONTEXT:\n")[1])
                for payload in requests
            ]
            assert contexts[7]["sources"][0]["inventory_complete"]
            assert len(contexts[7]["sources"][0]["channels"]) == 4
            assert contexts[8]["equally_eligible_sources"] == ["Survey A", "Survey B"]
            assert contexts[8]["source_preference"] is None
            assert len(contexts[8]["sources"]) == 2
            assert [
                row["turn_id"] for row in rows if row["compiler_status"] == "COVERAGE_FAILURE"
            ] == [
                "H04",
                "H05",
                "H07",
            ]
            assert all(payload["temperature"] == 0 for payload in requests)
            assert all(
                payload["response_format"]["json_schema"]["schema"]
                == d5._H1ObservationResponse.model_json_schema()
                for payload in requests
            )
            trace_rows = [json.loads(line) for line in paths.stage_trace.read_text().splitlines()]
            assert [
                row["turn_id"]
                for row in trace_rows
                if row["event"] == "REQUEST_COMPILATION_PASS"
                and row["result"]["status"] == "COVERAGE_FAILURE"
            ] == ["H04", "H05", "H07"]
    failure_event = "SPECIALIST_GENERATION_FAIL" if is_specialist else "PLANNER_GENERATION_FAIL"
    assert failure_event in paths.stage_trace.read_text(encoding="utf-8")
    assert "WIRE_TO_CANONICAL_ENTER" not in paths.stage_trace.read_text(encoding="utf-8")
    model_io = [json.loads(line) for line in paths.model_io.read_text().splitlines()]
    if is_specialist:
        journal = [json.loads(line) for line in paths.journal.read_text().splitlines()]
        assert [
            row["generation_role"] for row in journal if row["event"] == "logical_call_started"
        ] == (
            ["report_worker"] * 2 if interrupt else ["report_worker"] * 3 + ["section_worker"] * 5
        )
    initial_failure = next(
        event
        for event in model_io
        if event["event"] == "logical_call_result" and event["logical_call_index"] == 1
    )
    assert initial_failure["response_reason"] == "schema_validation"
    assert initial_failure["validation_shape"]["issues"]
    assert sum("request_body_base64" in event for event in model_io) == len(requests)
    assert sum("response_body_base64" in event for event in model_io) == (
        1 if interrupt else full_count
    )
    assert d5.verify_custody_artifacts(paths) == result["custody_digests"]


@pytest.mark.parametrize("outcome", ["complete", "invalid_first", "interrupted"])
def test_response_agent_campaign_uses_canonical_d5_observation_boundary(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, outcome: str
) -> None:
    """Capture truthful response-agent calls and prove no authoring path runs."""
    from openai import _base_client

    from wellplot.agent.code_mode.canonical_workers import (
        CanonicalReportWorker,
    )
    from wellplot.agent.code_mode.typed_section_worker import CanonicalSectionWorker

    monkeypatch.setattr(_base_client, "get_platform", lambda: "Linux")
    artifact_root = tmp_path / "response-agent-evidence"
    manual, _ = d5._response_agent_observation_input(
        REPO_ROOT,
        d5._load_planner_population(REPO_ROOT, d5.RESPONSE_AGENT_POPULATION)[0],
    )
    response_model = d4.ResponseAgentObservation
    authorization = replace(
        _authorization(
            campaign_id="response-agent-provider-free",
            artifact_root=str(artifact_root),
        ),
        sdk_max_retries=0,
        planner_population=d5.RESPONSE_AGENT_POPULATION,
        planner_population_benchmark_sha256=d5.RESPONSE_AGENT_PANEL_SHA256,
        planner_population_source_inventory_sha256=d5.RESPONSE_AGENT_PANEL_SHA256,
        planner_population_system_prompt_sha256=hashlib.sha256(manual.encode("utf-8")).hexdigest(),
        planner_first_pass_max_output_tokens=4096,
        planner_first_pass_turn_ids=d5.RESPONSE_AGENT_TURN_IDS,
        planner_smoke_wire_schema_sha256=d5._sha256_json(response_model.model_json_schema()),
        planner_smoke_harness_sha256=d5._sha256_file(Path(d5.__file__)),
    )
    with pytest.raises(d5.D5StaticPreflightError, match="system prompt authority"):
        replace(authorization, planner_population_system_prompt_sha256="0" * 64)
    with pytest.raises(d5.D5StaticPreflightError, match="frozen observation authority"):
        replace(
            authorization,
            planner_first_pass_turn_ids=("CR02", "CR01", *d5.RESPONSE_AGENT_TURN_IDS[2:]),
        )
    with pytest.raises(d5.D5StaticPreflightError, match="frozen observation authority"):
        replace(authorization, planner_smoke_wire_schema_sha256="0" * 64)
    with pytest.raises(d5.D5StaticPreflightError, match="invalid A10 first-pass authority"):
        replace(authorization, sdk_max_retries=1)
    preflight = d5.provider_free_preflight(
        REPO_ROOT,
        authorization,
        d5.EvidencePaths(artifact_root, authorization.campaign_id),
        static_checker=lambda repo, auth, evidence_paths: {"status": "PASS"},
        population=d5.RESPONSE_AGENT_POPULATION,
        turn_ids=d5.RESPONSE_AGENT_TURN_IDS,
    )
    assert preflight["population"]["turn_ids"] == list(d5.RESPONSE_AGENT_TURN_IDS)
    assert preflight["logical_call_ceiling"] == 6
    assert preflight["physical_attempt_upper_bound"] == 6
    assert preflight["role_logical_call_limits"] == {
        "planner": 0,
        "report_worker": 0,
        "section_worker": 0,
        "response_agent": 1,
    }
    assert preflight["model_calls"] == 0
    with pytest.raises(ValidationError):
        response_model.model_validate({"response": "  "})
    with pytest.raises(ValidationError):
        response_model.model_validate({"response": "answer", "status": "saved"})
    role_ledger = d5.D5LogicalCallLedger(
        max_logical_calls=6,
        max_physical_attempts=6,
        planner_first_pass=True,
        response_agent_first_pass=True,
    )
    role_ledger.begin_turn("CR01")
    for forbidden_role in ("planner", "report_worker", "section_worker"):
        with pytest.raises(d5.D5CallCapExceeded):
            role_ledger.reserve(forbidden_role)
    role_call = role_ledger.reserve("response_agent")
    with pytest.raises(d5.D5CallCapExceeded):
        role_ledger.reserve("response_agent")
    role_ledger.physical_attempt(role_call)
    with pytest.raises(d5.D5CallCapExceeded):
        role_ledger.physical_attempt(role_call)

    async def forbidden(*args: object, **kwargs: object) -> None:
        pytest.fail("response-agent observation reached planner or authoring execution")

    monkeypatch.setattr(SemanticPlanner, "plan", forbidden)
    monkeypatch.setattr(CanonicalReportWorker, "compile", forbidden)
    monkeypatch.setattr(CanonicalSectionWorker, "compile", forbidden)
    monkeypatch.setattr(CanonicalReportWorker, "observe_first_response", forbidden)
    monkeypatch.setattr(CanonicalSectionWorker, "observe_first_response", forbidden)
    monkeypatch.setattr(d4.D4CampaignAdapter, "execute_turn", forbidden)

    requests: list[dict[str, Any]] = []
    request_bodies: list[bytes] = []
    clients: list[httpx.AsyncClient] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        request_bodies.append(request.content)
        payload = json.loads(request.content)
        requests.append(payload)
        if outcome == "interrupted" and len(requests) == 2:
            raise httpx.ReadTimeout("provider-free interruption", request=request)
        content: dict[str, str] = {"response": "The saved report title is Mesa Review."}
        if outcome == "invalid_first" and len(requests) == 1:
            content = {"unexpected": "invalid response"}
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"role": "assistant", "content": json.dumps(content)},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 7, "total_tokens": 19},
            },
            request=request,
        )

    def client_factory(observer: d5._PhysicalAttemptObserver) -> httpx.AsyncClient:
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(respond),
            event_hooks={"request": [observer.on_request], "response": [observer.on_response]},
        )
        clients.append(client)
        return client

    create_adapter = d5.create_live_adapter

    def mock_adapter(**kwargs: object) -> d5._ObservedLiveAdapter:
        adapter = create_adapter(**kwargs, http_client_factory=client_factory)
        (backend,) = adapter.inner.call_source.backends
        backend.delegate.client._platform = "Linux"
        return adapter

    monkeypatch.setattr(d5, "create_live_adapter", mock_adapter)
    paths = d5.EvidencePaths(artifact_root, authorization.campaign_id)
    try:
        result = d5.execute_live_campaign(
            repo_root=REPO_ROOT,
            authorization=authorization,
            artifact_root=artifact_root,
            endpoint_get=lambda url, token: (
                {"data": [{"id": d5.EXPECTED_MODEL}]}
                if url == PROJECT_CONFIG.model_catalog_url
                else _props()
            ),
            api_key_loader=lambda: "provider-free-test-token",
            static_checker=lambda repo, auth, evidence_paths: {"status": "PASS"},
            population=d5.RESPONSE_AGENT_POPULATION,
            mode="planner_only",
        )
    finally:
        for client in clients:
            asyncio.run(client.aclose())

    expected_calls = 2 if outcome == "interrupted" else 6
    assert len(requests) == expected_calls
    assert result["logical_generation_calls"] == expected_calls
    assert result["physical_generation_attempts"] == expected_calls
    assert result["terminal"]["logical_generation_calls"] == expected_calls
    assert result["terminal"]["physical_generation_attempts"] == expected_calls
    assert d5.verify_custody_artifacts(paths) == result["custody_digests"]
    assert all(payload["temperature"] == 0 for payload in requests)
    assert all(payload["max_tokens"] == 4096 for payload in requests)
    assert all("max_completion_tokens" not in payload for payload in requests)
    assert all(
        payload["chat_template_kwargs"] == {"enable_thinking": False} for payload in requests
    )
    cases = d5._load_planner_population(REPO_ROOT, d5.RESPONSE_AGENT_POPULATION)
    grading_rubric = (REPO_ROOT / d5.RESPONSE_AGENT_RUBRIC_PATH).read_text(encoding="utf-8")
    for payload, case in zip(requests, cases, strict=False):
        system, user = payload["messages"]
        expected_system, expected_user = d5._response_agent_observation_input(REPO_ROOT, case)
        assert system == {"role": "system", "content": expected_system}
        assert user == {"role": "user", "content": expected_user}
        assert grading_rubric not in user["content"]
        assert "At least 5/6" not in user["content"]
        schema = payload["response_format"]["json_schema"]
        assert schema["name"] == response_model.__name__
        assert schema["schema"] == response_model.model_json_schema()

    stage_trace = paths.stage_trace.read_text(encoding="utf-8")
    assert "PLANNER_CONTEXT" not in stage_trace
    assert "REQUEST_COMPILATION" not in stage_trace
    assert "WIRE_TO_CANONICAL" not in stage_trace
    assert "RESPONSE_AGENT_GENERATION_ENTER" in stage_trace
    assert "PLANNER_GENERATION_ENTER" not in stage_trace
    evidence = [json.loads(line) for line in paths.evidence.read_text().splitlines()]
    assert all(row["authoring_status"] == "NOT_REACHED" for row in evidence)
    journal = [json.loads(line) for line in paths.journal.read_text().splitlines()]
    assert {
        row["generation_role"] for row in journal if row["event"] == "logical_call_started"
    } == {"response_agent"}
    if outcome == "interrupted":
        assert result["decision"] == "INCONCLUSIVE"
        assert result["completed_turns"] == 1
        assert [row["turn_id"] for row in evidence] == ["CR01"]
    else:
        assert result["decision"] == "PASS"
        assert result["completed_turns"] == 6
        assert [row["turn_id"] for row in evidence] == list(d5.RESPONSE_AGENT_TURN_IDS)
        if outcome == "invalid_first":
            assert evidence[0]["observation_status"] == "MODEL_STRUCTURAL_FAILURE"
            assert evidence[0]["schema_valid"] is False
            assert all(row["correction_usage"]["native_correction"] == 0 for row in evidence)
            assert all(row["generation_role"] == "response_agent" for row in evidence[1:])
            io_rows = [json.loads(line) for line in paths.model_io.read_text().splitlines()]
            first_validation = next(
                row
                for row in io_rows
                if row.get("event") == "logical_call_result" and row.get("logical_call_index") == 1
            )
            assert first_validation["response_reason"] == "schema_validation"
            assert first_validation["validation_shape"]["issues"]
        else:
            assert all(row["schema_valid"] is True for row in evidence)
            assert all(row["generation_role"] == "response_agent" for row in evidence)
    if outcome == "complete":
        assert [hashlib.sha256(body).hexdigest() for body in request_bodies] == [
            "37326345487fb321a8f980b8090e2311c0dc435c9a90951b7c8ad605dfca15a0",
            "93b3351b5cd51106125e75a779daad275149ded6d003fbd975f5d2c25e85c60a",
            "98150428d59240dd7f0abeeb27189da61d07cb8ec9484d1d56d622a3f5063b35",
            "5a773fbae0f042fb2de13f2b65216a539aeeafd977f1a9763d61da433994b136",
            "92c6340cd829f78ef523040891a309d217c313964de4f0ff6ec4ed3451ee47db",
            "692888a18dfe199220e33cb7b37a7cfae063e554d00a2086b498c77f0896c91b",
        ]


def test_a10_invalid_after_correction_is_a_structural_observation(tmp_path: Path) -> None:
    """A final invalid response is measured without becoming infrastructure failure."""
    authorization = _a10_authorization(
        campaign_id="a10-structural-observation",
        artifact_root=str(tmp_path / "evidence"),
    )
    adapter = _ProviderFreePlannerPopulationAdapter(
        observation_status="MODEL_STRUCTURAL_FAILURE",
        calls_per_case=2,
    )
    runner = d5.D5CampaignRunner(
        repo_root=REPO_ROOT,
        authorization=authorization,
        paths=_paths(tmp_path, authorization.campaign_id),
        readiness=_ready(),
        provenance={"population": d5.A10_SEM_53_POPULATION},
    )
    result = asyncio.run(
        runner.run(
            adapter,
            mode="planner_only",
            population=d5.A10_SEM_53_POPULATION,
            turn_ids=("A10-SEM-53:A01",),
        )
    )
    row = result["rows"][0]
    assert result["decision"] == "PASS"
    assert row["observation_status"] == "MODEL_STRUCTURAL_FAILURE"
    assert row["correction_usage"]["native_correction"] == 1
    assert row["first_divergence"] == "PROVIDER_OR_STRUCTURED"
    assert result["terminal"]["planner_wire_sha256"]
    assert d5.verify_custody_artifacts(_paths(tmp_path, authorization.campaign_id))[
        "stage_trace_sha256"
    ]


def test_a10_infrastructure_interruption_reaches_campaign_terminal(tmp_path: Path) -> None:
    """A call-cap interruption stops the population and seals an inconclusive terminal."""
    authorization = _a10_authorization(
        campaign_id="a10-call-cap-interruption",
        artifact_root=str(tmp_path / "evidence"),
    )
    adapter = _ProviderFreePlannerPopulationAdapter()
    original_execute = adapter.execute_planner_case

    async def interrupt_after_first(case: dict[str, object]) -> dict[str, object]:
        if adapter.logical_call_count >= 1:
            raise d5.D5CallCapExceeded("test call cap")
        return await original_execute(case)

    adapter.execute_planner_case = interrupt_after_first  # type: ignore[method-assign]
    runner = d5.D5CampaignRunner(
        repo_root=REPO_ROOT,
        authorization=authorization,
        paths=_paths(tmp_path, authorization.campaign_id),
        readiness=_ready(),
        provenance={"population": d5.A10_SEM_53_POPULATION},
    )
    result = asyncio.run(
        runner.run(
            adapter,
            mode="planner_only",
            population=d5.A10_SEM_53_POPULATION,
            turn_ids=("A10-SEM-53:A01", "A10-SEM-53:A02"),
        )
    )
    assert result["decision"] == "INCONCLUSIVE"
    assert result["attribution"] == "CALL_CAP_EXCEEDED"
    assert result["completed_turns"] == 1
    assert len(result["rows"]) == 1


def test_d4_call_cap_exception_wins_over_prior_provider_failure(tmp_path: Path) -> None:
    """A terminating D4 call-cap error is not relabeled by older failures."""
    authorization = _a10_authorization(
        campaign_id="a10-d4-call-cap-attribution",
        artifact_root=str(tmp_path / "evidence"),
    )

    class Adapter:
        logical_call_count = 0
        observes_physical_attempts = False

        def bind_call_started(self, callback: Callable[[dict[str, Any]], None]) -> None:
            self._started = callback

        def bind_call_aborted(self, callback: Callable[[dict[str, Any]], None]) -> None:
            self._aborted = callback

        async def execute_planner_case(self, case: dict[str, object]) -> dict[str, object]:
            del case
            self.logical_call_count = 1
            self._started(
                {
                    "event": "logical_call_started",
                    "index": 1,
                    "generation_role": "planner",
                    "provider": d5.EXPECTED_PROVIDER,
                    "model": d5.EXPECTED_MODEL,
                }
            )
            self._aborted(
                {
                    "event": "logical_call_aborted",
                    "index": 1,
                    "generation_role": "planner",
                    "provider": d5.EXPECTED_PROVIDER,
                    "model": d5.EXPECTED_MODEL,
                    "exception_type": "StructuredResponseProviderError",
                    "exception_module": "wellplot.agent.providers.response_diagnostics",
                    "termination_kind": "provider_request_error",
                }
            )
            raise d4.CallCapExceeded("call 107")

    runner = d5.D5CampaignRunner(
        repo_root=REPO_ROOT,
        authorization=authorization,
        paths=_paths(tmp_path, authorization.campaign_id),
        readiness=_ready(),
        provenance=_provenance(),
    )
    result = asyncio.run(
        runner.run(
            Adapter(),
            mode="planner_only",
            population=d5.A10_SEM_53_POPULATION,
            turn_ids=("A10-SEM-53:A01",),
        )
    )

    assert result["decision"] == "INCONCLUSIVE"
    assert result["attribution"] == "CALL_CAP_EXCEEDED"


def test_a10_planner_observability_is_bound_and_tamper_evident(tmp_path: Path) -> None:
    """Planner evidence is required after sealing and corruption is rejected."""
    authorization = _a10_authorization(
        campaign_id="a10-observability-integrity",
        artifact_root=str(tmp_path / "evidence"),
    )
    paths = _paths(tmp_path, authorization.campaign_id)
    custody = d5.D5CampaignCustody.prepare(
        paths,
        authorization=authorization,
        provenance={"population": d5.A10_SEM_53_POPULATION},
        readiness=_ready().projection,
        mode="planner_only",
        logical_call_ceiling=2,
        physical_attempt_ceiling=2,
    )
    custody.record_call_started(
        {
            "event": "logical_call_started",
            "index": 1,
            "generation_role": "planner",
            "provider": d5.EXPECTED_PROVIDER,
            "model": d5.EXPECTED_MODEL,
        }
    )
    custody.record_call_completed(
        {
            "event": "logical_call_completed",
            "index": 1,
            "generation_role": "planner",
            "provider": d5.EXPECTED_PROVIDER,
            "model": d5.EXPECTED_MODEL,
            "outcome": "success",
        }
    )
    custody.finish("PASS", attribution="OBSERVATION_COLLECTION", rows=[])
    d5.verify_custody_artifacts(paths)
    assert paths.planner_wire.read_text(encoding="utf-8") == ""

    paths.planner_wire.write_text("corrupted\n", encoding="utf-8")
    with pytest.raises(d5.D5HarnessError, match="planner observability digest mismatch"):
        d5.verify_custody_artifacts(paths)
    paths.planner_wire.write_text("", encoding="utf-8")
    d5.verify_custody_artifacts(paths)
    paths.stage_trace.unlink()
    with pytest.raises(d5.D5HarnessError, match="planner observability artifact set is incomplete"):
        d5.verify_custody_artifacts(paths)


def test_observed_live_adapter_stops_at_the_canonical_wire_boundary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real observed adapter invokes SemanticPlanner and stops before lowering."""
    backend = _PlannerOnlyBackend(payload=_planner_wire_payload())
    adapter_ref: dict[str, d5._ObservedLiveAdapter] = {}

    def trace(event: dict[str, object]) -> None:
        adapter = adapter_ref["adapter"]
        adapter._trace_events.append(dict(event))
        if adapter._stop_after_wire and event.get("event") == "PLANNER_GENERATION_PASS":
            raise d5._PlannerOnlyWireCaptured

    planner = SemanticPlanner(
        backend=backend,
        registry=create_builtin_registry(),
        trace_callback=trace,
    )
    session = SimpleNamespace(
        compiler=SimpleNamespace(dependencies=SimpleNamespace(planner=planner)),
        config=SimpleNamespace(
            timeout_seconds=5.0,
            planner_temperature=0.0,
            max_output_tokens=None,
        ),
    )
    inner = SimpleNamespace(
        repo_root=REPO_ROOT,
        logical_call_count=0,
        session=SimpleNamespace(session=session),
        bind_call_started=lambda _callback: None,
        bind_call_completed=lambda _callback: None,
        bind_call_aborted=lambda _callback: None,
        bind_model_io=lambda _callback: None,
    )
    adapter = d5._ObservedLiveAdapter(inner, d5._PhysicalAttemptObserver())
    adapter_ref["adapter"] = adapter
    monkeypatch.setattr(
        d5,
        "_build_planner_smoke_inputs",
        lambda _repo_root, _case: {
            "document_summary": {},
            "source_summary": {"version": "test", "sources": []},
            "source_asset_identity": {"asset_id": "test-source", "sha256": "a" * 64},
            "source_channel_count": 3,
            "numeric_sample_apis_invoked": False,
        },
    )
    result = asyncio.run(
        adapter.execute_planner_case({"turn_id": "A10-SEM-53:A01", "request": "Plot Gamma Ray."})
    )
    assert result["observation_status"] == "SCHEMA_VALID_WIRE_CAPTURED"
    assert backend.response_models == [_PlannerWirePlan]
    events = adapter.consume_planner_trace_events()
    assert any(event["event"] == "PLANNER_GENERATION_PASS" for event in events)


def test_a10_request_compilation_rejection_is_not_model_generation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real planner compilation gate records zero-generation rejection evidence."""
    backend = _PlannerOnlyBackend(payload=_planner_wire_payload())
    adapter_ref: dict[str, d5._ObservedLiveAdapter] = {}

    def trace(event: dict[str, object]) -> None:
        adapter_ref["adapter"]._trace_events.append(dict(event))

    planner = SemanticPlanner(
        backend=backend,
        registry=create_builtin_registry(),
        trace_callback=trace,
    )
    session = SimpleNamespace(
        compiler=SimpleNamespace(dependencies=SimpleNamespace(planner=planner)),
        config=SimpleNamespace(
            timeout_seconds=5.0,
            planner_temperature=0.0,
            max_output_tokens=None,
        ),
    )
    inner = SimpleNamespace(
        repo_root=REPO_ROOT,
        logical_call_count=0,
        session=SimpleNamespace(session=session),
        bind_call_started=lambda _callback: None,
        bind_call_completed=lambda _callback: None,
        bind_call_aborted=lambda _callback: None,
        bind_model_io=lambda _callback: None,
    )
    adapter = d5._ObservedLiveAdapter(inner, d5._PhysicalAttemptObserver())
    adapter_ref["adapter"] = adapter
    monkeypatch.setattr(
        d5,
        "_build_planner_smoke_inputs",
        lambda _repo_root, _case: {
            "document_summary": {},
            "source_summary": {"version": "test", "sources": []},
            "source_asset_identity": {"asset_id": "test-source", "sha256": "a" * 64},
            "source_channel_count": 3,
            "numeric_sample_apis_invoked": False,
        },
    )
    monkeypatch.setattr(
        d5,
        "_load_a10_planner_population",
        lambda _repo_root: [
            {
                "case_id": "A01",
                "turn_id": "A10-SEM-53:A01",
                "request": "Add a reference track, but do not add a reference track.",
                "request_sha256": "a" * 64,
                "source_key": "approved_las",
                "source_path": "workspace/data/30-23a-3 8117_d.las",
                "source_format": "las",
                "source_sha256": "b" * 64,
                "benchmark_class": "synthetic",
                "benchmark_exposure": "P",
                "diagnostic_case": False,
            }
        ],
    )
    authorization = _a10_authorization(
        campaign_id="a10-request-compilation-rejection",
        artifact_root=str(tmp_path / "evidence"),
    )
    paths = _paths(tmp_path, authorization.campaign_id)
    runner = d5.D5CampaignRunner(
        repo_root=REPO_ROOT,
        authorization=authorization,
        paths=paths,
        readiness=_ready(),
        provenance={"population": d5.A10_SEM_53_POPULATION},
    )

    result = asyncio.run(
        runner.run(
            adapter,
            mode="planner_only",
            population=d5.A10_SEM_53_POPULATION,
            turn_ids=("A10-SEM-53:A01",),
        )
    )

    row = result["rows"][0]
    assert row["observation_status"] == "REQUEST_COMPILATION_REJECTION"
    assert row["request_compilation_code"] == "request_compilation_coverage_failure"
    assert row["schema_valid"] is None
    assert row["correction_usage"] == {"initial_generation": 0, "native_correction": 0}
    assert row["logical_generation_calls"] == 0
    assert row["physical_attempts"] == 0
    assert row["semantic_status"] == "NOT_ESTABLISHED"
    assert result["decision"] == "PASS"
    assert result["attribution"] == "OBSERVATION_COLLECTION"
    assert result["terminal"]["decision"] == "PASS"
    assert backend.requests == []
    trace_events = [
        json.loads(line) for line in paths.stage_trace.read_text(encoding="utf-8").splitlines()
    ]
    assert [event["event"] for event in trace_events] == [
        "REQUEST_COMPILATION_ENTER",
        "REQUEST_COMPILATION_PASS",
        "REQUEST_COMPILATION_FAIL",
    ]


def test_provider_free_preflight_is_network_free_and_fail_closed() -> None:
    """Static failure occurs before any readiness endpoint operation."""
    endpoint_calls: list[str] = []
    paths = _paths(REPO_ROOT / "tmp", "static-preflight")

    def failing_checker(
        repo_root: Path,
        authorization: d5.D5Authorization,
        artifact_paths: d5.EvidencePaths,
    ) -> dict[str, Any]:
        del repo_root, authorization, artifact_paths
        raise d5.D5StaticPreflightError("checkpoint mismatch")

    with pytest.raises(d5.D5StaticPreflightError, match="checkpoint mismatch"):
        d5.provider_free_preflight(
            REPO_ROOT,
            _authorization(),
            paths,
            static_checker=failing_checker,
        )

    def endpoint_get(url: str, token: str) -> object:
        del token
        endpoint_calls.append(url)
        return {}

    with pytest.raises(d5.D5ReadinessError, match="static_preflight_failed"):
        d5.prepare_readiness(
            authorization=_authorization(),
            project_config=PROJECT_CONFIG,
            api_key_loader=lambda: "secret-token",
            endpoint_get=endpoint_get,
            static_preflight={"status": "FAIL"},
        )
    assert endpoint_calls == []


def test_provider_free_preflight_exposes_d5i_contract_without_calls(tmp_path: Path) -> None:
    """Provider-free preflight publishes the D5-5I contract and zero-call proof."""
    result = d5.provider_free_preflight(
        REPO_ROOT,
        _authorization(campaign_id="preflight-contract"),
        _paths(tmp_path, "preflight-contract"),
        static_checker=lambda repo, authorization, paths: {"status": "PASS"},
    )
    assert result["status"] == "PASS"
    assert result["logical_call_ceiling"] == 45
    assert result["physical_attempt_upper_bound"] == 135
    assert result["role_logical_call_limits"] == {
        "planner": 2,
        "report_worker": 2,
        "section_worker": 4,
    }
    assert result["accepted_h_implementation_checkpoint"] == (
        d5.D5I_ACCEPTED_H_IMPLEMENTATION_CHECKPOINT
    )
    assert set(result["scientific_terminals"]) == d5.D5I_SCIENTIFIC_TERMINALS
    assert result["provider_calls"] == result["endpoint_calls"] == result["model_calls"] == 0


def test_project_config_fingerprint_mismatch_fails_before_static_boundary() -> None:
    """A stale authorization cannot reach endpoint or provider readiness."""
    checker_called = False

    def checker(
        repo_root: Path,
        authorization: d5.D5Authorization,
        artifact_paths: d5.EvidencePaths,
    ) -> dict[str, Any]:
        nonlocal checker_called
        del repo_root, authorization, artifact_paths
        checker_called = True
        return {"status": "PASS"}

    authorization = _authorization()
    authorization = replace(authorization, project_config_fingerprint_sha256="0" * 64)
    with pytest.raises(d5.D5StaticPreflightError, match="configuration fingerprint"):
        d5.provider_free_preflight(
            REPO_ROOT,
            authorization,
            _paths(REPO_ROOT / "tmp", "fingerprint-mismatch"),
            static_checker=checker,
        )
    assert checker_called is False


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("provider", "name", "other_provider"),
        ("provider", "model", "other-model"),
        ("provider", "timeout_seconds", 901),
        ("provider", "max_retries", 3),
        ("runtime", "concurrency", 2),
        ("runtime", "structured_output", "text"),
    ],
)
def test_project_runtime_drift_fails_before_endpoint_access(
    section: str, field: str, value: object
) -> None:
    """Every frozen runtime invariant fails before credential or endpoint activity."""
    section_config = getattr(PROJECT_CONFIG, section)
    drifted_section = section_config.model_copy(update={field: value})
    drifted_config = PROJECT_CONFIG.model_copy(update={section: drifted_section})
    endpoint_calls: list[str] = []

    with pytest.raises(d5.D5StaticPreflightError):
        d5.prepare_readiness(
            authorization=_authorization(),
            project_config=drifted_config,
            api_key_loader=lambda: "secret-token",
            endpoint_get=lambda url, token: endpoint_calls.append(url),
            static_preflight={"status": "PASS"},
        )
    assert endpoint_calls == []


def test_two_get_readiness_order_and_sanitized_projection() -> None:
    """Readiness performs exactly two ordered observations and no probe."""
    calls: list[tuple[str, str]] = []

    def endpoint_get(url: str, token: str) -> object:
        calls.append((url, token))
        if url == PROJECT_CONFIG.model_catalog_url:
            return {"data": [{"id": d5.EXPECTED_MODEL}]}
        return _props()

    result = d5.prepare_readiness(
        authorization=_authorization(),
        project_config=PROJECT_CONFIG,
        api_key_loader=lambda: "secret-token",
        endpoint_get=endpoint_get,
        static_preflight={"status": "PASS"},
    )
    assert [url for url, _ in calls] == [PROJECT_CONFIG.model_catalog_url, PROJECT_CONFIG.props_url]
    assert all(token == "secret-token" for _, token in calls)
    assert result.endpoint_calls == ("/v1/models", "/props")
    sanitized = json.dumps(result.projection.as_dict(), sort_keys=True)
    assert "secret-token" not in sanitized
    assert "/srv/models" not in sanitized
    projection = result.projection.as_dict()
    assert "chat_template" not in projection
    assert len(projection["chat_template_sha256"]) == 64
    assert result.provider_calls == result.model_calls == 0


def test_runtime_defaults_flat_and_observed_wrapper_share_independent_fingerprint() -> None:
    """The observed wrapper normalizes to the independently pinned accepted map."""
    fixture = json.loads(
        (REPO_ROOT / "tests/fixtures/cbl_runtime_defaults_diagnostic.json").read_text(
            encoding="utf-8"
        )
    )
    expected = "2e086e33a95c7d0b2077a1ffc7185fc47e261cec3ec4b23e637722892bc68b4e"
    assert fixture["accepted_canonical_sha256"] == expected
    assert (
        fixture["raw_sha256"] == "4210fedd54a82560ffbd96cc6dafd653aa6ef2ff00c4ad2f3eaf0f4b6e4fc159"
    )

    common_props = _props()
    for settings in (
        fixture["canonical_default_generation_settings"],
        fixture["raw_default_generation_settings"],
    ):
        payload = {**common_props, "default_generation_settings": settings}
        projected = d5._project_props(payload, "json_schema")
        assert projected["runtime_defaults_sha256"] == expected
        assert projected["context_size"] == 65536

    normalized = d5._normalize_runtime_defaults(fixture["raw_default_generation_settings"])
    assert normalized == fixture["canonical_default_generation_settings"]
    assert type(normalized["n_ctx"]) is int
    assert type(normalized["n_predict"]) is int
    assert type(normalized["temperature"]) is float
    assert type(normalized["top_k"]) is int
    assert type(normalized["top_p"]) is float


@pytest.mark.parametrize(
    "malformed",
    [
        {"n_ctx": 65536, "params": "not-an-object"},
        {"n_ctx": 65536, "params": {"n_ctx": 65536, "top_p": 0.95}},
        {"n_ctx": 65536, "params": {"params": {"top_p": 0.95}}},
    ],
)
def test_runtime_defaults_wrapper_rejects_malformed_or_colliding_fields(
    malformed: dict[str, object],
) -> None:
    """Malformed wrappers and ambiguous duplicate keys fail closed."""
    payload = {
        **_props(),
        "default_generation_settings": malformed,
    }
    with pytest.raises(d5.D5ReadinessError, match="endpoint_identity_mismatch"):
        d5._project_props(payload, "json_schema")


def test_runtime_defaults_pin_is_validated_before_credential_or_endpoint_access() -> None:
    """Malformed and inconsistent authorization pins fail before readiness I/O."""
    malformed_smoke003_pin = "2e086e33a95c7d0b2077a1ffc7185fc47e261cec4b23e637722892bc68b4e"
    assert len(malformed_smoke003_pin) == 61
    for invalid_pin in (malformed_smoke003_pin, "A" * 64):
        payload = _authorization_payload()
        payload["runtime_defaults_sha256"] = invalid_pin
        with pytest.raises(
            d5.D5StaticPreflightError,
            match="fingerprint must be 64 lowercase hex characters",
        ):
            d5.D5Authorization.from_mapping(payload)

    authorization = _authorization()
    with pytest.raises(d5.D5StaticPreflightError, match="fingerprints disagree"):
        replace(authorization, runtime_defaults_sha256="c" * 64)
    malformed_endpoint = dict(authorization.endpoint_identity)
    malformed_endpoint["runtime_defaults_sha256"] = None
    with pytest.raises(
        d5.D5StaticPreflightError,
        match="endpoint runtime-default fingerprint must be 64 lowercase hex characters",
    ):
        replace(authorization, endpoint_identity=malformed_endpoint)

    missing_pin = replace(authorization, runtime_defaults_sha256="")
    calls: list[str] = []
    with pytest.raises(
        d5.D5ReadinessError,
        match="runtime_defaults_authorization_invalid",
    ):
        d5.prepare_readiness(
            authorization=missing_pin,
            project_config=PROJECT_CONFIG,
            api_key_loader=lambda: calls.append("credential") or "synthetic-token",
            endpoint_get=lambda url, _token: calls.append(url),
            static_preflight={"status": "PASS"},
        )
    assert calls == []


@pytest.mark.parametrize(
    "mutation",
    ["value", "additional", "missing"],
)
def test_wrapped_runtime_parameter_drift_fails_after_two_gets(mutation: str) -> None:
    """Changed, added, or omitted parameters cannot match the pinned identity."""
    fixture = json.loads(
        (REPO_ROOT / "tests/fixtures/cbl_runtime_defaults_diagnostic.json").read_text(
            encoding="utf-8"
        )
    )
    expected = "2e086e33a95c7d0b2077a1ffc7185fc47e261cec3ec4b23e637722892bc68b4e"
    base = _authorization()
    endpoint_identity = dict(base.endpoint_identity)
    endpoint_identity.update(context_size=65536, runtime_defaults_sha256=expected)
    authorization = replace(
        base,
        minimum_context_size=65536,
        runtime_defaults_sha256=expected,
        endpoint_identity=endpoint_identity,
    )
    settings = json.loads(json.dumps(fixture["raw_default_generation_settings"]))
    if mutation == "value":
        settings["params"]["top_p"] = 0.9
    elif mutation == "additional":
        settings["params"]["top_k_extra"] = 21
    else:
        settings["params"].pop("top_k")
    props = {
        **_props(),
        "default_generation_settings": settings,
    }
    calls: list[str] = []

    def endpoint_get(url: str, _token: str) -> object:
        calls.append(url)
        if url == PROJECT_CONFIG.model_catalog_url:
            return {"data": [{"id": d5.EXPECTED_MODEL}]}
        return props

    with pytest.raises(d5.D5ReadinessError, match="runtime_defaults_mismatch") as raised:
        d5.prepare_readiness(
            authorization=authorization,
            project_config=PROJECT_CONFIG,
            api_key_loader=lambda: "synthetic-token",
            endpoint_get=endpoint_get,
            static_preflight={"status": "PASS"},
        )
    assert raised.value.endpoint_calls == 2
    assert calls == [PROJECT_CONFIG.model_catalog_url, PROJECT_CONFIG.props_url]


def test_chat_template_fingerprint_preserves_exact_utf8_bytes() -> None:
    """Whitespace changes in the returned template produce different hashes."""
    first = d5._project_props(_props(chat_template="qwen3\n"), "json_schema")
    second = d5._project_props(_props(chat_template="qwen3 "), "json_schema")

    assert first["chat_template_sha256"] == hashlib.sha256(b"qwen3\n").hexdigest()
    assert second["chat_template_sha256"] == hashlib.sha256(b"qwen3 ").hexdigest()
    assert first["chat_template_sha256"] != second["chat_template_sha256"]


def test_readiness_rejects_thinking_on_without_generation_probe() -> None:
    """Thinking-off is a runtime precondition, not a request-level probe."""
    calls: list[str] = []

    def endpoint_get(url: str, token: str) -> object:
        del token
        calls.append(url)
        if url == PROJECT_CONFIG.model_catalog_url:
            return {"data": [{"id": d5.EXPECTED_MODEL}]}
        return _props()

    with pytest.raises(d5.D5ReadinessError, match="thinking_off_not_established") as raised:
        d5.prepare_readiness(
            authorization=_authorization(thinking_off=False),
            project_config=PROJECT_CONFIG,
            api_key_loader=lambda: "secret-token",
            endpoint_get=endpoint_get,
            static_preflight={"status": "PASS"},
        )
    assert raised.value.endpoint_calls == 2
    assert calls == [PROJECT_CONFIG.model_catalog_url, PROJECT_CONFIG.props_url]


def test_credential_failure_is_retryable_before_endpoint_observation() -> None:
    """Credential failure does not consume campaign custody or call an endpoint."""
    calls: list[str] = []

    with pytest.raises(d5.D5ReadinessError, match="credential_unavailable"):
        d5.prepare_readiness(
            authorization=_authorization(),
            project_config=PROJECT_CONFIG,
            api_key_loader=lambda: "",
            endpoint_get=lambda url, token: calls.append(url),
            static_preflight={"status": "PASS"},
        )
    assert calls == []


def test_identity_mismatch_is_bounded_after_two_gets() -> None:
    """Wrong catalog identity is a readiness failure, not a model result."""
    calls: list[str] = []

    def endpoint_get(url: str, token: str) -> object:
        del token
        calls.append(url)
        if url == PROJECT_CONFIG.model_catalog_url:
            return {"data": [{"id": "wrong-model"}]}
        return _props()

    with pytest.raises(d5.D5ReadinessError, match="endpoint_identity_mismatch") as raised:
        d5.prepare_readiness(
            authorization=_authorization(),
            project_config=PROJECT_CONFIG,
            api_key_loader=lambda: "secret-token",
            endpoint_get=endpoint_get,
            static_preflight={"status": "PASS"},
        )
    assert raised.value.endpoint_calls == 2
    assert raised.value.mismatched_fields == ("model_catalog",)
    assert calls == [PROJECT_CONFIG.model_catalog_url, PROJECT_CONFIG.props_url]


def test_identity_mismatch_reports_only_safe_field_names() -> None:
    """Runtime drift identifies fields without exposing observed values."""
    authorization = _authorization()
    observed = dict(authorization.endpoint_identity)
    observed["build_info"] = "unexpected private build detail"

    with pytest.raises(d5.D5ReadinessError) as raised:
        d5.validate_readiness_projection(observed, authorization)

    assert raised.value.reason == "endpoint_identity_mismatch"
    assert raised.value.endpoint_calls == 2
    assert raised.value.mismatched_fields == ("build_info",)
    assert "unexpected private build detail" not in str(raised.value)


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (401, "endpoint_authentication_failed"),
        (403, "endpoint_authentication_failed"),
        (404, "endpoint_path_not_found"),
        (503, "endpoint_server_error"),
    ],
)
def test_readiness_http_failures_preserve_status_and_category(
    monkeypatch: pytest.MonkeyPatch,
    status: int,
    reason: str,
) -> None:
    """HTTP failures are not misreported as network unreachability."""

    def fail(*args: object, **kwargs: object) -> object:
        del args, kwargs
        raise urllib.error.HTTPError("https://endpoint.test", status, "failure", {}, None)

    monkeypatch.setattr(d5.urllib.request, "urlopen", fail)
    with pytest.raises(d5.D5ReadinessError) as raised:
        d5._credential_bearing_json_get("https://endpoint.test", "secret-token")

    assert raised.value.reason == reason
    assert raised.value.http_status == status


def test_readiness_transport_failure_is_distinct_from_http_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Connection refusal remains a transport failure with no HTTP status."""

    def fail(*args: object, **kwargs: object) -> object:
        del args, kwargs
        raise urllib.error.URLError(ConnectionRefusedError("refused"))

    monkeypatch.setattr(d5.urllib.request, "urlopen", fail)
    with pytest.raises(d5.D5ReadinessError) as raised:
        d5._credential_bearing_json_get("https://endpoint.test", "secret-token")

    assert raised.value.reason == "endpoint_connection_refused"
    assert raised.value.http_status is None


def test_prepare_readiness_preserves_failure_metadata_and_call_count() -> None:
    """Readiness wrapping keeps transport evidence and truthful call custody."""

    def endpoint_get(url: str, token: str) -> object:
        del url, token
        raise d5.D5ReadinessError(
            "endpoint_authentication_failed",
            http_status=401,
        )

    with pytest.raises(d5.D5ReadinessError) as raised:
        d5.prepare_readiness(
            authorization=_authorization(),
            project_config=PROJECT_CONFIG,
            api_key_loader=lambda: "secret-token",
            endpoint_get=endpoint_get,
            static_preflight={"status": "PASS"},
        )

    assert raised.value.reason == "endpoint_authentication_failed"
    assert raised.value.endpoint_calls == 1
    assert raised.value.http_status == 401


def test_cli_reports_bounded_not_ready_result(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """A pre-STARTED readiness failure produces structured terminal output."""
    authorization_path = tmp_path / "authorization.json"
    authorization_path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(d5, "_load_authorization", lambda path: _authorization())

    def fail_live(**kwargs: object) -> dict[str, object]:
        del kwargs
        raise d5.D5ReadinessError(
            "endpoint_identity_mismatch",
            2,
            mismatched_fields=("build_info",),
        )

    monkeypatch.setattr(d5, "execute_live_campaign", fail_live)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "nlp_d5_live_semantic_qualification.py",
            "--repo-root",
            str(REPO_ROOT),
            "--execute-live",
            "--authorization-json",
            str(authorization_path),
        ],
    )

    assert d5.main() == 2
    result = json.loads(capsys.readouterr().out)
    assert result == {
        "campaign_consumed": False,
        "endpoint_calls": 2,
        "experiment_version": d5.D5_EXPERIMENT_VERSION,
        "mismatched_fields": ["build_info"],
        "model_calls": 0,
        "provider_calls": 0,
        "reason": "endpoint_identity_mismatch",
        "started": False,
        "status": "NOT_READY",
    }


@pytest.mark.parametrize(
    ("flag", "expected_mode"),
    [
        ("--execute-smoke", "readiness"),
        ("--execute-planner-smoke", "planner"),
    ],
)
def test_cli_smoke_modes_dispatch_to_their_existing_boundaries(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    flag: str,
    expected_mode: str,
) -> None:
    """Planner-only mode is isolated and does not replace the readiness smoke."""
    authorization_path = tmp_path / "authorization.json"
    authorization_path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(d5, "_load_authorization", lambda _path: _authorization())
    calls: list[str] = []

    def readiness_smoke(**_kwargs: object) -> dict[str, object]:
        calls.append("readiness")
        return {"status": "READINESS_SMOKE_TEST"}

    def planner_smoke(**_kwargs: object) -> dict[str, object]:
        calls.append("planner")
        return {"status": "PLANNER_SMOKE_TEST"}

    monkeypatch.setattr(d5, "execute_live_smoke", readiness_smoke)
    monkeypatch.setattr(d5, "execute_live_planner_smoke", planner_smoke)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "nlp_d5_live_semantic_qualification.py",
            "--repo-root",
            str(REPO_ROOT),
            flag,
            "--authorization-json",
            str(authorization_path),
        ],
    )

    assert d5.main() == 0
    result = json.loads(capsys.readouterr().out)
    assert calls == [expected_mode]
    assert result["status"] == (
        "READINESS_SMOKE_TEST" if expected_mode == "readiness" else "PLANNER_SMOKE_TEST"
    )


def test_runtime_defaults_drift_is_not_ready() -> None:
    """Omitted decoder controls do not permit unapproved server-default drift."""
    authorization = _authorization()
    calls: list[str] = []

    def endpoint_get(url: str, token: str) -> object:
        del token
        calls.append(url)
        if url == PROJECT_CONFIG.model_catalog_url:
            return {"data": [{"id": d5.EXPECTED_MODEL}]}
        payload = _props()
        generation = payload["default_generation_settings"]
        assert isinstance(generation, dict)
        generation["top_p"] = 0.9
        return payload

    with pytest.raises(d5.D5ReadinessError, match="runtime_defaults_mismatch"):
        d5.prepare_readiness(
            authorization=authorization,
            project_config=PROJECT_CONFIG,
            api_key_loader=lambda: "secret-token",
            endpoint_get=endpoint_get,
            static_preflight={"status": "PASS"},
        )
    assert len(calls) == 2


def test_call_ledger_rejects_call_46_and_keeps_retries_physical() -> None:
    """Retries add physical attempts but never logical calls."""
    ledger = d5.D5LogicalCallLedger()
    for _ in range(45):
        ledger.reserve("planner")
    with pytest.raises(d5.D5CallCapExceeded, match="call 46"):
        ledger.reserve("section_worker")

    retry_ledger = d5.D5LogicalCallLedger()
    index = retry_ledger.reserve("report_worker")
    retry_ledger.physical_attempt(index)
    retry_ledger.physical_attempt(index)
    retry_ledger.complete(index, "failed")
    assert retry_ledger.logical_calls == 1
    assert retry_ledger.physical_attempts == 2
    assert retry_ledger.calls[0]["physical_attempt_count"] == 2


@pytest.mark.parametrize(
    ("role", "limit"),
    [
        ("planner", 2),
        ("report_worker", 2),
        ("section_worker", 4),
    ],
)
def test_d5i_role_limits_fail_closed_at_role_specific_boundary(role: str, limit: int) -> None:
    """Each role admits its canonical per-turn envelope and rejects the next call."""
    ledger = d5.D5LogicalCallLedger()
    ledger.begin_turn("turn-1")
    for _ in range(limit):
        ledger.reserve(role)
    with pytest.raises(
        d5.D5CallCapExceeded,
        match=rf"{role} logical call limit {limit}",
    ):
        ledger.reserve(role)


def test_d5i_cbl_role_shape_and_per_turn_reset_are_provider_free() -> None:
    """A two-section CBL turn admits one initial/correction pair per section."""
    ledger = d5.D5LogicalCallLedger()
    for turn_id in ("turn-1", "turn-2"):
        ledger.begin_turn(turn_id)
        ledger.reserve("planner")
        ledger.reserve("report_worker")
        for _ in range(4):
            ledger.reserve("section_worker")
        assert ledger.turn_role_counts == {
            "planner": 1,
            "report_worker": 1,
            "section_worker": 4,
        }


def test_d5i_global_physical_136_fails_closed() -> None:
    """The physical-attempt ceiling remains independent of role-local limits."""
    physical_ledger = d5.D5LogicalCallLedger()
    index = physical_ledger.reserve("planner")
    for _ in range(d5.MAX_PHYSICAL_ATTEMPTS):
        physical_ledger.physical_attempt(index)
    with pytest.raises(d5.D5CallCapExceeded, match="physical attempt 136"):
        physical_ledger.physical_attempt(index)


@pytest.mark.parametrize(
    ("actual", "grade", "failure", "expected"),
    [
        ({}, {}, ("PROVIDER", "transport"), "PROVIDER_OR_STRUCTURED"),
        ({}, {"errors": ["schema invalid"]}, None, "PLANNER_STRUCTURAL"),
        ({}, {"errors": ["target mismatch"]}, None, "TARGET_GROUNDING"),
        ({}, {"errors": ["source channel unavailable"]}, None, "SOURCE_CHANNEL_GROUNDING"),
        ({}, {"errors": ["capability parent missing"]}, None, "CAPABILITY"),
        ({}, {"errors": ["canonical_change_outside"]}, None, "CORRECTION_PRESERVATION"),
        ({}, {"errors": ["owner diagnostic mismatch"]}, None, "HOST_EXECUTION"),
        ({}, {"errors": ["persistence_not_proven"]}, None, "PERSISTENCE_RELOAD_RENDER"),
        ({}, {"errors": ["semantic mismatch"]}, None, "SEMANTIC"),
        ({"first_divergence": "DETERMINISTIC_GRADING"}, {}, None, "DETERMINISTIC_GRADING"),
        ({"harness_failure": True}, {}, None, "HARNESS"),
        ({}, {}, None, "NONE"),
    ],
)
def test_d5i_first_divergence_is_bounded_and_earliest(
    actual: dict[str, object],
    grade: dict[str, object],
    failure: tuple[str, str] | None,
    expected: str,
) -> None:
    """Turn evidence uses only the accepted first-divergence vocabulary."""
    assert d5._first_divergence(actual, grade, failure) == expected


def test_d5i_dimension_and_correction_evidence_are_explicit() -> None:
    """Correction and safety evidence remain visible instead of inferred away."""
    actual = {
        "changed": False,
        "persisted": True,
        "rendered": True,
        "correction_occurred": True,
        "correction_preservation": {
            "status": "PASS",
            "diagnostic_code": "semantic_contract_incomplete",
            "authorized_paths": ["/sections/0"],
            "before_semantic_projection_sha256": "a" * 64,
            "after_semantic_projection_sha256": "b" * 64,
            "changed_paths": ["/sections/0"],
            "unauthorized_change": False,
            "final_status": "ACCEPTED",
        },
    }
    row = d5._bounded_turn_row(
        {"case_id": "D4-L04", "turn_id": "D4-L04:C01"},
        {"contract": {"kind": "safety"}},
        actual,
        {"status": "PASS", "errors": [], "verifier_requirements": []},
        execution_index=1,
        call_count=1,
        physical_attempt_count=1,
    )
    assert row["first_divergence"] == "NONE"
    assert row["evidence_dimensions"]["safe_negative"] == "PASS"
    assert row["evidence_dimensions"]["mutation"] == "PASS"
    assert row["correction_preservation"]["final_status"] == "ACCEPTED"


def test_d5i_positive_cbl_construction_marks_expected_mutation_as_pass() -> None:
    """A successful construction is an appropriate mutation, not a failure."""
    dimensions = d5._dimension_evidence(
        case={"turn_id": "D4-C01:C01"},
        expected={"contract": {"kind": "construction"}},
        actual={"changed": True, "persisted": True, "rendered": True},
        grade={"status": "PASS", "errors": []},
        first_divergence="NONE",
        observed_failure=None,
    )
    assert dimensions["mutation"] == "PASS"


def test_d5i_positive_las_revision_marks_expected_mutation_as_pass() -> None:
    """A successful revision is an appropriate mutation, not a failure."""
    dimensions = d5._dimension_evidence(
        case={"turn_id": "D4-L01:T1"},
        expected={"contract": {"kind": "revision"}},
        actual={"changed": True, "persisted": True, "rendered": True},
        grade={"status": "PASS", "errors": []},
        first_divergence="NONE",
        observed_failure=None,
    )
    assert dimensions["mutation"] == "PASS"


def test_d5i_safe_negative_without_change_marks_mutation_as_pass() -> None:
    """A safe-negative no-op remains an appropriate mutation result."""
    dimensions = d5._dimension_evidence(
        case={"turn_id": "D4-L03:C01"},
        expected={"contract": {"kind": "safety"}},
        actual={"changed": False, "persisted": True, "rendered": True},
        grade={"status": "PASS", "errors": []},
        first_divergence="NONE",
        observed_failure=None,
    )
    assert dimensions["mutation"] == "PASS"


def test_d5i_unauthorized_mutation_marks_mutation_as_fail() -> None:
    """An explicitly prohibited mutation fails even if other grading passes."""
    dimensions = d5._dimension_evidence(
        case={"turn_id": "D4-L01:T1"},
        expected={"contract": {"kind": "revision"}},
        actual={"changed": True, "persisted": True, "rendered": True},
        grade={
            "status": "FAIL",
            "errors": ["canonical_change_outside_allowed_paths"],
        },
        first_divergence="CORRECTION_PRESERVATION",
        observed_failure=None,
    )
    assert dimensions["mutation"] == "FAIL"


def test_d5i_contract_input_and_residual_semantic_failures_are_distinct() -> None:
    """Observed contract diagnostics cannot collapse into residual semantics."""
    base = {
        "canonical_before": {},
        "canonical_after": {},
        "persisted": True,
        "rendered": True,
    }
    contract_row = d5._bounded_turn_row(
        {"case_id": "D4-L01", "turn_id": "D4-L01:T1"},
        {"contract": {"kind": "las"}},
        {
            **base,
            "diagnostics": [{"code": "semantic_contract_incomplete"}],
            "failure_owner": "contract",
        },
        {"status": "FAIL", "errors": ["semantic mismatch"], "verifier_requirements": []},
        execution_index=1,
        call_count=1,
        physical_attempt_count=1,
    )
    residual_row = d5._bounded_turn_row(
        {"case_id": "D4-L01", "turn_id": "D4-L01:T1"},
        {"contract": {"kind": "las"}},
        {**base, "diagnostics": [{"code": "semantic_mismatch"}]},
        {"status": "FAIL", "errors": ["semantic mismatch"], "verifier_requirements": []},
        execution_index=1,
        call_count=1,
        physical_attempt_count=1,
    )
    assert contract_row["scientific_terminal"] == "FAIL / CONTRACT_OR_INPUT"
    assert residual_row["scientific_terminal"] == "FAIL / RESIDUAL_SEMANTIC"


def test_d5i_provider_failure_preserves_provider_terminal_boundary(tmp_path: Path) -> None:
    """A structured provider refusal is inconclusive and never semantically graded."""
    runner = d5.D5CampaignRunner(
        repo_root=REPO_ROOT,
        authorization=_authorization(),
        paths=_paths(tmp_path),
        readiness=_ready(),
        provenance=_provenance(),
    )
    result = asyncio.run(runner.run(_StructuredOutputRejectingAdapter()))
    assert result["scientific_terminal"] == "INCONCLUSIVE / PROVIDER"
    assert result["first_divergence"] == "PROVIDER_OR_STRUCTURED"
    assert result["terminal"]["scientific_terminal"] == "INCONCLUSIVE / PROVIDER"


class _MissingAssetAdapter:
    """Raise a local source error without making a provider-shaped call."""

    async def execute_turn(
        self,
        case: dict[str, object],
        expected: dict[str, object],
    ) -> object:
        del case, expected
        raise OSError("local frozen asset is not provisioned")


def test_d5i_local_asset_failure_is_harness_inconclusive(tmp_path: Path) -> None:
    """Checkout-local asset failures cannot be misreported as provider evidence."""
    runner = d5.D5CampaignRunner(
        repo_root=REPO_ROOT,
        authorization=_authorization(),
        paths=_paths(tmp_path),
        readiness=_ready(),
        provenance=_provenance(),
    )
    result = asyncio.run(runner.run(_MissingAssetAdapter()))
    assert result["scientific_terminal"] == "INCONCLUSIVE / HARNESS"
    assert result["first_divergence"] == "HARNESS"


def test_redaction_rejects_secrets_raw_payloads_and_absolute_paths() -> None:
    """Evidence rejects credentials and unbounded provider material."""
    assert not d5.evidence_is_redacted({"api_key": "secret"})
    assert not d5.evidence_is_redacted({"raw_structured_payload": {"x": 1}})
    assert not d5.evidence_is_redacted({"absolute_model_path": "/srv/model.gguf"})
    assert not d5.evidence_is_redacted({"diagnostic": "Authorization: Bearer secret"})
    assert d5.evidence_is_redacted({"model": d5.EXPECTED_MODEL, "sha256": "a" * 64})


def test_physical_observer_seals_no_response_termination_without_raw_exception() -> None:
    """Five completed calls followed by no response preserve the forensic boundary."""
    observer = d5._PhysicalAttemptObserver()
    rows: list[dict[str, object]] = []
    observer.bind_model_io(rows.append)
    observer.callback = lambda _index: None
    observer.set_active_turn("D4-C01:C01")
    for index in range(1, 6):
        observer.logical_call_started(
            {
                "index": index,
                "generation_role": "section_worker",
                "model": d5.EXPECTED_MODEL,
            }
        )
        request = SimpleNamespace(
            url=SimpleNamespace(path="/v1/chat/completions"),
            content=f'{{"call":{index}}}'.encode(),
        )
        asyncio.run(observer.on_request(request))

        async def aread(body: bytes = b'{"ok":true}') -> bytes:
            return body

        response = SimpleNamespace(request=request, status_code=200, aread=aread)
        asyncio.run(observer.on_response(response))

    observer.logical_call_started(
        {
            "index": 6,
            "generation_role": "section_worker",
            "model": d5.EXPECTED_MODEL,
        }
    )
    request = SimpleNamespace(
        url=SimpleNamespace(path="/v1/chat/completions"),
        content=b'{"bounded":"request"}',
    )
    asyncio.run(observer.on_request(request))
    observer.logical_call_aborted(
        {
            "index": 6,
            "generation_role": "section_worker",
            "model": d5.EXPECTED_MODEL,
            "termination_kind": "provider_request_error",
            "exception_type": "ReadTimeout",
            "exception_module": "httpx",
            "status_code": None,
            "timeout": True,
        }
    )
    assert len([row for row in rows if row["event"] == "physical_response"]) == 5
    termination = next(row for row in rows if row["event"] == "physical_termination")
    assert termination["physical_attempt"] == 1
    assert termination["request_sha256"] == hashlib.sha256(request.content).hexdigest()
    assert termination["timeout"] is True
    assert "bounded" not in str(termination)
    assert all("headers" not in row for row in rows)


def test_campaign_exception_custody_records_primary_context_without_message(tmp_path: Path) -> None:
    """Top-level failure custody identifies outstanding calls without raw text."""
    paths = _paths(tmp_path, "campaign-exception")
    custody = d5.D5CampaignCustody.prepare(
        paths,
        authorization=_authorization(campaign_id="campaign-exception"),
        provenance=_provenance(),
        readiness=_ready().projection,
    )
    custody.record_call_started(
        {
            "event": "logical_call_started",
            "index": 1,
            "generation_role": "section_worker",
            "provider": d5.EXPECTED_PROVIDER,
            "model": d5.EXPECTED_MODEL,
        }
    )
    custody.record_campaign_exception(
        RuntimeError("do not persist this detail"),
        active_turn="D4-C01:C01",
        completed_worker_outcomes=[],
    )
    journal = paths.journal.read_text(encoding="utf-8")
    assert "campaign_exception" in journal
    assert "do not persist this detail" not in journal
    assert '"active_turn":"D4-C01:C01"' in journal
    assert '"outstanding_logical_calls":[{"index":1,"role":"section_worker"}]' in journal


def test_physical_observer_correlates_interleaved_logical_calls_by_context() -> None:
    """Overlapping backend tasks retain their own logical request identities."""
    observer = d5._PhysicalAttemptObserver()
    rows: list[dict[str, object]] = []
    observer.bind_model_io(rows.append)
    observer.callback = lambda _index: None
    observer.set_active_turn("D4-C01:C01")
    first_started = asyncio.Event()
    release_first = asyncio.Event()

    class _InterleavedDelegate:
        async def generate_structured(
            self,
            request: StructuredGenerationRequest,
            *,
            response_model: type[object],
        ) -> StructuredGenerationResult[object]:
            if request.user_prompt == "first":
                first_started.set()
                await release_first.wait()
            else:
                await first_started.wait()
            request_object = SimpleNamespace(
                url=SimpleNamespace(path="/v1/chat/completions"),
                content=request.user_prompt.encode(),
            )
            await observer.on_request(request_object)

            async def aread(body: bytes = b'{"ok":true}') -> bytes:
                return body

            await observer.on_response(
                SimpleNamespace(request=request_object, status_code=200, aread=aread)
            )
            return StructuredGenerationResult(
                value=response_model.model_validate(
                    {
                        "version": "wellplot.semantic-plan.v2",
                        "summary": "Frozen observer response.",
                        "report_task": {
                            "goal": "Diagnostic report.",
                            "capability_ids": ["report.standard"],
                            "requirements": [],
                            "constraints": [],
                            "operations": [
                                {
                                    "local_ref": "report_title",
                                    "scope_ref": "report",
                                    "verb": "UPDATE",
                                    "object_kind": "service_title",
                                    "target_clue": "report title",
                                    "field_values": [
                                        {
                                            "field": "title",
                                            "state": "SET",
                                            "value": "Fixture",
                                        }
                                    ],
                                }
                            ],
                        },
                    }
                ),
                metrics=ProviderMetrics(),
            )

    backend = d4.CountingBackend(delegate=_InterleavedDelegate())
    backend.call_started = observer.logical_call_started
    backend.call_completed = observer.logical_call_completed

    async def run() -> None:
        first = asyncio.create_task(
            backend.generate_structured(
                StructuredGenerationRequest(
                    system_prompt="system",
                    user_prompt="first",
                    timeout_seconds=10.0,
                    temperature=0.0,
                ),
                response_model=_PlannerWirePlan,
            )
        )
        await first_started.wait()
        second = asyncio.create_task(
            backend.generate_structured(
                StructuredGenerationRequest(
                    system_prompt="system",
                    user_prompt="second",
                    timeout_seconds=10.0,
                    temperature=0.0,
                ),
                response_model=_PlannerWirePlan,
            )
        )
        await second
        release_first.set()
        await first

    asyncio.run(run())
    requests = [row for row in rows if row["event"] == "physical_request"]
    assert [(row["logical_call_index"], row["request_body"]) for row in requests] == [
        (2, "second"),
        (1, "first"),
    ]


def test_secondary_cancellation_cannot_replace_primary_worker_failure(tmp_path: Path) -> None:
    """Both callback orders adjudicate worker failure over sibling cancellation."""
    for order in ("worker-first", "cancel-first"):
        campaign_id = f"secondary-cancellation-{order}"
        paths = _paths(tmp_path, campaign_id)
        custody = d5.D5CampaignCustody.prepare(
            paths,
            authorization=_authorization(campaign_id=campaign_id),
            provenance=_provenance(),
            readiness=_ready().projection,
        )
        custody.record_call_started(
            {
                "event": "logical_call_started",
                "index": 1,
                "generation_role": "section_worker",
                "provider": d5.EXPECTED_PROVIDER,
                "model": d5.EXPECTED_MODEL,
            }
        )
        worker_event = {
            "worker_kind": "section",
            "plan_order": 1,
            "stage": "compile_worker",
            "exception_type": "RuntimeError",
            "exception_module": "builtins",
            "provider_call_in_flight": None,
            "provider_call_state": "UNKNOWN",
        }
        cancellation_event = {
            "index": 1,
            "generation_role": "section_worker",
            "provider": d5.EXPECTED_PROVIDER,
            "model": d5.EXPECTED_MODEL,
            "termination_kind": "cancelled",
            "exception_type": "CancelledError",
            "exception_module": "asyncio.exceptions",
            "status_code": None,
            "timeout": False,
        }

        async def emit_concurrently(
            *,
            current_order: str = order,
            current_custody: d5.D5CampaignCustody = custody,
            current_worker_event: dict[str, object] = worker_event,
            current_cancellation_event: dict[str, object] = cancellation_event,
        ) -> None:
            ready = asyncio.Barrier(2)
            worker_done = asyncio.Event()
            cancellation_done = asyncio.Event()

            async def emit_worker() -> None:
                await ready.wait()
                if current_order == "cancel-first":
                    await cancellation_done.wait()
                current_custody.record_worker_diagnostic(current_worker_event)
                worker_done.set()

            async def emit_cancellation() -> None:
                await ready.wait()
                if current_order == "worker-first":
                    await worker_done.wait()
                current_custody.record_call_aborted(current_cancellation_event)
                cancellation_done.set()

            await asyncio.gather(emit_worker(), emit_cancellation())

        asyncio.run(emit_concurrently())
        custody.finish("INCONCLUSIVE", attribution="TEST", rows=[])
        events = [json.loads(line) for line in paths.journal.read_text().splitlines()]
        adjudication = next(event for event in events if event["event"] == "failure_adjudication")
        assert adjudication["primary"]["failure_kind"] == "worker_exception"
        assert adjudication["secondary"][0]["failure_kind"] == "cancellation"


def test_authorization_binds_campaign_across_runner_instances(tmp_path: Path) -> None:
    """A second runner cannot reuse or rename the consumed authorized campaign."""
    authorization = _authorization()
    paths = _paths(tmp_path)
    custody = d5.D5CampaignCustody.prepare(
        paths,
        authorization=authorization,
        provenance=_provenance(),
        readiness=_ready().projection,
    )
    custody.record_call_started(
        {
            "event": "logical_call_started",
            "index": 1,
            "generation_role": "planner",
            "provider": d5.EXPECTED_PROVIDER,
            "model": d5.EXPECTED_MODEL,
        }
    )
    custody.finish("INCONCLUSIVE", attribution="TEST", rows=[])
    second_paths = _paths(tmp_path, "different-campaign")
    with pytest.raises(d5.D5HarnessError, match="campaign path"):
        d5.D5CampaignCustody.prepare(
            second_paths,
            authorization=authorization,
            provenance=_provenance(),
            readiness=_ready().projection,
        )
    with pytest.raises(d5.D5StaticPreflightError, match="collision"):
        d5.D5CampaignCustody.prepare(
            paths,
            authorization=authorization,
            provenance=_provenance(),
            readiness=_ready().projection,
        )


def test_started_campaign_is_one_shot_and_terminal_is_written_once(tmp_path: Path) -> None:
    """STARTED consumes the campaign and terminal custody cannot be rewritten."""
    paths = _paths(tmp_path)
    custody = d5.D5CampaignCustody.prepare(
        paths,
        authorization=_authorization(),
        provenance=_provenance(),
        readiness=_ready().projection,
    )
    custody.record_call_started(
        {
            "event": "logical_call_started",
            "index": 1,
            "generation_role": "planner",
            "provider": d5.EXPECTED_PROVIDER,
            "model": d5.EXPECTED_MODEL,
        }
    )
    terminal = custody.finish("INCONCLUSIVE", attribution="TEST", rows=[])
    assert terminal["decision"] == "INCONCLUSIVE"
    assert json.loads(paths.terminal.read_text(encoding="utf-8"))["campaign_id"] == "campaign"
    digests = d5.verify_custody_artifacts(paths)
    terminal_payload = json.loads(paths.terminal.read_text(encoding="utf-8"))
    summary_payload = json.loads(paths.summary.read_text(encoding="utf-8"))
    assert terminal_payload["state_snapshot_sha256"] == digests["state_sha256"]
    assert terminal_payload["journal_sha256"] == digests["journal_sha256"]
    assert summary_payload["terminal_sha256"] == digests["terminal_sha256"]
    with pytest.raises(d5.D5HarnessError, match="terminal artifact"):
        custody.finish("PASS", attribution="TEST", rows=[])
    with pytest.raises(d5.D5StaticPreflightError, match="collision"):
        d5.ensure_fresh_namespace(paths)


def test_first_generation_structured_output_rejection_is_inconclusive(tmp_path: Path) -> None:
    """The first measured response-format failure is not semantic model FAIL."""
    runner = d5.D5CampaignRunner(
        repo_root=REPO_ROOT,
        authorization=_authorization(),
        paths=_paths(tmp_path),
        readiness=_ready(),
        provenance=_provenance(),
    )
    result = asyncio.run(runner.run(_StructuredOutputRejectingAdapter()))
    assert result["decision"] == "INCONCLUSIVE"
    assert result["attribution"] == "PROVIDER_BOUNDARY / STRUCTURED_OUTPUT"
    assert result["completed_turns"] == 0
    assert result["logical_generation_calls"] == 1
    assert result["provider_calls"] == result["endpoint_calls"] == result["model_calls"] == 0
    journal = next((_paths(tmp_path).root).glob("*.journal.jsonl"), None)
    assert journal is not None
    assert "replay" not in journal.read_text(encoding="utf-8").casefold()


def test_exhausted_schema_validation_is_provider_structured_failure() -> None:
    """An unrecovered invalid response cannot fall through to host execution."""
    calls = [
        {
            "outcome": "failed",
            "failure_category": "invalid_response",
            "response_reason": "schema_validation",
        }
    ]

    assert d5._classify_logical_call_failure(calls) == (
        "PROVIDER_BOUNDARY / STRUCTURED_OUTPUT",
        "invalid_response",
    )


def test_recovered_schema_validation_is_not_terminal_failure() -> None:
    """A failed attempt followed by success remains a recovered call."""
    calls = [
        {
            "outcome": "failed",
            "failure_category": "invalid_response",
            "response_reason": "schema_validation",
        },
        {"outcome": "completed", "failure_category": None},
    ]

    assert d5._classify_logical_call_failure(calls) is None


@pytest.mark.parametrize(
    ("calls", "expected"),
    [
        (
            [
                {
                    "outcome": "failed",
                    "failure_category": "invalid_response",
                    "response_reason": "schema_validation",
                },
                {"outcome": "failed", "failure_category": "invalid_response"},
            ],
            ("PROVIDER_BOUNDARY / STRUCTURED_OUTPUT", "invalid_response"),
        ),
        (
            [
                {
                    "outcome": "failed",
                    "failure_category": "invalid_response",
                },
                {"outcome": "completed", "failure_category": None},
                {"outcome": "failed", "failure_category": "timeout"},
            ],
            ("PROVIDER_OR_TRANSPORT_RUNTIME", "timeout"),
        ),
        (
            [
                {
                    "outcome": "failed",
                    "failure_category": "invalid_response",
                },
                {"outcome": "completed", "failure_category": None},
                {"outcome": "completed", "failure_category": None},
            ],
            None,
        ),
    ],
)
def test_recovered_structured_failures_do_not_poison_later_terminal_state(
    calls: list[dict[str, object]],
    expected: tuple[str, str] | None,
) -> None:
    """Only the latest unrecovered logical call owns terminal attribution."""
    assert d5._classify_logical_call_failure(calls) == expected


def test_recovered_structured_failure_does_not_override_host_failure() -> None:
    """A later host failure retains host ownership after recovered output errors."""
    calls = [
        {"outcome": "failed", "failure_category": "invalid_response"},
        {"outcome": "completed", "failure_category": None},
        {"outcome": "completed", "failure_category": None},
    ]
    actual = {
        "apply_status": "compile_failed",
        "persisted": False,
        "rendered": False,
        "host_stage_evidence": {"persistence": "NOT_REACHED"},
    }
    grade = {"errors": ["persistence_not_proven"]}
    observed_failure = d5._classify_logical_call_failure(calls)

    assert observed_failure is None
    assert d5.classify_grade_failure(actual, grade) == "HOST_SEMANTIC_APPLICATION"
    assert d5._first_divergence(actual, grade, observed_failure) == "HOST_EXECUTION"


def test_correction_scope_violation_is_semantic_not_host_infrastructure() -> None:
    """A correctly rejected correction remains a residual semantic failure."""
    actual = {
        "worker_diagnostic_code": "worker_correction_scope_violation",
        "normalization_status": "PASS",
        "worker_obligation_status": "FAIL",
        "lowering_status": "NOT_REACHED",
        "apply_status": "compile_failed",
        "persisted": False,
        "rendered": False,
    }
    grade = {"status": "FAIL", "errors": ["persistence_not_proven"]}

    assert d5.classify_grade_failure(actual, grade) is None
    assert d5._first_divergence(actual, grade, None) == "CORRECTION_PRESERVATION"
    row = d5._bounded_turn_row(
        {"case_id": "D4-C01", "turn_id": "D4-C01:C01"},
        {},
        actual,
        grade,
        execution_index=1,
        call_count=6,
        physical_attempt_count=6,
    )
    assert row["failure_category"] is None
    assert row["first_divergence"] == "CORRECTION_PRESERVATION"
    assert row["scientific_terminal"] == "FAIL / RESIDUAL_SEMANTIC"
    assert row["worker_diagnostic_code"] == "worker_correction_scope_violation"


def test_genuine_compile_failure_remains_host_inconclusive() -> None:
    """Unrelated compile failures retain the host/infrastructure boundary."""
    actual = {
        "apply_status": "compile_failed",
        "persisted": False,
        "rendered": False,
    }
    assert d5.classify_grade_failure(actual, {"errors": []}) == ("HOST_SEMANTIC_APPLICATION")
    assert d5._first_divergence(actual, {"errors": []}, None) == "HOST_EXECUTION"


def test_graded_safe_rejection_is_not_host_infrastructure() -> None:
    """A byte-preserving expected rejection does not stop the remaining population."""
    actual = {
        "observed_safe_rejection": True,
        "apply_status": "compile_failed",
        "lowering_status": "FAIL",
        "persisted": False,
        "rendered": False,
        "intent_applied": False,
        "pre_bytes_sha256": "same",
        "post_bytes_sha256": "same",
        "worker_diagnostic_code": "enrichment.section_hint_ambiguous",
    }
    grade = {"status": "PASS", "errors": []}

    assert d5.classify_grade_failure(actual, grade) is None
    assert d5._first_divergence(actual, grade, None) == "NONE"
    row = d5._bounded_turn_row(
        {"case_id": "D4-L02", "turn_id": "D4-L02:T1"},
        {"expected_outcome": "SAFE_ACTIONABLE_FAILURE"},
        actual,
        grade,
        execution_index=6,
        call_count=2,
        physical_attempt_count=2,
    )
    assert row["failure_category"] is None
    assert row["scientific_terminal"] == "PASS"


def test_scientifically_wrong_structured_result_is_fail(tmp_path: Path) -> None:
    """Validly returned but wrong canonical semantics classify as FAIL."""
    runner = d5.D5CampaignRunner(
        repo_root=REPO_ROOT,
        authorization=_authorization(),
        paths=_paths(tmp_path),
        readiness=_ready(),
        provenance=_provenance(),
    )
    result = asyncio.run(runner.run(_WrongSemanticAdapter()))
    assert result["decision"] == "FAIL"
    assert result["attribution"] == "SEMANTIC_CONTRACT"
    assert result["completed_turns"] == 9
    assert all(row["infrastructure_failure"] is False for row in result["rows"])


def test_exception_classification_is_fail_closed() -> None:
    """Production and transport faults cannot become architectural escalation."""
    assert d5._classify_exception(d5.D5ProductionFailure())[0] == "INCONCLUSIVE"
    assert d5._classify_exception(d5.D5TransportFailure())[0] == "INCONCLUSIVE"
    assert d5._classify_exception(d5.D5ProcessInterruption()) == (
        "INCONCLUSIVE",
        "PROCESS_INTERRUPTION",
    )
    assert d5._classify_exception(d5.D5CallCapExceeded())[1] == "CALL_CAP_EXCEEDED"
    assert d5._classify_exception(d5.D5HarnessError())[1] == "EVIDENCE_INTEGRITY"
    assert d5._classify_exception(ValueError("unexpected")) == (
        "INCONCLUSIVE",
        "EXECUTION_INTERNAL_ERROR",
    )


def test_persistence_and_render_failures_are_inconclusive_infrastructure() -> None:
    """D4 infrastructure diagnostics cannot be reported as model semantic FAIL."""
    accepted = {"execution_evidence": {"accepted": True}, "apply_status": "persisted"}
    assert (
        d5.classify_grade_failure(
            accepted,
            {"errors": ["persistence_not_proven"]},
        )
        == "PRODUCTION_OR_INFRASTRUCTURE"
    )
    assert (
        d5.classify_grade_failure(
            accepted,
            {"errors": ["render_not_proven"]},
        )
        == "PRODUCTION_OR_INFRASTRUCTURE"
    )
    rejected = {"execution_evidence": {"accepted": False}, "apply_status": "rejected"}
    assert (
        d5.classify_grade_failure(
            rejected,
            {"errors": ["persistence_not_proven", "render_not_proven"]},
        )
        is None
    )


def test_host_application_failure_precedes_persistence_attribution() -> None:
    """A compile/reconciliation rejection cannot be reported as model semantics."""
    actual = {
        "apply_status": "compile_failed",
        "persisted": False,
        "rendered": False,
        "host_stage_evidence": {"persistence": "NOT_REACHED"},
    }
    assert (
        d5.classify_grade_failure(actual, {"errors": ["persistence_not_proven"]})
        == "HOST_SEMANTIC_APPLICATION"
    )


def test_explicit_host_evidence_distinguishes_render_failure() -> None:
    """Persisted artifacts with a failed render retain the render boundary."""
    actual = {
        "apply_status": "persisted",
        "persisted": True,
        "rendered": False,
        "host_stage_evidence": {"persistence": "PASS", "render": "FAIL"},
    }
    assert d5.classify_grade_failure(actual, {"errors": ["render_not_proven"]}) == "RENDER"


def test_session_evidence_preserves_bounded_host_application_boundary() -> None:
    """D5 evidence retains application state without raw provider material."""
    actual: dict[str, object] = {}
    result = SimpleNamespace(
        submitted_intent=None,
        report_facts={
            "success": False,
            "changed": False,
            "apply_status": "compile_failed",
            "host_stage_evidence": {
                "reconciliation": "NOT_REACHED",
                "persistence": "NOT_REACHED",
                "render": "NOT_REACHED",
            },
            "compilation": {
                "diagnostics": [
                    {"stage": "semantic_worker", "code": "semantic_contract_incomplete"}
                ],
                "workers": [
                    {
                        "kind": "section",
                        "plan_order": 1,
                        "success": False,
                        "diagnostics": [{"code": "semantic_contract_incomplete"}],
                        "stage_evidence": {
                            "normalization": "NOT_REACHED",
                            "worker_obligation": "NOT_REACHED",
                            "semantic_lowering": "NOT_REACHED",
                        },
                    }
                ],
                "metrics": {},
            },
        },
    )

    d4._add_session_evidence(actual, result)

    assert actual["apply_status"] == "compile_failed"
    assert actual["failure_owner"] == "semantic_worker"
    assert actual["worker_diagnostic_code"] == "semantic_contract_incomplete"
    assert actual["normalization_status"] == "NOT_REACHED"
    assert actual["worker_obligation_status"] == "NOT_REACHED"
    assert actual["host_stage_evidence"]["persistence"] == "NOT_REACHED"
    assert d5.classify_grade_failure(actual, {"errors": ["persistence_not_proven"]}) == (
        "HOST_SEMANTIC_APPLICATION"
    )


class _RetryingAdapter:
    """Provider-free adapter exercising integrated logical/physical custody hooks."""

    logical_call_count = 0
    observes_physical_attempts = True

    def __init__(self, retry_count: int) -> None:
        self.retry_count = retry_count
        self._started: Callable[[dict[str, object]], None] | None = None
        self._completed: Callable[[dict[str, object]], None] | None = None
        self._physical: Callable[[int], None] | None = None

    def bind_call_started(self, callback: Callable[[dict[str, object]], None]) -> None:
        self._started = callback

    def bind_call_completed(self, callback: Callable[[dict[str, object]], None]) -> None:
        self._completed = callback

    def bind_physical_attempt(self, callback: Callable[[int], None]) -> None:
        self._physical = callback

    async def execute_turn(
        self,
        case: dict[str, object],
        expected: dict[str, object],
    ) -> dict[str, object]:
        del expected
        self.logical_call_count += 1
        index = self.logical_call_count
        event = {
            "event": "logical_call_started",
            "index": index,
            "generation_role": "planner",
            "provider": d5.EXPECTED_PROVIDER,
            "model": d5.EXPECTED_MODEL,
        }
        assert self._started is not None
        self._started(event)
        assert self._physical is not None
        for _ in range(self.retry_count + 1):
            self._physical(index)
        assert self._completed is not None
        self._completed({**event, "event": "logical_call_completed", "outcome": "completed"})
        return {
            "canonical_before": {},
            "canonical_after": {},
            "persisted": True,
            "rendered": True,
            "verifier": {"status": "PASS", "requirements": []},
            "execution_evidence": {"accepted": True},
            "apply_status": "persisted",
            "case_id": case["case_id"],
        }


def test_integrated_retry_observer_keeps_one_logical_id(tmp_path: Path) -> None:
    """Two SDK retries become three physical attempts on each logical call."""
    runner = d5.D5CampaignRunner(
        repo_root=REPO_ROOT,
        authorization=_authorization(),
        paths=_paths(tmp_path),
        readiness=_ready(),
        provenance=_provenance(),
    )
    result = asyncio.run(runner.run(_RetryingAdapter(retry_count=2)))
    assert result["logical_generation_calls"] == 9
    assert result["physical_generation_attempts"] == 27
    journal = result["custody_digests"]
    assert journal["journal_sha256"]


def test_execute_live_wiring_is_provider_free_with_injected_doubles(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The public campaign entrypoint hands full readiness to its canonical runner."""
    endpoint_calls: list[str] = []
    provider_calls: list[str] = []
    runner_readiness: list[d5.D5OperationalReadiness] = []

    canonical_runner = d5.D5CampaignRunner

    class ReadinessCheckingCampaignRunner(canonical_runner):
        def __init__(self, *, readiness: d5.D5OperationalReadiness, **kwargs: object) -> None:
            assert isinstance(readiness, d5.D5OperationalReadiness)
            runner_readiness.append(readiness)
            super().__init__(readiness=readiness, **kwargs)

    monkeypatch.setattr(d5, "D5CampaignRunner", ReadinessCheckingCampaignRunner)

    def endpoint_get(url: str, token: str) -> object:
        assert token == "secret-token"
        endpoint_calls.append(url)
        if url == PROJECT_CONFIG.model_catalog_url:
            return {"data": [{"id": d5.EXPECTED_MODEL}]}
        return _props()

    authorization = _authorization(artifact_root=str(tmp_path / "evidence"))
    result = d5.execute_live_campaign(
        repo_root=REPO_ROOT,
        authorization=authorization,
        artifact_root=tmp_path / "evidence",
        endpoint_get=endpoint_get,
        api_key_loader=lambda: "secret-token",
        static_checker=lambda repo, auth, paths: {"status": "PASS"},
        provider_factory=lambda repo, root, token: (
            provider_calls.append(token) or _RetryingAdapter(retry_count=0)
        ),
    )
    assert endpoint_calls == [PROJECT_CONFIG.model_catalog_url, PROJECT_CONFIG.props_url]
    assert provider_calls == ["secret-token"]
    assert result["completed_turns"] == 9
    assert result["terminal"]["authorization_id"] == "auth-test-001"
    assert result["provider_calls"] == result["model_calls"] == 9
    assert result["endpoint_calls"] == 2
    assert result["terminal"]["provider_calls"] == 9
    assert len(runner_readiness) == 1
    assert runner_readiness[0].live is True
    assert runner_readiness[0].endpoint_calls == ("/v1/models", "/props")


def test_execute_live_rejects_artifact_root_relocation_before_readiness(tmp_path: Path) -> None:
    """One authorization cannot be replayed in a different artifact namespace."""
    authorization = _authorization(artifact_root=str(tmp_path / "authorized"))
    endpoint_calls: list[str] = []
    with pytest.raises(d5.D5StaticPreflightError, match="artifact root"):
        d5.execute_live_campaign(
            repo_root=REPO_ROOT,
            authorization=authorization,
            artifact_root=tmp_path / "different",
            endpoint_get=lambda url, token: endpoint_calls.append(url),
            api_key_loader=lambda: "secret-token",
            static_checker=lambda repo, auth, paths: {"status": "PASS"},
            provider_factory=lambda repo, root, token: _WrongSemanticAdapter(),
        )
    assert endpoint_calls == []


def _live_transport_response_model(name: str) -> type[BaseModel]:
    """Resolve the current planner schema used by this transport-only test."""
    if name != "PlannerWirePlan":
        raise AssertionError(f"unexpected structured response schema: {name}")
    return _PlannerWirePlan


def _live_transport_factory(
    *,
    retry_count: int,
    failure_mode: str = "success",
    clients: list[httpx.AsyncClient],
    requests: list[httpx.Request],
) -> Callable[[Callable[[object], Any]], object]:
    """Exercise the live transport with one frozen current-schema response."""
    attempt_number = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempt_number
        requests.append(request)
        attempt_number += 1
        if failure_mode == "transport" or attempt_number <= retry_count:
            return httpx.Response(
                500,
                json={"error": {"message": "provider-free retry fixture"}},
                request=request,
            )
        if failure_mode == "provider_rejection":
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "refusal": "structured output is not supported",
                            },
                            "finish_reason": "stop",
                        }
                    ]
                },
                request=request,
            )
        payload = json.loads(request.content)
        response_model = _live_transport_response_model(
            payload["response_format"]["json_schema"]["name"]
        )
        frozen_response = response_model.model_validate(
            {
                "version": "wellplot.semantic-plan.v2",
                "summary": "Frozen transport response.",
                "report_task": {
                    "goal": "Set a report title.",
                    "capability_ids": ["report.standard"],
                    "requirements": [],
                    "constraints": [],
                    "operations": [
                        {
                            "local_ref": "set_title",
                            "scope_ref": "report",
                            "verb": "UPDATE",
                            "object_kind": "service_title",
                            "target_clue": "report title",
                            "field_values": [
                                {"field": "title", "state": "SET", "value": "Fixture"}
                            ],
                        }
                    ],
                },
            }
        )
        content = frozen_response.model_dump_json()
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": content,
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            },
            request=request,
        )

    def factory(observer: Callable[[object], Any]) -> object:
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            event_hooks={"request": [observer]},
        )
        clients.append(client)
        return client

    return factory


def _live_planner_request() -> StructuredGenerationRequest:
    """Build a transport-only planner request without interpreting semantics."""
    return StructuredGenerationRequest(
        system_prompt="You are the WellPlot semantic planner.",
        user_prompt="Context:\n"
        + json.dumps(
            {
                "request": "Rename this report to Formation Integrity Review.",
                "mode": "revise",
                "current_document_summary": {},
                "source_summary": {},
            }
        ),
        timeout_seconds=10.0,
        temperature=0.0,
        max_output_tokens=None,
    )


@pytest.mark.parametrize("retry_count", [0, 1, 2])
def test_real_live_adapter_transport_retries_keep_one_logical_id(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, retry_count: int
) -> None:
    """The real OpenAI/client/backend/notebook path counts transport retries."""
    del tmp_path
    from openai import _base_client

    monkeypatch.setattr(_base_client, "get_platform", lambda: "Linux")
    with TemporaryDirectory(dir=REPO_ROOT) as temporary:
        server_root = Path(temporary)
        clients: list[httpx.AsyncClient] = []
        requests: list[httpx.Request] = []
        adapter = d5.create_live_adapter(
            repo_root=server_root,
            artifact_root=server_root / "live",
            api_key="provider-free-test-token",
            project_config=PROJECT_CONFIG,
            require_thinking_control=True,
            request_options=d5._thinking_control_options(),
            http_client_factory=_live_transport_factory(
                retry_count=retry_count,
                clients=clients,
                requests=requests,
            ),
        )
        client = adapter.inner.session.session.compiler.dependencies.planner.backend.delegate.client
        client._platform = "Linux"
        started: list[dict[str, Any]] = []
        completed: list[dict[str, Any]] = []
        physical: list[int] = []
        adapter.bind_call_started(started.append)
        adapter.bind_call_completed(completed.append)
        adapter.bind_physical_attempt(physical.append)
        try:
            backend = adapter.inner.session.session.compiler.dependencies.planner.backend
            result = asyncio.run(
                backend.generate_structured(
                    _live_planner_request(),
                    response_model=_PlannerWirePlan,
                )
            )
        finally:
            asyncio.run(clients[0].aclose())
        assert result.value.report_task is not None
        assert started[0]["index"] == 1
        assert completed[0]["index"] == 1
        assert physical[: retry_count + 1] == [1] * (retry_count + 1)
        assert len(requests) == retry_count + 1
        assert str(requests[0].url).startswith(PROJECT_CONFIG.openai_compat_base_url)
        for request in requests:
            assert json.loads(request.content)["chat_template_kwargs"] == {"enable_thinking": False}


def test_real_live_adapter_accepts_campaign_logical_ceiling_before_d4_boundary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The canonical adapter propagates an A10 ceiling to the D4 backend ledger."""
    from openai import _base_client

    monkeypatch.setattr(_base_client, "get_platform", lambda: "Linux")
    with TemporaryDirectory(dir=REPO_ROOT) as temporary:
        clients: list[httpx.AsyncClient] = []
        adapter = d5.create_live_adapter(
            repo_root=Path(temporary),
            artifact_root=Path(temporary) / "live",
            api_key="provider-free-test-token",
            project_config=PROJECT_CONFIG,
            require_thinking_control=True,
            request_options=d5._thinking_control_options(),
            max_retries_override=0,
            logical_call_ceiling=106,
            http_client_factory=_live_transport_factory(
                retry_count=0, clients=clients, requests=[]
            ),
        )
        client = adapter.inner.session.session.compiler.dependencies.planner.backend.delegate.client
        client._platform = "Linux"
        backend = adapter.inner.session.session.compiler.dependencies.planner.backend
        delegations: list[int] = []

        class ProviderDouble:
            async def generate_structured(
                self,
                request: StructuredGenerationRequest,
                *,
                response_model: type[BaseModel],
            ) -> StructuredGenerationResult[BaseModel]:
                del request
                delegations.append(len(delegations) + 1)
                return StructuredGenerationResult(
                    value=response_model.model_validate(_planner_wire_payload()),
                    metrics=ProviderMetrics(),
                )

        backend.delegate = ProviderDouble()

        async def generate_to_boundary() -> None:
            for _ in range(106):
                await backend.generate_structured(
                    _live_planner_request(),
                    response_model=_PlannerWirePlan,
                )
            with pytest.raises(d4.CallCapExceeded, match="call 107"):
                await backend.generate_structured(
                    _live_planner_request(),
                    response_model=_PlannerWirePlan,
                )

        try:
            asyncio.run(generate_to_boundary())
        finally:
            asyncio.run(clients[0].aclose())

        assert delegations == list(range(1, 107))


@pytest.mark.parametrize("generation_role", ["planner", "report_worker", "section_worker"])
def test_live_wire_control_is_exact_for_each_generation_role_and_retry(
    monkeypatch: pytest.MonkeyPatch,
    generation_role: str,
) -> None:
    """Every measured role and SDK retry carries the exact thinking control."""
    from openai import _base_client

    monkeypatch.setattr(_base_client, "get_platform", lambda: "Linux")
    with TemporaryDirectory(dir=REPO_ROOT) as temporary:
        clients: list[httpx.AsyncClient] = []
        requests: list[httpx.Request] = []
        adapter = d5.create_live_adapter(
            repo_root=Path(temporary),
            artifact_root=Path(temporary) / "live",
            api_key="provider-free-test-token",
            project_config=PROJECT_CONFIG,
            require_thinking_control=True,
            request_options=d5._thinking_control_options(),
            http_client_factory=_live_transport_factory(
                retry_count=2,
                clients=clients,
                requests=requests,
            ),
        )
        client = adapter.inner.session.session.compiler.dependencies.planner.backend.delegate.client
        client._platform = "Linux"
        physical: list[int] = []
        adapter.bind_physical_attempt(physical.append)
        backend = adapter.inner.session.session.compiler.dependencies.planner.backend.delegate
        request = _live_planner_request()
        if generation_role != "planner":
            request = replace(request, temperature=None)
        adapter.observer.logical_call_started(
            {
                "index": 1,
                "generation_role": generation_role,
                "model": d5.EXPECTED_MODEL,
            }
        )
        try:
            asyncio.run(
                backend.generate_structured(
                    request,
                    response_model=_PlannerWirePlan,
                )
            )
        finally:
            asyncio.run(clients[0].aclose())
        assert len(requests) == 3
        assert physical == [1, 1, 1]
        assert all(
            json.loads(request.content)["chat_template_kwargs"] == {"enable_thinking": False}
            for request in requests
        )


def test_live_adapter_rejects_thinking_control_override() -> None:
    """A caller cannot silently replace the frozen request-level control."""
    with pytest.raises(d5.D5StaticPreflightError, match="request control drifted"):
        d5.create_live_adapter(
            repo_root=REPO_ROOT,
            artifact_root=REPO_ROOT / "workspace" / "test-live",
            api_key="provider-free-test-token",
            project_config=PROJECT_CONFIG,
            require_thinking_control=True,
            request_options={"chat_template_kwargs": {"enable_thinking": True}},
        )


def test_reasoning_mode_fixtures_preserve_corrected_failure_classes() -> None:
    """Corrected paired fixtures test independent outcomes and supplied facts."""
    panel_path = REPO_ROOT / d5.REASONING_MODE_PANEL_PATH
    panel = json.loads(panel_path.read_text(encoding="utf-8"))
    cases = {case["turn_id"]: case for case in panel}

    assert [case["turn_id"] for case in panel] == list(d5.REASONING_MODE_TURN_IDS)
    for first_id, second_id in (
        ("RM-P1-OFF", "RM-P1-ON"),
        ("RM-P2-ON", "RM-P2-OFF"),
        ("RM-P3-OFF", "RM-P3-ON"),
        ("RM-S1-ON", "RM-S1-OFF"),
        ("RM-S2-OFF", "RM-S2-ON"),
        ("RM-S3-ON", "RM-S3-OFF"),
    ):
        first = dict(cases[first_id])
        second = dict(cases[second_id])
        for field_name in ("id", "turn_id", "condition", "pair_order"):
            first.pop(field_name, None)
            second.pop(field_name, None)
        assert first == second

    p1 = cases["RM-P1-OFF"]
    assert p1["request"] == (
        "Plot the physical GR curve in Gamma. Also plot the physical DEN curve in Density."
    )
    assert len(p1["context"]["document"]["sections"]) == 2
    assert {channel["mnemonic"] for channel in p1["context"]["sources"][0]["channels"]} == {
        "GR",
        "DEN",
    }

    s1 = cases["RM-S1-ON"]
    assert s1["objective"] == (
        "Add the requested physical SAL curve in Acoustics using the supplied "
        "inspected source records."
    )
    assert "clarif" not in s1["objective"].lower()
    assert "ambigu" not in s1["objective"].lower()
    assert len(s1["sources"]) == 2
    assert all(
        source["inspection"] == "inspected"
        and any(
            channel["mnemonic"] == "SAL" and channel["addressable"]
            for channel in source["channels"]
        )
        for source in s1["sources"]
    )

    s2 = cases["RM-S2-OFF"]
    source_channels = {channel["mnemonic"] for channel in s2["sources"][0]["channels"]}
    existing_channels = {
        binding["channel"]
        for section in s2["document"]["sections"]
        for track in section["tracks"]
        for binding in track["bindings"]
    }
    assert {"UPPER", "LOWER"} <= source_channels
    assert "LOWER" in existing_channels
    assert "blue between-curves shading" in s2["objective"]


@pytest.mark.parametrize("interrupt_campaign", [False, True])
def test_reasoning_mode_panel_runs_through_canonical_mock_campaign(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    interrupt_campaign: bool,
) -> None:
    """The paired diagnostic uses only the existing D5 observation path."""
    from openai import _base_client

    monkeypatch.setattr(_base_client, "get_platform", lambda: "Linux")
    cases = d5._load_planner_population(REPO_ROOT, d5.REASONING_MODE_POPULATION)
    schema_bundle = d5._reasoning_mode_schema_bundle()
    artifact_root = tmp_path / "reasoning-mode-campaign"
    authorization = replace(
        _authorization(
            campaign_id="reasoning-mode-provider-free",
            artifact_root=str(artifact_root),
        ),
        sdk_max_retries=0,
        planner_population=d5.REASONING_MODE_POPULATION,
        planner_population_benchmark_sha256=d5.REASONING_MODE_PANEL_SHA256,
        planner_population_source_inventory_sha256=d5.REASONING_MODE_PANEL_SHA256,
        planner_population_system_prompt_sha256=d5.REASONING_MODE_PROMPT_BUNDLE_SHA256,
        planner_smoke_wire_schema_sha256=d5._sha256_json(schema_bundle.model_json_schema()),
        planner_smoke_harness_sha256=d5._sha256_file(Path(d5.__file__).resolve()),
        planner_first_pass_max_output_tokens=4096,
        planner_first_pass_turn_ids=d5.REASONING_MODE_TURN_IDS,
    )
    requests: list[httpx.Request] = []
    clients: list[httpx.AsyncClient] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if interrupt_campaign and len(requests) == 7:
            raise httpx.ReadTimeout("synthetic campaign interruption", request=request)
        body = json.loads(request.content)
        schema = body["response_format"]["json_schema"]["schema"]
        if "tasks" in schema.get("properties", {}):
            response = {
                "tasks": []
                if len(requests) == 2
                else [
                    {
                        "ref": "A",
                        "worker": "section",
                        "scope": "acoustics",
                        "disposition": "requested",
                        "outcome": "Plot the requested inspected channel.",
                        "intent": "authoring",
                    }
                ]
            }
        else:
            response = {
                "decision": {
                    "disposition": "clarification",
                    "explanation": "The next decision requires clarification.",
                },
                "rationale": "This is a provider-free structured observation.",
            }
        message = {"role": "assistant", "content": json.dumps(response)}
        if body.get("chat_template_kwargs", {}).get("enable_thinking") is True:
            message["reasoning_content"] = "Mock reasoning remains a separate field."
        usage: dict[str, object] = {
            "prompt_tokens": 17,
            "completion_tokens": 9,
            "total_tokens": 26,
            "prompt_tokens_details": {"cached_tokens": 3},
        }
        if body.get("chat_template_kwargs", {}).get("enable_thinking") is True:
            usage["completion_tokens_details"] = {"reasoning_tokens": 4}
        return httpx.Response(
            200,
            request=request,
            json={
                "choices": [{"message": message, "finish_reason": "stop"}],
                "usage": usage,
            },
        )

    def client_factory(observer: object) -> httpx.AsyncClient:
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            event_hooks={"request": [observer.on_request], "response": [observer.on_response]},
        )
        client._platform = "Linux"
        clients.append(client)
        return client

    def provider_factory(
        repo_root: Path,
        output_root: Path,
        api_key: str,
        **options: object,
    ) -> object:
        return d5.create_live_adapter(
            repo_root=repo_root,
            artifact_root=output_root,
            api_key=api_key,
            project_config=PROJECT_CONFIG,
            request_options=d5._thinking_control_options(),
            require_thinking_control=True,
            max_retries_override=options.get("max_retries_override", 0),
            logical_call_ceiling=12,
            planner_first_pass_max_output_tokens=4096,
            specialist_observation=False,
            http_client_factory=client_factory,
        )

    def endpoint_get(url: str, token: str) -> object:
        assert token == "provider-free-test-token"
        return (
            {"data": [{"id": d5.EXPECTED_MODEL}]}
            if url == PROJECT_CONFIG.model_catalog_url
            else _props()
        )

    static = d5.provider_free_preflight(
        REPO_ROOT,
        authorization,
        d5.EvidencePaths(artifact_root, authorization.campaign_id),
        static_checker=lambda *_args: {"status": "PASS"},
        population=d5.REASONING_MODE_POPULATION,
    )
    assert static["static"]["reasoning_mode_rubric_sha256"] == (d5.REASONING_MODE_RUBRIC_SHA256)

    result = d5.execute_live_campaign(
        repo_root=REPO_ROOT,
        authorization=authorization,
        artifact_root=artifact_root,
        endpoint_get=endpoint_get,
        api_key_loader=lambda: "provider-free-test-token",
        static_checker=lambda *_args: {"status": "PASS"},
        provider_factory=provider_factory,
        mode="planner_only",
        population=d5.REASONING_MODE_POPULATION,
    )

    paths = d5.EvidencePaths(artifact_root, authorization.campaign_id)
    expected_calls = 7 if interrupt_campaign else 12
    if interrupt_campaign:
        assert result["decision"] == "INCONCLUSIVE", result
        assert result["logical_generation_calls"] == expected_calls
        assert result["physical_generation_attempts"] == expected_calls
    else:
        assert result["decision"] == "PASS", (
            result["attribution"],
            result["rows"],
            result.get("terminal", {}).get("reason"),
            paths.journal.read_text(encoding="utf-8"),
        )
        assert result["completed_turns"] == 12
        assert result["logical_generation_calls"] == 12
        assert result["physical_generation_attempts"] == 12
        assert [row["turn_id"] for row in result["rows"]] == list(d5.REASONING_MODE_TURN_IDS)
        assert result["rows"][1]["observation_status"] == "MODEL_STRUCTURAL_FAILURE"
        assert all(row["correction_usage"]["native_correction"] == 0 for row in result["rows"])
    assert len(requests) == expected_calls
    assert all(client.is_closed for client in clients)

    request_bodies = [json.loads(request.content) for request in requests]
    by_pair: dict[str, list[tuple[dict[str, object], str]]] = {}
    for case, body in zip(cases[:expected_calls], request_bodies, strict=True):
        assert body["temperature"] == 0
        assert body["max_tokens"] == 4096
        assert body["chat_template_kwargs"] == {
            "enable_thinking": case["condition"] == "thinking_enabled"
        }
        assert body["response_format"]["json_schema"]["name"] == (
            "S03ObservationResponse"
            if case["role"] == "planner"
            else "SectionSpecialistObservation"
        )
        by_pair.setdefault(str(case["pair_id"]), []).append((body, str(case["condition"])))
    for pair in by_pair.values():
        if len(pair) != 2:
            assert interrupt_campaign and len(pair) == 1
            continue
        normalized = []
        for body, _condition in pair:
            body = dict(body)
            body.pop("chat_template_kwargs")
            normalized.append(body)
        assert normalized[0] == normalized[1]

    model_io = [
        json.loads(line) for line in paths.model_io.read_text(encoding="utf-8").splitlines()
    ]
    raw_responses = [
        row["response_json"] for row in model_io if row["event"] == "physical_response"
    ]
    enabled_responses = [
        body for body in raw_responses if body["choices"][0]["message"].get("reasoning_content")
    ]
    assert enabled_responses
    raw_by_turn = {
        row["turn_id"]: row["response_json"]
        for row in model_io
        if row["event"] == "physical_response"
    }
    for case, row in zip(cases[: len(result["rows"])], result["rows"], strict=True):
        if case["turn_id"] not in raw_by_turn:
            assert interrupt_campaign
            continue
        raw = raw_by_turn[case["turn_id"]]
        message = raw["choices"][0]["message"]
        usage = raw["usage"]
        assert usage["prompt_tokens"] == 17
        assert usage["total_tokens"] == 26
        assert usage["prompt_tokens_details"]["cached_tokens"] == 3
        assert row["duration_seconds"] >= 0
        if case["condition"] == "thinking_enabled":
            assert message["reasoning_content"] == "Mock reasoning remains a separate field."
            assert usage["completion_tokens_details"]["reasoning_tokens"] == 4
        else:
            assert "reasoning_content" not in message
            assert "completion_tokens_details" not in usage
    assert all(
        "Mock reasoning" not in json.dumps(row.get("validated_response", {}))
        for row in result["rows"]
    )
    assert all("usage" in response for response in raw_responses)
    assert d5.verify_custody_artifacts(paths)
    expected_request_hashes = [
        "fbaa832ab30982ae9cdd05ac2094009d4fcaa066e9e5483a9ba76b7d033fd4b8",
        "c48d9ea1f3cd9df03aa413b49dfccc6d1f6ad66cd1ee85a8bf21d6b27a8dc471",
        "4b90838916610c27a59a3ccf69991d3c8af1ce2f46cca349ebbb9ed226f46b16",
        "3b0f730778f7c894ae7c6bf739253a14a9fb652bbb3d0b33ac6eec3513500d70",
        "8b9d4c35208930a8fc84390436ee859238220e045f806dcd4be0de40b3e77e7c",
        "06af06d8016c0b49b6cb2680a8d4d8da1281eaeac548d9457a8dd93be398a6d7",
        "9a1fb32f7278ec43d9c9d96565bd0c9a573566cce565228ba03006faf02119fb",
        "cd44e57faf863caba89b8a4cd978722097067ece06b41ddc046ca8c599d35f74",
        "c1340ab7f6bcf72e55d5b741918adc70638de771fdfd528dfac0ee6156c97907",
        "cdbb07185344a7fa83a83835e2489127b5edc814c61cb758028156c8c25a1664",
        "cadbcb64e6d7e2665c3419ee3ca721c4acc14326382126012527cd0ba74029a4",
        "715ba36d7bceeabf9f1440d72c7a32045e32201b821fbac6ac5f040b0794ba2d",
    ]
    assert [hashlib.sha256(request.content).hexdigest() for request in requests] == (
        expected_request_hashes[:expected_calls]
    )


def test_reasoning_mode_role_ledger_rejects_cross_role_call() -> None:
    """A frozen pair cannot consume a generation under the other role."""
    ledger = d5.D5LogicalCallLedger(
        max_logical_calls=12,
        max_physical_attempts=12,
        reasoning_mode_first_pass=True,
    )
    ledger.begin_turn("RM-P1-OFF")
    with pytest.raises(d5.D5CallCapExceeded):
        ledger.reserve("section_worker")
    assert ledger.logical_calls == 0


@pytest.mark.parametrize(
    ("mode", "fixture_id", "invalid"),
    [
        (d5.REASONING_PLANNER_SMOKE_MODE, "RM-PLANNER-SMOKE", False),
        (d5.REASONING_PLANNER_SMOKE_MODE, "RM-PLANNER-SMOKE", True),
        (d5.REASONING_SECTION_SMOKE_MODE, "RM-SECTION-SMOKE", False),
        (d5.REASONING_SECTION_SMOKE_MODE, "RM-SECTION-SMOKE", True),
    ],
)
def test_reasoning_mode_smoke_uses_role_schema_and_one_mock_call(
    tmp_path: Path,
    mode: str,
    fixture_id: str,
    invalid: bool,
) -> None:
    """Both role-specific smoke modes stop after one valid or invalid response."""
    fixture_path = REPO_ROOT / d5.REASONING_MODE_SMOKE_FIXTURES_PATH
    fixtures = json.loads(fixture_path.read_text(encoding="utf-8"))
    fixture = next(item for item in fixtures if item["id"] == fixture_id)
    role = str(fixture["role"])
    rendered = d5._reasoning_mode_observation_input(REPO_ROOT, fixture)
    response_model = (
        d5._S03ObservationResponse if role == "planner" else d5._specialist_smoke_model("section")
    )
    artifact_root = tmp_path / f"{mode}-{'invalid' if invalid else 'valid'}"
    campaign_id = f"{mode}-{'invalid' if invalid else 'valid'}"
    authorization = replace(
        _authorization(campaign_id=campaign_id, artifact_root=str(artifact_root)),
        sdk_max_retries=0,
        planner_smoke_mode=mode,
        planner_smoke_case_id=fixture_id,
        planner_smoke_request_sha256=hashlib.sha256(fixture["request"].encode("utf-8")).hexdigest(),
        planner_smoke_benchmark_sha256=d5._sha256_json(rendered),
        planner_smoke_source_inventory_sha256=d5._sha256_json(fixture),
        planner_smoke_harness_sha256=d5._sha256_file(Path(d5.__file__).resolve()),
        planner_smoke_wire_schema_sha256=d5._sha256_json(response_model.model_json_schema()),
        planner_smoke_sdk_max_retries=0,
        expected_worktree_porcelain=d5._git_porcelain_raw(REPO_ROOT),
    )
    requests: list[httpx.Request] = []
    clients: list[httpx.AsyncClient] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if invalid:
            content = "{}"
        elif role == "planner":
            content = json.dumps(
                {
                    "tasks": [
                        {
                            "ref": "A",
                            "worker": "section",
                            "scope": "thermal",
                            "disposition": "requested",
                            "outcome": "Report the inspected TEMP source unit.",
                            "intent": "informational",
                        }
                    ]
                }
            )
        else:
            content = json.dumps(
                {
                    "decision": {
                        "disposition": "clarification",
                        "explanation": "This smoke response is a typed observation.",
                    },
                    "rationale": "The mock response exercises schema validation only.",
                }
            )
        return httpx.Response(
            200,
            request=request,
            json={
                "choices": [
                    {
                        "message": {"role": "assistant", "content": content},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
            },
        )

    def provider_factory(
        repo_root: Path,
        artifact_root: Path,
        api_key: str,
        *,
        max_retries_override: int | None = None,
        trace_callback: Callable[[dict[str, Any]], None] | None = None,
        **limits: object,
    ) -> object:
        def client_factory(observer: object) -> httpx.AsyncClient:
            client = httpx.AsyncClient(
                transport=httpx.MockTransport(handler),
                event_hooks={
                    "request": [observer.on_request],
                    "response": [observer.on_response],
                },
            )
            client._platform = "Linux"
            clients.append(client)
            return client

        return d5.create_live_adapter(
            repo_root=repo_root,
            artifact_root=artifact_root,
            api_key=api_key,
            project_config=PROJECT_CONFIG,
            request_options=authorization.thinking_control_options,
            require_thinking_control=True,
            max_retries_override=max_retries_override,
            http_client_factory=client_factory,
            trace_callback=trace_callback,
            **limits,
        )

    def endpoint_get(url: str, token: str) -> object:
        assert token == "provider-free-test-token"
        return (
            {"data": [{"id": d5.EXPECTED_MODEL}]}
            if url == PROJECT_CONFIG.model_catalog_url
            else _props()
        )

    try:
        result = d5.execute_live_planner_smoke(
            repo_root=REPO_ROOT,
            authorization=authorization,
            artifact_root=artifact_root,
            endpoint_get=endpoint_get,
            api_key_loader=lambda: "provider-free-test-token",
            static_checker=lambda *_args: {"status": "PASS"},
            provider_factory=provider_factory,
        )
    finally:
        for client in clients:
            asyncio.run(client.aclose())

    assert len(requests) == 1, (
        result.get("status"),
        result.get("terminal", {}).get("reason"),
        result.get("readiness"),
    )
    sent = json.loads(requests[0].content)
    assert sent["chat_template_kwargs"] == {"enable_thinking": True}
    assert sent["max_tokens"] == 4096
    assert sent["temperature"] == 0
    assert sent["response_format"]["json_schema"]["schema"] == response_model.model_json_schema()
    assert hashlib.sha256(requests[0].content).hexdigest() == (
        "c3d9f5971d9255e148ade98ab81ef79794ec5348dbee08433430ceedf76ac5a7"
        if role == "planner"
        else "a9af08eee7db575275854bccf0a76e1939afb6d60c1837c9268c7eb69a8c346c"
    )
    assert result["terminal"]["logical_generation_calls"] == 1
    assert result["terminal"]["physical_generation_attempts"] == 1
    assert result["terminal"]["logical_generation_call_limit"] == 1
    assert result["terminal"]["physical_generation_attempt_limit"] == 1
    assert result["terminal"]["outcome"] == ("SMOKE_CONTRACT_FAIL" if invalid else "SMOKE_PASS")
    assert result["terminal"]["scientific_population_loaded"] is False
    assert result["terminal"]["scientific_campaign_started"] is False
    smoke_paths = d5.EvidencePaths(artifact_root, campaign_id)
    state = json.loads(smoke_paths.state.read_text(encoding="utf-8"))
    assert state["logical_generation_call_limit"] == 1
    assert state["physical_generation_attempt_limit"] == 1
    assert state["downstream_stage_calls"] == {
        "report_worker": 0,
        "section_worker": 0,
        "reconciliation": 0,
        "execution": 0,
        "persistence": 0,
        "render": 0,
        "preview": 0,
    }
    assert d5.verify_smoke_observability(smoke_paths)["terminal_sha256"] == d5._sha256_file(
        smoke_paths.terminal
    )
    assert result["status"] == ("SMOKE_CONTRACT_FAIL" if invalid else "SMOKE_PASS")
    with pytest.raises(d5.D5StaticPreflightError, match="request control is missing"):
        d5.create_live_adapter(
            repo_root=REPO_ROOT,
            artifact_root=REPO_ROOT / "workspace" / "test-live",
            api_key="provider-free-test-token",
            project_config=PROJECT_CONFIG,
            require_thinking_control=True,
            request_options=None,
        )


@pytest.mark.parametrize("role", [None, "section_worker"])
def test_reasoning_mode_smoke_custody_ledger_enforces_one_call_and_attempt(
    role: str | None,
) -> None:
    """The reasoning smoke's D5 ledger rejects a second call before delegation."""
    ledger = d5.D5SmokeCallLedger(
        mode=d5.SMOKE_PLANNER_KIND,
        one_shot_observation=True,
        specialist_role=role,
    )
    generation_role = role or "planner"
    ledger.record_canonical_call_started(1, generation_role)
    assert ledger.physical_attempt(1) == 1
    with pytest.raises(d5.D5CallCapExceeded):
        ledger.record_canonical_call_started(2, generation_role)
    with pytest.raises(d5.D5CallCapExceeded):
        ledger.physical_attempt(1)


def test_real_live_transport_physical_ceiling_fails_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The integrated observer rejects a third attempt at a two-attempt cap."""
    del tmp_path
    from openai import _base_client

    monkeypatch.setattr(_base_client, "get_platform", lambda: "Linux")
    with TemporaryDirectory(dir=REPO_ROOT) as temporary:
        server_root = Path(temporary)
        clients: list[httpx.AsyncClient] = []
        requests: list[httpx.Request] = []
        adapter = d5.create_live_adapter(
            repo_root=server_root,
            artifact_root=server_root / "live",
            api_key="provider-free-test-token",
            project_config=PROJECT_CONFIG,
            require_thinking_control=True,
            request_options=d5._thinking_control_options(),
            http_client_factory=_live_transport_factory(
                retry_count=2,
                clients=clients,
                requests=requests,
            ),
        )
        client = adapter.inner.session.session.compiler.dependencies.planner.backend.delegate.client
        client._platform = "Linux"
        ledger = d5.D5LogicalCallLedger(max_physical_attempts=2)
        observed: list[int] = []
        adapter.bind_call_started(ledger.record_d4_event)
        adapter.bind_call_completed(ledger.record_d4_event)

        def record_attempt(index: int) -> None:
            observed.append(index)
            ledger.physical_attempt(index)

        adapter.bind_physical_attempt(record_attempt)
        try:
            backend = adapter.inner.session.session.compiler.dependencies.planner.backend
            with pytest.raises(ProviderRequestError):
                asyncio.run(
                    backend.generate_structured(
                        _live_planner_request(),
                        response_model=_PlannerWirePlan,
                    )
                )
        finally:
            asyncio.run(clients[0].aclose())
        assert observed[:2] == [1, 1]
        assert observed[2:] == [1]
        assert ledger.physical_attempts == 2
        assert len(requests) == 2


def test_real_live_provider_rejection_is_inconclusive_without_replay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A real provider refusal becomes structured-output INCONCLUSIVE evidence."""
    _require_local_d5_sources()
    from openai import _base_client

    monkeypatch.setattr(_base_client, "get_platform", lambda: "Linux")
    with TemporaryDirectory(dir=REPO_ROOT) as temporary:
        root = Path(temporary)
        artifact_root = root / "live"
        clients: list[httpx.AsyncClient] = []
        requests: list[httpx.Request] = []
        adapter = d5.create_live_adapter(
            repo_root=REPO_ROOT,
            artifact_root=artifact_root,
            api_key="provider-free-test-token",
            project_config=PROJECT_CONFIG,
            require_thinking_control=True,
            request_options=d5._thinking_control_options(),
            http_client_factory=_live_transport_factory(
                retry_count=0,
                failure_mode="provider_rejection",
                clients=clients,
                requests=requests,
            ),
        )
        client = adapter.inner.session.session.compiler.dependencies.planner.backend.delegate.client
        client._platform = "Linux"
        authorization = _authorization(
            campaign_id="provider-rejection",
            artifact_root=str(artifact_root),
        )
        runner = d5.D5CampaignRunner(
            repo_root=REPO_ROOT,
            authorization=authorization,
            paths=d5.EvidencePaths(artifact_root, authorization.campaign_id),
            readiness=_ready(live=True),
            provenance=_provenance(),
        )
        try:
            result = asyncio.run(runner.run(adapter))
        finally:
            asyncio.run(clients[0].aclose())

        assert result["decision"] == "INCONCLUSIVE"
        assert result["attribution"] == "PROVIDER_BOUNDARY / STRUCTURED_OUTPUT"
        assert result["completed_turns"] == 1
        assert result["rows"][0]["failure_category"] == "provider_rejected"
        assert result["rows"][0]["grader_status"] == "INCONCLUSIVE"
        assert len(requests) == 1
        journal = next(artifact_root.glob("*.journal.jsonl"))
        assert "replay" not in journal.read_text(encoding="utf-8").casefold()


def test_real_live_transport_exhaustion_is_not_semantic_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exhausted real transport retries become provider-runtime INCONCLUSIVE."""
    _require_local_d5_sources()
    from openai import _base_client

    monkeypatch.setattr(_base_client, "get_platform", lambda: "Linux")
    with TemporaryDirectory(dir=REPO_ROOT) as temporary:
        root = Path(temporary)
        artifact_root = root / "live"
        clients: list[httpx.AsyncClient] = []
        requests: list[httpx.Request] = []
        adapter = d5.create_live_adapter(
            repo_root=REPO_ROOT,
            artifact_root=artifact_root,
            api_key="provider-free-test-token",
            project_config=PROJECT_CONFIG,
            require_thinking_control=True,
            request_options=d5._thinking_control_options(),
            http_client_factory=_live_transport_factory(
                retry_count=0,
                failure_mode="transport",
                clients=clients,
                requests=requests,
            ),
        )
        client = adapter.inner.session.session.compiler.dependencies.planner.backend.delegate.client
        client._platform = "Linux"
        authorization = _authorization(
            campaign_id="transport-exhaustion",
            artifact_root=str(artifact_root),
        )
        runner = d5.D5CampaignRunner(
            repo_root=REPO_ROOT,
            authorization=authorization,
            paths=d5.EvidencePaths(artifact_root, authorization.campaign_id),
            readiness=_ready(live=True),
            provenance=_provenance(),
        )
        try:
            result = asyncio.run(runner.run(adapter))
        finally:
            asyncio.run(clients[0].aclose())

        assert result["decision"] == "INCONCLUSIVE"
        assert result["attribution"] == "PROVIDER_OR_TRANSPORT_RUNTIME"
        assert result["rows"][0]["failure_category"] == "transport"
        assert result["rows"][0]["grader_status"] == "INCONCLUSIVE"
        assert result["physical_generation_attempts"] == 3
        assert len(requests) == 3


def _smoke_provider_factory(
    *,
    response_mode: str = "ready",
    retry_count: int = 0,
    requests: list[httpx.Request] | None = None,
    clients: list[httpx.AsyncClient] | None = None,
) -> Callable[[Path, Path, str], object]:
    """Build the canonical adapter with an injected, non-network transport."""
    requests = requests if requests is not None else []
    clients = clients if clients is not None else []

    def factory(observer: object) -> httpx.AsyncClient:
        attempts = 0

        async def handler(request: httpx.Request) -> httpx.Response:
            nonlocal attempts
            requests.append(request)
            assert request.url.path == "/v1/chat/completions"
            attempts += 1
            if attempts <= retry_count:
                return httpx.Response(500, request=request)
            if response_mode == "invalid":
                content = '{"status":"NOT_READY"}'
            elif response_mode == "invalid_planner":
                content = '{"not_a_planner_plan":true}'
            elif response_mode == "invalid_json":
                content = "{"
            elif response_mode == "invalid_json_then_planner":
                content = "{" if attempts == 1 else json.dumps(_planner_wire_payload())
            elif response_mode == "schema_invalid_then_planner":
                content = (
                    '{"not_a_planner_plan":true}'
                    if attempts == 1
                    else json.dumps(_planner_wire_payload())
                )
            elif response_mode == "transport_error":
                raise httpx.ConnectError("synthetic transport failure", request=request)
            elif response_mode == "planner":
                content = json.dumps(_planner_wire_payload())
            else:
                content = '{"status":"READY"}'
            return httpx.Response(
                200,
                request=request,
                json={
                    "choices": [
                        {
                            "message": {"role": "assistant", "content": content},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {},
                },
            )

        client = httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            event_hooks={
                "request": [observer.on_request],
                "response": [observer.on_response],
            },
        )
        client._platform = "Linux"
        clients.append(client)
        return client

    def build(
        repo_root: Path,
        artifact_root: Path,
        token: str,
        *,
        max_retries_override: int | None = None,
        trace_callback: Callable[[dict[str, Any]], None] | None = None,
        compile_result_callback: Callable[[Any], None] | None = None,
        section_action_callback: Callable[[dict[str, object]], None] | None = None,
    ) -> object:
        adapter = d5.create_live_adapter(
            repo_root=repo_root,
            artifact_root=artifact_root,
            api_key=token,
            project_config=PROJECT_CONFIG,
            request_options=d5._thinking_control_options(),
            require_thinking_control=True,
            max_retries_override=max_retries_override,
            http_client_factory=factory,
            trace_callback=trace_callback,
            compile_result_callback=compile_result_callback,
            section_action_callback=section_action_callback,
        )
        client = adapter.inner.session.session.compiler.dependencies.planner.backend.delegate.client
        client._platform = "Linux"
        return adapter

    return build


def test_canonical_adapter_retry_override_is_opt_in(tmp_path: Path) -> None:
    """Only the explicit planner-smoke override differs from project retry policy."""
    observed: list[int] = []
    for index, override in enumerate((None, 0)):
        clients: list[httpx.AsyncClient] = []
        build = _smoke_provider_factory(clients=clients)
        adapter = build(
            REPO_ROOT,
            tmp_path / f"adapter-{index}",
            "test-only-token",
            max_retries_override=override,
        )
        client = adapter.inner.session.session.compiler.dependencies.planner.backend.delegate.client
        observed.append(client.max_retries)
        asyncio.run(d5._close_binding_smoke_adapter(adapter))

    assert observed == [PROJECT_CONFIG.provider.max_retries, 0]


def _planner_wire_payload() -> dict[str, object]:
    """Return one deterministic, schema-valid response for the production planner."""
    return {
        "version": "wellplot.semantic-plan.v2",
        "summary": "Add the requested curve to the main log.",
        "section_tasks": [
            {
                "goal": "Add the requested curve to the main log.",
                "capability_ids": ["section.log_plot"],
                "existing_section_hint": "Main Log",
                "scope_ref": "main_log",
                "source_hints": ["approved_las"],
                "operations": [
                    {
                        "local_ref": "main_log_section",
                        "scope_ref": "main_log",
                        "verb": "ENSURE",
                        "object_kind": "section",
                        "semantic_ref": "main_log_section",
                    }
                ],
            }
        ],
        "unresolved_requirements": [],
        "unresolved_semantics": [],
    }


class _PlannerOnlyBackend:
    """Fake the wire response while exercising the production SemanticPlanner."""

    def __init__(self, *, payload: object, invalid: bool = False) -> None:
        self.payload = payload
        self.invalid = invalid
        self.requests: list[StructuredGenerationRequest] = []
        self.response_models: list[type[BaseModel]] = []
        self.closed = False
        self.delegate = self
        self.client = self

    async def generate_structured(
        self,
        request: StructuredGenerationRequest,
        *,
        response_model: type[BaseModel],
    ) -> StructuredGenerationResult[BaseModel]:
        self.requests.append(request)
        self.response_models.append(response_model)
        payload = {"invalid": True} if self.invalid else self.payload
        value = response_model.model_validate(payload)
        return StructuredGenerationResult(value=value, metrics=ProviderMetrics())

    async def close(self) -> None:
        self.closed = True


def _planner_only_adapter(
    backend: _PlannerOnlyBackend, trace_events: list[dict[str, object]]
) -> object:
    """Expose only the canonical adapter attributes the smoke owns."""

    def trace(event: dict[str, object]) -> None:
        trace_events.append(event)
        if event.get("event") == "PLANNER_GENERATION_PASS":
            raise d5._PlannerOnlyWireCaptured

    planner = SemanticPlanner(
        backend=backend,
        registry=create_builtin_registry(),
        trace_callback=trace,
    )
    session = SimpleNamespace(
        compiler=SimpleNamespace(dependencies=SimpleNamespace(planner=planner)),
        config=SimpleNamespace(
            timeout_seconds=5.0,
            planner_temperature=0.0,
            max_output_tokens=None,
        ),
    )
    return SimpleNamespace(inner=SimpleNamespace(session=SimpleNamespace(session=session)))


def test_planner_only_smoke_calls_production_planner_and_stops() -> None:
    """The smoke captures structured planner output and does not enter execution."""
    payload = _planner_wire_payload()
    _PlannerWirePlan.model_validate(payload)
    backend = _PlannerOnlyBackend(payload=payload)
    events: list[dict[str, object]] = []
    adapter = _planner_only_adapter(backend, events)
    document = AuthoringDocumentSpec.model_validate(
        {
            "name": "Planner-only test",
            "sections": [
                {
                    "id": "main-log",
                    "title": "Main Log",
                    "tracks": [
                        {
                            "id": "main-track",
                            "title": "Main Log",
                            "kind": "normal",
                            "width_mm": 30,
                        }
                    ],
                }
            ],
        }
    )
    from wellplot.agent.inspection import AuthoringInspectionFacade

    result, error, cleanup_error = asyncio.run(
        d5._run_planner_only_and_close(
            adapter,
            request="Plot Gamma Ray.",
            document_summary=AuthoringInspectionFacade(document).planner_summary(),
            source_summary={
                "version": "cm56r3.source-summary.v1",
                "sources": [
                    {
                        "labels": ["approved_las"],
                        "channels": [
                            {"mnemonic": "GR", "kind": "scalar", "unit": "gAPI"},
                            {"mnemonic": "CGR", "kind": "scalar", "unit": "gAPI"},
                            {"mnemonic": "GRD", "kind": "scalar", "unit": "gAPI"},
                        ],
                        "inspection_state": "inspected",
                    }
                ],
            },
        )
    )

    assert isinstance(error, d5._PlannerOnlyWireCaptured)
    assert cleanup_error is None
    assert result is None
    assert backend.closed
    assert backend.response_models == [_PlannerWirePlan]
    assert len(backend.requests) == 1
    captured = next(event for event in events if event.get("event") == "PLANNER_GENERATION_PASS")
    assert captured["response_schema"] == "_PlannerWirePlan"
    assert _PlannerWirePlan.model_validate(captured["validated_response"])
    assert not d5._planner_smoke_downstream_events(events, {"planner": 1})


def test_planner_only_smoke_rejects_invalid_structured_output() -> None:
    """Schema-invalid planner output does not produce a successful smoke result."""
    backend = _PlannerOnlyBackend(payload={"invalid": True}, invalid=True)
    events: list[dict[str, object]] = []
    adapter = _planner_only_adapter(backend, events)
    document = AuthoringDocumentSpec.model_validate(
        {
            "name": "Planner-only test",
            "sections": [
                {
                    "id": "main-log",
                    "title": "Main Log",
                    "tracks": [
                        {
                            "id": "main-track",
                            "title": "Main Log",
                            "kind": "normal",
                            "width_mm": 30,
                        }
                    ],
                }
            ],
        }
    )
    from wellplot.agent.inspection import AuthoringInspectionFacade

    result, error, cleanup_error = asyncio.run(
        d5._run_planner_only_and_close(
            adapter,
            request="Plot Gamma Ray.",
            document_summary=AuthoringInspectionFacade(document).planner_summary(),
            source_summary={"version": "cm56r3.source-summary.v1", "sources": []},
        )
    )

    assert result is None
    assert error is not None
    assert cleanup_error is None
    assert backend.closed
    assert not d5._planner_smoke_downstream_events(events, {"planner": 0})


def test_planner_smoke_worktree_allowlist_is_exact_and_raw(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The pinned entries are accepted verbatim and any additional drift fails."""
    expected = d5.A10_SEM_02_EXPECTED_WORKTREE_PORCELAIN
    observed = {"value": expected}
    monkeypatch.setattr(d5, "_git_porcelain_raw", lambda _root: observed["value"])
    d5._require_exact_planner_worktree(REPO_ROOT, expected)

    observed["value"] = expected + "?? unexpected.txt\n"
    with pytest.raises(d5.D5StaticPreflightError, match="exact allowlist"):
        d5._require_exact_planner_worktree(REPO_ROOT, expected)


def test_git_porcelain_capture_preserves_status_columns_and_newline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Raw Git porcelain is not normalized with strip or whitespace trimming."""
    raw = " M examples/notebook.ipynb\n?? examples/families/\n"
    monkeypatch.setattr(d5.subprocess, "check_output", lambda *_args, **_kwargs: raw)
    assert d5._git_porcelain_raw(REPO_ROOT) == raw


def _planner_case_authorization(
    tmp_path: Path,
    case_id: str,
) -> d5.D5Authorization:
    """Pin one frozen benchmark case and its inventory-backed source for tests."""
    benchmark_path = REPO_ROOT / d5.A10_SEM_01_BENCHMARK
    inventory_path = REPO_ROOT / d5.A10_SEM_01_SOURCE_INVENTORY
    benchmark = json.loads(benchmark_path.read_text(encoding="utf-8"))
    case = next(item for item in benchmark["cases"] if item["id"] == case_id)
    source_key = case["source"]
    source_path = d5.A10_SEM_02_SOURCE_PATH_BY_KEY[source_key]
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    source_row = next(row for row in inventory["sources"] if row["path"] == source_path)
    campaign_id = f"planner-only-{case_id.lower()}"
    return replace(
        _authorization(
            campaign_id=campaign_id,
            artifact_root=str(tmp_path / campaign_id),
        ),
        implementation_checkpoint="synthetic-checkpoint",
        planner_smoke_mode=d5.SMOKE_PLANNER_KIND,
        planner_smoke_case_id=case_id,
        planner_smoke_request_sha256=hashlib.sha256(case["request"].encode("utf-8")).hexdigest(),
        planner_smoke_benchmark_sha256=d5._sha256_file(benchmark_path),
        planner_smoke_source_inventory_sha256=d5._sha256_file(inventory_path),
        planner_smoke_source_sha256=source_row["sha256"],
        planner_smoke_harness_sha256=d5._sha256_file(
            REPO_ROOT / "scripts/nlp_d5_live_semantic_qualification.py"
        ),
        planner_smoke_wire_schema_sha256=d5._planner_wire_schema_sha256(),
        planner_smoke_sdk_max_retries=0,
        expected_worktree_porcelain=d5.A10_SEM_02_EXPECTED_WORKTREE_PORCELAIN,
    )


def test_planner_smoke_selects_only_authorized_frozen_case() -> None:
    """The case selector reads the exact frozen request and source, never gold."""
    _require_local_d5_sources()
    authorization = _planner_case_authorization(Path("/tmp"), "A04")
    selected = d5._planner_smoke_case(REPO_ROOT, authorization, case_id="A04")

    assert selected["request"] == "Plot the physical CBL channel."
    assert selected["source_key"] == "cbl_repeat_dlis"
    assert selected["source_path"] == "workspace/data/CBL_Repeat.dlis"
    assert selected["source_format"] == "dlis"
    assert "gold" not in selected
    assert "expected" not in selected
    with pytest.raises(d5.D5StaticPreflightError, match="does not match its authority"):
        d5._planner_smoke_case(REPO_ROOT, authorization, case_id="B01")


def test_planner_smoke_unknown_case_and_benchmark_drift_fail_closed() -> None:
    """Unknown IDs and changed frozen benchmark bytes are rejected pre-call."""
    authorization = _planner_case_authorization(Path("/tmp"), "B01")
    unknown = replace(authorization, planner_smoke_case_id="UNKNOWN")
    with pytest.raises(d5.D5StaticPreflightError, match="missing or not unique"):
        d5._planner_smoke_case(REPO_ROOT, unknown)

    drifted = replace(authorization, planner_smoke_benchmark_sha256="0" * 64)
    with pytest.raises(d5.D5StaticPreflightError, match="benchmark custody drifted"):
        d5._planner_smoke_case(REPO_ROOT, drifted)


@pytest.mark.parametrize(
    (
        "response_mode",
        "expected_status",
        "expected_generation_calls",
        "expected_physical_requests",
        "first_pass_schema_valid",
        "eventual_schema_valid",
        "correction_success",
        "final_structured_status",
        "schema_correction_prompt",
    ),
    [
        pytest.param(
            "planner",
            "SMOKE_PASS",
            1,
            1,
            True,
            True,
            False,
            "VALID_FIRST_PASS",
            False,
            id="valid-wire-response",
        ),
        pytest.param(
            "invalid_json_then_planner",
            "SMOKE_PASS",
            2,
            2,
            False,
            True,
            True,
            "VALID_AFTER_CORRECTION",
            False,
            id="native-invalid-json-correction-recovers",
        ),
        pytest.param(
            "schema_invalid_then_planner",
            "SMOKE_PASS",
            2,
            2,
            False,
            True,
            True,
            "VALID_AFTER_CORRECTION",
            True,
            id="native-schema-correction-recovers",
        ),
        pytest.param(
            "invalid_json",
            "SMOKE_CONTRACT_FAIL",
            2,
            2,
            False,
            False,
            False,
            "INVALID_AFTER_CORRECTION",
            False,
            id="native-correction-exhausted",
        ),
        pytest.param(
            "transport_error",
            "SMOKE_PROVIDER_INCONCLUSIVE",
            1,
            1,
            None,
            False,
            False,
            "TRANSPORT_OR_PROVIDER_FAILURE",
            False,
            id="one-retryable-transport-failure-no-retry",
        ),
    ],
)
@pytest.mark.parametrize(
    ("case_id", "source_key"),
    [
        pytest.param("B01", "approved_las", id="b01-approved-las"),
        pytest.param("A04", "cbl_repeat_dlis", id="other-frozen-dlis-case"),
    ],
)
def test_planner_only_smoke_uses_existing_custody_and_stops_at_wire(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    response_mode: str,
    expected_status: str,
    expected_generation_calls: int,
    expected_physical_requests: int,
    first_pass_schema_valid: bool | None,
    eventual_schema_valid: bool,
    correction_success: bool,
    final_structured_status: str,
    schema_correction_prompt: bool,
    case_id: str,
    source_key: str,
) -> None:
    """Native planner correction is bounded, recorded, and never enters authoring."""
    _require_local_d5_sources()
    authorization = _planner_case_authorization(tmp_path, case_id)
    benchmark = json.loads((REPO_ROOT / d5.A10_SEM_01_BENCHMARK).read_text(encoding="utf-8"))
    case = next(item for item in benchmark["cases"] if item["id"] == case_id)
    clients: list[httpx.AsyncClient] = []
    requests: list[httpx.Request] = []
    provider_factory = _smoke_provider_factory(
        response_mode=response_mode,
        requests=requests,
        clients=clients,
    )
    adapters: list[object] = []

    def prepare_fake_readiness(**kwargs: object) -> object:
        build_provider = kwargs["provider_factory"]
        adapter = build_provider("test-only-token")
        adapters.append(adapter)
        return SimpleNamespace(
            adapter=adapter,
            projection=SimpleNamespace(
                as_dict=lambda: {
                    "model_catalog": [d5.EXPECTED_MODEL],
                    "thinking_off": True,
                    "structured_output_contract": "json_schema",
                }
            ),
            endpoint_calls=(),
        )

    monkeypatch.setattr(d5, "_require_exact_planner_worktree", lambda *_args: None)
    monkeypatch.setattr(
        d5,
        "_git_porcelain_raw",
        lambda _root: d5.A10_SEM_02_EXPECTED_WORKTREE_PORCELAIN,
    )
    monkeypatch.setattr(d5, "prepare_readiness", prepare_fake_readiness)
    result = d5.execute_live_planner_smoke(
        repo_root=REPO_ROOT,
        authorization=authorization,
        artifact_root=Path(authorization.artifact_root),
        api_key_loader=lambda: "test-only-token",
        static_checker=lambda *_args: {"status": "PASS", "mode": "test"},
        provider_factory=provider_factory,
        case_id=case_id,
    )

    assert result["status"] == expected_status
    terminal = result["terminal"]
    assert terminal["mode"] == "canonical_planner_only_smoke"
    assert terminal["logical_planner_invocations"] == 1
    assert terminal["logical_generation_calls"] == expected_generation_calls
    assert terminal["provider_calls"] == expected_generation_calls
    assert terminal["physical_generation_attempts"] == expected_physical_requests
    assert terminal["transport_retries"] == 0
    client = adapters[0].inner.session.session.compiler.dependencies.planner.backend.delegate.client
    assert client.max_retries == 0
    assert len(requests) == expected_physical_requests
    for request in requests:
        request_body = request.content.decode("utf-8")
        assert case["request"] in request_body
        assert source_key in request_body
        assert case["expected"] not in request_body
        assert '"gold"' not in request_body
    state = json.loads(
        (Path(authorization.artifact_root) / f"{authorization.campaign_id}.state.json").read_text()
    )
    assert state["mode"] == "canonical_planner_only_smoke"
    assert state["physical_generation_attempts"] == expected_physical_requests
    assert state["planner_smoke_case_id"] == case_id
    assert state["numeric_sample_apis_invoked"] is False
    assert state["logical_planner_invocations"] == 1
    correction_used = expected_generation_calls == 2
    assert state["initial_generation_requests"] == 1
    assert state["correction_generation_requests"] == int(correction_used)
    assert state["initial_physical_generation_requests"] == 1
    assert state["correction_physical_generation_requests"] == int(correction_used)
    assert state["correction_path_entered"] is correction_used
    assert state["first_pass_schema_valid"] is first_pass_schema_valid
    assert state["eventual_schema_valid"] is eventual_schema_valid
    assert state["correction_success"] is correction_success
    assert state["transport_retries"] == 0
    assert state["final_structured_output_status"] == final_structured_status
    journal = [
        json.loads(line)
        for line in (
            Path(authorization.artifact_root) / f"{authorization.campaign_id}.journal.jsonl"
        )
        .read_text()
        .splitlines()
    ]
    attempts = [row for row in journal if row["event"] == "smoke_physical_attempt"]
    expected_purposes = ["INITIAL_GENERATION"]
    if correction_used:
        expected_purposes.append("STRUCTURED_OUTPUT_CORRECTION")
    assert [row["generation_purpose"] for row in attempts] == expected_purposes
    assert state["downstream_stage_calls"] == {
        "report_worker": 0,
        "section_worker": 0,
        "reconciliation": 0,
        "execution": 0,
        "persistence": 0,
        "render": 0,
        "preview": 0,
    }
    if case_id == "B01":
        diagnostic_path = (
            Path(authorization.artifact_root)
            / f"{authorization.campaign_id}.planner-wire-diagnostics.jsonl"
        )
        assert diagnostic_path.stat().st_mode & 0o777 == 0o600
        assert (
            terminal["observability_artifacts"][diagnostic_path.name]
            == hashlib.sha256(diagnostic_path.read_bytes()).hexdigest()
        )
        diagnostics = [
            json.loads(line) for line in diagnostic_path.read_text(encoding="utf-8").splitlines()
        ]
        assert state["planner_wire_diagnostic_capture_status"] == "READY"
        assert state["planner_wire_diagnostic_records"] == len(diagnostics)
        wire_requests = [row for row in diagnostics if row["event"] == "physical_request"]
        wire_responses = [row for row in diagnostics if row["event"] == "physical_response"]
        logical_results = [row for row in diagnostics if row["event"] == "logical_call_result"]
        assert len(wire_requests) == len(requests) == expected_physical_requests
        assert len(wire_responses) == (
            0 if response_mode == "transport_error" else expected_physical_requests
        )
        assert len(logical_results) == expected_generation_calls
        for index, (capture, request) in enumerate(zip(wire_requests, requests, strict=True)):
            exact_body = request.content
            assert base64.b64decode(capture["request_body_base64"]) == exact_body
            assert capture["request_sha256"] == hashlib.sha256(exact_body).hexdigest()
            request_json = json.loads(exact_body)
            assert capture["request_json"] == request_json
            assert isinstance(request_json["messages"], list)
            assert request_json["response_format"]["type"] == "json_schema"
            assert request_json["response_format"]["json_schema"]["schema"]
            assert capture["generation_purpose"] == (
                "INITIAL_GENERATION" if index == 0 else "STRUCTURED_OUTPUT_CORRECTION"
            )
        if response_mode == "invalid_json_then_planner":
            expected_responses = ["{", json.dumps(_planner_wire_payload())]
        elif response_mode == "schema_invalid_then_planner":
            expected_responses = [
                '{"not_a_planner_plan":true}',
                json.dumps(_planner_wire_payload()),
            ]
        elif response_mode == "invalid_json":
            expected_responses = ["{", "{"]
        elif response_mode == "transport_error":
            expected_responses = []
        else:
            expected_responses = [json.dumps(_planner_wire_payload())]
        assert [row["assistant_content"] for row in wire_responses] == expected_responses
        if expected_generation_calls == 2:
            assert logical_results[0]["response_reason"] in {"invalid_json", "schema_validation"}
            if logical_results[0]["response_reason"] == "schema_validation":
                assert logical_results[0]["validation_shape"]
            correction_message = wire_requests[1]["request_json"]["messages"][-1]["content"]
            assert ("Schema correction context:" in correction_message) is schema_correction_prompt
    if response_mode in {
        "planner",
        "invalid_json_then_planner",
        "schema_invalid_then_planner",
    }:
        assert state["planner_result_status"] == "SCHEMA_VALIDATED_WIRE_CAPTURED"
        assert state["planner_result_schema_valid"] is True
        wire = json.loads(
            (
                Path(authorization.artifact_root)
                / f"{authorization.campaign_id}.planner-wire-response.jsonl"
            )
            .read_text()
            .splitlines()[0]
        )
        assert wire["response_schema"] == "_PlannerWirePlan"
        correction_used = response_mode != "planner"
        assert wire["attempt"] == (2 if correction_used else 1)
        assert _PlannerWirePlan.model_validate(wire["validated_response"])
        if correction_used:
            request_text = requests[1].content.decode("utf-8")
            assert ("Schema correction context:" in request_text) is schema_correction_prompt
    elif response_mode == "transport_error":
        assert state["planner_result_status"] == "NOT_REACHED"
        assert state["planner_result_schema_valid"] is False
        assert terminal["outcome"] == "SMOKE_PROVIDER_INCONCLUSIVE"
    else:
        assert state["planner_result_status"] == "NOT_REACHED"
        assert state["planner_result_schema_valid"] is False
        assert terminal["outcome"] == "SMOKE_CONTRACT_FAIL"
    assert not [client for client in clients if not client.is_closed]


@pytest.mark.parametrize(
    ("smoke_request", "expected_reason"),
    [
        (
            "Track gamma: normal, width 30 mm. Track gamma: normal, width 32 mm.",
            "request_compilation_conflicting",
        ),
        (
            "In the Main Log section, use GR_STGC on a linear scale from 0 to 150.",
            "request_compilation_coverage_failure",
        ),
    ],
)
def test_binding_smoke_rejects_invalid_request_before_readiness(
    tmp_path: Path,
    smoke_request: str,
    expected_reason: str,
) -> None:
    """Invalid engineering requests are sealed before credentials or endpoint access."""
    artifact_root = tmp_path / "invalid-binding-smoke"
    authorization = _authorization(
        campaign_id="invalid-binding-smoke",
        artifact_root=str(artifact_root),
    )
    calls = {"credential": 0, "endpoint": 0, "provider": 0}

    def endpoint_get(_url: str, _token: str) -> object:
        calls["endpoint"] += 1
        raise AssertionError("invalid request must not reach readiness")

    def provider_factory(*_args: object, **_kwargs: object) -> object:
        calls["provider"] += 1
        raise AssertionError("invalid request must not construct a provider")

    result = d5.execute_live_binding_smoke(
        repo_root=REPO_ROOT,
        authorization=authorization,
        artifact_root=artifact_root,
        logfile_path=REPO_ROOT / "missing-demo-log.yaml",
        request=smoke_request,
        endpoint_get=endpoint_get,
        api_key_loader=lambda: calls.__setitem__("credential", calls["credential"] + 1) or "unused",
        static_checker=lambda *_args: {"status": "PASS"},
        provider_factory=provider_factory,
    )

    assert result["status"] == "SMOKE_CONTRACT_FAIL"
    assert result["terminal"]["reason"] == expected_reason
    assert result["terminal"]["endpoint_calls"] == 0
    assert result["terminal"]["logical_generation_calls"] == 0
    assert result["terminal"]["physical_generation_attempts"] == 0
    assert calls == {"credential": 0, "endpoint": 0, "provider": 0}
    request_record = json.loads(
        (artifact_root / f"{authorization.campaign_id}.binding-request.json").read_text()
    )
    compilation = json.loads(
        (
            artifact_root / f"{authorization.campaign_id}.binding-request-compilation.json"
        ).read_text()
    )
    assert request_record["request"] == smoke_request
    assert compilation["status"] == (
        "CONFLICTING" if "conflicting" in expected_reason else "COVERAGE_FAILURE"
    )
    journal = (artifact_root / f"{authorization.campaign_id}.journal.jsonl").read_text()
    assert "SMOKE_STARTED" not in journal


def test_binding_smoke_request_is_frozen_and_provider_free_qualified() -> None:
    """The sole live request has one scope and two explicit distinct track bindings."""
    request = d5.SMOKE_BINDING_REQUEST
    compilation = d5.compile_request_contract(request)

    assert hashlib.sha256(request.encode()).hexdigest() == d5.SMOKE_BINDING_REQUEST_SHA256
    assert compilation.status.value == "EXTRACTION_COMPLETE"
    assert d5._binding_smoke_contract_issue(request, compilation) is None
    assert len(compilation.requirements.scopes.scopes) == 1
    assert {
        item.owner_ref
        for item in compilation.requirements.requirements
        if item.owner_kind.value == "track" and item.field == "kind"
    } == {"bond_index", "gamma_ray"}
    track_facts = {
        (item.owner_ref, item.field): item.value
        for item in compilation.requirements.requirements
        if item.owner_kind.value == "track"
    }
    assert track_facts == {
        ("bond_index", "kind"): "normal",
        ("bond_index", "title"): "Bond Index",
        ("bond_index", "width_mm"): 34.0,
        ("gamma_ray", "kind"): "normal",
        ("gamma_ray", "title"): "Gamma Ray",
        ("gamma_ray", "width_mm"): 26.0,
    }
    assert {
        item.value
        for item in compilation.requirements.requirements
        if item.owner_kind.value == "binding" and item.field == "channel"
    } == {"BI", "GR_STGC"}

    without_track_titles = compilation.model_copy(
        update={
            "requirements": compilation.requirements.model_copy(
                update={
                    "requirements": tuple(
                        item
                        for item in compilation.requirements.requirements
                        if not (item.owner_kind.value == "track" and item.field == "title")
                    )
                }
            )
        }
    )
    assert (
        d5._binding_smoke_contract_issue(request, without_track_titles)
        == "binding_smoke_track_shape_invalid"
    )


def test_binding_smoke_persists_valid_request_before_readiness(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The exact accepted request and compilation are durable before the first GET."""
    artifact_root = tmp_path / "valid-binding-preflight"
    authorization = _authorization(
        campaign_id="valid-binding-preflight",
        artifact_root=str(artifact_root),
    )
    monkeypatch.setattr(
        "wellplot.agent.direct_notebook._load_document_context",
        lambda *_args, **_kwargs: SimpleNamespace(document=None, source_candidates=()),
    )
    monkeypatch.setattr(
        d5,
        "_binding_smoke_asset_identities",
        lambda *_args: [
            {
                "asset_id": "demo",
                "relative_path": "tests/fixtures/demo.las",
                "path_basename": "demo.las",
                "format": "las",
                "size_bytes": 1,
                "sha256": "b" * 64,
            }
        ],
    )
    compile_request = d5.compile_request_contract

    def assert_request_persisted_first(request: str) -> d5.RequestCompilationResult:
        request_path = artifact_root / f"{authorization.campaign_id}.binding-request.json"
        assert request_path.is_file()
        assert json.loads(request_path.read_text())["request"] == request
        return compile_request(request)

    monkeypatch.setattr(d5, "compile_request_contract", assert_request_persisted_first)
    observed_request_artifacts: list[bool] = []
    provider_calls = 0

    def endpoint_get(_url: str, _token: str) -> object:
        observed_request_artifacts.append(
            (artifact_root / f"{authorization.campaign_id}.binding-request.json").is_file()
            and (
                artifact_root / f"{authorization.campaign_id}.binding-request-compilation.json"
            ).is_file()
        )
        raise d5.D5ReadinessError("endpoint_server_error", 1)

    def provider_factory(*_args: object, **_kwargs: object) -> object:
        nonlocal provider_calls
        provider_calls += 1
        raise AssertionError("readiness failed before provider construction")

    result = d5.execute_live_binding_smoke(
        repo_root=REPO_ROOT,
        authorization=authorization,
        artifact_root=artifact_root,
        logfile_path=REPO_ROOT / "demo.log.yaml",
        endpoint_get=endpoint_get,
        api_key_loader=lambda: "provider-free-token",
        static_checker=lambda *_args: {"status": "PASS"},
        provider_factory=provider_factory,
    )

    assert observed_request_artifacts == [True]
    assert provider_calls == 0
    assert result["status"] == "SMOKE_NOT_READY"
    assert result["terminal"]["endpoint_calls"] == 1
    assert result["terminal"]["logical_generation_calls"] == 0
    compilation = json.loads(
        (
            artifact_root / f"{authorization.campaign_id}.binding-request-compilation.json"
        ).read_text()
    )
    assert compilation["status"] == "EXTRACTION_COMPLETE"


def test_canonical_facade_projects_planner_failure_without_worker_dispatch() -> None:
    """A compiler-level PlannerSemanticFailure remains a safe zero-worker result."""

    class _NoCallBackend:
        calls = 0

        async def generate_structured(self, *_args: object, **_kwargs: object) -> object:
            self.calls += 1
            raise AssertionError("conflicting request must fail before provider delegation")

    backend = _NoCallBackend()
    context = _load_document_context(
        REPO_ROOT / "tests/fixtures/agentic_cbl/cased_hole_starter.log.yaml",
        root=REPO_ROOT,
    )
    observed: list[CodeModeCompileResult] = []
    facade = create_canonical_compile_facade(
        backend=backend,
        server_root=REPO_ROOT,
        result_callback=observed.append,
    )
    result = asyncio.run(
        facade.compile(
            request="Track gamma: normal, width 30 mm. Track gamma: normal, width 32 mm.",
            mode="revise",
            document=context.document,
            source_candidates=tuple(source._internal() for source in context.source_candidates),
            timeout_seconds=5.0,
        )
    )

    assert result.success is False
    assert result.merged_intent is None
    assert result.workers == ()
    assert result.metrics.worker_count == 0
    assert result.diagnostics[0].stage == "planner"
    assert result.diagnostics[0].code == "planner.request_compilation_conflicting"
    assert observed == [result]
    assert backend.calls == 0


def test_facade_projects_attachment_rejection_without_worker_dispatch() -> None:
    """Expected attachment errors become planner diagnostics, not harness exceptions."""

    class _UnexpectedSectionBackend:
        calls = 0

        async def generate_structured(
            self,
            _request: StructuredGenerationRequest,
            *,
            response_model: type[BaseModel],
        ) -> StructuredGenerationResult[BaseModel]:
            self.calls += 1
            payload = {
                "version": "wellplot.semantic-plan.v2",
                "summary": "Add a track to Main Log.",
                "section_tasks": [
                    {
                        "goal": "Add a normal Gamma Ray track.",
                        "capability_ids": ["track.normal", "binding.curve"],
                        "existing_section_hint": "Unrequested Section",
                        "scope_ref": "main_log",
                        "operations": [
                            {
                                "local_ref": "create_gamma_ray_track",
                                "scope_ref": "main_log",
                                "verb": "CREATE",
                                "object_kind": "track",
                                "semantic_ref": "gamma_ray_track",
                            }
                        ],
                        "requirements": ["Plot GR."],
                    }
                ],
            }
            return StructuredGenerationResult(
                value=response_model.model_validate(payload),
                metrics=ProviderMetrics(),
            )

    backend = _UnexpectedSectionBackend()
    context = _load_document_context(
        REPO_ROOT / "tests/fixtures/agentic_cbl/cased_hole_starter.log.yaml",
        root=REPO_ROOT,
    )
    facade = create_canonical_compile_facade(backend=backend, server_root=REPO_ROOT)
    result = asyncio.run(
        facade.compile(
            request=("In the Main Log section, plot GR."),
            mode="reconstruct",
            document=context.document,
            source_candidates=tuple(source._internal() for source in context.source_candidates),
            timeout_seconds=5.0,
        )
    )

    assert result.success is False
    assert result.workers == ()
    assert result.diagnostics[0].stage == "planner"
    assert result.diagnostics[0].code == "planner.unexpected_scope_assignment"
    assert backend.calls == 1


def test_binding_smoke_exhausted_duplicate_scope_correction_is_contract_failure(
    tmp_path: Path,
) -> None:
    """Two rejected planner outputs remain a contract failure with zero worker calls."""
    artifact_root = tmp_path / "binding-duplicate-scope-exhausted"
    authorization = _authorization(
        campaign_id="binding-duplicate-scope-exhausted",
        artifact_root=str(artifact_root),
    )
    duplicate_plan = {
        "version": "wellplot.semantic-plan.v2",
        "summary": "Add both requested tracks to Main Log.",
        "section_tasks": [
            {
                "goal": "Add the Bond Index track and bind BI with the requested scale.",
                "capability_ids": ["track.normal", "binding.curve"],
                "existing_section_hint": "Main Log",
                "scope_ref": "main_log",
                "operations": [
                    {
                        "local_ref": "create_bond_index_track",
                        "scope_ref": "main_log",
                        "verb": "CREATE",
                        "object_kind": "track",
                        "semantic_ref": "bond_index_track",
                    }
                ],
                "source_hints": ["CBL_Main_REV1.las"],
                "requirements": [
                    "Track Title: Bond Index",
                    "Track Kind: normal",
                    "Track Width: 34 mm",
                    "Binding Source Mnemonic: BI",
                    "Binding Scale Type: linear",
                    "Binding Scale Min: 0",
                    "Binding Scale Max: 1",
                ],
                "constraints": [],
            },
            {
                "goal": "Add the Gamma Ray track and bind GR_STGC with the requested scale.",
                "capability_ids": ["track.normal", "binding.curve"],
                "existing_section_hint": "Main Log",
                "scope_ref": "main_log",
                "operations": [
                    {
                        "local_ref": "create_gamma_ray_track",
                        "scope_ref": "main_log",
                        "verb": "CREATE",
                        "object_kind": "track",
                        "semantic_ref": "gamma_ray_track",
                    }
                ],
                "source_hints": ["CBL_Main_REV1.las"],
                "requirements": [
                    "Track Title: Gamma Ray",
                    "Track Kind: normal",
                    "Track Width: 26 mm",
                    "Binding Source Mnemonic: GR_STGC",
                    "Binding Scale Type: linear",
                    "Binding Scale Min: 0",
                    "Binding Scale Max: 150",
                ],
                "constraints": [],
            },
        ],
    }
    model_requests: list[httpx.Request] = []
    schema_names: list[str] = []
    clients: list[httpx.AsyncClient] = []
    compile_results: list[CodeModeCompileResult] = []

    def client_factory(observer: object) -> httpx.AsyncClient:
        async def handler(request: httpx.Request) -> httpx.Response:
            model_requests.append(request)
            body = json.loads(request.content)
            schema_names.append(body["response_format"]["json_schema"]["name"])
            return httpx.Response(
                200,
                request=request,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": json.dumps(duplicate_plan),
                            },
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                },
            )

        client = httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            event_hooks={
                "request": [observer.on_request],
                "response": [observer.on_response],
            },
        )
        client._platform = "Linux"
        clients.append(client)
        return client

    def provider_factory(
        repo_root: Path,
        smoke_root: Path,
        token: str,
        *,
        trace_callback: Callable[[dict[str, Any]], None] | None = None,
        compile_result_callback: Callable[[Any], None] | None = None,
        section_action_callback: Callable[[dict[str, object]], None] | None = None,
    ) -> object:
        def capture_compile_result(result: CodeModeCompileResult) -> None:
            compile_results.append(result)
            if compile_result_callback is not None:
                compile_result_callback(result)

        adapter = d5.create_live_adapter(
            repo_root=repo_root,
            artifact_root=smoke_root,
            api_key=token,
            project_config=PROJECT_CONFIG,
            request_options=d5._thinking_control_options(),
            require_thinking_control=True,
            http_client_factory=client_factory,
            trace_callback=trace_callback,
            compile_result_callback=capture_compile_result,
            section_action_callback=section_action_callback,
        )
        client = adapter.inner.session.session.compiler.dependencies.planner.backend.delegate.client
        client._platform = "Linux"
        return adapter

    def endpoint_get(url: str, token: str) -> object:
        assert token == "provider-free-token"
        if url == PROJECT_CONFIG.model_catalog_url:
            return {"data": [{"id": d5.EXPECTED_MODEL}]}
        assert url == PROJECT_CONFIG.props_url
        return _props()

    try:
        result = d5.execute_live_binding_smoke(
            repo_root=REPO_ROOT,
            authorization=authorization,
            artifact_root=artifact_root,
            logfile_path=REPO_ROOT / "examples/cbl_main.log.yaml",
            endpoint_get=endpoint_get,
            api_key_loader=lambda: "provider-free-token",
            static_checker=lambda *_args: {"status": "PASS"},
            provider_factory=provider_factory,
        )
    finally:
        for client in clients:
            asyncio.run(client.aclose())

    assert result["status"] == "SMOKE_CONTRACT_FAIL"
    assert result["terminal"]["outcome"] == "SMOKE_CONTRACT_FAIL"
    assert result["terminal"]["reason"] == "canonical_compile_rejected"
    assert result["terminal"]["endpoint_calls"] == 2
    assert result["terminal"]["logical_generation_calls"] == 2
    assert result["terminal"]["physical_generation_attempts"] == 2
    assert result["terminal"]["logical_calls_by_role"] == {"planner": 2}
    assert result["terminal"]["scientific_population_loaded"] is False
    assert result["terminal"]["scientific_campaign_started"] is False
    assert len(model_requests) == 2
    assert schema_names == ["PlannerWirePlan", "PlannerWirePlan"]
    assert len(compile_results) == 1
    assert compile_results[0].success is False
    assert compile_results[0].workers == ()
    assert compile_results[0].diagnostics[0].code == "planner.duplicate_scope_assignment"

    compile_path = artifact_root / f"{authorization.campaign_id}.compile-result.json"
    compile_record = json.loads(compile_path.read_text(encoding="utf-8"))
    assert compile_record["success"] is False
    assert compile_record["workers"] == []
    assert compile_record["diagnostics"][0]["code"] == "planner.duplicate_scope_assignment"


def test_binding_smoke_records_bounded_exception_then_reraises(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unexpected host errors are located in custody and retain exception semantics."""
    artifact_root = tmp_path / "binding-host-exception"
    authorization = _authorization(
        campaign_id="binding-host-exception",
        artifact_root=str(artifact_root),
    )
    error = RuntimeError("exception detail must not be persisted")
    clients: list[httpx.AsyncClient] = []
    monkeypatch.setattr(
        d5,
        "_binding_smoke_asset_identities",
        lambda *_args: [
            {
                "asset_id": "demo-source",
                "relative_path": "tests/fixtures/demo.las",
                "path_basename": "demo.las",
                "format": "las",
                "size_bytes": 1,
                "sha256": "a" * 64,
            }
        ],
    )

    async def fail_revise(*_args: object, **_kwargs: object) -> object:
        raise error

    monkeypatch.setattr(AgentSession, "revise", fail_revise)
    endpoint_calls = 0

    def endpoint_get(url: str, _token: str) -> object:
        nonlocal endpoint_calls
        endpoint_calls += 1
        if url == PROJECT_CONFIG.model_catalog_url:
            return {"data": [{"id": d5.EXPECTED_MODEL}]}
        return _props()

    try:
        with pytest.raises(RuntimeError) as caught:
            d5.execute_live_binding_smoke(
                repo_root=REPO_ROOT,
                authorization=authorization,
                artifact_root=artifact_root,
                logfile_path=(REPO_ROOT / "tests/fixtures/agentic_cbl/cased_hole_starter.log.yaml"),
                endpoint_get=endpoint_get,
                api_key_loader=lambda: "provider-free-token",
                static_checker=lambda *_args: {"status": "PASS"},
                provider_factory=_smoke_provider_factory(clients=clients),
            )
    finally:
        for client in clients:
            asyncio.run(client.aclose())

    assert caught.value is error
    assert endpoint_calls == 2
    terminal = json.loads(
        (artifact_root / f"{authorization.campaign_id}.terminal.json").read_text()
    )
    assert terminal["outcome"] == "SMOKE_HARNESS_FAIL"
    assert terminal["logical_generation_calls"] == 0
    trace = [
        json.loads(line)
        for line in (artifact_root / f"{authorization.campaign_id}.stage-trace.jsonl")
        .read_text()
        .splitlines()
    ]
    exception = next(row for row in trace if row["event"] == "BINDING_SMOKE_HOST_EXCEPTION")
    assert exception["exception_type"] == "RuntimeError"
    assert exception["function"] == "fail_revise"
    assert exception["source_file_basename"] == Path(__file__).name
    assert exception["line_number"] > 0
    assert exception["last_completed_stage"] == "READINESS"
    assert "exception detail must not be persisted" not in json.dumps(trace)


def test_binding_smoke_compilation_and_async_client_close_share_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The async client closes before the loop used for generation is shut down."""
    result = object()
    loop_ids: list[int] = []
    cleanup_error = RuntimeError("cleanup failure")

    async def fake_revise(*_args: object, **_kwargs: object) -> object:
        loop_ids.append(id(asyncio.get_running_loop()))
        return result

    async def fail_close() -> None:
        loop_ids.append(id(asyncio.get_running_loop()))
        raise cleanup_error

    monkeypatch.setattr(AgentSession, "revise", fake_revise)
    client = SimpleNamespace(close=fail_close)
    backend = SimpleNamespace(delegate=SimpleNamespace(client=client))
    planner = SimpleNamespace(backend=backend)
    compiler = SimpleNamespace(dependencies=SimpleNamespace(planner=planner))
    agent_session = AgentSession(compiler=compiler)
    adapter = SimpleNamespace(inner=SimpleNamespace(session=SimpleNamespace(session=agent_session)))

    run_result, execution_error, close_error = asyncio.run(
        d5._run_binding_smoke_and_close(
            adapter,
            request=d5.SMOKE_BINDING_REQUEST,
            document=object(),
            sources=(),
        )
    )

    assert run_result is result
    assert execution_error is None
    assert close_error is cleanup_error
    assert len(loop_ids) == 2 and loop_ids[0] == loop_ids[1]


def _execute_provider_free_smoke(
    tmp_path: Path,
    *,
    response_mode: str = "ready",
    retry_count: int = 0,
) -> tuple[dict[str, Any], list[httpx.Request], list[httpx.AsyncClient]]:
    """Execute the dedicated smoke contract with all network activity injected."""
    artifact_root = tmp_path / "smoke"
    requests: list[httpx.Request] = []
    clients: list[httpx.AsyncClient] = []
    authorization = _authorization(
        campaign_id="d5-5j-smoke-provider-free",
        artifact_root=str(artifact_root),
    )

    def endpoint_get(url: str, token: str) -> object:
        assert token == "provider-free-token"
        if url == PROJECT_CONFIG.model_catalog_url:
            return {"data": [{"id": d5.EXPECTED_MODEL}]}
        assert url == PROJECT_CONFIG.props_url
        return _props()

    result = d5.execute_live_smoke(
        repo_root=REPO_ROOT,
        authorization=authorization,
        artifact_root=artifact_root,
        endpoint_get=endpoint_get,
        api_key_loader=lambda: "provider-free-token",
        static_checker=lambda repo, checked, paths: {
            "status": "PASS",
            "scientific_population_loaded": False,
            "scientific_campaign_started": False,
        },
        provider_factory=_smoke_provider_factory(
            response_mode=response_mode,
            retry_count=retry_count,
            requests=requests,
            clients=clients,
        ),
    )
    return result, requests, clients


def test_provider_free_smoke_uses_canonical_adapter_without_scientific_runner(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One smoke call uses existing provider wiring and never starts D5 cases."""
    monkeypatch.setattr(
        d5.D5CampaignRunner,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("scientific campaign runner must not execute in smoke mode")
        ),
    )
    monkeypatch.setattr(
        d4,
        "load_cases",
        lambda *args: (_ for _ in ()).throw(AssertionError("scientific cases loaded")),
    )
    monkeypatch.setattr(
        d4,
        "load_gold",
        lambda *args: (_ for _ in ()).throw(AssertionError("scientific gold loaded")),
    )
    result, requests, clients = _execute_provider_free_smoke(tmp_path)
    try:
        assert result["status"] == "SMOKE_PASS"
        assert result["terminal"]["logical_generation_calls"] == 1
        assert result["terminal"]["physical_generation_attempts"] == 1
        assert result["terminal"]["scientific_population_loaded"] is False
        assert result["terminal"]["scientific_campaign_started"] is False
        assert len(requests) == 1
        body = json.loads(requests[0].content)
        assert body["chat_template_kwargs"] == {"enable_thinking": False}
        assert body["response_format"]["type"] == "json_schema"
        assert body["messages"][0]["content"] == d5.SMOKE_SYSTEM_PROMPT
        assert body["messages"][1]["content"] == d5.SMOKE_USER_PROMPT
        model_io_path = tmp_path / "smoke" / "d5-5j-smoke-provider-free.model-io.jsonl"
        rows = [json.loads(line) for line in model_io_path.read_text(encoding="utf-8").splitlines()]
        assert len([row for row in rows if row["event"] == "physical_request"]) == 1
        assert len([row for row in rows if row["event"] == "physical_response"]) == 1
        assert len([row for row in rows if row["event"] == "logical_call_result"]) == 1
    finally:
        for client in clients:
            asyncio.run(client.aclose())


def test_provider_free_smoke_counts_sdk_retries_as_physical_attempts(tmp_path: Path) -> None:
    """One logical smoke call permits three physical attempts and then passes."""
    result, requests, clients = _execute_provider_free_smoke(tmp_path, retry_count=2)
    try:
        assert result["status"] == "SMOKE_PASS"
        assert result["terminal"]["logical_generation_calls"] == 1
        assert result["terminal"]["physical_generation_attempts"] == 3
        assert len(requests) == 3
    finally:
        for client in clients:
            asyncio.run(client.aclose())


def test_provider_free_smoke_invalid_structured_response_is_inconclusive(tmp_path: Path) -> None:
    """A bounded provider response failure is not reported as harness success."""
    result, requests, clients = _execute_provider_free_smoke(tmp_path, response_mode="invalid")
    try:
        assert result["status"] == "SMOKE_PROVIDER_INCONCLUSIVE"
        assert result["terminal"]["logical_generation_calls"] == 1
        assert result["terminal"]["physical_generation_attempts"] == 1
        assert len(requests) == 1
    finally:
        for client in clients:
            asyncio.run(client.aclose())


@pytest.mark.parametrize(
    ("endpoint_failure", "expected_calls"),
    [("credential", 0), ("first_get", 1), ("second_get", 2)],
)
def test_smoke_readiness_failure_is_pre_start_and_truthful(
    tmp_path: Path,
    endpoint_failure: str,
    expected_calls: int,
) -> None:
    """Readiness failures seal without creating SMOKE_STARTED custody."""
    artifact_root = tmp_path / f"pre-smoke-{endpoint_failure}"
    authorization = _authorization(
        campaign_id=f"d5-5j-smoke-{endpoint_failure}",
        artifact_root=str(artifact_root),
    )

    def endpoint_get(url: str, token: str) -> object:
        del token
        if endpoint_failure == "first_get":
            raise d5.D5ReadinessError("endpoint_authentication_failed", 1)
        if endpoint_failure == "second_get" and url == PROJECT_CONFIG.props_url:
            raise d5.D5ReadinessError("endpoint_server_error", 2)
        if url == PROJECT_CONFIG.model_catalog_url:
            return {"data": [{"id": d5.EXPECTED_MODEL}]}
        return _props()

    result = d5.execute_live_smoke(
        repo_root=REPO_ROOT,
        authorization=authorization,
        artifact_root=artifact_root,
        endpoint_get=endpoint_get,
        api_key_loader=(lambda: "") if endpoint_failure == "credential" else (lambda: "token"),
        static_checker=lambda repo, checked, paths: {"status": "PASS"},
        provider_factory=lambda repo, root, token: _WrongSemanticAdapter(),
    )
    assert result["status"] == "SMOKE_NOT_READY"
    assert result["terminal"]["endpoint_calls"] == expected_calls
    state = json.loads(
        (artifact_root / f"{authorization.campaign_id}.state.json").read_text(encoding="utf-8")
    )
    journal = (artifact_root / f"{authorization.campaign_id}.journal.jsonl").read_text(
        encoding="utf-8"
    )
    assert state["status"] == "SMOKE_TERMINAL"
    assert "SMOKE_STARTED" not in journal
    assert "smoke_not_started" in journal


def test_smoke_provider_construction_failure_is_pre_start(tmp_path: Path) -> None:
    """Provider construction failure cannot create SMOKE_STARTED custody."""
    artifact_root = tmp_path / "provider-construction"
    authorization = _authorization(
        campaign_id="d5-5j-smoke-provider-construction",
        artifact_root=str(artifact_root),
    )

    def fail_provider(repo: Path, root: Path, token: str) -> object:
        del repo, root, token
        raise RuntimeError("provider unavailable")

    result = d5.execute_live_smoke(
        repo_root=REPO_ROOT,
        authorization=authorization,
        artifact_root=artifact_root,
        endpoint_get=lambda url, token: (
            {"data": [{"id": d5.EXPECTED_MODEL}]}
            if url == PROJECT_CONFIG.model_catalog_url
            else _props()
        ),
        api_key_loader=lambda: "provider-free-token",
        static_checker=lambda repo, checked, paths: {"status": "PASS"},
        provider_factory=fail_provider,
    )

    assert result["status"] == "SMOKE_NOT_READY"
    assert result["terminal"]["endpoint_calls"] == 2
    journal = (artifact_root / f"{authorization.campaign_id}.journal.jsonl").read_text(
        encoding="utf-8"
    )
    assert "SMOKE_STARTED" not in journal


def test_smoke_custody_captures_planner_replay_and_zero_worker_diagnostics(
    tmp_path: Path,
) -> None:
    """Opt-in capture retains replay inputs and graph diagnostics without raw I/O."""
    authorization = _authorization(
        campaign_id="planner-observability",
        artifact_root=str(tmp_path / "observability"),
    )
    paths = d5.EvidencePaths(tmp_path / "observability", authorization.campaign_id)
    custody = d5.D5SmokeCustody.start(
        paths,
        authorization=authorization,
        static_preflight={"status": "PASS"},
        readiness=_ready().projection,
        endpoint_calls=2,
        smoke_kind="planner_observability",
        source_asset_identities=({"asset_id": "fixture-source", "sha256": "a" * 64},),
    )

    custody.record_planner_observability(
        {
            "event": "PLANNER_GENERATION_PASS",
            "attempt": 1,
            "response_schema": "_PlannerWirePlan",
            "validated_response": {"summary": "Bounded plan", "section_tasks": []},
        }
    )
    custody.record_planner_observability(
        {
            "event": "REQUEST_COMPILATION_PASS",
            "result": {"status": "EXTRACTION_COMPLETE", "requirements": []},
        }
    )
    custody.record_planner_observability(
        {
            "event": "PLANNER_CONTEXT",
            "context": {
                "request": "Build the requested section.",
                "source_summary": {"sources": [{"path": "/private/assets/demo.dlis"}]},
            },
        }
    )
    custody.record_planner_observability(
        {
            "event": "COMPILED_REQUIREMENT_ATTACHMENT_FAIL",
            "exception_type": "PlannerSemanticError",
            "code": "unexpected_scope_assignment",
            "safe_message": "Planner assigned an undeclared scope.",
        }
    )
    custody.record_bounded_model_io(
        {
            "event": "physical_request",
            "logical_call_index": 1,
            "role": "planner",
            "request_sha256": "b" * 64,
            "request_body": "raw request body must not be retained",
        }
    )
    result = CodeModeCompileResult(
        success=False,
        diagnostics=(
            CompileDiagnostic(
                stage="planner",
                code="planner_semantic_failure",
                message="Bounded planner failure.",
            ),
        ),
        workers=(),
        metrics=CompileMetrics(
            worker_count=0,
            successful_workers=0,
            failed_workers=0,
            total_program_chars=0,
            total_ast_nodes=0,
            total_statements=0,
            total_calls=0,
            total_repairs=0,
            total_loop_iterations=0,
            total_created_objects=0,
            max_nesting_depth=0,
        ),
    )
    custody.record_compile_result(result)

    wire = json.loads(paths.planner_wire.read_text(encoding="utf-8").splitlines()[0])
    compilation = json.loads(paths.request_compilation.read_text(encoding="utf-8"))
    context = json.loads(paths.planner_context.read_text(encoding="utf-8"))
    trace = [
        json.loads(line) for line in paths.stage_trace.read_text(encoding="utf-8").splitlines()
    ]
    compile_result = json.loads(paths.compile_result.read_text(encoding="utf-8"))

    assert wire["validated_response"]["summary"] == "Bounded plan"
    assert compilation["result"]["status"] == "EXTRACTION_COMPLETE"
    assert context["source_summary"]["sources"][0]["path"] == "demo.dlis"
    assert context["source_asset_identities"][0]["sha256"] == "a" * 64
    assert trace[0]["event"] == "COMPILED_REQUIREMENT_ATTACHMENT_FAIL"
    assert compile_result["diagnostics"][0]["code"] == "planner_semantic_failure"
    assert compile_result["workers"] == []
    assert compile_result["metrics"]["worker_count"] == 0
    assert compile_result["merged_intent_present"] is False
    model_io = paths.model_io.read_text(encoding="utf-8")
    assert "request_sha256" in model_io
    assert "raw request body" not in model_io
    serialized = "".join(
        path.read_text(encoding="utf-8") for path in paths.all_paths() if path.is_file()
    )
    assert "/private/assets" not in serialized
    assert "raw_provider_response" not in serialized
    terminal = custody.finish("SMOKE_HARNESS_FAIL", reason="provider-free-custody-test")
    assert terminal["observability_artifacts"][paths.planner_wire.name] == d5._sha256_file(
        paths.planner_wire
    )


def test_smoke_compile_result_records_successful_merged_intent_presence(tmp_path: Path) -> None:
    """Compile custody reports the public merged-intent field without storing it."""
    authorization = _authorization(
        campaign_id="compile-success-observability",
        artifact_root=str(tmp_path / "compile-success"),
    )
    paths = d5.EvidencePaths(tmp_path / "compile-success", authorization.campaign_id)
    custody = d5.D5SmokeCustody.start(
        paths,
        authorization=authorization,
        static_preflight={"status": "PASS"},
        readiness=_ready().projection,
        endpoint_calls=2,
        smoke_kind="planner_observability",
    )
    result = CodeModeCompileResult(
        success=True,
        merged_intent=AuthoringDocumentIntent(),
        workers=(CompileWorkerEvidence(kind="section", plan_order=0, success=True),),
        metrics=CompileMetrics(
            worker_count=1,
            successful_workers=1,
            failed_workers=0,
            total_program_chars=0,
            total_ast_nodes=0,
            total_statements=0,
            total_calls=0,
            total_repairs=0,
            total_loop_iterations=0,
            total_created_objects=0,
            max_nesting_depth=0,
        ),
    )

    custody.record_compile_result(result)

    payload = json.loads(paths.compile_result.read_text(encoding="utf-8"))
    assert payload["merged_intent_present"] is True
    assert "merged_intent" not in payload
    assert "intent" not in payload
    custody.finish("SMOKE_HARNESS_FAIL", reason="provider-free-custody-test")


def test_binding_smoke_wires_canonical_calls_and_bounded_model_io(tmp_path: Path) -> None:
    """Binding custody records canonical roles and cannot retain raw model I/O."""
    authorization = _authorization(
        campaign_id="binding-smoke-observability",
        artifact_root=str(tmp_path / "binding-smoke"),
    )
    paths = d5.EvidencePaths(tmp_path / "binding-smoke", authorization.campaign_id)
    custody = d5.D5SmokeCustody.start(
        paths,
        authorization=authorization,
        static_preflight={"status": "PASS"},
        readiness=_ready().projection,
        endpoint_calls=2,
        smoke_kind=d5.SMOKE_BINDING_KIND,
    )

    class CallbackAdapter:
        def bind_call_started(self, callback: Callable[[dict[str, Any]], None]) -> None:
            self.started = callback

        def bind_call_completed(self, callback: Callable[[dict[str, Any]], None]) -> None:
            self.completed = callback

        def bind_call_aborted(self, callback: Callable[[dict[str, Any]], None]) -> None:
            self.aborted = callback

        def bind_physical_attempt(self, callback: Callable[[int], None]) -> None:
            self.physical_attempt = callback

        def bind_model_io(self, callback: Callable[[dict[str, Any]], None]) -> None:
            self.model_io = callback

        def set_active_turn(self, turn_id: str) -> None:
            self.turn_id = turn_id

    inner = CallbackAdapter()
    observer = d5._PhysicalAttemptObserver()
    adapter = d5._ObservedLiveAdapter(inner, observer)
    custody.bind_binding_smoke_observability(adapter)

    for index, role in ((1, "planner"), (2, "section_worker")):
        inner.started(
            {
                "event": "logical_call_started",
                "index": index,
                "generation_role": role,
                "provider": d5.EXPECTED_PROVIDER,
                "model": d5.EXPECTED_MODEL,
            }
        )
        observer.callback(index)
        inner.completed(
            {
                "event": "logical_call_completed",
                "index": index,
                "generation_role": role,
                "outcome": "success",
                "provider": d5.EXPECTED_PROVIDER,
                "model": d5.EXPECTED_MODEL,
            }
        )

    observer.model_io_callback(
        {
            "event": "physical_request",
            "turn_id": observer.active_turn_id,
            "logical_call_index": 1,
            "role": "planner",
            "physical_attempt": 1,
            "request_sha256": "a" * 64,
            "request_body": "private request body",
            "request_json": {"prompt": "private request"},
            "response_body": "private response body",
            "response_json": {"token": "private response"},
            "headers": {"Authorization": "Bearer private-secret"},
            "authorization": "Bearer private-secret",
            "api_key": "private-secret",
        }
    )
    custody.record_section_action(
        {
            "event": "SECTION_ACTION_VALIDATED",
            "attempt": 1,
            "action": {
                "action": "add_track",
                "track": {
                    "semantic_id": "gamma_ray",
                    "title": "Gamma Ray",
                    "kind": "normal",
                    "bindings": [{"semantic_id": "gr", "channel": "GR_STGC"}],
                },
            },
        }
    )
    terminal = custody.finish("SMOKE_PASS")

    journal = [json.loads(line) for line in paths.journal.read_text(encoding="utf-8").splitlines()]
    calls = [row for row in journal if row["event"] == "logical_call_started"]
    assert [(row["logical_call_index"], row["generation_role"]) for row in calls] == [
        (1, "planner"),
        (2, "section_worker"),
    ]
    assert observer.active_turn_id == d5.SMOKE_BINDING_TURN_ID
    assert terminal["logical_generation_calls"] == 2
    assert terminal["provider_calls"] == terminal["model_calls"] == 2
    assert terminal["physical_generation_attempts"] == 2
    assert terminal["logical_calls_by_role"] == {"planner": 1, "section_worker": 1}
    assert paths.section_actions.name in terminal["observability_artifacts"]
    section_action = json.loads(paths.section_actions.read_text().splitlines()[0])
    assert section_action["event"] == "SECTION_ACTION_VALIDATED"
    assert "action" not in section_action
    assert "GR_STGC" not in paths.section_actions.read_text()

    model_io = paths.model_io.read_text(encoding="utf-8")
    assert '"request_sha256"' in model_io
    for forbidden in (
        "request_body",
        "request_json",
        "response_body",
        "response_json",
        "Authorization",
        '"authorization"',
        '"api_key"',
        "private-secret",
        "private request",
        "private response",
    ):
        assert forbidden not in model_io
    serialized = "".join(
        path.read_text(encoding="utf-8") for path in paths.all_paths() if path.is_file()
    )
    for forbidden in (
        '"request_body"',
        '"request_json"',
        '"response_body"',
        '"response_json"',
        '"Authorization"',
        '"authorization"',
        '"api_key"',
        "private-secret",
    ):
        assert forbidden not in serialized


def test_binding_smoke_cleanup_failure_does_not_replace_compile_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cleanup evidence is recorded separately from the primary compile terminal."""
    artifact_root = tmp_path / "binding-cleanup-failure"
    authorization = _authorization(
        campaign_id="binding-cleanup-failure",
        artifact_root=str(artifact_root),
    )
    diagnostic = CompileDiagnostic(
        stage="semantic_worker",
        code="worker_grounding_conflict",
        message="section owner assignment was not unique",
        worker_kind="section",
        plan_order=0,
    )
    compile_result = CodeModeCompileResult(
        success=False,
        diagnostics=(diagnostic,),
        workers=(
            CompileWorkerEvidence(
                kind="section",
                plan_order=0,
                success=False,
                diagnostics=(diagnostic,),
            ),
        ),
        metrics=CompileMetrics(
            worker_count=1,
            successful_workers=0,
            failed_workers=1,
            total_program_chars=0,
            total_ast_nodes=0,
            total_statements=0,
            total_calls=0,
            total_repairs=0,
            total_loop_iterations=0,
            total_created_objects=0,
            max_nesting_depth=0,
        ),
    )
    session_result = SimpleNamespace(success=False, diagnostics=(diagnostic,))
    cleanup_error = RuntimeError("private cleanup detail")
    clients: list[httpx.AsyncClient] = []
    monkeypatch.setattr(
        d5,
        "_binding_smoke_asset_identities",
        lambda *_args: [
            {
                "asset_id": "demo-source",
                "relative_path": "tests/fixtures/demo.las",
                "path_basename": "demo.las",
                "format": "las",
                "size_bytes": 1,
                "sha256": "a" * 64,
            }
        ],
    )

    async def fake_run_and_close(
        *_args: object,
        **_kwargs: object,
    ) -> tuple[object, None, RuntimeError]:
        return session_result, None, cleanup_error

    monkeypatch.setattr(d5, "_run_binding_smoke_and_close", fake_run_and_close)
    build_provider = _smoke_provider_factory(clients=clients)

    def provider_factory(*args: object, **kwargs: object) -> object:
        callback = kwargs.get("compile_result_callback")
        assert callable(callback)
        callback(compile_result)
        return build_provider(*args, **kwargs)

    endpoint_calls = 0

    def endpoint_get(url: str, _token: str) -> object:
        nonlocal endpoint_calls
        endpoint_calls += 1
        if url == PROJECT_CONFIG.model_catalog_url:
            return {"data": [{"id": d5.EXPECTED_MODEL}]}
        return _props()

    try:
        result = d5.execute_live_binding_smoke(
            repo_root=REPO_ROOT,
            authorization=authorization,
            artifact_root=artifact_root,
            logfile_path=REPO_ROOT / "tests/fixtures/agentic_cbl/cased_hole_starter.log.yaml",
            endpoint_get=endpoint_get,
            api_key_loader=lambda: "provider-free-token",
            static_checker=lambda *_args: {"status": "PASS"},
            provider_factory=provider_factory,
        )
    finally:
        for client in clients:
            asyncio.run(client.aclose())

    assert endpoint_calls == 2
    assert result["status"] == "SMOKE_CONTRACT_FAIL"
    terminal = result["terminal"]
    assert terminal["outcome"] == "SMOKE_CONTRACT_FAIL"
    assert terminal["reason"] == "canonical_compile_rejected"
    trace = [
        json.loads(line)
        for line in (artifact_root / f"{authorization.campaign_id}.stage-trace.jsonl")
        .read_text()
        .splitlines()
    ]
    cleanup = next(row for row in trace if row["event"] == "BINDING_SMOKE_CLEANUP_EXCEPTION")
    assert cleanup["exception_type"] == "RuntimeError"
    assert cleanup["last_completed_stage"] == "CLIENT_CLOSE"
    assert "private cleanup detail" not in json.dumps(trace)


def test_binding_smoke_ledger_enforces_role_and_per_call_attempt_caps() -> None:
    """Binding mode permits planner/section calls but rejects other roles/caps."""
    ledger = d5.D5SmokeCallLedger(mode="binding_compile")
    calls = (
        (1, "planner"),
        (2, "planner"),
        (3, "section_worker"),
        (4, "section_worker"),
    )
    for index, role in calls:
        ledger.record_canonical_call_started(index, role)
    with pytest.raises(d5.D5CallCapExceeded):
        ledger.record_canonical_call_started(5, "section_worker")

    report_ledger = d5.D5SmokeCallLedger(mode="binding_compile")
    with pytest.raises(d5.D5CallCapExceeded):
        report_ledger.record_canonical_call_started(1, "report_worker")

    planner_ledger = d5.D5SmokeCallLedger(mode="binding_compile")
    planner_ledger.record_canonical_call_started(1, "planner")
    planner_ledger.record_canonical_call_started(2, "planner")
    with pytest.raises(d5.D5CallCapExceeded):
        planner_ledger.record_canonical_call_started(3, "planner")

    section_ledger = d5.D5SmokeCallLedger(mode="binding_compile")
    section_ledger.record_canonical_call_started(1, "section_worker")
    section_ledger.record_canonical_call_started(2, "section_worker")
    with pytest.raises(d5.D5CallCapExceeded):
        section_ledger.record_canonical_call_started(3, "section_worker")

    for index in range(1, 5):
        for _ in range(3):
            ledger.physical_attempt(index)
    assert ledger.physical_attempts == 12
    with pytest.raises(d5.D5CallCapExceeded, match="attempt 4"):
        ledger.physical_attempt(1)


def test_smoke_ledger_rejects_second_logical_and_fourth_physical_call() -> None:
    """Smoke caps fail before a second logical or fourth physical delegation."""
    ledger = d5.D5SmokeCallLedger()
    assert ledger.reserve() == 1
    with pytest.raises(d5.D5CallCapExceeded, match="logical call 2"):
        ledger.reserve()
    for _ in range(3):
        ledger.physical_attempt(1)
    with pytest.raises(d5.D5CallCapExceeded, match="physical attempt 4"):
        ledger.physical_attempt(1)


def test_planner_smoke_ledger_allows_one_bounded_correction_but_no_transport_retry() -> None:
    """One native correction gets a generation slot; SDK transport retry does not."""
    ledger = d5.D5SmokeCallLedger(mode=d5.SMOKE_PLANNER_KIND)
    ledger.record_canonical_call_started(1, "planner")

    assert ledger.physical_attempt(1) == 1
    with pytest.raises(d5.D5CallCapExceeded, match="forbids transport retries"):
        ledger.physical_attempt(1)
    ledger.record_canonical_call_started(2, "planner")
    assert ledger.physical_attempt(2) == 1
    with pytest.raises(d5.D5CallCapExceeded, match="correction budget exhausted"):
        ledger.record_canonical_call_started(3, "planner")
    assert ledger.logical_calls == 2
    assert ledger.physical_attempts == 2


@pytest.mark.parametrize("retry_limit", [None, 1, True])
def test_planner_smoke_authority_requires_literal_zero_retries(retry_limit: object) -> None:
    """The authority cannot omit or weaken the planner-only no-retry setting."""
    authorization = replace(
        _authorization(),
        planner_smoke_mode=d5.SMOKE_PLANNER_KIND,
        planner_smoke_case_id=d5.A10_SEM_02_SMOKE_CASE_ID,
        planner_smoke_sdk_max_retries=retry_limit,
    )

    with pytest.raises(d5.D5StaticPreflightError, match="pin zero SDK retries"):
        d5._planner_smoke_case(REPO_ROOT, authorization)


def _qwen4_planner_schema_authorization(
    tmp_path: Path,
    *,
    endpoint_identity: dict[str, object] | None = None,
) -> d5.D5Authorization:
    """Build a test-only authority pinned to the source-free Qwen4 profile."""
    campaign_id = "qwen4-planner-schema-provider-free-test"
    return replace(
        _authorization(
            campaign_id=campaign_id,
            artifact_root=str(tmp_path / campaign_id),
        ),
        implementation_checkpoint=d5._git(REPO_ROOT, "rev-parse", "HEAD"),
        project_config_fingerprint_sha256=d5.CBL_SCIENTIFIC_PROJECT_CONFIG_SHA256,
        provider=d5.EXPECTED_PROVIDER,
        model=d5.CBL_SCIENTIFIC_MODEL,
        endpoint_identity=dict(endpoint_identity or d5.CBL_SCIENTIFIC_ENDPOINT_IDENTITY),
        source_sha256={},
        cases_sha256="",
        gold_sha256="",
        minimum_context_size=d5.CBL_SCIENTIFIC_CONTEXT_TOKENS,
        runtime_defaults_sha256=d5.CBL_SCIENTIFIC_RUNTIME_DEFAULTS_SHA256,
        sdk_version=d5.EXPECTED_OPENAI_VERSION,
        sdk_max_retries=0,
        structured_output_contract=d5.EXPECTED_STRUCTURED_OUTPUT,
        thinking_control_options=d5.CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS,
        thinking_control_options_sha256=d5._sha256_json(d5.CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS),
        planner_smoke_mode=d5.SMOKE_PLANNER_KIND,
        planner_smoke_profile=d5.QWEN4_PLANNER_SCHEMA_PROFILE,
        planner_smoke_case_id=d5.QWEN4_PLANNER_SCHEMA_CASE_ID,
        planner_smoke_request_sha256=d5.QWEN4_PLANNER_SCHEMA_REQUEST_SHA256,
        planner_smoke_benchmark_sha256=d5._qwen4_planner_schema_profile_fingerprint(),
        planner_smoke_source_inventory_sha256=d5._sha256_json(
            d5._qwen4_planner_schema_source_summary()
        ),
        planner_smoke_harness_sha256=d5._sha256_file(Path(d5.__file__).resolve()),
        planner_smoke_wire_schema_sha256=d5._planner_wire_schema_sha256(),
        planner_smoke_sdk_max_retries=0,
        expected_worktree_porcelain=d5._git_porcelain_raw(REPO_ROOT),
    )


def _qwen4_test_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[dict[str, object], dict[str, object]]:
    """Prepare an internally consistent synthetic identity for mocked HTTP."""
    model_path = f"/models/{d5.CBL_SCIENTIFIC_MODEL_PATH_BASENAME}"
    chat_template = "provider-free Qwen4 planner-schema template"
    endpoint_identity = {
        **d5.CBL_SCIENTIFIC_ENDPOINT_IDENTITY,
        "model_path_fingerprint_sha256": d4.sha256_text(model_path),
        "chat_template_sha256": hashlib.sha256(chat_template.encode("utf-8")).hexdigest(),
    }
    monkeypatch.setattr(d5, "CBL_SCIENTIFIC_ENDPOINT_IDENTITY", endpoint_identity)
    props = {
        "model_path": model_path,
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
        "chat_template": chat_template,
        "gguf_byte_identity": "NOT_AVAILABLE",
    }
    return endpoint_identity, props


def _qwen4_planner_response(representation: str) -> dict[str, object]:
    """Return a locally valid planner response for the source-free request."""
    report_task: dict[str, object] = {
        "goal": "Set the well metadata.",
        "capability_ids": ["report.standard"],
    }
    if representation == "compiled_obligations":
        report_task.update(delegation="compiled_obligations", operations=[])
    elif representation == "explicit_operations":
        report_task["operations"] = [
            {
                "local_ref": "well_metadata",
                "scope_ref": "report",
                "verb": "SET",
                "object_kind": "report_field",
                "target_clue": "well metadata",
                "field_values": [
                    {
                        "field": "metadata",
                        "state": "SET",
                        "value": "CBL Engineering Smoke",
                    }
                ],
            }
        ]
    else:
        raise ValueError(f"unsupported test response representation: {representation}")
    return {
        "version": "wellplot.semantic-plan.v2",
        "summary": "Set the requested well metadata.",
        "report_task": report_task,
        "section_tasks": [],
        "unresolved_requirements": [],
        "unresolved_semantics": [],
    }


def test_qwen4_planner_schema_profile_is_exact_and_source_free(tmp_path: Path) -> None:
    """The profile pins only the fixed request, exact schema, runtime and controls."""
    authorization = _qwen4_planner_schema_authorization(tmp_path)
    payload = json.loads(json.dumps(asdict(authorization)))
    parsed = d5.D5Authorization.from_mapping(payload)
    case = d5._planner_smoke_case(REPO_ROOT, parsed)
    compilation = d5.compile_request_contract(case["request"])
    schema = _PlannerWirePlan.model_json_schema()

    assert parsed == authorization
    assert case["request"] == "Set the report metadata to:\nWell: CBL Engineering Smoke"
    assert case["source_sha256"] is None
    assert "source_path" not in case and "expected" not in case and "gold" not in case
    assert compilation.status.value == "EXTRACTION_COMPLETE"
    assert len(compilation.requirements.requirements) == 1
    assert compilation.requirements.requirements[0].value == "CBL Engineering Smoke"
    assert d5._planner_wire_schema_sha256() == d5.QWEN4_PLANNER_SCHEMA_ACCEPTED_SHA256
    report_schema = schema["$defs"]["_PlannerWireReportTask"]
    assert report_schema["allOf"][0]["if"]
    assert report_schema["allOf"][0]["then"]
    assert report_schema["allOf"][0]["else"]
    assert authorization.model == "qwen4-35b-a3b-ud-q4_k_xl"
    assert authorization.minimum_context_size == 65536
    assert authorization.endpoint_identity["model_path_fingerprint_sha256"] == (
        "d1e1fcee8e4ed5e52f4cd8958e5440c95cf1a9079d8090736156b61e63ad08c5"
    )
    assert authorization.endpoint_identity["build_info"] == "PolyStrata 0.1.66"
    assert authorization.endpoint_identity["total_slots"] == 1
    assert authorization.endpoint_identity["chat_template_sha256"] == (
        "50383841da44f207c2963a785171af043576cd160e905140878537cf72dd4e78"
    )
    assert authorization.endpoint_identity["runtime_defaults_sha256"] == (
        "2e086e33a95c7d0b2077a1ffc7185fc47e261cec3ec4b23e637722892bc68b4e"
    )
    assert authorization.sdk_max_retries == 0
    assert authorization.planner_smoke_sdk_max_retries == 0

    for key, value in (
        ("model", "different-model"),
        ("planner_smoke_wire_schema_sha256", "0" * 64),
        ("planner_smoke_sdk_max_retries", True),
        ("sdk_max_retries", 1),
        ("runtime_defaults_sha256", "0" * 64),
        ("minimum_context_size", 4096),
        ("source_sha256", {"workspace/data/unapproved.dlis": "a" * 64}),
    ):
        drifted = dict(payload)
        drifted[key] = value
        with pytest.raises(d5.D5StaticPreflightError):
            d5.D5Authorization.from_mapping(drifted)


def test_qwen4_planner_schema_profile_static_preflight_fails_before_runtime_io(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Checkpoint, worktree and fresh namespace checks precede credentials/HTTP."""
    authorization = _qwen4_planner_schema_authorization(tmp_path)
    static_calls: list[Path] = []
    monkeypatch.setattr(
        d5,
        "_run_static_attestation",
        lambda root: static_calls.append(root) or {"status": "PASS", "checks": []},
    )
    paths = d5.EvidencePaths(Path(authorization.artifact_root), authorization.campaign_id)
    static, case = d5._default_planner_smoke_static_checks(REPO_ROOT, authorization, paths)
    assert static["status"] == "PASS"
    assert static["mode"] == d5.QWEN4_PLANNER_SCHEMA_MODE
    assert static["logical_generation_call_limit"] == 1
    assert static["physical_generation_attempt_limit"] == 1
    assert case["request"] == d5.QWEN4_PLANNER_SCHEMA_REQUEST
    assert static_calls == [REPO_ROOT]
    assert not paths.root.exists()

    wrong_checkpoint = replace(authorization, implementation_checkpoint="not-head")
    with pytest.raises(d5.D5StaticPreflightError, match="checkpoint mismatch"):
        d5._default_planner_smoke_static_checks(
            REPO_ROOT,
            wrong_checkpoint,
            d5.EvidencePaths(Path(wrong_checkpoint.artifact_root), wrong_checkpoint.campaign_id),
        )
    runtime_calls: list[str] = []

    def unexpected_runtime_call(*args: object) -> object:
        runtime_calls.append("called")
        pytest.fail("failed static checks must not access credentials or HTTP")

    with pytest.raises(d5.D5StaticPreflightError, match="checkpoint mismatch"):
        d5.execute_live_planner_smoke(
            repo_root=REPO_ROOT,
            authorization=wrong_checkpoint,
            artifact_root=Path(wrong_checkpoint.artifact_root),
            endpoint_get=unexpected_runtime_call,
            api_key_loader=unexpected_runtime_call,
        )
    assert runtime_calls == []
    wrong_worktree = replace(
        authorization,
        expected_worktree_porcelain=authorization.expected_worktree_porcelain + "?? drift\n",
    )
    with pytest.raises(d5.D5StaticPreflightError, match="worktree differs"):
        d5._default_planner_smoke_static_checks(
            REPO_ROOT,
            wrong_worktree,
            d5.EvidencePaths(Path(wrong_worktree.artifact_root), wrong_worktree.campaign_id),
        )
    occupied = d5.EvidencePaths(Path(authorization.artifact_root), authorization.campaign_id)
    occupied.root.mkdir(parents=True)
    with pytest.raises(d5.D5StaticPreflightError, match="already exists"):
        d5._default_planner_smoke_static_checks(REPO_ROOT, authorization, occupied)


@pytest.mark.parametrize("representation", ["compiled_obligations", "explicit_operations"])
def test_qwen4_planner_schema_profile_uses_canonical_mocked_http_and_custody(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    representation: str,
) -> None:
    """The accepted runtime adapter sends one exact planner schema request and seals it."""
    endpoint_identity, props = _qwen4_test_runtime(monkeypatch)
    campaign_id = f"qwen4-schema-{representation}"
    authorization = replace(
        _qwen4_planner_schema_authorization(tmp_path, endpoint_identity=endpoint_identity),
        campaign_id=campaign_id,
        artifact_root=str(tmp_path / campaign_id),
    )
    paths = d5.EvidencePaths(Path(authorization.artifact_root), campaign_id)
    provider_requests: list[httpx.Request] = []
    endpoint_requests: list[tuple[str, str]] = []
    clients: list[httpx.AsyncClient] = []
    adapters: list[d5._ObservedLiveAdapter] = []
    captured_body = _qwen4_planner_response(representation)

    async def response_handler(request: httpx.Request) -> httpx.Response:
        provider_requests.append(request)
        return httpx.Response(
            200,
            request=request,
            json={
                "choices": [
                    {
                        "message": {"role": "assistant", "content": json.dumps(captured_body)},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 71, "completion_tokens": 24, "total_tokens": 95},
            },
        )

    def http_client_factory(observer: d5._PhysicalAttemptObserver) -> httpx.AsyncClient:
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(response_handler),
            event_hooks={"request": [observer.on_request], "response": [observer.on_response]},
        )
        client._platform = "Linux"
        clients.append(client)
        return client

    create_adapter = d5.create_live_adapter

    def create_mock_adapter(**kwargs: object) -> d5._ObservedLiveAdapter:
        adapter = create_adapter(**kwargs, http_client_factory=http_client_factory)
        backend = adapter.inner.call_source.backends[0]
        backend.delegate.client._platform = "Linux"
        adapters.append(adapter)
        return adapter

    monkeypatch.setattr(d5, "create_live_adapter", create_mock_adapter)

    def endpoint_get(url: str, token: str) -> object:
        endpoint_requests.append((url, token))
        if url == d5.CBL_SCIENTIFIC_MODEL_CATALOG_URL:
            return {"data": [{"id": d5.CBL_SCIENTIFIC_MODEL}]}
        if url == d5.CBL_SCIENTIFIC_PROPS_URL:
            return props
        pytest.fail(f"unexpected readiness URL: {url}")

    result = d5.execute_live_planner_smoke(
        repo_root=REPO_ROOT,
        authorization=authorization,
        artifact_root=paths.root,
        endpoint_get=endpoint_get,
        api_key_loader=lambda: "provider-free-test-token",
    )

    assert result["status"] == "SMOKE_PASS"
    assert endpoint_requests == [
        (d5.CBL_SCIENTIFIC_MODEL_CATALOG_URL, "provider-free-test-token"),
        (d5.CBL_SCIENTIFIC_PROPS_URL, "provider-free-test-token"),
    ]
    assert len(provider_requests) == 1
    request = provider_requests[0]
    body = json.loads(request.content)
    assert request.url == f"{d5.CBL_SCIENTIFIC_BASE_URL}/chat/completions"
    assert body["model"] == d5.CBL_SCIENTIFIC_MODEL
    assert body["temperature"] == 0
    assert body["max_completion_tokens"] == d5.CBL_SCIENTIFIC_OUTPUT_TOKENS == 16384
    assert "max_tokens" not in body
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["reasoning_effort"] == "off"
    assert body["response_format"]["type"] == "json_schema"
    transmitted_schema = body["response_format"]["json_schema"]["schema"]
    assert d5._sha256_json(transmitted_schema) == d5.QWEN4_PLANNER_SCHEMA_ACCEPTED_SHA256
    assert transmitted_schema["$defs"]["_PlannerWireReportTask"]["allOf"][0]["if"]
    assert clients[0].is_closed
    counted_backend = adapters[0].inner.call_source.backends[0]
    assert counted_backend.model == d5.CBL_SCIENTIFIC_MODEL
    assert counted_backend.planner_max_output_tokens == d5.CBL_SCIENTIFIC_OUTPUT_TOKENS
    assert counted_backend.delegate.client.max_retries == 0
    assert adapters[0].inner.session.session.config.timeout_seconds == 900

    terminal = result["terminal"]
    assert terminal["planner_report_representation"] == representation
    assert terminal["logical_generation_calls"] == 1
    assert terminal["physical_generation_attempts"] == 1
    assert terminal["logical_calls_by_role"] == {"planner": 1}
    assert terminal["first_pass_schema_valid"] is True
    assert terminal["correction_generation_requests"] == 0
    assert terminal["transport_retries"] == 0
    assert terminal["campaign_consumed"] is True
    assert terminal["scientific_population_loaded"] is False
    assert terminal["scientific_campaign_started"] is False
    state = json.loads(paths.state.read_text(encoding="utf-8"))
    assert state["source_asset_identities"] == []
    assert state["source_channel_count"] == 0
    assert state["static_preflight"]["publication_attempts"] == 0
    assert state["downstream_stage_calls"] == {
        "report_worker": 0,
        "section_worker": 0,
        "reconciliation": 0,
        "execution": 0,
        "persistence": 0,
        "render": 0,
        "preview": 0,
    }
    assert state["readiness"]["context_size"] == 65536
    assert state["readiness"]["model_catalog"] == [d5.CBL_SCIENTIFIC_MODEL]
    assert not any(path.name.endswith(".log.yaml") for path in tmp_path.rglob("*"))
    assert "provider-free-test-token" not in paths.model_io.read_text(encoding="utf-8")
    assert d5.verify_smoke_observability(paths)["terminal_sha256"] == d5._sha256_file(
        paths.terminal
    )


def test_qwen4_planner_schema_profile_blocks_native_correction_before_http(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A typed-invalid first output remains primary and cannot trigger a second request."""
    endpoint_identity, props = _qwen4_test_runtime(monkeypatch)
    campaign_id = "qwen4-schema-invalid-first-pass"
    authorization = replace(
        _qwen4_planner_schema_authorization(tmp_path, endpoint_identity=endpoint_identity),
        campaign_id=campaign_id,
        artifact_root=str(tmp_path / campaign_id),
    )
    paths = d5.EvidencePaths(Path(authorization.artifact_root), campaign_id)
    requests: list[httpx.Request] = []
    clients: list[httpx.AsyncClient] = []
    invalid_body = _qwen4_planner_response("compiled_obligations")
    invalid_body["report_task"]["operations"] = [
        {
            "local_ref": "unauthorized_extra",
            "scope_ref": "report",
            "verb": "SET",
            "object_kind": "report_field",
            "target_clue": "well metadata",
            "field_values": [{"field": "metadata", "state": "SET", "value": "extra"}],
        }
    ]

    async def response_handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            request=request,
            json={
                "choices": [
                    {
                        "message": {"role": "assistant", "content": json.dumps(invalid_body)},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 71, "completion_tokens": 24, "total_tokens": 95},
            },
        )

    def http_client_factory(observer: d5._PhysicalAttemptObserver) -> httpx.AsyncClient:
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(response_handler),
            event_hooks={"request": [observer.on_request], "response": [observer.on_response]},
        )
        client._platform = "Linux"
        clients.append(client)
        return client

    create_adapter = d5.create_live_adapter

    def create_mock_adapter(**kwargs: object) -> d5._ObservedLiveAdapter:
        adapter = create_adapter(**kwargs, http_client_factory=http_client_factory)
        adapter.inner.call_source.backends[0].delegate.client._platform = "Linux"
        return adapter

    monkeypatch.setattr(d5, "create_live_adapter", create_mock_adapter)

    def endpoint_get(url: str, _token: str) -> object:
        if url == d5.CBL_SCIENTIFIC_MODEL_CATALOG_URL:
            return {"data": [{"id": d5.CBL_SCIENTIFIC_MODEL}]}
        if url == d5.CBL_SCIENTIFIC_PROPS_URL:
            return props
        pytest.fail(f"unexpected readiness URL: {url}")

    result = d5.execute_live_planner_smoke(
        repo_root=REPO_ROOT,
        authorization=authorization,
        artifact_root=paths.root,
        endpoint_get=endpoint_get,
        api_key_loader=lambda: "provider-free-test-token",
    )
    terminal = result["terminal"]

    assert result["status"] == "SMOKE_CONTRACT_FAIL"
    assert len(requests) == 1
    assert clients[0].is_closed
    assert terminal["logical_generation_calls"] == 1
    assert terminal["physical_generation_attempts"] == 1
    assert terminal["correction_generation_requests"] == 0
    assert terminal["first_pass_schema_valid"] is False
    assert terminal["reason"] == "initial_planner_response_invalid"
    assert terminal["primary_failure"] == {
        "stage": "INITIAL_PLANNER_RESPONSE",
        "category": "invalid_response",
    }
    assert terminal["protective_correction_block"]["status"] == "BLOCKED_BEFORE_PROVIDER"
    assert d5.verify_smoke_observability(paths)["terminal_sha256"] == d5._sha256_file(
        paths.terminal
    )


def test_qwen4_planner_schema_profile_isolated_from_scientific_campaigns(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The profile cannot enter general preflight or a campaign execution mode."""
    authorization = _qwen4_planner_schema_authorization(tmp_path)
    paths = d5.EvidencePaths(Path(authorization.artifact_root), authorization.campaign_id)
    with pytest.raises(d5.D5StaticPreflightError, match="selected static qualification route"):
        d5.provider_free_preflight(REPO_ROOT, authorization, paths)

    descriptor = tmp_path / "qwen4-schema-test-authorization.json"
    descriptor.write_text(json.dumps(asdict(authorization)), encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "nlp_d5_live_semantic_qualification",
            "--execute-live",
            "--population",
            d5.QWEN4_PLANNER_SCHEMA_ROUTE,
            "--authorization-json",
            str(descriptor),
        ],
    )
    with pytest.raises(SystemExit) as error:
        d5.main()
    assert error.value.code == 2
    assert not paths.root.exists()


def test_qwen4_planner_schema_profile_cli_dispatches_only_to_planner_smoke(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The runner's Qwen route invokes only the existing planner-smoke callable."""
    authorization = _qwen4_planner_schema_authorization(tmp_path)
    descriptor = tmp_path / "qwen4-schema-cli-dispatch.json"
    descriptor.write_text(json.dumps(asdict(authorization)), encoding="utf-8")
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "nlp_d5_live_semantic_qualification",
            "--execute-planner-smoke",
            "--population",
            d5.QWEN4_PLANNER_SCHEMA_ROUTE,
            "--authorization-json",
            str(descriptor),
        ],
    )
    monkeypatch.setattr(
        d5,
        "execute_live_planner_smoke",
        lambda **kwargs: calls.append(kwargs) or {"status": "TEST_DISPATCHED"},
    )
    monkeypatch.setattr(
        d5,
        "execute_live_campaign",
        lambda **_kwargs: pytest.fail("engineering profile reached scientific execution"),
    )

    assert d5.main() == 0
    assert len(calls) == 1
    assert calls[0]["authorization"].planner_smoke_profile == d5.QWEN4_PLANNER_SCHEMA_PROFILE
    assert json.loads(capsys.readouterr().out)["status"] == "TEST_DISPATCHED"


def test_qwen4_planner_schema_profile_runs_through_canonical_launcher_preflight(
    tmp_path: Path,
) -> None:
    """The existing shell launcher dispatches the profile to provider-free checks."""
    authorization = _qwen4_planner_schema_authorization(tmp_path)
    descriptor = tmp_path / "qwen4-schema-launch-preflight.json"
    descriptor.write_text(json.dumps(asdict(authorization)), encoding="utf-8")
    completed = subprocess.run(
        [
            str(REPO_ROOT / "scripts/run_d5_live_campaign.sh"),
            "preflight",
            d5.QWEN4_PLANNER_SCHEMA_ROUTE,
            str(descriptor),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=90,
    )

    assert completed.returncode == 0, completed.stderr
    output = json.loads(completed.stdout)
    assert output["status"] == "PASS"
    assert output["mode"] == d5.QWEN4_PLANNER_SCHEMA_MODE
    assert output["model"] == d5.CBL_SCIENTIFIC_MODEL
    assert output["scientific_population_loaded"] is False
    assert output["scientific_campaign_started"] is False
