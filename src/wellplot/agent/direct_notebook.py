"""Direct Code Mode v2 adapter for notebook project sessions."""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from enum import Enum
from pathlib import Path
from typing import Literal, TypeVar

from ..api.serialize import report_to_dict
from ..authoring_executor import AuthoringExecutionResult
from ..authoring_service import AuthoringService
from ..errors import AuthoringPublicationRecoveryError, AuthoringSnapshotConflictError
from ..file_revision import file_revision_token
from ..logfile import LogFileSpec, load_logfile_text, resolve_section_data_sources_for_logfile
from ..mcp import service as mcp_service
from ..model.authoring import AuthoringDocumentSpec
from ..model.channels import DLISChannelAddress, PhysicalChannelRef
from ._private_apply import _apply_private_authoring
from .code_mode.enrichment import validate_enriched_snapshot
from .code_mode.obligations import (
    ObligationState,
    OwnerKind,
    RequestCompilationStatus,
    is_bounded_baseline_split,
    is_bounded_sparse_revision,
    verify_standalone_baseline_split,
)
from .code_mode.section_semantics import (
    PhysicalSlot,
    physical_choices,
    physical_selections,
    physical_targets,
)
from .code_mode.worker_contracts import _baseline_fill_target
from .composition import create_canonical_compile_facade, create_provider_backend
from .providers.base import ProviderRequestError, StructuredGenerationRequest
from .response_agent import ResponseAgentObservation
from .results import AuthoringResult, AuthoringRunState, AuthoringUserReport
from .session import (
    AgentSession,
    AgentSessionConfig,
    AgentSessionResult,
    AgentSourceConfig,
)


@dataclass(frozen=True, slots=True)
class _NotebookDocumentContext:
    """Canonical document and declared source candidates for one notebook run."""

    logfile_path: Path
    baseline_text: str
    source_file_sha256: str
    dependency_revisions: tuple[tuple[str, str], ...]
    document: AuthoringDocumentSpec
    source_candidates: tuple[AgentSourceConfig, ...]


_ProjectionValue = TypeVar("_ProjectionValue")
RESPONSE_AGENT_MANUAL_PATH = Path("docs/research/WELLPLOT_V2_RESPONSE_AGENT_INSTRUCTIONS.md")
RESPONSE_AGENT_MANUAL_SHA256 = "782a1cf6b463b57211d3231aeb62214b50a681d5e4e69b68e6781c2555d33bcd"


def _capture_projection(
    name: str,
    operation: Callable[[], _ProjectionValue],
    *,
    statuses: dict[str, str],
    errors: list[str],
    fallback: _ProjectionValue,
) -> _ProjectionValue:
    """Capture one bounded result-projection failure without obscuring apply state."""
    try:
        value = operation()
    except Exception as error:
        statuses[name] = "FAIL"
        errors.append(f"post_publication_{name}_failed ({type(error).__name__})")
        return fallback
    statuses[name] = "PASS"
    return value


def _json_value(value: object) -> object:
    """Convert deterministic service dataclasses into JSON-shaped values."""
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Enum):
        return value.value
    if hasattr(value, "model_dump"):
        return _json_value(value.model_dump(mode="json"))
    if hasattr(value, "__dataclass_fields__"):
        return _json_value(asdict(value))
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    return value


def _relative_path(path: Path, *, root: Path) -> str:
    """Render one root-contained path in the notebook's stable form."""
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path.resolve())


def _canonical_document_sha256(document: AuthoringDocumentSpec) -> str:
    """Hash one canonical document model for private-candidate provenance."""
    payload = document.model_dump(mode="json")
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _safe_operation_outcomes(
    execution: AuthoringExecutionResult | None,
) -> tuple[dict[str, object], ...]:
    """Project executor outcomes without exposing host object identities."""
    if execution is None:
        return ()
    return tuple(
        {
            "action": outcome.action.value,
            "object_kind": outcome.object_kind.value,
            "status": outcome.status.value,
            "postcondition_verified": outcome.postcondition_verified,
            "after_document_sha256": outcome.after_document_sha256,
        }
        for outcome in execution.outcomes
    )


def _declared_source_inventory(
    spec: object,
    *,
    logfile_path: Path,
    root: Path,
) -> tuple[AgentSourceConfig, ...]:
    """Project source identities without eagerly parsing numerical sources."""
    declared = resolve_section_data_sources_for_logfile(
        spec,
        base_dir=logfile_path.parent,
        allowed_root=root,
    )
    unique_sources = sorted(set(declared.values()), key=lambda item: (str(item[0]), item[1]))
    candidates_list: list[AgentSourceConfig] = []
    for index, (path, source_format) in enumerate(unique_sources, start=1):
        revision = file_revision_token(path) if path.is_file() else None
        section_labels = tuple(
            section_id
            for section_id, declared_source in declared.items()
            if declared_source == (path, source_format)
        )
        candidate = AgentSourceConfig(
            candidate_id=f"source-{index}",
            root_id="server",
            path=str(path),
            labels=section_labels or (f"source-{index}",),
            trusted_format=source_format if source_format in {"las", "dlis"} else None,
            inspection_state="not_inspected",
            expected_revision_token=revision,
            declared_section_ids=section_labels,
        )
        candidates_list.append(candidate)
    return tuple(candidates_list)


def _load_document_context(logfile_path: Path, *, root: Path) -> _NotebookDocumentContext:
    """Load one canonical logfile and its explicitly declared sources."""
    raw_bytes = logfile_path.read_bytes()
    baseline_text = raw_bytes.decode("utf-8")
    template_paths: list[Path] = []
    spec = load_logfile_text(
        baseline_text,
        base_dir=logfile_path.parent,
        allowed_root=root,
        resolved_template_paths=template_paths,
    )
    source_candidates = _declared_source_inventory(
        spec,
        logfile_path=logfile_path,
        root=root,
    )
    dependency_paths = {
        candidate.path
        for candidate in source_candidates
        if candidate.expected_revision_token is not None
    }
    dependency_paths.update(str(path) for path in template_paths)
    dependency_revisions = tuple(
        sorted(
            ((path, file_revision_token(Path(path))) for path in dependency_paths),
            key=lambda item: item[0],
        )
    )
    return _NotebookDocumentContext(
        logfile_path=logfile_path,
        baseline_text=baseline_text,
        source_file_sha256=hashlib.sha256(raw_bytes).hexdigest(),
        dependency_revisions=dependency_revisions,
        document=AuthoringService.from_mapping(report_to_dict(spec)).document,
        source_candidates=source_candidates,
    )


def _provider_backend(
    *,
    provider: str,
    model: str,
    root: Path,
    api_key: str | None,
    base_url: str | None,
    timeout: float | None,
    max_retries: int | None = None,
    request_options: Mapping[str, object] | None = None,
) -> tuple[object, str | None]:
    """Construct one shared provider-v2 backend and bounded credential label."""
    return (
        create_provider_backend(
            provider=provider,  # type: ignore[arg-type]
            model=model,
            server_root=root,
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            request_options=request_options,
            max_retries=max_retries,
        ),
        "configured",
    )


def _build_agent_session(
    *,
    provider: str,
    model: str,
    root: Path,
    api_key: str | None,
    base_url: str | None,
    timeout: float | None,
    independent_scalar_section_decision: bool = False,
    planner_temperature: float | None = 0.0,
    temperature: float | None = None,
    max_output_tokens: int | None = None,
    request_options: Mapping[str, object] | None = None,
) -> tuple[AgentSession, str | None]:
    """Compose the direct notebook v2 graph without an MCP edge."""
    session_settings: dict[str, object] = {
        "timeout_seconds": 120.0 if timeout is None else timeout,
    }
    if planner_temperature is not None:
        session_settings["planner_temperature"] = planner_temperature
    if temperature is not None:
        session_settings["temperature"] = temperature
    if max_output_tokens is not None:
        session_settings["max_output_tokens"] = max_output_tokens
    session_config = AgentSessionConfig(**session_settings)
    backend, credential_source = _provider_backend(
        provider=provider,
        model=model,
        root=root,
        api_key=api_key,
        base_url=base_url,
        timeout=timeout,
        max_retries=0 if independent_scalar_section_decision else None,
        request_options=request_options,
    )
    return (
        AgentSession(
            compiler=create_canonical_compile_facade(
                backend=backend,
                server_root=root,
                independent_scalar_section_decision=independent_scalar_section_decision,
            ),
            config=session_config,
        ),
        credential_source,
    )


def _diagnostic_text(result: AgentSessionResult) -> list[str]:
    """Project v2 diagnostics into notebook result text."""
    return [f"{item.code}: {item.message}" for item in result.diagnostics]


def _apply_result(
    *,
    context: _NotebookDocumentContext,
    result: AgentSessionResult,
    root: Path,
    request: str | None = None,
    staged_observer: Callable[[LogFileSpec, str], None] | None = None,
) -> tuple[
    bool,
    bool,
    bool,
    list[str],
    str,
    dict[str, str],
    AuthoringExecutionResult | None,
]:
    """Apply one v2 intent through a private canonical transaction."""
    stages = {
        "reconciliation": "NOT_REACHED",
        "private_execution": "NOT_REACHED",
        "canonical_validation": "NOT_REACHED",
        "post_lowering_obligation": "NOT_REACHED",
        "preservation": "NOT_REACHED",
        "semantic_postcondition": "NOT_REACHED",
        "persistence": "NOT_REACHED",
    }
    if not result.success:
        return False, False, False, _diagnostic_text(result), "compile_failed", stages, None
    if result.intent is None:
        return (
            False,
            False,
            False,
            ["Compilation succeeded without an intent."],
            "compile_failed",
            stages,
            None,
        )

    inspected = result.inspection_context
    private = _apply_private_authoring(
        document=context.document,
        intent=result.intent,
        obligations=result.obligations,
        inspected=inspected,
        semantic_contract=result.semantic_publication_contract,
        request=request.strip() if request is not None else None,
        requirement_compilation=result.requirement_compilation,
        scope_binding=result.scope_binding,
        source_base_dir=context.logfile_path.parent,
        source_allowed_root=root,
    )
    stages.update(private.stages)
    accepted = private.candidate
    if accepted is None:
        return (
            False,
            False,
            private.rolled_back,
            list(private.errors),
            private.failure_status,
            stages,
            private.execution,
        )
    changed = private.changed
    if changed:
        try:
            if inspected is not None:
                validate_enriched_snapshot(inspected, context.document)
            mcp_service.persist_authoring_document(
                accepted,
                logfile_path=context.logfile_path,
                root=root,
                expected_file_sha256=context.source_file_sha256,
                expected_dependency_revisions=context.dependency_revisions,
                staged_observer=staged_observer,
            )
        except AuthoringSnapshotConflictError as error:
            stages["persistence"] = "FAIL"
            return (
                False,
                False,
                True,
                [str(error)],
                "stale_snapshot_conflict",
                stages,
                private.execution,
            )
        except AuthoringPublicationRecoveryError as error:
            stages["persistence"] = "RECOVERY_FAIL"
            return (
                False,
                True,
                False,
                [str(error)],
                "publication_recovery_failed",
                stages,
                private.execution,
            )
    stages["persistence"] = "PASS"
    return (
        True,
        changed,
        False,
        [],
        "persisted" if changed else "no_op",
        stages,
        private.execution,
    )


def _response_agent_failure(
    result: AuthoringResult,
    failure_code: str,
    *,
    final_text: str | None = None,
) -> AuthoringResult:
    """Record response failure separately without changing transaction success."""
    facts = dict(result.report_facts)
    facts["response_agent"] = {"status": "failed", "failure_code": failure_code}
    return replace(
        result,
        final_text=result.final_text if final_text is None else final_text,
        response_agent_status="failed",
        response_agent_failure_code=failure_code,
        report_facts=facts,
    )


def _saved_document_response_view(
    draft_text: str,
    *,
    logfile_path: Path,
    root: Path,
    content_sha256: str,
) -> tuple[AuthoringDocumentSpec, dict[str, object]]:
    """Project the reloaded saved document without exposing filesystem paths or IDs."""
    spec = load_logfile_text(
        draft_text,
        base_dir=logfile_path.parent,
        allowed_root=root,
    )
    document = AuthoringService.from_mapping(report_to_dict(spec)).document
    sections: list[dict[str, object]] = []
    for section in document.sections:
        source_path = section.data_source.source_path if section.data_source else None
        tracks: list[dict[str, object]] = []
        for track in section.tracks:
            channels = {
                binding.binding_id: binding.channel for binding in getattr(track, "bindings", ())
            }
            bindings: list[dict[str, object]] = []
            for binding in getattr(track, "bindings", ()):
                bindings.append(
                    {
                        "channel": binding.channel,
                        "label": binding.label,
                        "scale": (
                            binding.scale.model_dump(mode="json")
                            if binding.scale is not None
                            else None
                        ),
                        "style": binding.style.model_dump(mode="json"),
                    }
                )
            tracks.append(
                {
                    "title": track.title,
                    "kind": track.kind,
                    "width_mm": track.width_mm,
                    "bindings": bindings,
                    "fills": [
                        {
                            "kind": fill.kind.value,
                            "channel": channels.get(fill.binding_id),
                            "other_channel": (
                                channels.get(fill.other_binding_id)
                                if fill.other_binding_id
                                else None
                            ),
                            "baseline": fill.baseline.value if fill.baseline is not None else None,
                        }
                        for fill in getattr(track, "fills", ())
                    ],
                }
            )
        sections.append(
            {
                "title": section.title,
                "subtitle": section.subtitle,
                "source_basename": Path(source_path).name if source_path else None,
                "tracks": tracks,
            }
        )
    return document, {
        "content_sha256": content_sha256,
        "canonical_document_sha256": _canonical_document_sha256(document),
        "name": document.name,
        "title": document.title,
        "subtitle": document.subtitle,
        "general_header_fields": [
            {"key": field.key, "label": field.label, "value": field.value.value}
            for field in document.header.general_fields
        ],
        "sections": sections,
    }


def _response_inspected_facts(
    *,
    compile_result: AgentSessionResult,
    original_context: _NotebookDocumentContext,
) -> dict[str, object]:
    """Use only source facts that still match the original inspected snapshot."""
    inspected = compile_result.inspection_context
    if inspected is None:
        return {"status": "not_available", "sections": []}
    try:
        validate_enriched_snapshot(inspected, original_context.document)
    except ValueError:
        return {"status": "stale", "sections": []}

    sections: list[dict[str, object]] = []
    for section_context in inspected.sections:
        document_sections = [
            section
            for section in original_context.document.sections
            if section.id == section_context.section_id
        ]
        section_title = document_sections[0].title if len(document_sections) == 1 else None
        sections.append(
            {
                "title": section_title,
                "sources": [
                    {
                        "basename": Path(source.canonical_path).name
                        if source.canonical_path
                        else None,
                        "labels": tuple(
                            Path(label.replace("\\", "/")).name for label in source.labels
                        ),
                        "format": source.source_format,
                        "inspection_state": source.inspection_state,
                        "content_sha256": source.source_content_sha256,
                        "channels": [
                            {
                                "mnemonic": channel.mnemonic,
                                "kind": channel.kind,
                                "unit": channel.unit,
                                "physical_identity": channel.physical_identity,
                                "addressability": channel.addressability,
                            }
                            for channel in source.channels
                        ],
                    }
                    for source in section_context.sources
                ],
            }
        )
    return {"status": "verified", "sections": sections}


def _response_transaction_view(
    *,
    projected_result: AuthoringResult,
    saved_document: Mapping[str, object],
) -> dict[str, object]:
    """Describe actual transaction evidence without treating a model claim as proof."""
    facts = projected_result.report_facts
    host_stages = facts.get("host_stage_evidence", {})
    if not isinstance(host_stages, Mapping):
        host_stages = {}
    private_hash = facts.get("private_candidate_sha256")
    persisted = host_stages.get("persistence") == "PASS"
    publication = facts["publication_readback"]
    private_verified = isinstance(private_hash, str) and all(
        host_stages.get(stage) == "PASS"
        for stage in (
            "reconciliation",
            "private_execution",
            "canonical_validation",
            "post_lowering_obligation",
            "preservation",
            "semantic_postcondition",
        )
    )
    if "source_snapshot_recheck" in host_stages:
        private_verified = private_verified and host_stages["source_snapshot_recheck"] == "PASS"
    candidate_document_hash = publication["expected_canonical_sha256"]
    saved_document_hash = saved_document["canonical_document_sha256"]
    readback_matches_candidate = (
        isinstance(candidate_document_hash, str) and candidate_document_hash == saved_document_hash
    )

    if private_verified and persisted and readback_matches_candidate:
        status = (
            "published_and_verified" if facts.get("changed") is True else "saved_state_verified"
        )
    else:
        status = "blocked_or_unverified"
    unresolved_work: list[str] = []
    if status == "blocked_or_unverified":
        unresolved_work.extend(str(item) for item in projected_result.user_report.why_not)
        unresolved_work.extend(str(item) for item in projected_result.user_report.could_not_do)
        if not unresolved_work:
            unresolved_work.append(
                "Canonical execution or saved-state verification did not complete."
            )
    return {
        "status": status,
        "private_candidate_sha256": private_hash,
        "serialized_candidate_sha256": publication["expected_content_sha256"],
        "serialized_candidate_canonical_sha256": candidate_document_hash,
        "saved_document_content_sha256": saved_document["content_sha256"],
        "saved_document_canonical_sha256": saved_document_hash,
        "saved_state_readback_matches_candidate": readback_matches_candidate,
        "operation_outcomes": projected_result.operation_outcomes,
        "unresolved_work": tuple(unresolved_work),
    }


def _saved_sparse_revision_acknowledgement(
    *,
    request: str,
    document: AuthoringDocumentSpec,
    compile_result: AgentSessionResult,
    execution: AuthoringExecutionResult | None,
) -> str | None:
    """Acknowledge only exact, completed sparse objectives, from readback values."""
    compilation = compile_result.requirement_compilation
    inspected = compile_result.inspection_context
    if (
        compilation is None
        or compilation.requirements.dependencies
        or compilation.requirements.shared_scope_rules
        or inspected is None
        or execution is None
        or not execution.success
    ):
        return None
    if is_bounded_baseline_split(request):
        try:
            verify_standalone_baseline_split(request, compilation)
            (context,) = inspected.sections
            _, curve = _baseline_fill_target(compilation.requirements.requirements, context)
        except ValueError:
            return None
        if len(execution.outcomes) != 1:
            return None
        (outcome,) = execution.outcomes
        if not _verified_outcomes_match(execution, {("fill", outcome.object_id, "create")}):
            return None
        matches = [
            (section, fill)
            for section in document.sections
            if section.id == context.section_id
            for track in section.tracks
            if track.id == curve.track_id
            and any(
                binding.binding_id == curve.binding_id and binding.channel == curve.channel
                for binding in getattr(track, "bindings", ())
            )
            for fill in getattr(track, "fills", ())
            if fill.fill_id == outcome.object_id and fill.binding_id == curve.binding_id
        ]
        if len(matches) != 1:
            return None
        section, fill = matches[0]
        baseline = next(
            item.value for item in compilation.requirements.requirements if item.field == "baseline"
        )
        if (
            fill.kind.value != "baseline_split"
            or fill.other_binding_id is not None
            or fill.baseline is None
            or fill.baseline.value != baseline
        ):
            return None
        return (
            f"Saved and verified: {curve.channel} in {section.title}: "
            f"baseline split at {fill.baseline.value}."
        )
    if not is_bounded_sparse_revision(request):
        return None
    facts = compilation.requirements.requirements
    fields = {(fact.owner_kind, fact.field): fact for fact in facts}
    if len(fields) != len(facts) or any(fact.state is not ObligationState.SET for fact in facts):
        return None
    expected: set[tuple[str, str, str]] = set()
    changes: list[str] = []
    report = fields.pop((OwnerKind.REPORT, "metadata"), None)
    if report is not None:
        metadata = [
            binding
            for binding in inspected.report.metadata_bindings
            if binding.fact == report
            and binding.status == "resolved"
            and binding.group == "general"
        ]
        if report.owner_ref != "well" or len(metadata) != 1:
            return None
        slots = [
            field
            for field in document.header.general_fields
            if field.slot_id == metadata[0].slot_id
        ]
        if len(slots) != 1 or slots[0].value.value is None or slots[0].value.value != report.value:
            return None
        (slot,) = slots
        changes.append(f"{slot.label}: {slot.value.value}")
        expected.add(("header_slot", slot.slot_id, "update"))
    if fields:
        if (
            set(fields)
            != {
                (OwnerKind.SECTION, "target"),
                (OwnerKind.SOURCE, "source"),
                (OwnerKind.BINDING, "target"),
                (OwnerKind.BINDING, "scale_kind"),
                (OwnerKind.BINDING, "scale_minimum"),
                (OwnerKind.BINDING, "scale_maximum"),
            }
            or len(inspected.sections) != 1
        ):
            return None
        section_context = inspected.sections[0]
        sections = [
            section for section in document.sections if section.id == section_context.section_id
        ]
        target = str(fields[OwnerKind.BINDING, "target"].value).casefold()
        curves = [
            curve for curve in section_context.existing_curves if curve.channel.casefold() == target
        ]
        if len(sections) != 1 or len(curves) != 1 or not curves[0].physical_identity:
            return None
        (section,) = sections
        (curve,) = curves
        bindings = [
            binding
            for track in section.tracks
            if track.id == curve.track_id
            for binding in getattr(track, "bindings", ())
            if binding.binding_id == curve.binding_id and binding.channel == curve.channel
        ]
        if len(bindings) != 1 or bindings[0].scale is None:
            return None
        scale = bindings[0].scale
        if (scale.kind.value, scale.minimum, scale.maximum) != tuple(
            fields[OwnerKind.BINDING, field].value
            for field in ("scale_kind", "scale_minimum", "scale_maximum")
        ):
            return None
        changes.append(
            f"{curve.channel} in {section.title}: {scale.kind.value} scale "
            f"{scale.minimum} to {scale.maximum}"
        )
        expected.add(("curve_binding", curve.binding_id, "update"))
    if not _verified_outcomes_match(execution, expected):
        return None
    return "Saved and verified: " + "; ".join(changes) + "."


def _verified_outcomes_match(
    execution: AuthoringExecutionResult, expected: set[tuple[str, str, str]]
) -> bool:
    return (
        bool(expected)
        and len(execution.outcomes) == len(expected)
        and {
            (outcome.object_kind.value, outcome.object_id, outcome.action.value)
            for outcome in execution.outcomes
        }
        == expected
        and all(
            outcome.status.value == "completed" and outcome.postcondition_verified
            for outcome in execution.outcomes
        )
    )


@dataclass(frozen=True, slots=True)
class _PendingPhysicalTurn:
    request: str
    mode: Literal["reconstruct", "revise"]
    revision: str
    result: AgentSessionResult
    choices: dict[str, tuple[PhysicalSlot, PhysicalChannelRef]]
    response_agent: bool
    expires_at: float
    confirmed: dict[PhysicalSlot, PhysicalChannelRef]


@dataclass(frozen=True, slots=True)
class DirectNotebookSession:
    """Notebook-facing v2 adapter with no MCP transport or subprocess."""

    session: AgentSession
    provider: str
    model: str
    credential_source: str | None
    server_root: Path
    _pending: dict[Path, _PendingPhysicalTurn] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )

    def cancel_clarification(self, *, logfile_path: str | Path) -> None:
        """Discard the outstanding choices without changing the draft."""
        self._pending.pop(self._resolve(logfile_path, field_name="logfile_path"), None)

    async def continue_clarification(
        self, *, logfile_path: str | Path, selections: Sequence[str] | str
    ) -> AuthoringResult:
        """Confirm issued choices and recompile the original request without reseeding."""
        path = self._resolve(logfile_path, field_name="logfile_path")
        pending = self._pending.get(path)
        if pending is None:
            raise ValueError("No pending physical clarification.")
        if time.monotonic() >= pending.expires_at:
            del self._pending[path]
            raise ValueError("The physical clarification expired.")
        if isinstance(selections, str):
            match = re.fullmatch(
                r"use\s+([\w-]+)(?:\s+for\s+(both passes|all bindings))?\.?",
                selections.strip(),
                re.IGNORECASE,
            )
            slots = {slot for slot, _ in pending.choices.values()}
            if (
                not match
                or (not match[2] and len(slots) != 1)
                or (
                    match[2]
                    and match[2].casefold() == "both passes"
                    and len({slot[2:4] for slot in slots}) != 2
                )
            ):
                raise ValueError("Ambiguous clarification answer; select one candidate per slot.")
            frame = match[1].casefold()
            handles: dict[PhysicalSlot, list[str]] = {slot: [] for slot in slots}
            for handle, (slot, ref) in pending.choices.items():
                if isinstance(ref.address, DLISChannelAddress):
                    label = ref.address.frame_fingerprint.removeprefix("T.FRAME-I.").rsplit(
                        "-O.", 1
                    )[0]
                    if label.casefold() == frame:
                        handles[slot].append(handle)
            if any(len(matches) != 1 for matches in handles.values()):
                raise ValueError("The named frame must identify exactly one candidate per slot.")
            selections = [matches[0] for matches in handles.values()]
        if any(handle not in pending.choices for handle in selections):
            raise ValueError("Unknown physical selection handle.")
        selected = dict(pending.choices[handle] for handle in selections)
        if not selected or len(selections) != len(selected):
            raise ValueError("Select at most one representation per binding slot.")
        if pending.confirmed.keys() & selected.keys():
            raise ValueError("A confirmed binding slot cannot be changed in this request.")
        del self._pending[path]
        return await self._compile_and_project(
            request=pending.request,
            logfile_path=path,
            mode=pending.mode,
            example_id=None,
            source_logfile_path=None,
            max_rounds=0,
            response_agent=pending.response_agent,
            continuation=(pending, pending.confirmed | selected),
        )

    def _resolve(self, path: str | Path, *, field_name: str) -> Path:
        """Resolve a server-rooted notebook path."""
        raw_path = Path(path).expanduser()
        resolved = (raw_path if raw_path.is_absolute() else self.server_root / raw_path).resolve()
        try:
            resolved.relative_to(self.server_root)
        except ValueError as exc:
            raise ValueError(
                f"{field_name} must resolve inside the configured server_root."
            ) from exc
        return resolved

    async def run(
        self,
        *,
        goal: str,
        output_logfile: str | Path,
        example_id: str | None = None,
        source_logfile_path: str | Path | None = None,
        max_rounds: int = 12,
    ) -> AuthoringResult:
        """Seed one draft deterministically, then compile and apply through v2."""
        if (example_id is None) == (source_logfile_path is None):
            raise ValueError("Provide exactly one of example_id or source_logfile_path.")
        output_path = self._resolve(output_logfile, field_name="output_logfile")
        mcp_service.create_logfile_draft(
            str(output_path),
            example_id=example_id,
            source_logfile_path=None
            if source_logfile_path is None
            else str(self._resolve(source_logfile_path, field_name="source_logfile_path")),
            overwrite=True,
            root=self.server_root,
        )
        return await self._compile_and_project(
            request=goal,
            logfile_path=output_path,
            mode="reconstruct",
            example_id=example_id,
            source_logfile_path=None if source_logfile_path is None else str(source_logfile_path),
            max_rounds=max_rounds,
        )

    async def revise(
        self,
        *,
        feedback: str,
        logfile_path: str | Path,
        max_rounds: int = 12,
        response_agent: bool = False,
    ) -> AuthoringResult:
        """Compile and privately apply one sparse v2 revision."""
        resolved_logfile = self._resolve(logfile_path, field_name="logfile_path")
        if not resolved_logfile.exists():
            raise FileNotFoundError(f"Draft logfile does not exist: {resolved_logfile}")
        return await self._compile_and_project(
            request=feedback,
            logfile_path=resolved_logfile,
            mode="revise",
            example_id=None,
            source_logfile_path=None,
            max_rounds=max_rounds,
            response_agent=response_agent,
        )

    async def _compile_and_project(
        self,
        *,
        request: str,
        logfile_path: Path,
        mode: Literal["reconstruct", "revise"],
        example_id: str | None,
        source_logfile_path: str | None,
        max_rounds: int,
        response_agent: bool = False,
        continuation: tuple[_PendingPhysicalTurn, dict[PhysicalSlot, PhysicalChannelRef]]
        | None = None,
    ) -> AuthoringResult:
        """Compile, apply, inspect, and project one direct v2 operation."""
        del max_rounds
        context = _load_document_context(logfile_path, root=self.server_root)
        baseline_text = context.baseline_text
        self._pending.pop(logfile_path, None)
        if continuation is not None:
            pending, selected = continuation
            if (
                context.source_file_sha256 != pending.revision
                or pending.result.inspection_context is None
            ):
                raise ValueError("The clarification document revision is stale.")
            validate_enriched_snapshot(pending.result.inspection_context, context.document)
        else:
            selected = None
        choices: dict[str, tuple[PhysicalSlot, PhysicalChannelRef]] = {}
        choice_token = physical_choices.set(choices)
        selection_token = physical_selections.set(selected)
        targets: dict[PhysicalSlot, tuple[str, str, str]] = {}
        target_token = physical_targets.set(targets)
        try:
            result = (
                await self.session.build(
                    request=request,
                    document=context.document,
                    sources=context.source_candidates,
                )
                if mode == "reconstruct"
                else await self.session.revise(
                    request=request,
                    document=context.document,
                    sources=context.source_candidates,
                )
            )
        finally:
            physical_targets.reset(target_token)
            physical_selections.reset(selection_token)
            physical_choices.reset(choice_token)
        if continuation is not None and result.success:
            old_result = continuation[0].result
            if result.obligations != old_result.obligations:
                raise ValueError("Recompilation changed the original request obligations.")
            assert result.intent is not None and selected is not None
            refs = {
                (section.section_id, track.track_id, binding.binding_id): binding.physical_ref
                for section in result.intent.sections or ()
                for track in section.tracks or ()
                for binding in track.bindings or ()
            }
            refs.update(
                {
                    (binding.section_id, binding.track_id, binding.binding_id): binding.physical_ref
                    for binding in (
                        *(result.intent.curve_bindings or ()),
                        *(result.intent.raster_bindings or ()),
                    )
                }
            )
            if (
                targets.keys() != selected.keys()
                or len(set(targets.values())) != len(targets)
                or any(refs.get(targets[slot]) != ref for slot, ref in selected.items())
            ):
                raise ValueError("Recompilation did not retain confirmed binding targets.")
        publication: dict[str, object] = {
            "expected_content_sha256": None,
            "expected_canonical_sha256": None,
        }

        def record_staged_identity(spec: LogFileSpec, text: str) -> None:
            candidate = AuthoringService.from_mapping(report_to_dict(spec)).document
            publication["expected_content_sha256"] = hashlib.sha256(
                text.encode("utf-8")
            ).hexdigest()
            publication["expected_canonical_sha256"] = _canonical_document_sha256(candidate)

        (
            success,
            changed,
            rolled_back,
            errors,
            apply_status,
            host_stage_evidence,
            execution,
        ) = _apply_result(
            request=request,
            context=context,
            result=result,
            root=self.server_root,
            staged_observer=record_staged_identity if response_agent else None,
        )
        projected = self._project_result(
            request=request,
            mode=mode,
            logfile_path=logfile_path,
            baseline_text=baseline_text,
            result=result,
            success=success,
            changed=changed,
            rolled_back=rolled_back,
            errors=errors,
            apply_status=apply_status,
            example_id=example_id,
            source_logfile_path=source_logfile_path,
            host_stage_evidence=host_stage_evidence,
            execution=execution,
        )
        if projected.needs_clarification and choices:
            issued = {
                candidate["handle"]
                for group in projected.needs_clarification
                for slot in group["slots"]
                for candidate in slot["candidates"]
            }
            self._pending[logfile_path] = _PendingPhysicalTurn(
                request,
                mode,
                context.source_file_sha256,
                result,
                {handle: choices[handle] for handle in issued},
                response_agent,
                continuation[0].expires_at if continuation else time.monotonic() + 900,
                selected or {},
            )
        if not response_agent:
            return projected
        if success and not changed:
            publication["expected_content_sha256"] = context.source_file_sha256
            publication["expected_canonical_sha256"] = _canonical_document_sha256(context.document)
        projected.report_facts["publication_readback"] = publication
        return await self._generate_response_agent(
            request=request,
            logfile_path=logfile_path,
            original_context=context,
            compile_result=result,
            projected_result=projected,
            execution=execution,
        )

    def _project_result(
        self,
        *,
        request: str,
        mode: Literal["reconstruct", "revise"],
        logfile_path: Path,
        baseline_text: str,
        result: AgentSessionResult,
        success: bool,
        changed: bool,
        rolled_back: bool,
        errors: list[str],
        apply_status: str,
        example_id: str | None,
        source_logfile_path: str | None,
        host_stage_evidence: dict[str, str],
        execution: AuthoringExecutionResult | None = None,
    ) -> AuthoringResult:
        """Build the existing notebook result envelope from bounded v2 evidence."""
        projection_status: dict[str, str] = {}
        projection_errors: list[str] = []
        validation = _capture_projection(
            "validation",
            lambda: mcp_service.validate_logfile(
                str(logfile_path), root=self.server_root, level="render"
            ),
            statuses=projection_status,
            errors=projection_errors,
            fallback={"valid": False, "message": "Render validation failed."},
        )
        draft_summary = _capture_projection(
            "draft_summary",
            lambda: mcp_service.summarize_logfile_draft(str(logfile_path), root=self.server_root),
            statuses=projection_status,
            errors=projection_errors,
            fallback={},
        )
        inspect_summary = _capture_projection(
            "inspection",
            lambda: mcp_service.inspect_logfile(str(logfile_path), root=self.server_root),
            statuses=projection_status,
            errors=projection_errors,
            fallback={"section_ids": []},
        )
        change_summary = _capture_projection(
            "change_summary",
            lambda: mcp_service.summarize_logfile_changes(
                str(logfile_path), previous_text=baseline_text, root=self.server_root
            ),
            statuses=projection_status,
            errors=projection_errors,
            fallback={},
        )
        draft_text = _capture_projection(
            "draft_text",
            lambda: logfile_path.read_text(encoding="utf-8"),
            statuses=projection_status,
            errors=projection_errors,
            fallback="",
        )
        section_ids = list(getattr(inspect_summary, "section_ids", []))
        if isinstance(inspect_summary, Mapping):
            section_ids = list(inspect_summary.get("section_ids", []))
        report_preview = b""
        section_preview = b""
        if success:
            validation_valid = (
                validation.get("valid")
                if isinstance(validation, Mapping)
                else getattr(validation, "valid", None)
            )
            if validation_valid is not True:
                projection_status["render"] = "FAIL"
                projection_status["report_preview"] = "NOT_REACHED"
                projection_status["section_preview"] = "NOT_REACHED"
                projection_errors.append("persisted_artifact_failed_render_validation")
            else:
                report_preview = _capture_projection(
                    "report_preview",
                    lambda: mcp_service.preview_logfile_png(
                        str(logfile_path),
                        root=self.server_root,
                        include_report_pages=True,
                        dpi=72,
                    ),
                    statuses=projection_status,
                    errors=projection_errors,
                    fallback=b"",
                )
                if projection_status.get("inspection") != "PASS":
                    projection_status["section_preview"] = "NOT_REACHED"
                elif section_ids:
                    section_preview = _capture_projection(
                        "section_preview",
                        lambda: mcp_service.preview_section_png(
                            str(logfile_path),
                            section_id=section_ids[0],
                            root=self.server_root,
                            dpi=72,
                        ),
                        statuses=projection_status,
                        errors=projection_errors,
                        fallback=b"",
                    )
                else:
                    section_preview = report_preview
                    projection_status["section_preview"] = projection_status.get(
                        "report_preview", "NOT_REACHED"
                    )
                report_has_no_data = (
                    projection_status.get("report_preview") == "PASS" and not report_preview
                )
                section_has_no_data = (
                    bool(section_ids)
                    and projection_status.get("section_preview") == "PASS"
                    and not section_preview
                )
                if (
                    projection_status.get("report_preview") != "PASS"
                    or (section_ids and projection_status.get("section_preview") != "PASS")
                    or report_has_no_data
                    or section_has_no_data
                ):
                    projection_status["render"] = "FAIL"
                    if report_has_no_data or section_has_no_data:
                        projection_errors.append("preview_generation_returned_no_image_data")
                elif projection_status.get("section_preview") == "NOT_REACHED":
                    projection_status["render"] = "FAIL"
                else:
                    projection_status["render"] = "PASS"

        if "render" not in projection_status:
            projection_status["render"] = "NOT_REACHED"

        projection_failed = bool(projection_errors)
        final_success = success and not projection_failed
        final_apply_status = apply_status
        final_errors = [*errors, *projection_errors]
        if success and projection_failed:
            if projection_status.get("render") == "FAIL":
                final_apply_status = "persisted_render_failed" if changed else "render_failed_noop"
            else:
                final_apply_status = (
                    "persisted_projection_failed" if changed else "projection_failed_noop"
                )

        inspection = result.inspection()
        host_stage_evidence = dict(host_stage_evidence)
        host_stage_evidence["reload"] = "PASS" if success else "NOT_REACHED"
        host_stage_evidence.update(projection_status)
        host_stage_evidence["result_projection"] = "FAIL" if projection_failed else "PASS"
        report_facts = {
            "engine": "v2",
            "compilation": inspection,
            "apply_status": final_apply_status,
            "success": final_success,
            "changed": changed,
            "rolled_back": rolled_back,
            "host_stage_evidence": host_stage_evidence,
            "private_candidate_sha256": (
                _canonical_document_sha256(execution.document)
                if execution is not None and execution.success
                else None
            ),
            "operation_outcomes": _safe_operation_outcomes(execution),
        }
        slots = [slot for diagnostic in result.diagnostics for slot in diagnostic.physical_choices]
        clarifications: list[dict[str, object]] = []
        if slots:
            clarifications.append(
                {
                    "kind": "physical_channel_selection",
                    "clarification_question": "Select a physical representation for each binding.",
                    "slots": slots,
                }
            )
        for diagnostic in result.diagnostics:
            if diagnostic.code == "planner.explicit_scale_requires_clarification":
                clarifications.append(
                    {
                        "kind": "scale_values",
                        "clarification_question": (
                            "Provide valid scale endpoints for the requested scale."
                        ),
                        "diagnostic_code": diagnostic.code,
                    }
                )
            elif diagnostic.code == "planner.scale_interpretation_requires_clarification":
                clarifications.append(
                    {
                        "kind": "scale_interpretation",
                        "clarification_question": (
                            "Clarify the intended scale change or provide exact endpoints."
                        ),
                        "diagnostic_code": diagnostic.code,
                    }
                )
        clarification = tuple(clarifications)
        if final_success:
            user_report = AuthoringUserReport(
                done=("Compiled and applied the request through the direct Code Mode v2 path.",),
            )
        elif success and changed and projection_failed:
            user_report = AuthoringUserReport(
                could_not_do=("Complete the post-publication result projection.",),
                why_not=tuple(final_errors),
                next_help=("The requested change persisted; review it before retrying.",),
            )
        else:
            user_report = (
                AuthoringUserReport(needs_clarification=clarification)
                if clarification
                else AuthoringUserReport(
                    could_not_do=("Apply the requested v2 authoring change.",),
                    why_not=tuple(final_errors) or ("The v2 authoring request failed.",),
                    next_help=("Inspect the deterministic validation and compilation evidence.",),
                )
            )
        if final_success:
            final_text = "Direct Code Mode v2 authoring completed."
        elif success and changed and projection_failed:
            final_text = (
                "The requested change was persisted, but post-publication inspection or preview "
                "failed; no rollback was performed."
            )
        elif success and projection_failed:
            final_text = "No file change was made, but post-operation inspection or preview failed."
        else:
            final_text = "Direct Code Mode v2 authoring did not produce an accepted change."
        return AuthoringResult(
            provider=self.provider,
            model=self.model,
            credential_source=self.credential_source,
            request_kind="author" if mode == "reconstruct" else "revise",
            example_id=example_id,
            source_logfile_path=source_logfile_path,
            goal=request,
            draft_logfile=_relative_path(logfile_path, root=self.server_root),
            server_root=self.server_root,
            tool_trace=(),
            final_text=final_text,
            validation=_json_value(validation),
            draft_summary=_json_value(draft_summary),
            inspect_summary=_json_value(inspect_summary),
            change_summary=_json_value(change_summary),
            draft_text=draft_text,
            report_preview_png=report_preview,
            section_preview_png=section_preview,
            run_state=AuthoringRunState(),
            user_report=user_report,
            needs_clarification=clarification,
            operation_outcomes=_safe_operation_outcomes(execution),
            submitted_intent=(
                None
                if result.intent is None
                else result.intent.model_dump(
                    mode="json",
                    exclude_none=True,
                    exclude_unset=True,
                )
            ),
            report_facts=report_facts,
        )

    async def _generate_response_agent(
        self,
        *,
        request: str,
        logfile_path: Path,
        original_context: _NotebookDocumentContext,
        compile_result: AgentSessionResult,
        projected_result: AuthoringResult,
        execution: AuthoringExecutionResult | None,
    ) -> AuthoringResult:
        """Answer from the actual saved document and canonical transaction evidence."""
        try:
            actual_bytes = logfile_path.read_bytes()
            if actual_bytes.decode("utf-8") != projected_result.draft_text:
                return _response_agent_failure(
                    projected_result,
                    "saved_document_changed_before_response",
                    final_text=(
                        "The saved document changed before verification; "
                        "I cannot confirm its current state."
                    ),
                )
            saved_model, saved_document = _saved_document_response_view(
                projected_result.draft_text,
                logfile_path=logfile_path,
                root=self.server_root,
                content_sha256=hashlib.sha256(actual_bytes).hexdigest(),
            )
            inspected_facts = _response_inspected_facts(
                compile_result=compile_result,
                original_context=original_context,
            )
            if inspected_facts.get("status") == "stale":
                facts = dict(projected_result.report_facts)
                facts["response_agent"] = {
                    "status": "not_run",
                    "reason": "inspected_source_state_stale",
                }
                return replace(
                    projected_result,
                    final_text=(
                        "The inspected source changed after verification; "
                        "I cannot confirm the result against the current source."
                    ),
                    response_agent_status="not_run",
                    response_agent_failure_code=None,
                    report_facts=facts,
                )
            transaction = _response_transaction_view(
                projected_result=projected_result,
                saved_document=saved_document,
            )
            projected_result.report_facts["publication_readback"].update(
                observed_content_sha256=transaction["saved_document_content_sha256"],
                observed_canonical_sha256=transaction["saved_document_canonical_sha256"],
                matches_candidate=transaction["saved_state_readback_matches_candidate"],
            )
            if transaction["status"] == "blocked_or_unverified":
                facts = dict(projected_result.report_facts)
                facts["response_agent"] = {
                    "status": "not_run",
                    "reason": "transaction_not_verified",
                }
                return replace(
                    projected_result,
                    final_text=(
                        "The transaction could not be verified against the saved document; "
                        "I cannot confirm completion."
                    ),
                    response_agent_status="not_run",
                    response_agent_failure_code=None,
                    report_facts=facts,
                )
            facts = projected_result.report_facts
            compilation = compile_result.requirement_compilation
            inspected = compile_result.inspection_context
            fully_resolved = (
                facts.get("success") is True
                and not transaction["unresolved_work"]
                and not projected_result.needs_clarification
                and not projected_result.user_report.needs_clarification
                and not projected_result.user_report.could_not_do
                and not projected_result.user_report.why_not
                and not compile_result.diagnostics
                and inspected is not None
                and not inspected.plan.unresolved_requirements
                and not inspected.plan.unresolved_semantics
                and compilation is not None
                and compilation.status is RequestCompilationStatus.EXTRACTION_COMPLETE
                and bool(compilation.requirements.requirements)
                and {item.requirement_id for item in compile_result.obligations}
                == {item.requirement_id for item in inspected.plan.obligations}
                and all(
                    item.state not in {ObligationState.UNRESOLVED, ObligationState.CONFLICTING}
                    for item in compilation.requirements.requirements
                )
            )
            verified_no_op = (
                fully_resolved
                and transaction["status"] == "saved_state_verified"
                and facts.get("apply_status") == "no_op"
                and facts.get("changed") is False
                and not projected_result.operation_outcomes
                and saved_document["content_sha256"] == original_context.source_file_sha256
            )
            deterministic_reason = None
            response_text = None
            if verified_no_op:
                deterministic_reason = "verified_no_op"
                response_text = (
                    "The saved document already satisfies the request. "
                    "I verified it; no changes were made or saved."
                )
            elif (
                fully_resolved
                and transaction["status"] == "published_and_verified"
                and facts.get("apply_status") == "persisted"
                and inspected_facts["status"] == "verified"
                and not projected_result.user_report.request_inconsistencies
            ):
                response_text = _saved_sparse_revision_acknowledgement(
                    request=request,
                    document=saved_model,
                    compile_result=compile_result,
                    execution=execution,
                )
                if response_text is not None:
                    deterministic_reason = "verified_sparse_revision"
            if response_text is None:
                manual_bytes = (self.server_root / RESPONSE_AGENT_MANUAL_PATH).read_bytes()
                if hashlib.sha256(manual_bytes).hexdigest() != RESPONSE_AGENT_MANUAL_SHA256:
                    return _response_agent_failure(
                        projected_result, "response_manual_identity_mismatch"
                    )
                payload = {
                    "original_request": request,
                    "ordered_dialogue": [{"role": "user", "content": request}],
                    "saved_document": saved_document,
                    "inspected_facts": inspected_facts,
                    "verified_outcome": transaction,
                }
                generation_request = StructuredGenerationRequest(
                    system_prompt=manual_bytes.decode("utf-8"),
                    user_prompt=json.dumps(payload, ensure_ascii=False, sort_keys=True),
                    timeout_seconds=self.session.config.timeout_seconds,
                    temperature=self.session.config.temperature,
                    max_output_tokens=self.session.config.max_output_tokens,
                )
                generated = await self.session.generate_structured(
                    generation_request,
                    response_model=ResponseAgentObservation,
                )
                response_text = ResponseAgentObservation.model_validate(generated.value).response
        except ProviderRequestError as error:
            return _response_agent_failure(
                projected_result,
                f"response_provider_{error.category.value}",
            )
        except Exception:
            return _response_agent_failure(projected_result, "response_generation_failed")

        try:
            current_bytes = logfile_path.read_bytes()
            _, current_view = _saved_document_response_view(
                current_bytes.decode("utf-8"),
                logfile_path=logfile_path,
                root=self.server_root,
                content_sha256=hashlib.sha256(current_bytes).hexdigest(),
            )
        except Exception:
            return _response_agent_failure(
                projected_result,
                "saved_document_changed_during_response",
                final_text="The saved document could not be reverified after response generation.",
            )
        if (
            current_view["content_sha256"] != saved_document["content_sha256"]
            or current_view["canonical_document_sha256"]
            != saved_document["canonical_document_sha256"]
        ):
            return _response_agent_failure(
                projected_result,
                "saved_document_changed_during_response",
                final_text=(
                    "The saved document changed while generating the response; "
                    "review its current state."
                ),
            )
        if (
            _response_inspected_facts(
                compile_result=compile_result,
                original_context=original_context,
            ).get("status")
            == "stale"
        ):
            return _response_agent_failure(
                projected_result,
                "inspected_source_changed_during_response",
                final_text=(
                    "The inspected source changed while generating the response; "
                    "review the saved result against the current source."
                ),
            )

        facts = dict(projected_result.report_facts)
        if deterministic_reason is not None:
            facts["response_agent"] = {"status": "not_run", "reason": deterministic_reason}
            return replace(
                projected_result,
                final_text=response_text,
                user_report=replace(projected_result.user_report, done=(response_text,)),
                response_agent_status="not_run",
                report_facts=facts,
            )
        facts["response_agent"] = {"status": "succeeded"}
        return replace(
            projected_result,
            final_text=response_text,
            response_agent_status="succeeded",
            response_agent_text=response_text,
            report_facts=facts,
        )

    async def render_logfile_to_file(
        self,
        *,
        logfile_path: str | Path,
        output_path: str | Path,
        overwrite: bool = False,
    ) -> dict[str, object]:
        """Render one logfile directly through the deterministic renderer."""
        result = mcp_service.render_logfile_to_file(
            str(self._resolve(logfile_path, field_name="logfile_path")),
            str(self._resolve(output_path, field_name="output_path")),
            overwrite=overwrite,
            root=self.server_root,
        )
        return _json_value(result)  # type: ignore[return-value]

    async def inspect_heading_slots(self, *, logfile_path: str | Path) -> dict[str, object]:
        """Inspect heading slots directly without opening an MCP session."""
        result = mcp_service.inspect_heading_slots(
            logfile_path=str(self._resolve(logfile_path, field_name="logfile_path")),
            root=self.server_root,
        )
        return _json_value(result)  # type: ignore[return-value]

    async def preview_header_mapping(
        self,
        *,
        logfile_path: str | Path,
        values: dict[str, object],
        overwrite_policy: str = "fill_empty",
    ) -> dict[str, object]:
        """Preview deterministic header assignments directly."""
        result = mcp_service.preview_header_mapping(
            str(self._resolve(logfile_path, field_name="logfile_path")),
            values=values,
            overwrite_policy=overwrite_policy,
            root=self.server_root,
        )
        return _json_value(result)  # type: ignore[return-value]

    async def apply_header_values(
        self,
        *,
        logfile_path: str | Path,
        values: dict[str, object],
        overwrite_policy: str = "fill_empty",
    ) -> dict[str, object]:
        """Apply deterministic header assignments directly."""
        result = mcp_service.apply_header_values(
            str(self._resolve(logfile_path, field_name="logfile_path")),
            values=values,
            overwrite_policy=overwrite_policy,
            root=self.server_root,
        )
        return _json_value(result)  # type: ignore[return-value]


def create_direct_notebook_session(
    *,
    provider: str,
    model: str,
    server_root: str | Path,
    api_key: str | None,
    base_url: str | None,
    timeout: float | None,
    independent_scalar_section_decision: bool = False,
    planner_temperature: float | None = 0.0,
    temperature: float | None = None,
    max_output_tokens: int | None = None,
    request_options: Mapping[str, object] | None = None,
) -> DirectNotebookSession:
    """Create the direct v2 adapter used by ``ProjectSession``."""
    root = Path(server_root).expanduser().resolve()
    session, credential_source = _build_agent_session(
        provider=provider,
        model=model,
        root=root,
        api_key=api_key,
        base_url=base_url,
        timeout=timeout,
        independent_scalar_section_decision=independent_scalar_section_decision,
        planner_temperature=planner_temperature,
        temperature=temperature,
        max_output_tokens=max_output_tokens,
        request_options=request_options,
    )
    return DirectNotebookSession(
        session=session,
        provider=provider,
        model=model,
        credential_source=credential_source,
        server_root=root,
    )


__all__ = ["DirectNotebookSession", "create_direct_notebook_session"]
