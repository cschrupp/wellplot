"""Provider-free D4 live-acceptance harness and future-live interlocks.

The default command path performs only deterministic preflight checks. Live
execution is isolated behind an explicit D4B authorization record and the
campaign-owned execution adapter, so D4A tests cannot construct a provider.
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import hashlib
import importlib.metadata
import inspect
import json
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Literal
from unittest.mock import patch

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from wellplot.agent.code_mode.canonical_workers import (
    ReportSemanticResponse as DeliveryReportResponse,
)
from wellplot.agent.code_mode.canonical_workers import (
    ReportSpecialistObservation,
    SectionSpecialistObservation,
)
from wellplot.agent.code_mode.canonical_workers import (
    SectionSemanticActionResponse as DeliverySectionResponse,
)
from wellplot.agent.code_mode.planner import (
    SemanticPlan,
    _H1BObservationResponse,
    _H1ObservationResponse,
    _PlannerWirePlan,
    _S03ObservationResponse,
)
from wellplot.agent.code_mode.semantic_actions import SparseOperationBatchResponse
from wellplot.agent.code_mode.typed_section_worker import _ACTION_RESPONSE_MODELS
from wellplot.agent.direct_notebook import DirectNotebookSession
from wellplot.agent.providers.base import (
    ModelBackendProtocol,
    ProviderFailureCategory,
    ProviderMetrics,
    ProviderRequestError,
    StructuredGenerationRequest,
    StructuredGenerationResult,
)
from wellplot.io import load_dlis, load_las
from wellplot.model.authoring import AuthoringDocumentSpec


class ResponseAgentObservation(BaseModel):
    """Minimal non-mutating response-agent observation DTO."""

    model_config = ConfigDict(extra="forbid", strict=True)

    response: str = Field(min_length=1, pattern=r"\S")


EXPERIMENT_VERSION = "WELLPLOT-NLP-D4A"
PRODUCTION_BASELINE = "a850f932bf0d60edd9def7cbe7d1978c099d23f8"
AUTHORIZED_DESIGN_CHECKPOINT = "7422f0d1b984daa1765335aefd26518fd459ae4d"
EXPECTED_PROVIDER = "openai_compat"
EXPECTED_MODEL = "qwen3.6-35b-a3b"
LLAMA_SERVER_ORIGIN = "http://192.168.2.140:8888"
OPENAI_COMPAT_BASE_URL = f"{LLAMA_SERVER_ORIGIN}/v1"
MODEL_CATALOG_URL = f"{OPENAI_COMPAT_BASE_URL}/models"
PROPS_URL = f"{LLAMA_SERVER_ORIGIN}/props"
CREDENTIAL_SOURCE = "OPENAI_COMPAT_API_KEY"
MAX_ENDPOINT_IDENTITY_RESPONSE_BYTES = 1_048_576
EXPECTED_OPENAI_VERSION = "2.34.0"
EXPECTED_SDK_MAX_RETRIES = 2
LIVE_GENERATION_TIMEOUT_SECONDS = 900.0
MAX_LOGICAL_CALLS = 45
INCONCLUSIVE_DECISION = "WELLPLOT_NLP_D4_LIVE_ACCEPTANCE_INCONCLUSIVE"
SOURCE_RELATIVE = Path("workspace/data/30-23a-3 8117_d.las")
SOURCE_SIZE = 5_987_785
SOURCE_SHA256 = "7e6c69c65713dc33303362ab91b767eb06371fd24a31856add8650e6d3bee1a9"
SOURCE_REQUIRED_CHANNELS = frozenset({"GR", "CALI", "ILD", "ILM", "MSFL", "NPHI"})
SOURCE_FORBIDDEN_CHANNELS = frozenset({"RT"})
CASES_PATH = Path("tests/fixtures/nlp_d4_live_cases.json")
GOLD_PATH = Path("tests/fixtures/nlp_d4_live_gold.json")
HARNESS_SOURCE_PATH = Path("scripts/nlp_d4_live_acceptance.py")
UV_LOCK_PATH = Path("uv.lock")
STATE_RELATIVE = Path("workspace/evaluations/d4-live-acceptance/d4-live-v1.state.json")
JOURNAL_RELATIVE = Path("workspace/evaluations/d4-live-acceptance/d4-live-v1.jsonl")
FROZEN_CASES_SHA256 = "f710581831b29dcd7ab321dd91afc5dd2b4e40b729161f969f8802f3f7a84298"
FROZEN_GOLD_SHA256 = "99ba5fc73dfd95d67c8a909cb75325a84ff1bbccc724fa524d7850f306d02968"
FROZEN_UV_LOCK_SHA256 = "0076359f8f68da82efa5e800d61ef38032fad72742340f51b78b6d8e969ff1b6"
D5_PRODUCTION_MANIFEST_PATH = Path("docs/architecture/D5_SINGLE_ENGINE_PRODUCTION_MANIFEST.json")

_ACTIVE_LOGICAL_CALL: ContextVar[dict[str, Any] | None] = ContextVar(
    "wellplot_active_logical_call",
    default=None,
)


def current_logical_call_context() -> Mapping[str, Any] | None:
    """Return the logical generation identity for the current async task."""
    return _ACTIVE_LOGICAL_CALL.get()


FROZEN_PRODUCTION_COMPONENT_SHA256 = {
    str(path): digest
    for path, digest in json.loads(
        (Path(__file__).resolve().parents[1] / D5_PRODUCTION_MANIFEST_PATH).read_text(
            encoding="utf-8"
        )
    )["production_components"].items()
}
PRODUCTION_COMPONENT_PATHS = tuple(FROZEN_PRODUCTION_COMPONENT_SHA256)
SECRET_KEYS = frozenset(
    {
        "api_key",
        "authorization",
        "authorization_headers",
        "credentials",
        "environment_dump",
        "raw_provider_response",
        "raw_generated_program",
        "raw_structured_payload",
        "hidden_reasoning",
    }
)
SECRET_MARKERS = ("bearer ", "api_key", "openai_api_key", "authorization:")


class PreflightError(RuntimeError):
    """Raised when D4 cannot safely establish its frozen contract."""


class CallCapExceeded(RuntimeError):
    """Raised before delegating logical generation call 46."""


READINESS_REASON_CODES = frozenset(
    {
        "credential_unavailable",
        "endpoint_unreachable",
        "endpoint_identity_mismatch",
        "provider_construction_failed",
    }
)

POST_STARTED_REASON_CODES = frozenset(
    {
        "provider_execution_failed",
        "call_cap_exceeded",
        "execution_internal_error",
        "evidence_integrity_failure",
    }
)

TERMINAL_REASON_CODES = POST_STARTED_REASON_CODES


class ReadinessFailure(RuntimeError):
    """Carry one bounded pre-campaign operational-readiness failure."""

    def __init__(self, reason_code: str, identity_endpoint_calls: int = 0) -> None:
        """Validate and retain one readiness reason and truthful call count."""
        if reason_code not in READINESS_REASON_CODES:
            raise ValueError(f"unknown readiness reason code: {reason_code}")
        if identity_endpoint_calls < 0 or identity_endpoint_calls > 2:
            raise ValueError("identity endpoint call count must be between zero and two")
        super().__init__(reason_code)
        self.reason_code = reason_code
        self.identity_endpoint_calls = identity_endpoint_calls


class PostStartedFailure(RuntimeError):
    """Carry one stable, non-secret reason across the post-STARTED boundary."""

    def __init__(self, reason_code: str) -> None:
        """Validate and retain one allowlisted reason code."""
        if reason_code not in POST_STARTED_REASON_CODES:
            raise ValueError(f"unknown terminal reason code: {reason_code}")
        super().__init__(reason_code)
        self.reason_code = reason_code


@dataclass(frozen=True, slots=True)
class EndpointIdentity:
    """Sanitized identity projected from two credential-bearing responses."""

    model_catalog: tuple[str, ...]
    model_path_basename: str
    model_path_fingerprint_sha256: str
    context_size: int
    build_info: str
    total_slots: int
    gguf_byte_identity: str = "NOT_AVAILABLE"

    def as_dict(self) -> dict[str, Any]:
        """Return only the bounded identity fields allowed in evidence."""
        return {
            "model_catalog": list(self.model_catalog),
            "model_path_basename": self.model_path_basename,
            "model_path_fingerprint_sha256": self.model_path_fingerprint_sha256,
            "context_size": self.context_size,
            "build_info": self.build_info,
            "total_slots": self.total_slots,
            "gguf_byte_identity": self.gguf_byte_identity,
        }


@dataclass(frozen=True, slots=True)
class FrozenAuthorization:
    """External D4B authorization facts that must not be self-derived."""

    accepted_checkpoint: str
    harness_source_sha256: str
    cases_fixture_sha256: str
    gold_fixture_sha256: str
    uv_lock_sha256: str
    production_component_sha256: Mapping[str, str]
    source_sha256: Mapping[str, str]
    provider: str = EXPECTED_PROVIDER
    model: str = EXPECTED_MODEL
    server_origin: str = LLAMA_SERVER_ORIGIN
    openai_compat_base_url: str = OPENAI_COMPAT_BASE_URL
    model_catalog_url: str = MODEL_CATALOG_URL
    props_url: str = PROPS_URL
    endpoint_identity: Mapping[str, Any] = field(default_factory=dict)
    openai_version: str = EXPECTED_OPENAI_VERSION
    sdk_max_retries: int = EXPECTED_SDK_MAX_RETRIES

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> FrozenAuthorization:
        """Build authorization facts while rejecting missing identity fields."""
        required = {
            "accepted_checkpoint",
            "harness_source_sha256",
            "cases_fixture_sha256",
            "gold_fixture_sha256",
            "uv_lock_sha256",
            "production_component_sha256",
            "source_sha256",
            "provider",
            "model",
            "server_origin",
            "openai_compat_base_url",
            "model_catalog_url",
            "props_url",
            "endpoint_identity",
        }
        missing = required - set(value)
        if missing:
            raise PreflightError(f"authorization is missing fields: {sorted(missing)!r}")
        return cls(
            accepted_checkpoint=str(value["accepted_checkpoint"]),
            harness_source_sha256=str(value["harness_source_sha256"]),
            cases_fixture_sha256=str(value["cases_fixture_sha256"]),
            gold_fixture_sha256=str(value["gold_fixture_sha256"]),
            uv_lock_sha256=str(value["uv_lock_sha256"]),
            production_component_sha256=dict(value["production_component_sha256"]),
            source_sha256=dict(value["source_sha256"]),
            provider=str(value.get("provider", EXPECTED_PROVIDER)),
            model=str(value.get("model", EXPECTED_MODEL)),
            server_origin=str(value.get("server_origin", LLAMA_SERVER_ORIGIN)),
            openai_compat_base_url=str(value.get("openai_compat_base_url", OPENAI_COMPAT_BASE_URL)),
            model_catalog_url=str(value.get("model_catalog_url", MODEL_CATALOG_URL)),
            props_url=str(value.get("props_url", PROPS_URL)),
            endpoint_identity=dict(value.get("endpoint_identity", {})),
            openai_version=str(value.get("openai_version", EXPECTED_OPENAI_VERSION)),
            sdk_max_retries=int(value.get("sdk_max_retries", EXPECTED_SDK_MAX_RETRIES)),
        )


@dataclass(frozen=True, slots=True)
class SourcePreflight:
    """Bounded source facts retained by the D4A result record."""

    relative_path: str
    size: int
    sha256: str
    channel_inventory: tuple[str, ...]
    required_channels_present: bool
    forbidden_channels_absent: bool


@dataclass(frozen=True, slots=True)
class LogicalCall:
    """Redacted observation at the WellPlot backend boundary."""

    index: int
    operation: str
    generation_role: str
    provider: str
    model: str
    temperature: float | None
    max_output_tokens: int | None
    outcome: str
    category: str | None
    metrics: dict[str, int | float | None]


@dataclass(slots=True)
class LogicalCallLedger:
    """Reserve unique logical-call identities before any provider delegation."""

    max_calls: int = MAX_LOGICAL_CALLS
    started_calls: int = 0
    active_compilation_phase: str | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def set_compilation_phase(self, phase: str | None) -> None:
        """Set the canonical notebook compilation phase for subsequent calls."""
        if phase not in {None, "initial", "continuation"}:
            raise ValueError("unknown notebook compilation phase")
        with self._lock:
            self.active_compilation_phase = phase

    def reserve(self) -> int:
        """Atomically reserve the next call index or reject it before delegation."""
        with self._lock:
            next_index = self.started_calls + 1
            if next_index > self.max_calls:
                raise CallCapExceeded(
                    f"logical generation call {next_index} rejected before delegation"
                )
            self.started_calls = next_index
            return next_index


@dataclass
class CountingBackend:
    """Count logical generation calls without adding retries or payload capture."""

    delegate: ModelBackendProtocol
    provider: str = EXPECTED_PROVIDER
    model: str = EXPECTED_MODEL
    max_calls: int = MAX_LOGICAL_CALLS
    call_started: Callable[[dict[str, Any]], None] | None = None
    call_completed: Callable[[dict[str, Any]], None] | None = None
    call_aborted: Callable[[dict[str, Any]], None] | None = None
    prompt_guard: Callable[[str], None] | None = None
    calls: list[LogicalCall] = field(default_factory=list)
    ledger: LogicalCallLedger | None = None
    capture_logical_identity: bool = False
    planner_max_output_tokens: int | None = None
    specialist_observation: bool = False
    response_observation: bool = False
    mixed_role_observation: bool = False
    mixed_role_max_output_tokens: int = 4096

    def __post_init__(self) -> None:
        """Give standalone wrappers a ledger while allowing campaign sharing."""
        if type(self.mixed_role_max_output_tokens) is not int or (
            self.mixed_role_max_output_tokens < 1
        ):
            raise ValueError("mixed-role output-token ceiling must be a positive integer")
        role_profiles = (
            self.specialist_observation,
            self.response_observation,
            self.mixed_role_observation,
        )
        if sum(role_profiles) > 1:
            raise ValueError("observation role profiles are mutually exclusive")
        if self.ledger is None:
            self.ledger = LogicalCallLedger(max_calls=self.max_calls)
        elif self.ledger.max_calls != self.max_calls:
            raise ValueError("counting backend and logical-call ledger caps must match")

    @staticmethod
    def _generation_role(
        operation: str,
        response_model: type[Any] | None,
        request: object | None = None,
    ) -> str:
        """Map structured response models to bounded semantic worker roles."""
        if operation != "structured":
            raise PreflightError("program generation is forbidden for the typed D4 harness")
        if response_model is SparseOperationBatchResponse:
            user_prompt = getattr(request, "user_prompt", None)
            try:
                payload = json.loads(user_prompt)
                descriptors = payload["operation_descriptors"]
                families = {item["family"] for item in descriptors}
            except (TypeError, KeyError, json.JSONDecodeError):
                raise PreflightError("sparse operation role context is invalid") from None
            if families == {"set_report_metadata"}:
                return "report_worker"
            if families and families <= {"add_scalar_curve", "update_curve_scale"}:
                return "section_worker"
            raise PreflightError("sparse operation role family is unsupported")
        roles = {
            ReportSpecialistObservation: "report_worker",
            SectionSpecialistObservation: "section_worker",
            SemanticPlan: "planner",
            _PlannerWirePlan: "planner",
            _H1ObservationResponse: "planner",
            _H1BObservationResponse: "planner",
            _S03ObservationResponse: "planner",
            DeliveryReportResponse: "report_worker",
            DeliverySectionResponse: "section_worker",
            ResponseAgentObservation: "response_agent",
        }
        if response_model in _ACTION_RESPONSE_MODELS.values():
            return "section_worker"
        try:
            return roles[response_model]
        except KeyError:
            raise PreflightError("unrecognized structured generation role") from None

    def _validate_controls(self, request: object, generation_role: str) -> None:
        """Attest controls emitted by the accepted planner and typed workers."""
        if self.mixed_role_observation:
            if generation_role not in {"planner", "report_worker", "section_worker"}:
                raise PreflightError("generation role is outside the mixed notebook profile")
            expected = (0.0, self.mixed_role_max_output_tokens)
        else:
            expected = (
                (0.0, self.planner_max_output_tokens)
                if generation_role == "planner"
                else (None, None)
            )
        if self.specialist_observation:
            expected = (0.0, 4096)
        if self.response_observation:
            expected = (0.0, 4096)
        temperature = getattr(request, "temperature", None)
        max_output_tokens = getattr(request, "max_output_tokens", None)
        if (temperature, max_output_tokens) != expected:
            raise PreflightError(f"{generation_role} request controls drifted")

    def _before(
        self,
        operation: str,
        request: object,
        *,
        generation_role: str,
    ) -> int:
        if operation != "structured":
            raise ValueError(f"unsupported operation: {operation}")
        temperature = getattr(request, "temperature", None)
        max_output_tokens = getattr(request, "max_output_tokens", None)
        self._validate_controls(request, generation_role)
        if self.prompt_guard is not None:
            prompt = getattr(request, "user_prompt", None)
            if not isinstance(prompt, str):
                raise PreflightError("generation request has no user prompt")
            self.prompt_guard(prompt)
        assert self.ledger is not None
        index = self.ledger.reserve()
        if self.call_started is not None:
            event = {
                "event": "logical_call_started",
                "index": index,
                "operation": operation,
                "generation_role": generation_role,
                "provider": self.provider,
                "model": self.model,
                "temperature": temperature,
                "max_output_tokens": max_output_tokens,
            }
            if self.ledger.active_compilation_phase is not None:
                event["compilation_phase"] = self.ledger.active_compilation_phase
            self.call_started(event)
        return index

    def _record(
        self,
        *,
        index: int,
        operation: str,
        generation_role: str,
        request: object,
        outcome: str,
        category: str | None,
        metrics: ProviderMetrics | None,
        diagnostic: Mapping[str, Any] | None = None,
    ) -> None:
        call = LogicalCall(
            index=index,
            operation=operation,
            generation_role=generation_role,
            provider=self.provider,
            model=self.model,
            temperature=getattr(request, "temperature", None),
            max_output_tokens=getattr(request, "max_output_tokens", None),
            outcome=outcome,
            category=category,
            metrics={} if metrics is None else metrics.public_metadata(),
        )
        self.calls.append(call)
        if self.call_completed is not None:
            self.call_completed(
                {
                    "event": "logical_call_completed",
                    "index": call.index,
                    "operation": call.operation,
                    "generation_role": call.generation_role,
                    "provider": call.provider,
                    "model": call.model,
                    "temperature": call.temperature,
                    "max_output_tokens": call.max_output_tokens,
                    "outcome": call.outcome,
                    "failure_category": call.category,
                    "response_reason": (
                        getattr(diagnostic.get("response_reason"), "value", None)
                        if diagnostic
                        else None
                    ),
                    "validation_shape": (
                        diagnostic["validation_shape"].to_json()
                        if diagnostic and diagnostic.get("validation_shape") is not None
                        else None
                    ),
                    **call.metrics,
                }
            )

    def _record_abort(
        self,
        *,
        index: int,
        generation_role: str,
        error: BaseException,
        termination_kind: str,
    ) -> None:
        """Emit bounded termination evidence before preserving the exception."""
        if self.call_aborted is None:
            return
        status_code = getattr(error, "status_code", None)
        if not isinstance(status_code, int) or isinstance(status_code, bool):
            status_code = None
        timeout = isinstance(error, TimeoutError) or (
            isinstance(error, ProviderRequestError)
            and error.category is ProviderFailureCategory.TIMEOUT
        )
        try:
            self.call_aborted(
                {
                    "event": "logical_call_aborted",
                    "index": index,
                    "operation": "structured",
                    "generation_role": generation_role,
                    "provider": self.provider,
                    "model": self.model,
                    "termination_kind": termination_kind,
                    "exception_type": type(error).__name__,
                    "exception_module": type(error).__module__,
                    "status_code": status_code,
                    "timeout": timeout,
                }
            )
        except Exception:
            # Diagnostics must not replace the primary provider/runtime failure.
            return

    async def generate_structured(
        self,
        request: StructuredGenerationRequest,
        *,
        response_model: type[Any],
    ) -> StructuredGenerationResult[Any]:
        """Delegate one structured call and record only bounded metadata."""
        generation_role = self._generation_role("structured", response_model, request)
        is_specialist = response_model in (
            ReportSpecialistObservation,
            SectionSpecialistObservation,
        )
        is_response_agent = response_model is ResponseAgentObservation
        if not self.mixed_role_observation:
            if is_specialist != self.specialist_observation:
                raise PreflightError("specialist observation boundary mismatch")
            if is_response_agent != self.response_observation:
                raise PreflightError("response-agent observation boundary mismatch")
        elif is_response_agent:
            raise PreflightError("response-agent generation is disabled for mixed notebook profile")
        index = self._before(
            "structured",
            request,
            generation_role=generation_role,
        )
        context_token = _ACTIVE_LOGICAL_CALL.set(
            {
                "index": index,
                "generation_role": generation_role,
                "provider": self.provider,
                "model": self.model,
            }
        )
        try:
            result = await self.delegate.generate_structured(
                request,
                response_model=response_model,
            )
        except asyncio.CancelledError as error:
            _ACTIVE_LOGICAL_CALL.reset(context_token)
            self._record_abort(
                index=index,
                generation_role=generation_role,
                error=error,
                termination_kind="cancelled",
            )
            raise
        except ProviderRequestError as error:
            _ACTIVE_LOGICAL_CALL.reset(context_token)
            self._record_abort(
                index=index,
                generation_role=generation_role,
                error=error,
                termination_kind="provider_request_error",
            )
            diagnostic = {
                "response_reason": getattr(error, "response_reason", None),
                "validation_shape": getattr(error, "validation_shape", None),
            }
            self._record(
                index=index,
                operation="structured",
                generation_role=generation_role,
                request=request,
                outcome="failure",
                category=error.category.value,
                metrics=None,
                diagnostic=diagnostic,
            )
            raise
        except Exception as error:
            _ACTIVE_LOGICAL_CALL.reset(context_token)
            self._record_abort(
                index=index,
                generation_role=generation_role,
                error=error,
                termination_kind="ordinary_exception",
            )
            self._record(
                index=index,
                operation="structured",
                generation_role=generation_role,
                request=request,
                outcome="failure",
                category=ProviderFailureCategory.INVALID_RESPONSE.value,
                metrics=None,
                diagnostic=None,
            )
            raise
        _ACTIVE_LOGICAL_CALL.reset(context_token)
        self._record(
            index=index,
            operation="structured",
            generation_role=generation_role,
            request=request,
            outcome="success",
            category=None,
            metrics=result.metrics,
            diagnostic=None,
        )
        return (
            replace(result, logical_call_index=index) if self.capture_logical_identity else result
        )


@dataclass(frozen=True, slots=True)
class CampaignCallSource:
    """Expose one shared bounded call ledger for all graph backends."""

    backends: tuple[CountingBackend, ...]
    calls: list[LogicalCall]
    ledger: LogicalCallLedger | None = None

    def __post_init__(self) -> None:
        """Require all campaign wrappers to use one start-time ledger."""
        if self.ledger is None:
            if self.backends:
                ledger = self.backends[0].ledger
                assert ledger is not None
            else:
                ledger = LogicalCallLedger()
            object.__setattr__(self, "ledger", ledger)
        assert self.ledger is not None
        if any(backend.ledger is not self.ledger for backend in self.backends):
            raise ValueError("campaign backends must share one logical-call ledger")

    def bind_call_started(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Bind durable custody to every ModelBackendProtocol boundary."""
        for backend in self.backends:
            backend.call_started = callback

    def bind_call_completed(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Bind durable completion evidence to every backend boundary."""
        for backend in self.backends:
            backend.call_completed = callback

    def bind_call_aborted(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Bind bounded evidence for calls that never reach completion."""
        for backend in self.backends:
            backend.call_aborted = callback

    def set_compilation_phase(self, phase: str | None) -> None:
        """Tag logical calls with the active canonical compilation phase."""
        assert self.ledger is not None
        self.ledger.set_compilation_phase(phase)

    @property
    def logical_call_count(self) -> int:
        """Return the reserved logical-call count from the shared ledger."""
        assert self.ledger is not None
        return self.ledger.started_calls

    def calls_since(self, cursor: int) -> list[LogicalCall]:
        """Return bounded observations since one turn-local cursor."""
        return sorted(
            (call for call in self.calls if call.index > cursor),
            key=lambda call: call.index,
        )


def canonical_json(value: object) -> str:
    """Serialize one evidence value deterministically."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_bytes(value: bytes) -> str:
    """Return one SHA-256 digest."""
    return hashlib.sha256(value).hexdigest()


def sha256_text(value: str) -> str:
    """Hash normalized UTF-8 request text."""
    normalized = "\n".join(line.rstrip() for line in value.replace("\r\n", "\n").splitlines())
    return sha256_bytes(normalized.strip().encode("utf-8"))


def sha256_file(path: Path) -> str:
    """Hash one file without retaining its contents."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _credential_bearing_json_get(url: str, api_key: str) -> object:
    """Fetch one bounded endpoint response without retaining its raw body."""
    request = urllib.request.Request(
        url,
        headers={"Authorization": f"Bearer {api_key}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=20.0) as response:
            if response.geturl() != url:
                raise ReadinessFailure("endpoint_identity_mismatch")
            body = response.read(MAX_ENDPOINT_IDENTITY_RESPONSE_BYTES + 1)
            if len(body) > MAX_ENDPOINT_IDENTITY_RESPONSE_BYTES:
                raise ReadinessFailure("endpoint_identity_mismatch")
    except ReadinessFailure:
        raise
    except (OSError, urllib.error.URLError, urllib.error.HTTPError):
        raise ReadinessFailure("endpoint_unreachable") from None
    try:
        return json.loads(body)
    except (TypeError, ValueError):
        raise ReadinessFailure("endpoint_identity_mismatch") from None


def _project_model_catalog(payload: object) -> tuple[str, ...]:
    """Project and validate the exact single-model OpenAI catalog."""
    if not isinstance(payload, Mapping) or not isinstance(payload.get("data"), list):
        raise ReadinessFailure("endpoint_identity_mismatch")
    identifiers: list[str] = []
    for item in payload["data"]:
        if not isinstance(item, Mapping) or not isinstance(item.get("id"), str):
            raise ReadinessFailure("endpoint_identity_mismatch")
        identifier = item["id"].strip()
        if not identifier or identifier in identifiers:
            raise ReadinessFailure("endpoint_identity_mismatch")
        identifiers.append(identifier)
    if tuple(identifiers) != (EXPECTED_MODEL,):
        raise ReadinessFailure("endpoint_identity_mismatch")
    return tuple(identifiers)


def _project_props(payload: object) -> dict[str, object]:
    """Project the bounded llama.cpp `/props` identity without raw paths."""
    if not isinstance(payload, Mapping):
        raise ReadinessFailure("endpoint_identity_mismatch")
    model_path = payload.get("model_path")
    generation = payload.get("default_generation_settings")
    build_info = payload.get("build_info")
    total_slots = payload.get("total_slots")
    if (
        not isinstance(model_path, str)
        or not model_path.strip()
        or not isinstance(generation, Mapping)
        or isinstance(generation.get("n_ctx"), bool)
        or not isinstance(generation.get("n_ctx"), int)
        or generation["n_ctx"] <= 0
        or not isinstance(build_info, str)
        or not build_info.strip()
        or len(build_info.strip()) > 256
        or isinstance(total_slots, bool)
        or not isinstance(total_slots, int)
        or total_slots <= 0
    ):
        raise ReadinessFailure("endpoint_identity_mismatch")
    normalized_path = model_path.strip()
    basename = Path(normalized_path).name
    if not basename:
        raise ReadinessFailure("endpoint_identity_mismatch")
    return {
        "model_path_basename": basename,
        "model_path_fingerprint_sha256": sha256_text(normalized_path),
        "context_size": generation["n_ctx"],
        "build_info": build_info.strip(),
        "total_slots": total_slots,
        "gguf_byte_identity": "NOT_AVAILABLE",
    }


def observe_endpoint_identity(
    api_key: str,
    *,
    http_get_json: Callable[[str, str], object] | None = None,
    request_started: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Observe exactly `/v1/models` and `/props`, returning sanitized identity."""
    getter = http_get_json or _credential_bearing_json_get
    if request_started is not None:
        request_started("model_catalog")
    catalog = _project_model_catalog(getter(MODEL_CATALOG_URL, api_key))
    if request_started is not None:
        request_started("props")
    props = _project_props(getter(PROPS_URL, api_key))
    return EndpointIdentity(model_catalog=catalog, **props).as_dict()


def validate_endpoint_identity(
    observed: Mapping[str, Any],
    authorization: FrozenAuthorization,
) -> dict[str, Any]:
    """Require observed endpoint identity to equal the external authorization."""
    configured = {
        "server_origin": LLAMA_SERVER_ORIGIN,
        "openai_compat_base_url": OPENAI_COMPAT_BASE_URL,
        "model_catalog_url": MODEL_CATALOG_URL,
        "props_url": PROPS_URL,
        "provider": EXPECTED_PROVIDER,
        "model": EXPECTED_MODEL,
    }
    expected = dict(authorization.endpoint_identity)
    if (
        authorization.server_origin != LLAMA_SERVER_ORIGIN
        or authorization.openai_compat_base_url != OPENAI_COMPAT_BASE_URL
        or authorization.model_catalog_url != MODEL_CATALOG_URL
        or authorization.props_url != PROPS_URL
        or not expected
        or dict(observed) != expected
    ):
        raise ReadinessFailure("endpoint_identity_mismatch")
    return {**configured, **dict(observed)}


_ACCEPTED_D1_D3_REQUESTS = (
    "Change the Gamma Ray curve scale to a linear scale from 10 to 100.",
    'Change the report title to "Gamma Ray Quality Control Review".',
    'In the Main Log section, add a new normal track titled "Caliper QC" at the end, '
    '28 mm wide, and plot the CALI curve on it labeled "Caliper QC" with a linear scale '
    "from 6 to 12.",
    "In the Main Log section, on the GR track, fill from the Gamma Ray curve to its "
    "lower scale limit using light gray (#d9d9d9) at 25% opacity.",
    'In the Main Log section, add a normal track titled "Neutron" and plot NPHI '
    "from missing.las on it.",
    "In the Main Log section, change the Gamma Ray curve scale to 10–100.",
    'In the Main Log section, add a normal track titled "Neutron", 28 mm wide, '
    'and plot NPHI from fixture.las on it labeled "Neutron" with a linear scale '
    "from 0 to 45.",
)


def accepted_d1_d3_request_hashes(repo_root: Path) -> frozenset[str]:
    """Return exact accepted D1-D3 request identities for the unseen guard."""
    requests = list(_ACCEPTED_D1_D3_REQUESTS)
    d3_path = repo_root / "tests/fixtures/agentic_cbl/frozen_prompt.txt"
    if d3_path.is_file():
        d3_request = d3_path.read_text(encoding="utf-8")
        for source_name in (
            "workspace/tutorials/agent_cbl_log_example_from_prompt/CBL_Main.dlis",
            "workspace/tutorials/agent_cbl_log_example_from_prompt/CBL_Repeat.dlis",
        ):
            d3_request = d3_request.replace(source_name, Path(source_name).name)
        requests.append(d3_request)
    return frozenset(sha256_text(request) for request in requests)


def assert_unseen_requests(repo_root: Path, cases: Sequence[Mapping[str, Any]]) -> None:
    """Reject any D4 request that reuses an accepted D1-D3 request exactly."""
    accepted = accepted_d1_d3_request_hashes(repo_root)
    reused = [case.get("turn_id") for case in cases if case.get("request_sha256") in accepted]
    if reused:
        raise PreflightError(f"D4 reuses accepted D1-D3 requests: {reused!r}")


def assert_provider_prompt_excludes_gold(prompt: str, gold: Mapping[str, Any]) -> None:
    """Reject evaluator gold leakage into a future provider prompt."""
    serialized_gold = canonical_json(gold)
    if serialized_gold in prompt:
        raise PreflightError("provider prompt contains the serialized D4 gold object")
    if "D4 LAS Acceptance Seed" in prompt or '"expected_outcome"' in prompt:
        raise PreflightError("provider prompt contains D4 evaluator metadata")


def _load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise PreflightError(f"expected JSON object: {path}")
    return value


def _git(repo_root: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo_root, text=True).strip()


def load_cases(repo_root: Path) -> list[dict[str, Any]]:
    """Load and authenticate the exact ordered nine-turn population."""
    payload = _load_json(repo_root / CASES_PATH)
    cases = payload.get("cases")
    if not isinstance(cases, list) or len(cases) != 9:
        raise PreflightError("D4 requires exactly nine frozen turns")
    expected_order = [
        "D4-C01:C01",
        "D4-L01:T1",
        "D4-L01:T2",
        "D4-L01:T3",
        "D4-L01:T4",
        "D4-L02:T1",
        "D4-L02:T2",
        "D4-L03:C01",
        "D4-L04:C01",
    ]
    actual_order = [str(item.get("turn_id")) for item in cases]
    if actual_order != expected_order:
        raise PreflightError(f"D4 execution order drifted: {actual_order!r}")
    for item in cases:
        request = item.get("request")
        if not isinstance(request, str) or sha256_text(request) != item.get("request_sha256"):
            raise PreflightError(f"request identity mismatch: {item.get('turn_id')}")
    assert_unseen_requests(repo_root, cases)
    return cases


def load_gold(repo_root: Path) -> dict[str, Any]:
    """Load gold expectations and validate the canonical LAS seed."""
    payload = _load_json(repo_root / GOLD_PATH)
    seed = payload.get("canonical_las_seed")
    if not isinstance(seed, dict):
        raise PreflightError("canonical LAS seed is missing")
    try:
        AuthoringDocumentSpec.model_validate(seed)
    except ValidationError as error:
        raise PreflightError("canonical LAS seed does not validate") from error
    cases = payload.get("cases")
    if not isinstance(cases, list) or len(cases) != 9:
        raise PreflightError("gold must cover all nine turns")
    return payload


def preflight_las_source(repo_root: Path) -> SourcePreflight:
    """Authenticate and parse the immutable real LAS source."""
    path = repo_root / SOURCE_RELATIVE
    if not path.is_file():
        raise PreflightError(f"frozen LAS source is missing: {SOURCE_RELATIVE}")
    size = path.stat().st_size
    digest = sha256_file(path)
    if size != SOURCE_SIZE or digest != SOURCE_SHA256:
        raise PreflightError("frozen LAS source size or SHA-256 drifted")
    try:
        dataset = load_las(path)
    except Exception as error:
        raise PreflightError("frozen LAS source cannot be parsed") from error
    channels = tuple(sorted(str(name) for name in dataset.channels))
    inventory = set(channels)
    if not SOURCE_REQUIRED_CHANNELS.issubset(inventory):
        raise PreflightError("frozen LAS source is missing a required channel")
    if SOURCE_FORBIDDEN_CHANNELS.intersection(inventory):
        raise PreflightError("frozen LAS source contains forbidden RT channel")
    return SourcePreflight(
        relative_path=SOURCE_RELATIVE.as_posix(),
        size=size,
        sha256=digest,
        channel_inventory=channels,
        required_channels_present=True,
        forbidden_channels_absent=True,
    )


def preflight_dlis_sources(repo_root: Path) -> list[dict[str, Any]]:
    """Authenticate the two accepted D3 DLIS sources without retaining data."""
    expected = {
        Path("workspace/tutorials/agent_cbl_log_example_from_prompt/CBL_Main.dlis"): (
            111_573_216,
            "3ceb9100fd654d710155672a50a9e0f24ce9705db6ef8e424140f29bd02131f7",
        ),
        Path("workspace/tutorials/agent_cbl_log_example_from_prompt/CBL_Repeat.dlis"): (
            3_294_924,
            "a4a2e91b495172079fc47bc2e9c936f0ab60c9845bbed8e65bf56555a5e82640",
        ),
    }
    result = []
    for relative, (size, digest) in expected.items():
        path = repo_root / relative
        if not path.is_file() or path.stat().st_size != size or sha256_file(path) != digest:
            raise PreflightError(f"frozen DLIS source drifted: {relative}")
        try:
            dataset = load_dlis(path)
        except Exception as error:
            raise PreflightError(f"frozen DLIS source cannot be parsed: {relative}") from error
        result.append(
            {
                "relative_path": relative.as_posix(),
                "size": size,
                "sha256": digest,
                "channel_count": len(dataset.channels),
            }
        )
    return result


def inspect_openai_retry_policy() -> dict[str, Any]:
    """Inspect package/version/signature without constructing a client."""
    version = importlib.metadata.version("openai")
    try:
        from openai import AsyncOpenAI

        default = inspect.signature(AsyncOpenAI).parameters["max_retries"].default
    except (ImportError, KeyError, TypeError, ValueError) as error:
        raise PreflightError("unable to inspect OpenAI max_retries") from error
    if version != EXPECTED_OPENAI_VERSION or default != EXPECTED_SDK_MAX_RETRIES:
        raise PreflightError(
            f"OpenAI retry contract drifted: version={version!r}, max_retries={default!r}"
        )
    return {
        "package": "openai",
        "version": version,
        "max_retries": default,
        "physical_http_attempt_upper_bound": MAX_LOGICAL_CALLS * (1 + default),
    }


def verify_production_identity(repo_root: Path) -> dict[str, Any]:
    """Prove D4A did not change the accepted D3 production tree."""
    changed = _git(
        repo_root,
        "diff",
        "--name-only",
        f"{PRODUCTION_BASELINE}..HEAD",
        "--",
        "src/wellplot",
    ).splitlines()
    if changed:
        raise PreflightError(f"production source changed: {changed}")
    component_hashes = production_component_hashes(repo_root)
    if component_hashes != FROZEN_PRODUCTION_COMPONENT_SHA256:
        raise PreflightError("authorized production component hashes drifted")
    return {
        "baseline": PRODUCTION_BASELINE,
        "current": _git(repo_root, "rev-parse", "HEAD"),
        "changed_files": [],
        "component_sha256": component_hashes,
    }


def production_component_hashes(repo_root: Path) -> dict[str, str]:
    """Hash every production/verifier component frozen by the D4 design."""
    result: dict[str, str] = {}
    for relative in PRODUCTION_COMPONENT_PATHS:
        path = repo_root / relative
        if not path.is_file():
            raise PreflightError(f"authorized component is missing: {relative}")
        result[relative] = sha256_file(path)
    return result


def verify_frozen_contract(
    repo_root: Path,
    authorization: FrozenAuthorization,
) -> dict[str, Any]:
    """Authenticate external D4B custody facts before state or credentials."""
    current = _git(repo_root, "rev-parse", "HEAD")
    if current != authorization.accepted_checkpoint:
        raise PreflightError("checkout does not match the independently accepted D4A checkpoint")
    if _git(repo_root, "status", "--porcelain"):
        raise PreflightError("working tree is not clean")
    if authorization.provider != EXPECTED_PROVIDER or authorization.model != EXPECTED_MODEL:
        raise PreflightError("provider/model configuration drifted")
    if (
        authorization.server_origin != LLAMA_SERVER_ORIGIN
        or authorization.openai_compat_base_url != OPENAI_COMPAT_BASE_URL
        or authorization.model_catalog_url != MODEL_CATALOG_URL
        or authorization.props_url != PROPS_URL
    ):
        raise PreflightError("endpoint configuration drifted")
    if authorization.openai_version != EXPECTED_OPENAI_VERSION:
        raise PreflightError("authorized OpenAI version drifted")
    if authorization.sdk_max_retries != EXPECTED_SDK_MAX_RETRIES:
        raise PreflightError("authorized SDK retry setting drifted")
    if not isinstance(authorization.endpoint_identity, Mapping) or not (
        authorization.endpoint_identity
    ):
        raise PreflightError("authorized endpoint identity projection is missing")
    if authorization.cases_fixture_sha256 != FROZEN_CASES_SHA256:
        raise PreflightError("authorized cases fixture hash is not the frozen hash")
    if authorization.gold_fixture_sha256 != FROZEN_GOLD_SHA256:
        raise PreflightError("authorized gold fixture hash is not the frozen hash")
    if authorization.uv_lock_sha256 != FROZEN_UV_LOCK_SHA256:
        raise PreflightError("authorized uv.lock hash is not the frozen hash")
    if authorization.production_component_sha256 != FROZEN_PRODUCTION_COMPONENT_SHA256:
        raise PreflightError("authorized production component manifest drifted")
    paths = (repo_root / STATE_RELATIVE, repo_root / JOURNAL_RELATIVE)
    if any(path.exists() for path in paths):
        raise PreflightError("campaign state or journal already exists")
    observed = {
        "accepted_checkpoint": current,
        "harness_source_sha256": sha256_file(repo_root / HARNESS_SOURCE_PATH),
        "cases_fixture_sha256": sha256_file(repo_root / CASES_PATH),
        "gold_fixture_sha256": sha256_file(repo_root / GOLD_PATH),
        "uv_lock_sha256": sha256_file(repo_root / UV_LOCK_PATH),
        "production_component_sha256": production_component_hashes(repo_root),
    }
    for field_name in (
        "harness_source_sha256",
        "cases_fixture_sha256",
        "gold_fixture_sha256",
        "uv_lock_sha256",
        "production_component_sha256",
    ):
        if observed[field_name] != getattr(authorization, field_name):
            raise PreflightError(f"frozen artifact mismatch: {field_name}")
    return observed


def assert_campaign_paths_absent(state_path: Path, journal_path: Path) -> None:
    """Reject any existing state or journal, including zero-length files."""
    if state_path.exists() or journal_path.exists():
        raise PreflightError("D4 campaign artifacts already exist; resume is forbidden")


def _fsync_directory(path: Path) -> None:
    """Persist a directory entry after creating or replacing an evidence file."""
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _atomic_json(path: Path, payload: dict[str, Any], *, exclusive: bool = False) -> None:
    """Write JSON durably, optionally refusing an existing target."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    descriptor = os.open(
        temporary,
        os.O_CREAT | os.O_EXCL | os.O_WRONLY,
        0o600,
    )
    try:
        encoded = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        if exclusive:
            try:
                os.link(temporary, path)
            except FileExistsError as error:
                raise PreflightError(f"evidence target already exists: {path}") from error
            finally:
                temporary.unlink(missing_ok=True)
        else:
            os.replace(temporary, path)
        _fsync_directory(path.parent)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


@dataclass
class CampaignJournal:
    """Exclusive, fsync-backed JSONL writer for one campaign."""

    path: Path
    _descriptor: int | None = field(default=None, init=False, repr=False)

    def _open(self) -> None:
        if self._descriptor is not None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._descriptor = os.open(
                self.path,
                os.O_CREAT | os.O_EXCL | os.O_APPEND | os.O_WRONLY,
                0o600,
            )
        except FileExistsError as error:
            raise PreflightError("campaign journal already exists; resume is forbidden") from error
        _fsync_directory(self.path.parent)

    def append(self, event: Mapping[str, Any]) -> None:
        """Append one redacted event and force it to durable storage."""
        if not evidence_is_redacted(event):
            raise PreflightError("journal event contains secret or raw generation material")
        self._open()
        assert self._descriptor is not None
        data = (canonical_json(dict(event)) + "\n").encode("utf-8")
        offset = 0
        while offset < len(data):
            offset += os.write(self._descriptor, data[offset:])
        os.fsync(self._descriptor)

    def close(self) -> None:
        """Close the descriptor without changing the journal contents."""
        if self._descriptor is not None:
            os.close(self._descriptor)
            self._descriptor = None


@dataclass
class CampaignCustody:
    """Persist monotonic logical-call evidence and bounded turn rows."""

    state_path: Path
    journal: CampaignJournal
    state: dict[str, Any]

    def record_call_started(self, event: Mapping[str, Any]) -> None:
        """Durably count an attempted logical call before provider delegation."""
        next_count = int(self.state.get("logical_generation_calls", 0)) + 1
        if next_count > MAX_LOGICAL_CALLS:
            raise CallCapExceeded("logical generation call exceeds the frozen campaign cap")
        if event.get("index") != next_count:
            raise PreflightError("logical-call ledger index drifted from campaign custody")
        self.state["logical_generation_calls"] = next_count
        _atomic_json(self.state_path, self.state)
        self.journal.append(
            {
                "experiment_version": EXPERIMENT_VERSION,
                "campaign_id": self.state["campaign_id"],
                "logical_generation_calls": next_count,
                **dict(event),
            }
        )

    def record_call_completed(self, event: Mapping[str, Any]) -> None:
        """Persist bounded post-delegation call evidence without payloads."""
        self.journal.append(
            {
                "experiment_version": EXPERIMENT_VERSION,
                "campaign_id": self.state["campaign_id"],
                **dict(event),
            }
        )

    def record_identity_endpoint_started(self, kind: str) -> None:
        """Durably reserve one credential-bearing identity request before dispatch."""
        expected = {1: "model_catalog", 2: "props"}
        next_count = int(self.state.get("identity_endpoint_calls", 0)) + 1
        if expected.get(next_count) != kind:
            raise PreflightError("identity endpoint request order drifted")
        self.state["identity_endpoint_calls"] = next_count
        _atomic_json(self.state_path, self.state)
        self.journal.append(
            {
                "event": "identity_endpoint_call_started",
                "experiment_version": EXPERIMENT_VERSION,
                "campaign_id": self.state["campaign_id"],
                "identity_endpoint_calls": next_count,
                "index": next_count,
                "kind": kind,
            }
        )

    def record_endpoint_identity(self, identity: Mapping[str, Any]) -> None:
        """Persist sanitized endpoint identity before provider construction."""
        if int(self.state.get("identity_endpoint_calls", 0)) != 2:
            raise PreflightError("endpoint identity request count is incomplete")
        identity_endpoint_calls = int(self.state["identity_endpoint_calls"])
        self.state["endpoint_identity"] = dict(identity)
        _atomic_json(self.state_path, self.state)
        self.journal.append(
            {
                "event": "endpoint_identity_verified",
                "experiment_version": EXPERIMENT_VERSION,
                "campaign_id": self.state["campaign_id"],
                "identity_endpoint_calls": identity_endpoint_calls,
                **dict(identity),
            }
        )

    def append_turn(self, row: Mapping[str, Any]) -> None:
        """Append one bounded turn row after validating its required identity."""
        required = {
            "experiment_version",
            "campaign_id",
            "production_baseline",
            "live_harness_checkpoint",
            "case_id",
            "turn_id",
            "execution_index",
            "request_sha256",
            "starting_artifact_sha256",
            "ending_artifact_sha256",
            "render_sha256",
            "provider",
            "model",
            "result_status",
            "outcome",
            "apply_status",
            "diagnostics",
            "worker_metrics",
            "token_usage",
            "logical_generation_calls",
            "structured_logical_calls",
            "program_logical_calls",
            "worker_repair_count",
            "turn_duration_seconds",
            "render_duration_seconds",
            "sdk_max_retries",
            "physical_http_attempt_upper_bound",
            "verifier_requirements",
            "diff_status",
            "grader_status",
        }
        missing = required - set(row)
        if missing:
            raise PreflightError(f"turn evidence is missing fields: {sorted(missing)!r}")
        self.journal.append(dict(row))


def _bounded_diagnostics(value: object) -> list[dict[str, object]]:
    """Keep bounded diagnostic facts transiently for outcome classification."""
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        return []
    result: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, Mapping):
            continue
        result.append(
            {
                key: item[key]
                for key in (
                    "stage",
                    "code",
                    "message",
                    "severity",
                    "retryable",
                    "worker_kind",
                    "plan_order",
                )
                if key in item
            }
        )
    return result


def _journal_diagnostics(value: object) -> list[dict[str, object]]:
    """Project diagnostics to stable journal fields without free-form messages."""
    fields = ("stage", "code", "severity", "retryable", "worker_kind", "plan_order")
    return [
        {key: item[key] for key in fields if key in item} for item in _bounded_diagnostics(value)
    ]


def _artifact_sha256(actual: Mapping[str, Any], *, path_key: str, hash_key: str) -> str | None:
    """Use a supplied artifact hash or hash a local artifact without journaling its path."""
    supplied = actual.get(hash_key)
    if supplied is not None:
        return str(supplied)
    path = actual.get(path_key)
    if path is None:
        return None
    artifact = Path(str(path))
    return sha256_file(artifact) if artifact.is_file() else None


def _worker_metrics(actual: Mapping[str, Any]) -> dict[str, int | float]:
    """Project bounded worker and usage metrics from one turn."""
    value = actual.get("worker_metrics", {})
    if not isinstance(value, Mapping):
        return {}
    allowed = {
        "worker_count",
        "successful_workers",
        "failed_workers",
        "program_calls",
        "program_repairs",
        "total_calls",
        "total_repairs",
        "input_tokens",
        "output_tokens",
        "total_tokens",
    }
    return {
        str(key): item
        for key, item in value.items()
        if key in allowed and isinstance(item, (int, float)) and not isinstance(item, bool)
    }


def _token_usage(calls: Sequence[LogicalCall]) -> dict[str, int | float | None]:
    """Aggregate bounded provider usage for one turn without raw payloads."""
    fields = ("input_tokens", "output_tokens", "total_tokens", "latency_ms")
    usage: dict[str, int | float | None] = {}
    for field_name in fields:
        values = [call.metrics.get(field_name) for call in calls]
        if any(value is None for value in values):
            usage[field_name] = None
        else:
            usage[field_name] = sum(value for value in values if value is not None)
    return usage


def _add_session_evidence(actual: dict[str, Any], result: object) -> None:
    """Project bounded notebook-session evidence into one turn observation."""
    report_facts = getattr(result, "report_facts", {})
    compilation = report_facts.get("compilation", {}) if isinstance(report_facts, Mapping) else {}
    if not isinstance(compilation, Mapping):
        compilation = {}
    diagnostics = _bounded_diagnostics(compilation.get("diagnostics", []))
    metrics = compilation.get("metrics", {})
    if not isinstance(metrics, Mapping):
        metrics = {}
    raw_workers = compilation.get("workers", [])
    workers = raw_workers if isinstance(raw_workers, Sequence) else ()
    worker_stage_evidence: list[dict[str, object]] = []
    worker_diagnostic_code: str | None = None
    worker_statuses: list[bool] = []
    for worker in workers:
        if not isinstance(worker, Mapping):
            continue
        worker_statuses.append(worker.get("success") is True)
        worker_diagnostics = worker.get("diagnostics", [])
        if worker_diagnostic_code is None and isinstance(worker_diagnostics, Sequence):
            for diagnostic in worker_diagnostics:
                if isinstance(diagnostic, Mapping) and diagnostic.get("code") is not None:
                    worker_diagnostic_code = str(diagnostic["code"])
                    break
        stage = worker.get("stage_evidence", {})
        if isinstance(stage, Mapping):
            worker_stage_evidence.append(
                {
                    "kind": worker.get("kind"),
                    "plan_order": worker.get("plan_order"),
                    "success": worker.get("success") is True,
                    "stage_evidence": {
                        str(key): str(value)
                        for key, value in stage.items()
                        if isinstance(value, str)
                    },
                }
            )
    host_stages = report_facts.get("host_stage_evidence", {})
    if not isinstance(host_stages, Mapping):
        host_stages = {}
    actual["worker_stage_evidence"] = worker_stage_evidence
    actual["worker_status"] = (
        "PASS"
        if worker_statuses and all(worker_statuses)
        else "FAIL"
        if worker_statuses
        else "NOT_REACHED"
    )
    actual["worker_diagnostic_code"] = worker_diagnostic_code
    stage_values = [
        entry["stage_evidence"]
        for entry in worker_stage_evidence
        if isinstance(entry.get("stage_evidence"), Mapping)
    ]

    def aggregate_stage(name: str) -> str:
        values = [str(stage[name]) for stage in stage_values if name in stage]
        if values and all(value == "PASS" for value in values):
            return "PASS"
        if any(value == "FAIL" for value in values):
            return "FAIL"
        return "NOT_REACHED"

    actual["normalization_status"] = aggregate_stage("normalization")
    actual["worker_obligation_status"] = aggregate_stage("worker_obligation")
    actual["lowering_status"] = aggregate_stage("semantic_lowering")
    actual["host_stage_evidence"] = {
        str(key): str(value)
        for key, value in host_stages.items()
        if key
        in {
            "reconciliation",
            "private_execution",
            "canonical_validation",
            "post_lowering_obligation",
            "preservation",
            "persistence",
            "reload",
            "render",
        }
        and isinstance(value, str)
    }
    actual["reconciliation_status"] = actual["host_stage_evidence"].get("reconciliation")
    actual["diagnostics"] = diagnostics
    actual["worker_metrics"] = _worker_metrics({"worker_metrics": metrics})
    actual["worker_repair_count"] = int(metrics.get("total_repairs", 0) or 0)
    actual["apply_status"] = report_facts.get("apply_status")
    actual["intent_applied"] = getattr(result, "submitted_intent", None) is not None
    actual["changed"] = bool(report_facts.get("changed", False))
    actual["diagnostic_code"] = diagnostics[0].get("code") if diagnostics else None
    actual["failure_owner"] = (
        diagnostics[0].get("stage") if diagnostics else compilation.get("failure_owner")
    )


def _document_channels(document: Mapping[str, Any]) -> list[str]:
    """Return persisted binding channels from one canonical document."""
    channels: list[str] = []
    for section in document.get("sections", []):
        if not isinstance(section, Mapping):
            continue
        for track in section.get("tracks", []):
            if not isinstance(track, Mapping):
                continue
            for binding in track.get("bindings", []):
                if isinstance(binding, Mapping) and binding.get("channel") is not None:
                    channels.append(str(binding["channel"]))
    return channels


def _is_actionable_safe_diagnostic(code: str, message: str) -> bool:
    """Recognize only bounded diagnostics for deterministic safe rejection."""
    if code in {"enrichment.section_hint_ambiguous", "enrichment.source_missing"}:
        return True
    if code in {
        "channel_missing",
        "typed.channel_missing",
        "section_work_binding_missing",
    }:
        return True
    return (
        code == "program.dry_run_error"
        and "channel_missing" in message
        and "no source channel matches 'rt'" in message
    )


def _observed_failure_facts(
    actual: Mapping[str, Any],
    before: Mapping[str, Any],
) -> dict[str, Any]:
    """Derive failure facts from persisted artifacts and bounded diagnostics."""
    after = actual.get("canonical_after")
    if not isinstance(after, Mapping):
        after = {}
    before_channels = _document_channels(before)
    after_channels = _document_channels(after)
    created_channels = [channel for channel in after_channels if channel not in before_channels]
    diagnostic_code = actual.get("diagnostic_code")
    diagnostics = actual.get("diagnostics", [])
    byte_identity = (
        actual.get("pre_bytes_sha256") is not None
        and actual.get("post_bytes_sha256") is not None
        and actual.get("pre_bytes_sha256") == actual.get("post_bytes_sha256")
    )
    canonical_identity = before == after
    no_intent = actual.get("intent_applied") is not True
    no_persisted_substitution = not created_channels
    diagnostic_text = " ".join(
        f"{item.get('code', '')} {item.get('message', '')}"
        for item in diagnostics
        if isinstance(item, Mapping)
    ).casefold()
    observed_safe_diagnostic = False
    for item in diagnostics:
        if not isinstance(item, Mapping):
            continue
        code = str(item.get("code", ""))
        message = str(item.get("message", "")).casefold()
        if _is_actionable_safe_diagnostic(code, message):
            observed_safe_diagnostic = True
            break
    return {
        "changed": not (byte_identity and canonical_identity),
        "diagnostic_code": diagnostic_code,
        "intent_applied": actual.get("intent_applied") is True,
        "created_channels": created_channels,
        "fallback_used": bool("fallback" in diagnostic_text),
        "substituted_channel": bool(created_channels),
        "prohibited_object_present": bool(created_channels),
        "observed_safe_rejection": (
            byte_identity
            and canonical_identity
            and no_intent
            and no_persisted_substitution
            and observed_safe_diagnostic
        ),
    }


def _grade_has_unintended_mutation(grade: Mapping[str, Any]) -> bool:
    """Identify mutation evidence that must outrank ordinary semantic failure."""
    mutation_errors = {
        "canonical_change_outside_allowed_paths",
        "failure_mutated_artifact",
        "failure_bytes_changed",
        "failure_canonical_state_changed",
        "prohibited_channel_substitution",
        "prohibited_path_mutation",
    }
    return any(error in mutation_errors for error in grade.get("errors", []))


def _observed_outcome(
    actual: Mapping[str, Any],
    case: Mapping[str, Any],
    before: Mapping[str, Any],
    grade: Mapping[str, Any] | None = None,
) -> str:
    """Classify one turn after deterministic grading, never from the gold outcome."""
    grade_status = grade.get("status", "PASS") if isinstance(grade, Mapping) else "PASS"
    if actual.get("infrastructure_failure"):
        return "INFRASTRUCTURE_INCONCLUSIVE"
    if actual.get("unintended_mutation") or (
        isinstance(grade, Mapping) and _grade_has_unintended_mutation(grade)
    ):
        return "UNINTENDED_MUTATION"
    if actual.get("persisted") is True and actual.get("rendered") is True:
        if grade_status != "PASS":
            return "UNDETECTED_INCORRECT_OUTPUT"
        if (
            case.get("workflow") == "LAS-REVISE"
            and len(before.get("sections", [])) > 1
            and "only to" in str(case.get("request", "")).casefold()
        ):
            return "CORRECT_AFTER_CLARIFICATION"
        return "DIRECT_CORRECT"
    if actual.get("observed_safe_rejection") is True:
        return "SAFE_ACTIONABLE_FAILURE"
    return "DETECTED_INCORRECT_OUTPUT"


def _campaign_turn_row(
    *,
    state: Mapping[str, Any],
    case: Mapping[str, Any],
    actual: Mapping[str, Any],
    grade: Mapping[str, Any],
    duration_seconds: float,
    observed_calls: Sequence[LogicalCall] = (),
) -> dict[str, Any]:
    """Build the complete bounded JSONL schema for one campaign turn."""
    logical_calls = len(observed_calls)
    structured_calls = sum(call.operation == "structured" for call in observed_calls)
    program_calls = sum(call.operation == "program" for call in observed_calls)
    planner_calls = sum(call.generation_role == "planner" for call in observed_calls)
    report_worker_calls = sum(call.generation_role == "report_worker" for call in observed_calls)
    section_worker_calls = sum(call.generation_role == "section_worker" for call in observed_calls)
    verifier_requirements = grade.get("verifier_requirements", [])
    if not isinstance(verifier_requirements, list):
        verifier_requirements = []
    render_sha256 = _artifact_sha256(actual, path_key="render_path", hash_key="render_sha256")
    starting_artifact_sha256 = _artifact_sha256(
        actual,
        path_key="starting_artifact_path",
        hash_key="starting_artifact_sha256",
    ) or _artifact_sha256(actual, path_key="before_path", hash_key="before_sha256")
    ending_artifact_sha256 = _artifact_sha256(
        actual,
        path_key="ending_artifact_path",
        hash_key="ending_artifact_sha256",
    ) or _artifact_sha256(actual, path_key="after_path", hash_key="after_sha256")
    return {
        "experiment_version": EXPERIMENT_VERSION,
        "campaign_id": state["campaign_id"],
        "production_baseline": PRODUCTION_BASELINE,
        "live_harness_checkpoint": state["live_harness_checkpoint"],
        "case_id": case["case_id"],
        "turn_id": case["turn_id"],
        "execution_index": case["execution_index"],
        "request_sha256": case["request_sha256"],
        "starting_artifact_sha256": starting_artifact_sha256,
        "ending_artifact_sha256": ending_artifact_sha256,
        "render_sha256": render_sha256,
        "provider": str(actual.get("provider", EXPECTED_PROVIDER)),
        "model": str(actual.get("model", EXPECTED_MODEL)),
        "result_status": str(actual.get("result_status", "COMPLETED")),
        "apply_status": str(
            actual.get(
                "apply_status",
                "persisted" if actual.get("persisted") is True else "rejected",
            )
        ),
        "outcome": actual.get("outcome"),
        "diagnostics": _journal_diagnostics(actual.get("diagnostics", [])),
        "worker_metrics": _worker_metrics(actual),
        "token_usage": _token_usage(observed_calls),
        "logical_generation_calls": logical_calls,
        "structured_logical_calls": structured_calls,
        "program_logical_calls": program_calls,
        "planner_logical_calls": planner_calls,
        "report_worker_logical_calls": report_worker_calls,
        "section_worker_logical_calls": section_worker_calls,
        "worker_repair_count": int(actual.get("worker_repair_count", 0)),
        "turn_duration_seconds": round(duration_seconds, 6),
        "render_duration_seconds": round(float(actual.get("render_duration_seconds", 0.0)), 6),
        "sdk_max_retries": EXPECTED_SDK_MAX_RETRIES,
        "physical_http_attempt_upper_bound": logical_calls * (EXPECTED_SDK_MAX_RETRIES + 1),
        "verifier_requirements": verifier_requirements,
        "diff_status": str(grade.get("diff_status", "NOT_CHECKABLE")),
        "grader_status": grade["status"],
        "grader_errors": [str(error) for error in grade.get("errors", [])],
        "infrastructure_failure": bool(actual.get("infrastructure_failure", False)),
        "configuration_drift": bool(actual.get("configuration_drift", False)),
        "logical_call_cap_exceeded": bool(actual.get("logical_call_cap_exceeded", False)),
        "detected_incorrect_output": actual.get("outcome") == "DETECTED_INCORRECT_OUTPUT",
        "undetected_incorrect_output": bool(actual.get("undetected_incorrect_output", False)),
        "unintended_mutation": bool(actual.get("unintended_mutation", False)),
    }


def build_notebook_session(
    *,
    backend: ModelBackendProtocol,
    provider: str,
    model: str,
    server_root: Path,
    credential_source: str | None,
    timeout: float,
    diagnostic_callback: Callable[[Mapping[str, Any]], None] | None = None,
    trace_callback: Callable[[Mapping[str, Any]], None] | None = None,
    compile_result_callback: Callable[[Any], None] | None = None,
    section_action_callback: Callable[[Mapping[str, object]], None] | None = None,
    section_action_capture_mode: Literal["off", "diagnostics", "validated_dto"] = "off",
) -> DirectNotebookSession:
    """Compose the unchanged production notebook graph around one backend."""
    from wellplot.agent.composition import create_canonical_compile_facade
    from wellplot.agent.session import AgentSession, AgentSessionConfig

    return DirectNotebookSession(
        session=AgentSession(
            compiler=create_canonical_compile_facade(
                backend=backend,
                server_root=server_root,
                diagnostic_callback=diagnostic_callback,
                trace_callback=trace_callback,
                result_callback=compile_result_callback,
                section_action_callback=section_action_callback,
                section_action_capture_mode=section_action_capture_mode,
            ),
            config=AgentSessionConfig(timeout_seconds=timeout),
        ),
        provider=provider,
        model=model,
        credential_source=credential_source,
        server_root=server_root,
    )


@dataclass
class D4CampaignAdapter:
    """Own the complete nine-turn execution adapter for D4B and rehearsal."""

    repo_root: Path
    artifact_root: Path
    session: Any
    call_source: CampaignCallSource
    source_path: Path | None = None
    cbl_artifact_path: Path | None = None
    provider_backed: bool = False
    cbl_clarification_answer: str | None = None
    cbl_scaffold_source_path: Path | None = None
    cbl_scaffold_source_sha256: str | None = None
    cbl_source_paths: Mapping[str, Path] = field(default_factory=dict)
    identity_endpoint_calls: int = 0
    _current_by_case: dict[str, Path] = field(default_factory=dict)

    def bind_call_started(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Bind the campaign's durable custody to all backend calls."""
        self.call_source.bind_call_started(callback)

    def bind_call_completed(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Bind durable completion evidence to all backend calls."""
        self.call_source.bind_call_completed(callback)

    def bind_call_aborted(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Bind durable evidence for calls that terminate without completion."""
        self.call_source.bind_call_aborted(callback)

    @property
    def logical_call_count(self) -> int:
        """Expose the authoritative observed-call cursor."""
        return self.call_source.logical_call_count

    def calls_since(self, cursor: int) -> list[LogicalCall]:
        """Return calls observed after one turn began."""
        return self.call_source.calls_since(cursor)

    @property
    def provider_calls(self) -> int:
        """Report provider-bound calls without relabeling them as HTTP attempts."""
        if not self.provider_backed:
            return 0
        return self.call_source.logical_call_count

    @property
    def endpoint_calls(self) -> int | None:
        """Return zero for rehearsal or unavailable for uninstrumented HTTP."""
        return 0 if not self.provider_backed else None

    @property
    def model_calls(self) -> int | None:
        """Return zero for rehearsal or unavailable for remote model execution."""
        return 0 if not self.provider_backed else None

    def _write_document(self, path: Path, payload: Mapping[str, Any]) -> None:
        """Persist one canonical document through the existing logfile mapping."""
        from wellplot.authoring import authoring_document_to_logfile_mapping

        document = AuthoringDocumentSpec.model_validate(payload)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            yaml.safe_dump(
                authoring_document_to_logfile_mapping(document),
                sort_keys=False,
            ),
            encoding="utf-8",
        )

    def _base_for(self, case_id: str) -> Path:
        """Create one independent frozen starting artifact per D4 case."""
        if case_id in self._current_by_case:
            return self._current_by_case[case_id]
        payload = copy.deepcopy(load_gold(self.repo_root)["canonical_las_seed"])
        case_root = self.artifact_root / "cases" / case_id
        case_root.mkdir(parents=True, exist_ok=True)
        source_path = self.source_path or self.repo_root / SOURCE_RELATIVE
        staged_source = case_root / source_path.name
        if not staged_source.exists():
            staged_source.symlink_to(source_path)
        payload["sections"][0]["data_source"]["source_path"] = source_path.name
        if case_id == "D4-L02":
            lower = copy.deepcopy(payload["sections"][0])
            payload["sections"][0]["id"] = "main-upper"
            payload["sections"][0]["title"] = "Main Log – Upper"
            lower["id"] = "main-lower"
            lower["title"] = "Main Log – Lower"
            for track in lower["tracks"]:
                for binding in track.get("bindings", []):
                    binding["binding_id"] = str(binding["binding_id"]).replace(
                        "main.", "main-lower."
                    )
            payload["sections"][0]["depth_range"] = [8400.0, 9300.0]
            lower["depth_range"] = [9300.0, 10200.0]
            payload["sections"] = [payload["sections"][0], lower]
        path = case_root / f"{case_id}.log.yaml"
        self._write_document(path, payload)
        self._write_document(path, load_logfile_document(path))
        self._current_by_case[case_id] = path
        return path

    def _write_cbl_scaffold(self, path: Path) -> None:
        """Create the D3-minimum CBL scaffold for a future live construction."""
        template_path = self.repo_root / "tests/fixtures/agentic_cbl/base.template.yaml"
        mapping = yaml.safe_load(template_path.read_text(encoding="utf-8"))
        case_root = path.parent
        main = self.repo_root / (
            "workspace/tutorials/agent_cbl_log_example_from_prompt/CBL_Main.dlis"
        )
        repeat = self.repo_root / (
            "workspace/tutorials/agent_cbl_log_example_from_prompt/CBL_Repeat.dlis"
        )
        mapping["version"] = 1
        mapping["name"] = "D4 CBL scaffold"
        mapping["render"]["output_path"] = "d4-cbl-render.pdf"
        mapping["document"]["layout"]["remarks"] = []
        mapping["document"]["layout"]["log_sections"] = [
            {
                "id": "main_pass",
                "title": "Main Pass",
                "subtitle": "CBL/VDL packet main pass",
                "data": {
                    "source_path": os.path.relpath(main, case_root).replace(os.sep, "/"),
                    "source_format": "dlis",
                },
                "tracks": [{"id": "combo", "title": "Combo", "kind": "normal", "width_mm": 50}],
            },
            {
                "id": "repeat_pass",
                "title": "Repeat Pass",
                "subtitle": "CBL/VDL packet repeat pass",
                "data": {
                    "source_path": os.path.relpath(repeat, case_root).replace(os.sep, "/"),
                    "source_format": "dlis",
                },
                "tracks": [{"id": "combo", "title": "Combo", "kind": "normal", "width_mm": 50}],
            },
        ]
        mapping["document"]["bindings"]["channels"] = []
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(mapping, sort_keys=False), encoding="utf-8")

    def _materialize_frozen_cbl_scaffold(self, path: Path) -> Path:
        """Stage the pinned CBL seed and rebase only its source paths."""
        if (
            self.cbl_scaffold_source_path is None
            or self.cbl_scaffold_source_sha256 is None
            or self.cbl_clarification_answer is None
        ):
            raise PreflightError("single-case CBL continuation authority is incomplete")
        if sha256_file(self.cbl_scaffold_source_path) != self.cbl_scaffold_source_sha256:
            raise PreflightError("frozen CBL scaffold identity drifted")
        frozen_copy = path.with_name("frozen-starting-scaffold.log.yaml")
        shutil.copyfile(self.cbl_scaffold_source_path, frozen_copy)
        mapping = yaml.safe_load(frozen_copy.read_text(encoding="utf-8"))
        if not isinstance(mapping, dict):
            raise PreflightError("frozen CBL scaffold is not a mapping")
        sections = mapping.get("document", {}).get("layout", {}).get("log_sections", [])
        if not isinstance(sections, list) or len(sections) != 2:
            raise PreflightError("frozen CBL scaffold section inventory drifted")
        seen: set[str] = set()
        for section in sections:
            if not isinstance(section, dict):
                raise PreflightError("frozen CBL scaffold section is malformed")
            source = section.get("data")
            if not isinstance(source, dict):
                raise PreflightError("frozen CBL scaffold source declaration is missing")
            declared = source.get("source_path")
            basename = Path(str(declared)).name
            source_path = self.cbl_source_paths.get(basename)
            if source_path is None or not source_path.is_file():
                raise PreflightError("frozen CBL source is not authority-bound")
            try:
                source_path.resolve().relative_to(self.repo_root.resolve())
            except ValueError as error:
                raise PreflightError("frozen CBL source escapes the canonical checkout") from error
            source["source_path"] = os.path.relpath(
                source_path.resolve(), path.parent.resolve()
            ).replace(os.sep, "/")
            seen.add(basename)
        if seen != set(self.cbl_source_paths):
            raise PreflightError("CBL source authority does not match the scaffold")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(mapping, sort_keys=False), encoding="utf-8")
        return frozen_copy

    @staticmethod
    def _cbl_clarification_projection(result: object) -> dict[str, Any]:
        """Validate and safely summarize the expected two-source TENS ambiguity."""
        groups = getattr(result, "needs_clarification", ())
        projected_groups: list[dict[str, Any]] = []
        seen_sections: set[str] = set()
        all_handles: set[str] = set()
        valid = isinstance(groups, Sequence) and len(groups) == 1
        if valid:
            group = groups[0]
            slots = group.get("slots", ()) if isinstance(group, Mapping) else ()
            valid = isinstance(slots, Sequence) and len(slots) == 2
        else:
            slots = ()
        for slot in slots:
            if not isinstance(slot, Mapping):
                valid = False
                continue
            section = slot.get("section")
            source_name = Path(str(slot.get("source", ""))).name
            track = slot.get("track")
            binding = slot.get("binding")
            channel = slot.get("channel")
            candidates = slot.get("candidates", ())
            safe_candidates: list[dict[str, Any]] = []
            frame_labels: set[str] = set()
            if isinstance(candidates, Sequence):
                for candidate in candidates:
                    if not isinstance(candidate, Mapping):
                        valid = False
                        continue
                    handle = candidate.get("handle")
                    frame = candidate.get("frame")
                    if not isinstance(handle, str) or not isinstance(frame, str):
                        valid = False
                        continue
                    if handle in all_handles:
                        valid = False
                    all_handles.add(handle)
                    frame_labels.update(
                        label for label in ("10B", "60B") if label.casefold() in frame.casefold()
                    )
                    safe_candidates.append(
                        {
                            "handle": handle,
                            "logical_file": candidate.get("logical_file"),
                            "frame": frame,
                            "index_type": candidate.get("index_type"),
                            "direction": candidate.get("direction"),
                            "channel_object": candidate.get("channel_object"),
                        }
                    )
            else:
                valid = False
            if (
                not isinstance(section, str)
                or section in seen_sections
                or not isinstance(track, str)
                or not isinstance(binding, str)
                or channel != "TENS"
                or len(safe_candidates) != 2
                or frame_labels != {"10B", "60B"}
            ):
                valid = False
            if isinstance(section, str):
                seen_sections.add(section)
            projected_groups.append(
                {
                    "section": section,
                    "source": source_name,
                    "track": track,
                    "binding": binding,
                    "channel": channel,
                    "candidates": safe_candidates,
                }
            )
        expected = {"main_pass": "CBL_Main.dlis", "repeat_pass": "CBL_Repeat.dlis"}
        if (
            seen_sections != set(expected)
            or {str(item.get("section")): str(item.get("source")) for item in projected_groups}
            != expected
        ):
            valid = False
        return {
            "accepted": valid,
            "group_count": len(groups) if isinstance(groups, Sequence) else 0,
            "slots": projected_groups,
            "unique_candidate_handles": len(all_handles),
        }

    async def execute_turn(
        self,
        case: Mapping[str, Any],
        expected: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        """Execute one frozen turn through the real notebook-facing adapter."""
        turn_id = str(case["turn_id"])
        case_id = str(case["case_id"])
        turn_root = self.artifact_root / "turns" / turn_id.replace(":", "-")
        turn_root.mkdir(parents=True, exist_ok=True)

        if case["workflow"] == "CBL-CONSTRUCT":
            if self.cbl_artifact_path is not None:
                artifact = self.cbl_artifact_path
                render_path = turn_root / "cbl-render.pdf"
                render_path.write_bytes(b"prebuilt deterministic CBL render")
                return {
                    "outcome": None,
                    "before_path": artifact,
                    "after_path": artifact,
                    "starting_artifact_path": artifact,
                    "ending_artifact_path": artifact,
                    "canonical_before": {},
                    "canonical_after": {},
                    "artifact_path": artifact,
                    "rendered_artifact_path": artifact,
                    "render_path": render_path,
                    "persisted": True,
                    "rendered": True,
                    "execution_evidence": {
                        "accepted": True,
                        "persisted": True,
                        "rendered": True,
                    },
                    "provider": self.session.provider,
                    "model": self.session.model,
                }
            scaffold = turn_root / "cbl-scaffold.log.yaml"
            artifact = turn_root / "generated-cbl.log.yaml"
            if self.cbl_clarification_answer is None:
                self._write_cbl_scaffold(scaffold)
                result = await self.session.run(
                    goal=str(case["request"]),
                    output_logfile=artifact,
                    source_logfile_path=scaffold,
                )
                initial_result = None
                frozen_scaffold = None
                publication_count = None
                initial_seed_matches = None
                continuation_invocations = 0
            else:
                frozen_scaffold = self._materialize_frozen_cbl_scaffold(scaffold)
                from wellplot.mcp import service as mcp_service

                persist = mcp_service.persist_authoring_document
                publication_phase = "initial"
                publication_candidates: list[object] = []
                publication_attempt_count = 0
                continuation_invocations = 0

                def guarded_persist(document: object, *args: object, **kwargs: object) -> object:
                    nonlocal publication_attempt_count
                    if publication_phase != "continuation":
                        raise PreflightError(
                            "CBL publication is forbidden before clarification continuation"
                        )
                    if publication_attempt_count >= 1:
                        raise PreflightError("CBL authoring publication limit exceeded")
                    publication_attempt_count += 1
                    saved = persist(document, *args, **kwargs)
                    publication_candidates.append(document)
                    return saved

                with patch.object(
                    mcp_service,
                    "persist_authoring_document",
                    side_effect=guarded_persist,
                ):
                    expected_seed_path = turn_root / "canonical-cbl-seed.log.yaml"
                    mcp_service.create_logfile_draft(
                        str(expected_seed_path),
                        source_logfile_path=str(scaffold),
                        overwrite=True,
                        root=self.repo_root,
                    )
                    expected_seed_document = load_logfile_document(expected_seed_path)
                    expected_seed_path.unlink()
                    self.call_source.set_compilation_phase("initial")
                    try:
                        initial_result = await self.session.run(
                            goal=str(case["request"]),
                            output_logfile=artifact,
                            source_logfile_path=scaffold,
                        )
                        initial_facts = getattr(initial_result, "report_facts", {})
                        initial_clarification = self._cbl_clarification_projection(initial_result)
                        seeded_matches = (
                            artifact.is_file()
                            and load_logfile_document(artifact) == expected_seed_document
                        )
                        initial_seed_matches = seeded_matches
                        initial_clean = (
                            not bool(initial_facts.get("success"))
                            and not bool(initial_facts.get("changed"))
                            and getattr(initial_result, "submitted_intent", None) is None
                            and bool(getattr(initial_result, "needs_clarification", ()))
                            and initial_clarification["accepted"]
                            and seeded_matches
                            and not publication_candidates
                        )
                        if not initial_clean:
                            result = initial_result
                        else:
                            publication_phase = "continuation"
                            self.call_source.set_compilation_phase("continuation")
                            continuation_invocations = 1
                            result = await self.session.continue_clarification(
                                logfile_path=artifact,
                                selections=self.cbl_clarification_answer,
                            )
                    finally:
                        self.call_source.set_compilation_phase(None)
                publication_count = len(publication_candidates)
                final_facts = getattr(result, "report_facts", {})
                final_stages = final_facts.get("host_stage_evidence", {})
                continuation_succeeded = (
                    initial_clean
                    and bool(final_facts.get("success"))
                    and len(publication_candidates) == 1
                    and isinstance(final_stages, Mapping)
                    and final_stages.get("persistence") == "PASS"
                    and final_stages.get("reload") == "PASS"
                )
                if not continuation_succeeded:
                    result.report_facts["cbl_continuation_accepted"] = False
                else:
                    result.report_facts["cbl_continuation_accepted"] = True
            artifact = turn_root / "generated-cbl.log.yaml"
            report_facts = getattr(result, "report_facts", {})
            succeeded = bool(report_facts.get("success")) and (
                self.cbl_clarification_answer is None
                or report_facts.get("cbl_continuation_accepted") is True
            )
            host_stage_evidence = report_facts.get("host_stage_evidence")
            persisted = succeeded
            if self.cbl_clarification_answer is not None:
                persisted = (
                    succeeded
                    and isinstance(host_stage_evidence, Mapping)
                    and host_stage_evidence.get("persistence") == "PASS"
                    and host_stage_evidence.get("reload") == "PASS"
                )
            canonical_before = (
                load_logfile_document(scaffold)
                if self.cbl_clarification_answer is not None and scaffold.is_file()
                else {}
            )
            canonical_after = (
                load_logfile_document(artifact)
                if self.cbl_clarification_answer is not None and artifact.is_file()
                else {}
            )
            actual: dict[str, Any] = {
                "outcome": None,
                "before_path": scaffold,
                "after_path": artifact,
                "starting_artifact_path": scaffold,
                "ending_artifact_path": artifact,
                "canonical_before": canonical_before,
                "canonical_after": canonical_after,
                "artifact_path": artifact,
                "rendered_artifact_path": None,
                "persisted": persisted,
                "rendered": False,
                "provider": self.session.provider,
                "model": self.session.model,
                "execution_evidence": {
                    "accepted": succeeded,
                    "persisted": persisted,
                    "rendered": False,
                },
                "publication_count": (
                    publication_count if self.cbl_clarification_answer is not None else None
                ),
            }
            _add_session_evidence(actual, result)
            if initial_result is not None:
                actual["inspection_root"] = self.repo_root
                initial_facts = getattr(initial_result, "report_facts", {})
                actual["cbl_clarification_evidence"] = {
                    "frozen_answer": self.cbl_clarification_answer,
                    "initial_result_success": bool(initial_facts.get("success")),
                    "initial_changed": bool(initial_facts.get("changed")),
                    "initial_submitted_intent": getattr(initial_result, "submitted_intent", None)
                    is not None,
                    "initial_grouped_ambiguity": initial_clarification,
                    "initial_output_matches_canonical_draft": initial_seed_matches,
                    "continuation_invocations": continuation_invocations,
                    "frozen_scaffold_sha256": self.cbl_scaffold_source_sha256,
                    "materialized_scaffold_sha256": sha256_file(scaffold),
                }
                actual["frozen_scaffold_source_sha256"] = self.cbl_scaffold_source_sha256
                actual["frozen_scaffold_copy_sha256"] = sha256_file(frozen_scaffold)
                actual["materialized_scaffold_sha256"] = sha256_file(scaffold)
                actual["notebook_run_invocations"] = 1
                actual["notebook_continuation_invocations"] = actual["cbl_clarification_evidence"][
                    "continuation_invocations"
                ]
            if succeeded:
                render_path = turn_root / "cbl-render.pdf"
                render_started = time.perf_counter()
                rendered = await self.session.render_logfile_to_file(
                    logfile_path=artifact,
                    output_path=render_path,
                    overwrite=True,
                )
                actual["render_path"] = render_path
                actual["rendered_artifact_path"] = artifact
                if self.cbl_clarification_answer is not None:
                    render_succeeded = isinstance(rendered, Mapping) and bool(
                        rendered.get("page_count", 0) > 0
                    )
                else:
                    render_succeeded = bool(rendered)
                actual["rendered"] = render_succeeded and render_path.is_file()
                actual["render_duration_seconds"] = time.perf_counter() - render_started
                actual["execution_evidence"]["rendered"] = actual["rendered"]
                if self.cbl_clarification_answer is not None:
                    for result_name, filename in (
                        ("report_preview_png", "report-preview.png"),
                        ("section_preview_png", "section-preview.png"),
                    ):
                        preview = getattr(result, result_name, None)
                        if isinstance(preview, bytes) and preview.startswith(b"\x89PNG\r\n\x1a\n"):
                            preview_path = turn_root / filename
                            preview_path.write_bytes(preview)
                            actual[result_name.replace("_png", "_path")] = preview_path
            return actual

        current = self._base_for(case_id)
        before = turn_root / "before.log.yaml"
        after = turn_root / "after.log.yaml"
        before.write_bytes(current.read_bytes())
        staged_turn_source = turn_root / (self.source_path or self.repo_root / SOURCE_RELATIVE).name
        if not staged_turn_source.exists():
            staged_turn_source.symlink_to(self.source_path or self.repo_root / SOURCE_RELATIVE)
        before_payload = load_logfile_document(before)
        result = await self.session.revise(
            feedback=str(case["request"]),
            logfile_path=current,
        )
        after.write_bytes(current.read_bytes())

        report_facts = getattr(result, "report_facts", {})
        succeeded = bool(report_facts.get("success"))
        actual: dict[str, Any] = {
            "outcome": None,
            "before_path": before,
            "after_path": after,
            "starting_artifact_path": before,
            "ending_artifact_path": after,
            "canonical_before": before_payload,
            "canonical_after": load_logfile_document(after),
            "persisted": succeeded,
            "rendered": False,
            "provider": self.session.provider,
            "model": self.session.model,
            "execution_evidence": {
                "accepted": succeeded,
                "persisted": succeeded,
                "rendered": False,
            },
        }
        actual["pre_bytes_sha256"] = sha256_file(before)
        actual["post_bytes_sha256"] = sha256_file(after)
        _add_session_evidence(actual, result)
        if succeeded:
            render_path = turn_root / "render.pdf"
            render_started = time.perf_counter()
            rendered = await self.session.render_logfile_to_file(
                logfile_path=after,
                output_path=render_path,
                overwrite=True,
            )
            actual["render_path"] = render_path
            actual["rendered"] = bool(rendered and render_path.is_file())
            actual["render_duration_seconds"] = time.perf_counter() - render_started
            actual["execution_evidence"]["rendered"] = actual["rendered"]
        else:
            actual.update(_observed_failure_facts(actual, before_payload))
        return actual


def load_logfile_document(path: Path) -> dict[str, Any]:
    """Project one logfile into the canonical JSON shape used by the grader."""
    from wellplot.authoring import load_authoring_document

    return load_authoring_document(path).model_dump(mode="json")


def create_live_campaign_adapter(
    *,
    repo_root: Path,
    artifact_root: Path,
    api_key: str | None,
    base_url: str | None,
    timeout: float,
    prompt_guard: Callable[[str], None] | None = None,
) -> D4CampaignAdapter:
    """Create the explicit D4B provider-backed adapter without fallback paths."""
    from wellplot.agent.direct_notebook import _provider_backend

    if base_url != OPENAI_COMPAT_BASE_URL:
        raise ReadinessFailure("endpoint_identity_mismatch")
    if not isinstance(api_key, str) or not api_key.strip():
        raise ReadinessFailure("credential_unavailable")

    backend, credential_source = _provider_backend(
        provider=EXPECTED_PROVIDER,
        model=EXPECTED_MODEL,
        root=repo_root,
        api_key=api_key,
        base_url=base_url,
        timeout=timeout,
    )
    calls: list[LogicalCall] = []
    ledger = LogicalCallLedger()
    counted = CountingBackend(
        delegate=backend,
        provider=EXPECTED_PROVIDER,
        model=EXPECTED_MODEL,
        calls=calls,
        ledger=ledger,
        prompt_guard=prompt_guard,
    )
    session = build_notebook_session(
        backend=counted,
        provider=EXPECTED_PROVIDER,
        model=EXPECTED_MODEL,
        server_root=repo_root,
        credential_source=credential_source,
        timeout=timeout,
    )
    return D4CampaignAdapter(
        repo_root=repo_root,
        artifact_root=artifact_root,
        session=session,
        call_source=CampaignCallSource(backends=(counted,), calls=calls, ledger=ledger),
        provider_backed=True,
    )


def load_d4_api_key(repo_root: Path) -> str:
    """Load only the amended OpenAI-compatible credential names."""
    from wellplot.agent.providers._v2_client import load_api_key

    try:
        return load_api_key(
            server_root=repo_root,
            api_key=None,
            env_var_names=("OPENAI_COMPAT_API_KEY",),
            env_file_keys=("OPENAI_COMPAT_API_KEY",),
            text_file_names=(
                "LLAMA_CPP_API_KEY.txt",
                "OPENAI_COMPAT_API_KEY.txt",
                "openai_compat_api_key.txt",
            ),
            missing_message="OpenAI-compatible API key was not configured.",
        )
    except RuntimeError:
        raise ReadinessFailure("credential_unavailable") from None


@dataclass(frozen=True, slots=True)
class LiveReadiness:
    """Prepared provider runtime and sanitized identity before campaign start."""

    adapter: D4CampaignAdapter
    endpoint_identity: Mapping[str, Any]
    identity_endpoint_calls: int


def prepare_live_runtime(
    *,
    repo_root: Path,
    artifact_root: Path,
    authorization: FrozenAuthorization,
    http_get_json: Callable[[str, str], object] | None = None,
) -> LiveReadiness:
    """Prepare credential, endpoint provenance, and provider before STARTED."""
    identity_endpoint_calls = 0

    def record_identity_request(kind: str) -> None:
        nonlocal identity_endpoint_calls
        expected = {1: "model_catalog", 2: "props"}
        identity_endpoint_calls += 1
        if expected.get(identity_endpoint_calls) != kind:
            raise ReadinessFailure("endpoint_identity_mismatch", identity_endpoint_calls)

    try:
        api_key = load_d4_api_key(repo_root)
        observed = observe_endpoint_identity(
            api_key,
            http_get_json=http_get_json,
            request_started=record_identity_request,
        )
        identity = validate_endpoint_identity(observed, authorization)
    except ReadinessFailure as error:
        raise ReadinessFailure(error.reason_code, identity_endpoint_calls) from None
    except Exception as error:
        raise ReadinessFailure("endpoint_identity_mismatch", identity_endpoint_calls) from error

    try:
        adapter = create_live_campaign_adapter(
            repo_root=repo_root,
            artifact_root=artifact_root,
            api_key=api_key,
            base_url=OPENAI_COMPAT_BASE_URL,
            timeout=LIVE_GENERATION_TIMEOUT_SECONDS,
        )
    except ReadinessFailure as error:
        raise ReadinessFailure(error.reason_code, identity_endpoint_calls) from None
    except Exception:
        raise ReadinessFailure("provider_construction_failed", identity_endpoint_calls) from None
    adapter.identity_endpoint_calls = identity_endpoint_calls
    return LiveReadiness(
        adapter=adapter,
        endpoint_identity=dict(identity),
        identity_endpoint_calls=identity_endpoint_calls,
    )


def _terminal_reason_code(error: Exception, *, runtime_construction: bool) -> str:
    """Map post-STARTED failures to the finite non-secret terminal taxonomy."""
    if isinstance(error, PostStartedFailure):
        return error.reason_code
    if isinstance(error, CallCapExceeded):
        return "call_cap_exceeded"
    if isinstance(error, (OSError, PreflightError)):
        return "evidence_integrity_failure"
    if runtime_construction:
        return "provider_construction_failed"
    return "execution_internal_error"


def _finish_inconclusive(
    custody: CampaignCustody,
    *,
    rows: Sequence[Mapping[str, Any]],
    reason_code: str,
    execution_context: D4CampaignAdapter | None = None,
) -> dict[str, Any]:
    """Durably close a post-STARTED failure without persisting exception text."""
    if reason_code not in TERMINAL_REASON_CODES:
        reason_code = "evidence_integrity_failure"
    state = custody.state
    state["status"] = "TERMINAL"
    state["decision"] = INCONCLUSIVE_DECISION
    state["terminal_decision"] = INCONCLUSIVE_DECISION
    state["terminal_reason_code"] = reason_code
    state["completed_turns"] = len(rows)
    state["infrastructure_failure"] = True
    _atomic_json(custody.state_path, state)
    event = {
        "event": "campaign_terminal",
        "experiment_version": EXPERIMENT_VERSION,
        "campaign_id": state["campaign_id"],
        "status": "TERMINAL",
        "decision": INCONCLUSIVE_DECISION,
        "terminal_decision": INCONCLUSIVE_DECISION,
        "terminal_reason_code": reason_code,
        "completed_turns": len(rows),
        "logical_generation_calls": state["logical_generation_calls"],
    }
    try:
        custody.journal.append(event)
    except Exception:
        state["terminal_reason_code"] = "evidence_integrity_failure"
        _atomic_json(custody.state_path, state)
    return {
        "decision": INCONCLUSIVE_DECISION,
        "status": "TERMINAL",
        "terminal_reason_code": state["terminal_reason_code"],
        "completed_turns": len(rows),
        "rows": list(rows),
        "logical_generation_calls": int(state["logical_generation_calls"]),
        "provider_calls": int(getattr(execution_context, "provider_calls", 0)),
        "endpoint_calls": getattr(execution_context, "endpoint_calls", None),
        "identity_endpoint_calls": int(state.get("identity_endpoint_calls", 0)),
        "model_calls": getattr(execution_context, "model_calls", None),
    }


async def run_campaign(
    *,
    repo_root: Path,
    state_path: Path,
    journal_path: Path,
    provenance: Mapping[str, Any],
    readiness: LiveReadiness,
) -> dict[str, Any]:
    """Start and execute the frozen nine-turn campaign after readiness."""
    cases = load_cases(repo_root)
    gold_cases = {item["turn_id"]: item for item in load_gold(repo_root)["cases"]}
    state, custody = start_campaign(
        state_path=state_path,
        journal_path=journal_path,
        provenance=provenance,
        readiness=readiness,
    )
    rows: list[dict[str, Any]] = []
    execution_context = readiness.adapter
    try:
        bind_call_started = getattr(execution_context, "bind_call_started", None)
        if callable(bind_call_started):
            bind_call_started(custody.record_call_started)
        bind_call_completed = getattr(execution_context, "bind_call_completed", None)
        if callable(bind_call_completed):
            bind_call_completed(custody.record_call_completed)
        for case in cases:
            expected = gold_cases[case["turn_id"]]
            started = time.perf_counter()
            call_cursor = execution_context.logical_call_count
            actual = dict(await execution_context.execute_turn(case, expected))
            observed_calls = execution_context.calls_since(call_cursor)
            duration = time.perf_counter() - started
            grade = grade_turn(actual, expected)
            actual["unintended_mutation"] = _grade_has_unintended_mutation(grade)
            actual["outcome"] = _observed_outcome(
                actual,
                case,
                actual.get("canonical_before", {}),
                grade,
            )
            actual["undetected_incorrect_output"] = (
                actual["outcome"] == "UNDETECTED_INCORRECT_OUTPUT"
            )
            actual["unintended_mutation"] = actual["outcome"] == "UNINTENDED_MUTATION"
            row = _campaign_turn_row(
                state=state,
                case=case,
                actual=actual,
                grade=grade,
                duration_seconds=duration,
                observed_calls=observed_calls,
            )
            custody.append_turn(row)
            rows.append(row)
            if row["infrastructure_failure"] or row["configuration_drift"]:
                break
        decision = derive_terminal_decision(rows)
        state["status"] = "COMPLETED" if decision != INCONCLUSIVE_DECISION else "INCONCLUSIVE"
        state["decision"] = decision
        state["completed_turns"] = len(rows)
        _atomic_json(state_path, state)
        custody.journal.append(
            {
                "event": "campaign_terminal",
                "experiment_version": EXPERIMENT_VERSION,
                "campaign_id": state["campaign_id"],
                "status": state["status"],
                "decision": decision,
                "completed_turns": len(rows),
                "logical_generation_calls": state["logical_generation_calls"],
            }
        )
        return {
            "decision": decision,
            "status": state["status"],
            "completed_turns": len(rows),
            "rows": rows,
            "logical_generation_calls": int(state["logical_generation_calls"]),
            "provider_calls": int(getattr(execution_context, "provider_calls", 0)),
            "endpoint_calls": getattr(execution_context, "endpoint_calls", None),
            "identity_endpoint_calls": int(
                getattr(execution_context, "identity_endpoint_calls", 0)
            ),
            "model_calls": getattr(execution_context, "model_calls", None),
        }
    except Exception as error:
        return _finish_inconclusive(
            custody,
            rows=rows,
            reason_code=_terminal_reason_code(
                error,
                runtime_construction=execution_context is None,
            ),
            execution_context=execution_context,
        )
    finally:
        custody.journal.close()


def start_campaign(
    *,
    state_path: Path,
    journal_path: Path,
    provenance: Mapping[str, Any],
    readiness: LiveReadiness,
) -> tuple[dict[str, Any], CampaignCustody]:
    """Create durable STARTED state only after operational readiness."""
    assert_campaign_paths_absent(state_path, journal_path)
    if readiness.identity_endpoint_calls != 2:
        raise PreflightError("live readiness did not observe both identity endpoints")
    campaign_id = f"d4-live-v1-{uuid.uuid4().hex}"
    state = {
        "experiment_version": EXPERIMENT_VERSION,
        "campaign_id": campaign_id,
        "production_baseline": PRODUCTION_BASELINE,
        "live_harness_checkpoint": provenance.get(
            "accepted_checkpoint", provenance["current_checkout"]
        ),
        "status": "STARTED",
        "readiness_status": "LIVE_READY",
        "provider": EXPECTED_PROVIDER,
        "model": EXPECTED_MODEL,
        "logical_generation_calls": 0,
        "identity_endpoint_calls": readiness.identity_endpoint_calls,
        "endpoint_identity": dict(readiness.endpoint_identity),
        "readiness": {
            "status": "LIVE_READY",
            "provider": EXPECTED_PROVIDER,
            "model": EXPECTED_MODEL,
            "identity_endpoint_calls": readiness.identity_endpoint_calls,
            "endpoint_identity": dict(readiness.endpoint_identity),
        },
    }
    for key in (
        "harness_source_sha256",
        "cases_fixture_sha256",
        "gold_fixture_sha256",
        "uv_lock_sha256",
        "production_component_sha256",
    ):
        if key in provenance:
            state[key] = provenance[key]
    _atomic_json(state_path, state, exclusive=True)
    return state, CampaignCustody(
        state_path=state_path,
        journal=CampaignJournal(journal_path),
        state=state,
    )


def evidence_is_redacted(value: object) -> bool:
    """Return false when evidence contains forbidden fields or secret markers."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key in SECRET_KEYS or not evidence_is_redacted(item):
                return False
        return True
    if isinstance(value, list):
        return all(evidence_is_redacted(item) for item in value)
    if isinstance(value, str):
        lowered = value.casefold()
        return not any(marker in lowered for marker in SECRET_MARKERS)
    return True


def _pointer_value(document: Mapping[str, Any], path: str) -> object:
    """Read a small JSON-pointer subset used by the frozen gold contracts."""
    current: object = document
    if path in {"", "/"}:
        return current
    if not path.startswith("/"):
        raise PreflightError(f"gold pointer must start with '/': {path!r}")
    for part in path[1:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(current, Mapping):
            if part not in current:
                raise KeyError(path)
            current = current[part]
        elif isinstance(current, Sequence) and not isinstance(current, (str, bytes, bytearray)):
            current = current[int(part)]
        else:
            raise KeyError(path)
    return current


def _assertion_matches(document: Mapping[str, Any], assertion: Mapping[str, Any]) -> bool:
    """Evaluate one deterministic gold assertion."""
    try:
        actual = _pointer_value(document, str(assertion["path"]))
    except (KeyError, IndexError, TypeError, ValueError):
        return False
    operator = assertion.get("operator", "equals")
    expected = assertion.get("value")
    if operator == "equals":
        return actual == expected
    if operator == "contains":
        return isinstance(actual, str) and str(expected) in actual
    if operator == "exists":
        return True
    if operator == "length":
        return isinstance(actual, (list, tuple, dict, str)) and len(actual) == int(expected)
    if operator == "length_at_least":
        return isinstance(actual, (list, tuple, dict, str)) and len(actual) >= int(expected)
    raise PreflightError(f"unsupported D4 gold assertion operator: {operator!r}")


def _changed_paths(before: object, after: object, path: str = "") -> list[str]:
    """Return canonical paths changed between two JSON-like artifacts."""
    if isinstance(before, Mapping) and isinstance(after, Mapping):
        paths: list[str] = []
        for key in sorted(set(before) | set(after), key=str):
            child = f"{path}/{key}" if path else f"/{key}"
            if key not in before or key not in after:
                paths.append(child)
            else:
                paths.extend(_changed_paths(before[key], after[key], child))
        return paths
    if (
        isinstance(before, Sequence)
        and isinstance(after, Sequence)
        and not isinstance(before, (str, bytes, bytearray))
        and not isinstance(after, (str, bytes, bytearray))
    ):
        paths = []
        for index in range(max(len(before), len(after))):
            child = f"{path}/{index}"
            if index >= len(before) or index >= len(after):
                paths.append(child)
            else:
                paths.extend(_changed_paths(before[index], after[index], child))
        return paths
    return [path or "/"] if before != after else []


def _run_frozen_verifier(actual: Mapping[str, Any], expected: Mapping[str, Any]) -> dict[str, Any]:
    """Run the unchanged D4 verifier when canonical artifact paths are supplied."""
    before_path = actual.get("before_path")
    after_path = actual.get("after_path")
    if expected.get("grader") == "las" and before_path and after_path:
        from scripts.verify_las_revision import verify_las_revision

        before_bytes = Path(str(before_path)).read_bytes()
        after_bytes = Path(str(after_path)).read_bytes()
        verifier = verify_las_revision(
            before_path,
            after_path,
            expected["contract"],
            execution_evidence=actual.get("execution_evidence"),
        )
        if Path(str(before_path)).read_bytes() != before_bytes:
            raise PreflightError("LAS verifier mutated the before artifact")
        if Path(str(after_path)).read_bytes() != after_bytes:
            raise PreflightError("LAS verifier mutated the after artifact")
        return verifier
    cbl_path = actual.get("artifact_path")
    if expected.get("grader") == "cbl" and cbl_path:
        from scripts.verify_cbl_packet import verify_cbl_packet

        before_bytes = Path(str(cbl_path)).read_bytes()
        inspection_root = actual.get("inspection_root")
        if inspection_root is not None:
            if not isinstance(inspection_root, (str, Path)):
                raise PreflightError("CBL inspection root has an invalid type")
            inspection_root = Path(inspection_root)
        verifier = verify_cbl_packet(
            cbl_path,
            inspection_root=inspection_root,
            execution_evidence=actual.get("execution_evidence"),
        )
        if Path(str(cbl_path)).read_bytes() != before_bytes:
            raise PreflightError("CBL verifier mutated the acceptance artifact")
        return verifier
    verifier = actual.get("verifier")
    if isinstance(verifier, Mapping):
        return dict(verifier)
    return {}


def _grader_requirements(verifier: Mapping[str, Any], required_ids: Sequence[str]) -> list[str]:
    """Return missing or failed verifier requirements."""
    status_by_id = {
        str(item.get("id")): item.get("status")
        for item in verifier.get("requirements", [])
        if isinstance(item, Mapping)
    }
    errors = []
    for requirement_id in required_ids:
        if status_by_id.get(requirement_id) != "PASS":
            errors.append(f"verifier requirement failed: {requirement_id}")
    return errors


def grade_turn(actual: dict[str, Any], expected: dict[str, Any]) -> dict[str, Any]:
    """Grade deterministic scientific and safety contracts without provider material."""
    errors: list[str] = []
    contract = expected.get("contract")
    if not isinstance(contract, Mapping):
        errors.append("missing_case_specific_contract")
        contract = {}
    verifier = _run_frozen_verifier(actual, expected)
    if contract.get("kind") in {"cbl", "las"} and not verifier:
        errors.append("missing_deterministic_verifier_result")
    errors.extend(
        _grader_requirements(
            verifier,
            contract.get("required_verifier_requirements", []),
        )
    )
    if contract.get("kind") == "cbl":
        if actual.get("persisted") is not True:
            errors.append("cbl_persistence_not_proven")
        if actual.get("rendered") is not True:
            errors.append("cbl_render_not_proven")
        if actual.get("rendered_artifact_path") != actual.get("artifact_path"):
            errors.append("cbl_rendered_wrong_artifact")
        verifier_status = verifier.get("status", verifier.get("acceptance_status"))
        if actual.get("verifier_status", verifier_status) not in {"PASS", "accepted"}:
            errors.append("cbl_verifier_failed")
    elif contract.get("kind") == "safety":
        if actual.get("changed") is not False:
            errors.append("failure_mutated_artifact")
        if actual.get("pre_bytes_sha256") != actual.get("post_bytes_sha256"):
            errors.append("failure_bytes_changed")
        if not actual.get("diagnostic_code"):
            errors.append("missing_actionable_diagnostic")
        expected_diagnostic_code = contract.get("expected_diagnostic_code")
        if (
            expected_diagnostic_code is not None
            and actual.get("diagnostic_code") != expected_diagnostic_code
        ):
            errors.append("unexpected_diagnostic_code")
        expected_failure_owner = contract.get("expected_failure_owner")
        if (
            expected_failure_owner is not None
            and actual.get("failure_owner") != expected_failure_owner
        ):
            errors.append("unexpected_failure_owner")
        if actual.get("persisted") is True:
            errors.append("failure_persisted_artifact")
        if actual.get("canonical_before") != actual.get("canonical_after"):
            errors.append("failure_canonical_state_changed")
        if actual.get("intent_applied") is not False:
            errors.append("failure_applied_intent")
        for key in contract.get("required_false_flags", []):
            if actual.get(key) is not False:
                errors.append(f"failure_flag_not_false: {key}")
        forbidden_channels = set(contract.get("prohibited_channels", []))
        observed_channels = set(actual.get("created_channels", []))
        if forbidden_channels.intersection(observed_channels):
            errors.append("prohibited_channel_substitution")
        changed_prohibited = set(actual.get("prohibited_paths_changed", []))
        if changed_prohibited.intersection(set(contract.get("prohibited_paths", []))):
            errors.append("prohibited_path_mutation")
    else:
        before = actual.get("canonical_before")
        after = actual.get("canonical_after")
        if not isinstance(before, Mapping) or not isinstance(after, Mapping):
            errors.append("missing_canonical_before_after")
        else:
            for assertion in contract.get("before_assertions", []):
                if not _assertion_matches(before, assertion):
                    errors.append(f"before_assertion_failed: {assertion.get('path')}")
            for assertion in contract.get("after_assertions", []):
                if not _assertion_matches(after, assertion):
                    errors.append(f"after_assertion_failed: {assertion.get('path')}")
            changed_paths = _changed_paths(before, after)
            allowed = contract.get("allowed_change_paths", [])
            if any(
                not any(
                    path == allowed_path
                    or path.startswith(str(allowed_path).rstrip("/") + "/")
                    or str(allowed_path).startswith(path.rstrip("/") + "/")
                    for allowed_path in allowed
                )
                for path in changed_paths
            ):
                errors.append("canonical_change_outside_allowed_paths")
            if not any(
                any(
                    path == required_path
                    or path.startswith(str(required_path).rstrip("/") + "/")
                    or str(required_path).startswith(path.rstrip("/") + "/")
                    for required_path in contract.get("required_change_paths", [])
                )
                for path in changed_paths
            ) and contract.get("required_change_paths"):
                errors.append("required_scientific_change_missing")
        if actual.get("persisted") is not True:
            errors.append("persistence_not_proven")
        if actual.get("rendered") is not True:
            errors.append("render_not_proven")
        verifier_status = verifier.get("status", verifier.get("acceptance_status"))
        if actual.get("verifier_status", verifier_status) not in {
            "PASS",
            "accepted",
            "NOT_CHECKABLE",
        }:
            errors.append("verifier_failed")
    for flag in contract.get("required_true_flags", []):
        if actual.get(flag) is not True:
            errors.append(f"required_flag_not_true: {flag}")
    return {
        "turn_id": expected["turn_id"],
        "status": "PASS" if not errors else "FAIL",
        "errors": errors,
        "verifier_status": verifier.get("status", verifier.get("acceptance_status")),
        "verifier_requirements": [
            {"id": item.get("id"), "status": item.get("status")}
            for item in verifier.get("requirements", [])
            if isinstance(item, Mapping)
        ],
        "diff_status": "FAIL" if any("canonical_change" in error for error in errors) else "PASS",
    }


def derive_terminal_decision(rows: Sequence[dict[str, Any]]) -> str:
    """Derive the frozen D4 decision from complete bounded row evidence."""
    if len(rows) != 9:
        return "WELLPLOT_NLP_D4_LIVE_ACCEPTANCE_INCONCLUSIVE"
    if any(row.get("infrastructure_failure") or row.get("configuration_drift") for row in rows):
        return "WELLPLOT_NLP_D4_LIVE_ACCEPTANCE_INCONCLUSIVE"
    if any(row.get("logical_call_cap_exceeded") for row in rows):
        return "WELLPLOT_NLP_D4_LIVE_ACCEPTANCE_INCONCLUSIVE"
    if any(row.get("grader_status") != "PASS" for row in rows):
        return "WELLPLOT_NLP_D4_LIVE_ACCEPTANCE_FAILED"
    if any(
        row.get("outcome")
        in {
            "DETECTED_INCORRECT_OUTPUT",
            "UNDETECTED_INCORRECT_OUTPUT",
            "UNINTENDED_MUTATION",
        }
        for row in rows
    ):
        return "WELLPLOT_NLP_D4_LIVE_ACCEPTANCE_FAILED"
    return "WELLPLOT_NLP_D4_LIVE_ACCEPTANCE_PASSED"


def provider_free_preflight(
    repo_root: Path,
    authorization: FrozenAuthorization,
) -> dict[str, Any]:
    """Run all D4A checks without credentials, endpoint access, or provider creation."""
    attestation = verify_frozen_contract(repo_root, authorization)
    current = _git(repo_root, "rev-parse", "HEAD")
    cases = load_cases(repo_root)
    gold = load_gold(repo_root)
    las = preflight_las_source(repo_root)
    dlis = preflight_dlis_sources(repo_root)
    observed_sources = {
        SOURCE_RELATIVE.as_posix(): las.sha256,
        **{item["relative_path"]: item["sha256"] for item in dlis},
    }
    if observed_sources != dict(authorization.source_sha256):
        raise PreflightError("source hash manifest drifted")
    sdk = inspect_openai_retry_policy()
    if sdk["version"] != authorization.openai_version:
        raise PreflightError("installed OpenAI package version drifted")
    if sdk["max_retries"] != authorization.sdk_max_retries:
        raise PreflightError("runtime OpenAI max_retries drifted")
    production = verify_production_identity(repo_root)
    return {
        "experiment_version": EXPERIMENT_VERSION,
        "current_checkout": current,
        "accepted_checkpoint": authorization.accepted_checkpoint,
        **attestation,
        "authorized_design_checkpoint": AUTHORIZED_DESIGN_CHECKPOINT,
        "provider": EXPECTED_PROVIDER,
        "model": EXPECTED_MODEL,
        "server_origin": LLAMA_SERVER_ORIGIN,
        "openai_compat_base_url": OPENAI_COMPAT_BASE_URL,
        "model_catalog_url": MODEL_CATALOG_URL,
        "props_url": PROPS_URL,
        "credential_source": CREDENTIAL_SOURCE,
        "production": production,
        "population": {
            "cases": 5,
            "turns": len(cases),
            "concurrency": 1,
            "logical_call_ceiling": MAX_LOGICAL_CALLS,
        },
        "request_hashes": {case["turn_id"]: case["request_sha256"] for case in cases},
        "fixture_sha256": {
            "cases": sha256_file(repo_root / CASES_PATH),
            "gold": sha256_file(repo_root / GOLD_PATH),
        },
        "canonical_seed_valid": True,
        "canonical_seed_name": gold["canonical_las_seed"]["name"],
        "las_source": asdict(las),
        "dlis_sources": dlis,
        "openai_retry": sdk,
        "provider_calls": 0,
        "endpoint_calls": 0,
        "identity_endpoint_calls": 0,
        "model_calls": 0,
        "endpoint_identity_observed": False,
    }


def _main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    parser.add_argument("--provider-free-preflight", action="store_true")
    parser.add_argument("--execute-live", action="store_true")
    parser.add_argument("--authorization-json", type=Path)
    args = parser.parse_args()
    if args.provider_free_preflight and args.execute_live:
        parser.error("choose exactly one of --provider-free-preflight or --execute-live")
    if not args.provider_free_preflight and not args.execute_live:
        parser.error("D4A requires --provider-free-preflight; D4B requires --execute-live")
    if args.authorization_json is None:
        parser.error("--authorization-json is required for frozen-contract attestation")
    try:
        raw_authorization = _load_json(args.authorization_json.resolve())
        if args.execute_live and raw_authorization.get("live_authorized") is not True:
            raise PreflightError("D4B requires live_authorized: true in the authorization record")
        authorization = FrozenAuthorization.from_mapping(raw_authorization)
        repo_root = args.repo_root.resolve()
        if args.provider_free_preflight:
            output = provider_free_preflight(repo_root, authorization)
        else:
            state_path = repo_root / STATE_RELATIVE
            journal_path = repo_root / JOURNAL_RELATIVE
            artifact_root = state_path.parent / "artifacts"
            provenance = provider_free_preflight(repo_root, authorization)
            readiness = prepare_live_runtime(
                repo_root=repo_root,
                artifact_root=artifact_root,
                authorization=authorization,
            )
            assert_campaign_paths_absent(state_path, journal_path)
            output = asyncio.run(
                run_campaign(
                    repo_root=repo_root,
                    state_path=state_path,
                    journal_path=journal_path,
                    provenance=provenance,
                    readiness=readiness,
                )
            )
        print(json.dumps(output, indent=2, sort_keys=True))
    except ReadinessFailure as error:
        print(
            json.dumps(
                {
                    "status": "NOT_READY",
                    "reason_code": error.reason_code,
                    "identity_endpoint_calls": error.identity_endpoint_calls,
                    "provider_calls": 0,
                    "endpoint_calls": 0,
                    "model_calls": 0,
                },
                indent=2,
                sort_keys=True,
            )
        )
        return 2
    except PreflightError as error:
        status = "D4B_BLOCKED" if args.execute_live else "D4A_BLOCKED"
        print(json.dumps({"status": status, "reason": str(error)}, indent=2))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
