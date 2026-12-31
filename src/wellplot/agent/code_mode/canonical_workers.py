"""Canonical typed semantic workers for the shared Code Mode engine."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel, ValidationError, model_validator

from ...model.authoring import AuthoringDocumentSpec
from ...model.intent import (
    AuthoringDepthIntent,
    AuthoringDocumentIntent,
    AuthoringHeaderFieldIntent,
    AuthoringHeaderIntent,
    AuthoringPageIntent,
    AuthoringRemarkIntent,
    AuthoringReportValueIntent,
    AuthoringServiceTitleIntent,
    AuthoringTailIntent,
)
from ..providers.base import (
    ModelBackendProtocol,
    ProviderRequestError,
    StructuredGenerationRequest,
    StructuredGenerationResult,
)
from ..semantic_runtime import SemanticDiagnostic, SemanticMetrics, SemanticStageEvidence
from .enrichment import ReportContext, ResolvedSectionContext, inspect_report_context
from .obligations import (
    ObligationState,
    OwnerKind,
    ReportMetadataBinding,
    RequestObligation,
    validate_report_obligations,
    verify_obligation_spans,
    verify_worker_correction_scope,
)
from .planner import MAX_SEMANTIC_OPERATIONS, ReportTask
from .semantic_actions import (
    SectionSemanticAction,
    SparseOperationBatchResponse,
    sparse_invocation_wire_schema,
)
from .worker_contracts import (
    CanonicalWorkerResult,
    ReportOperationContract,
    _safe_diagnostic_value,
    _safe_operation_handle,
    project_report_operation_descriptors,
    resolve_report_metadata,
)


class _SemanticModel(BaseModel):
    """Strict immutable base for canonical provider-facing semantics."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class SectionSemanticActionResponse(RootModel[SectionSemanticAction]):
    """Root response whose JSON Schema is the discriminated action union."""


class ReportSlotValue(_SemanticModel):
    """One host-approved report slot mutation."""

    slot_id: str = Field(min_length=1)
    value: str | float | int = Field(
        description="Explicit report-slot value, already resolved by the compiler."
    )
    unit: str | None = Field(
        default=None,
        min_length=1,
        description="Unit established by the request and report-slot contract.",
    )


class ReportRemark(_SemanticModel):
    """One report remark with request-local identity."""

    semantic_id: str = Field(min_length=1)
    title: str | None = Field(default=None, min_length=1)
    text: str | None = Field(
        default=None,
        description="Exact request-owned remark text when represented as a single value.",
    )
    lines: tuple[str, ...] = Field(
        default=(),
        description="Ordered lines when the compiled remark has an explicit line structure.",
    )
    alignment: Literal["left", "center", "right"] = "left"

    @model_validator(mode="after")
    def validate_content(self) -> ReportRemark:
        """Require non-empty remark content."""
        if self.text is None and not self.lines:
            raise ValueError("A report remark requires text or lines.")
        return self


def _add_report_nonempty_schema_constraint(schema: dict[str, object]) -> None:
    """Encode the sparse-response non-empty invariant for JSON-schema clients."""
    properties = schema.setdefault("properties", {})
    if not isinstance(properties, dict):
        return
    alternatives: list[dict[str, object]] = []
    for name in ("title", "subtitle", "page_size", "depth_unit"):
        alternatives.append(
            {"required": [name], "properties": {name: {"type": "string", "minLength": 1}}}
        )
    for name in ("general_fields", "service_titles", "detail_fields", "remarks"):
        alternatives.append(
            {"required": [name], "properties": {name: {"type": "array", "minItems": 1}}}
        )
    alternatives.append(
        {
            "required": ["page_orientation"],
            "properties": {"page_orientation": {"type": "string", "minLength": 1}},
        }
    )
    alternatives.append(
        {"required": ["tail_enabled"], "properties": {"tail_enabled": {"type": "boolean"}}}
    )
    alternatives.append(
        {"required": ["depth_scale"], "properties": {"depth_scale": {"type": ["string", "number"]}}}
    )
    schema.setdefault("allOf", []).append({"anyOf": alternatives})


class ReportSemanticResponse(_SemanticModel):
    """Sparse report semantics; omitted fields preserve the document."""

    title: str | None = Field(default=None, min_length=1)
    subtitle: str | None = Field(default=None, min_length=1)
    general_fields: tuple[ReportSlotValue, ...] = ()
    service_titles: tuple[ReportSlotValue, ...] = ()
    detail_fields: tuple[ReportSlotValue, ...] = ()
    remarks: tuple[ReportRemark, ...] = ()
    page_size: str | None = Field(default=None, min_length=1)
    page_orientation: Literal["portrait", "landscape"] | None = None
    depth_unit: str | None = Field(default=None, min_length=1)
    depth_scale: str | float | None = None
    tail_enabled: bool | None = Field(
        default=None,
        description="Whether the report tail is explicitly enabled or disabled.",
    )

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        str_strip_whitespace=True,
        json_schema_extra=_add_report_nonempty_schema_constraint,
    )

    @model_validator(mode="after")
    def validate_nonempty(self) -> ReportSemanticResponse:
        """Reject an empty report mutation."""
        if not any(
            (
                self.title,
                self.subtitle,
                self.general_fields,
                self.service_titles,
                self.detail_fields,
                self.remarks,
                self.page_size,
                self.page_orientation,
                self.depth_unit,
                self.depth_scale is not None,
                self.tail_enabled is not None,
            )
        ):
            raise ValueError("Report semantic response contains no report mutation.")
        return self


class SpecialistFinding(_SemanticModel):
    """Non-executable specialist disposition grounded in inspected facts."""

    disposition: Literal["already_satisfied", "unavailable", "unsupported", "clarification"]
    explanation: str = Field(min_length=1)


class ReportSpecialistObservation(_SemanticModel):
    decision: ReportSemanticResponse | SpecialistFinding
    rationale: str = Field(min_length=1)
    pending_objective: str | None = None


class SectionSpecialistObservation(_SemanticModel):
    decision: SectionSemanticAction | SpecialistFinding
    rationale: str = Field(min_length=1)
    pending_objective: str | None = None


class _ReportCorrectionRequired(ValueError):
    """Signal one bounded retry for an unknown general-slot alias."""


@dataclass(frozen=True, slots=True)
class CanonicalReportWorker:
    """Generate one sparse report semantic response and lower it deterministically."""

    backend: ModelBackendProtocol
    capability_descriptors: tuple[dict[str, object], ...] = ()

    async def observe_first_response(
        self, request: StructuredGenerationRequest
    ) -> StructuredGenerationResult[ReportSpecialistObservation]:
        """Capture a decision without resolving assignments or lowering it."""
        return await self.backend.generate_structured(
            request, response_model=ReportSpecialistObservation
        )

    async def compile(
        self,
        *,
        task: ReportTask,
        report_context: ReportContext,
        document: AuthoringDocumentSpec,
        authoritative_request: str,
        operation_contract: ReportOperationContract | None = None,
        timeout_seconds: float,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
    ) -> CanonicalWorkerResult:
        """Generate exactly one report semantic response."""
        metadata = resolve_report_metadata(task.obligations, report_context)
        if metadata:
            try:
                verify_obligation_spans(
                    authoritative_request, tuple(item.fact for item in metadata)
                )
            except ValueError:
                return _failure(
                    "report_metadata_request_mismatch",
                    "Report metadata facts do not belong to the authoritative request.",
                )
        if metadata and report_context.model_copy(
            update={"metadata_bindings": None}
        ) != inspect_report_context(document, report_context.snapshot_id):
            metadata = resolve_report_metadata(task.obligations, report_context, stale=True)
        for binding in metadata:
            if binding.status != "resolved":
                return _failure(f"report_metadata_{binding.status}", binding.diagnostic)
        if operation_contract is not None and (
            operation_contract.snapshot_id != report_context.snapshot_id
            or operation_contract.metadata_bindings != metadata
        ):
            return _failure(
                "report_metadata_stale", "Report operation bindings no longer match inspection."
            )
        sparse_report_mode = _compiled_report_batch_eligible(task, operation_contract)
        if sparse_report_mode:
            assert operation_contract is not None
            descriptors = project_report_operation_descriptors(
                operation_contract,
                obligations=task.obligations,
                report_context=report_context,
                capability_ids=task.capability_ids,
                capability_descriptors=self.capability_descriptors,
            )
            authorized_capability_ids = set(task.capability_ids)
            payload: dict[str, object] = {
                "report_scope": {
                    "goal": task.goal,
                    "capability_ids": task.capability_ids,
                },
                "capabilities": [
                    item
                    for item in self.capability_descriptors
                    if item.get("id") in authorized_capability_ids
                ],
                "operation_descriptors": [
                    {key: value for key, value in item.items() if key != "capabilities"}
                    for item in descriptors
                ],
                "authoritative_request": authoritative_request,
                "rules": (
                    "Invoke every descriptor whose compiler-established fact is explicitly "
                    "authorized by this request. Return only the host-issued operation handle "
                    "and no argument values. Omission, null, clear, rewording and substitution "
                    "are not authorized. The host materializes the exact compiled values and "
                    "preserves their ownership and order."
                ),
            }
        else:
            payload = {
                "report_task": task.model_dump(mode="json"),
                "operation_contract": (
                    operation_contract.model_dump(mode="json", exclude={"metadata_bindings"})
                    if operation_contract is not None
                    else None
                ),
                "report_context": {
                    "header_slots": [
                        slot.model_dump(mode="json") for slot in report_context.header_slots
                    ],
                    "slot_groups": {
                        "general_fields": _report_slots(
                            report_context,
                            report_context.general_slot_ids,
                        ),
                        "service_titles": _report_slots(
                            report_context,
                            report_context.service_title_slot_ids,
                        ),
                        "detail_fields": _report_slots(
                            report_context,
                            report_context.detail_slot_ids,
                        ),
                    },
                },
                "authoritative_request": authoritative_request,
                "rules": (
                    "The operation_descriptors, when present, are generated from the host-owned "
                    "report contract. Emit no argument for compiler-owned values; the host applies "
                    "those exact facts after admission. The operation_contract is the mapping "
                    "from each "
                    "request-local operation ref to its exact report field/slot and value. Satisfy "
                    "every mapped target; do not move values between slot groups. NO_OP entries "
                    "preserve existing state and require no response field. "
                    "Return only explicit report values. Put general values in general_fields, "
                    "service-title values in service_titles, and detail-table values in "
                    "detail_fields. Use only the slot IDs in the matching slot_groups list. "
                    "The report/document title and subtitle belong only to the top-level title "
                    "and subtitle fields; general_fields, service_titles, and detail_fields are "
                    "header-slot assignments only. An empty header-slot inventory does not "
                    "prevent a title or subtitle mutation. Never translate a report title into "
                    "a general or other header slot. "
                    "When a requested field matches a detail-table key or label, use that "
                    "detail_fields slot even if a similar general label exists. "
                    "Never place a service-title slot in detail_fields or general_fields. Do not "
                    "emit sections, bindings, fills, annotations, paths, programs, or SDK calls."
                ),
            }
        request = StructuredGenerationRequest(
            system_prompt=(
                "You are the Wellplot report semantic worker. Return one sparse operation batch "
                "containing only explicit report semantics requested by the user."
                if sparse_report_mode
                else "You are the Wellplot report semantic worker. Return one sparse JSON object "
                "containing only explicit report semantics requested by the user."
            ),
            user_prompt=_json_payload(payload),
            wire_schema=(
                sparse_invocation_wire_schema(payload["operation_descriptors"])
                if sparse_report_mode
                else None
            ),
            timeout_seconds=timeout_seconds,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        )
        previous_response: ReportSemanticResponse | None = None
        allowed_fields = frozenset(
            item.field for item in task.obligations if item.state.value == "SET"
        )
        for attempt in range(2):
            try:
                generated = await self.backend.generate_structured(
                    request,
                    response_model=(
                        SparseOperationBatchResponse
                        if sparse_report_mode
                        else ReportSemanticResponse
                    ),
                )
            except ProviderRequestError:
                raise
            except IndexError:
                return _failure(
                    "semantic_context_validation_failure",
                    "Report semantics could not be validated safely.",
                )
            except ValidationError:
                return _failure(
                    "structured_schema_validation_failure",
                    "Report output did not match the canonical semantic schema.",
                )
            if sparse_report_mode:
                assert operation_contract is not None
                return await _compile_sparse_report_batch(
                    self.backend,
                    generated.value,
                    task=task,
                    report_context=report_context,
                    document=document,
                    metadata=metadata,
                    operation_contract=operation_contract,
                    authoritative_request=authoritative_request,
                    timeout_seconds=timeout_seconds,
                    temperature=temperature,
                    max_output_tokens=max_output_tokens,
                    payload=payload,
                )
            try:
                response = _normalize_report_slot_groups(generated.value, report_context)
                response = _apply_compiled_report_requirements(
                    response, report_context, task.obligations, metadata
                )
                if previous_response is not None and allowed_fields:
                    verify_worker_correction_scope(
                        previous_response,
                        response,
                        allowed_fields,
                    )
                validate_report_obligations(response, task.obligations)
                if operation_contract is not None:
                    _validate_report_operation_contract(response, operation_contract)
                intent = _lower_report(response, report_context)
                return CanonicalWorkerResult(
                    True,
                    intent,
                    (),
                    SemanticMetrics(),
                    SemanticStageEvidence(
                        provider_wire="PASS",
                        python_validation="PASS",
                        worker_obligation="PASS",
                        semantic_lowering="PASS",
                        correction="PASS" if attempt else "NOT_REACHED",
                    ),
                )
            except (_ReportCorrectionRequired, ValidationError, ValueError) as error:
                if attempt:
                    return _failure(
                        "semantic_context_validation_failure",
                        "Report semantics could not be validated against host context.",
                    )
                correction_payload = {
                    **payload,
                    "correction": str(error),
                    "rules": (
                        payload["rules"] + " Do not emit unsupported fields or duplicate aliases."
                    ),
                }
                request = StructuredGenerationRequest(
                    system_prompt=(
                        "You are correcting an incomplete Wellplot report semantic response. "
                        "Preserve the top-level report title and subtitle ownership rule; "
                        "return only explicit report values in the host-approved slot groups."
                    ),
                    user_prompt=_json_payload(correction_payload),
                    timeout_seconds=timeout_seconds,
                    temperature=temperature,
                    max_output_tokens=max_output_tokens,
                )
                previous_response = response if "response" in locals() else None
            except Exception:
                return _failure(
                    "semantic_lowering_failure",
                    "Report semantics could not be lowered safely.",
                )
        return _failure(
            "semantic_context_validation_failure",
            "Report semantics could not be validated against host context.",
        )


def _report_operation_handle(
    entry: object,
    contract: ReportOperationContract,
) -> str:
    """Return a stable opaque host handle for one report operation."""
    operation_id = getattr(entry, "operation_id", None)
    if operation_id:
        return str(operation_id)
    operation_ref = str(entry.operation_ref)
    requirement_id = str(getattr(entry, "requirement_id", None) or "")
    identity = ":".join(
        (
            contract.scope_ref,
            contract.request_sha256,
            contract.snapshot_id,
            operation_ref,
            requirement_id,
        )
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]


def _compiled_report_batch_eligible(
    task: ReportTask,
    contract: ReportOperationContract | None,
) -> bool:
    """Admit sparse report execution only when contracts cover all compiled work."""
    if (
        contract is None
        or not contract.entries
        or len(contract.entries) > MAX_SEMANTIC_OPERATIONS
        or task.delegation != "compiled_obligations"
        or task.requirements
        or task.constraints
        or task.presentation_constraints
        or not task.operations
        or any(item.state is not ObligationState.SET for item in task.obligations)
    ):
        return False
    required_ids = {
        item.requirement_id
        for item in task.obligations
        if item.owner_kind is OwnerKind.REPORT and item.state is ObligationState.SET
    }
    operation_ids = {item.requirement_id for item in contract.entries}
    if (
        not required_ids
        or operation_ids != required_ids
        or len(operation_ids) != len(contract.entries)
    ):
        return False
    if any(item.request_sha256 != contract.request_sha256 for item in task.obligations):
        return False
    return all(
        item.field in {"metadata", "service_title", "remark", "tail_enabled"}
        and item.requirement_id is not None
        for item in contract.entries
    )


async def _compile_sparse_report_batch(
    backend: ModelBackendProtocol,
    proposal: SparseOperationBatchResponse,
    *,
    task: ReportTask,
    report_context: ReportContext,
    document: AuthoringDocumentSpec,
    metadata: tuple[ReportMetadataBinding, ...],
    operation_contract: ReportOperationContract,
    authoritative_request: str,
    timeout_seconds: float,
    temperature: float | None,
    max_output_tokens: int | None,
    payload: Mapping[str, object],
) -> CanonicalWorkerResult:
    """Select complete compiled report operations and materialize their values."""
    expected = {
        _report_operation_handle(item, operation_contract): item
        for item in operation_contract.entries
    }
    if len(expected) != len(operation_contract.entries):
        return _sparse_report_failure(
            "report_operation_identity_conflict",
            "Host report operations do not have unique request-local identities.",
            issue={
                "operation_handle": None,
                "parameter_path": "operation_handle",
                "received": None,
                "received_origin": "HOST_CONTRACT",
                "code": "report_operation_identity_conflict",
                "parameter_owner": "HOST_IDENTITY",
                "disposition": "HOST_FAILURE",
            },
        )
    actual: dict[str, object] = {}
    for invocation in proposal.invocations:
        handle = invocation.operation_handle
        if handle in actual:
            return _sparse_report_failure(
                "operation_handle_duplicate",
                "The report batch repeats an operation handle.",
                issue={
                    "operation_handle": _safe_operation_handle(handle),
                    "parameter_path": "operation_handle",
                    "received": handle,
                    "received_origin": "MODEL_OUTPUT",
                    "code": "operation_handle_duplicate",
                    "parameter_owner": "MODEL_OUTPUT",
                    "disposition": "FAIL_CLOSED",
                },
            )
        if handle not in expected:
            return _sparse_report_failure(
                "operation_handle_unauthorized",
                "The report batch includes an operation outside the host contract.",
                issue={
                    "operation_handle": _safe_operation_handle(handle),
                    "parameter_path": "operation_handle",
                    "received": handle,
                    "received_origin": "MODEL_OUTPUT",
                    "code": "operation_handle_unauthorized",
                    "parameter_owner": "MODEL_OUTPUT",
                    "disposition": "FAIL_CLOSED",
                },
            )
        actual[handle] = invocation

    issues = [
        {
            "operation_handle": _safe_operation_handle(handle),
            "parameter_path": "arguments",
            "received": invocation.arguments.model_dump(mode="json", exclude_unset=True),
            "message": "Compiler-owned report values must not be repeated by the worker.",
            "received_origin": "MODEL_OUTPUT",
            "code": "operation_parameter_not_authorized",
            "parameter_owner": "COMPILER_ESTABLISHED_FACT",
            "disposition": "CORRECT_INVOCATION",
        }
        for handle, invocation in actual.items()
        if invocation.arguments.model_fields_set
    ]
    issues.extend(
        {
            "operation_handle": _safe_operation_handle(handle),
            "parameter_path": "invocation",
            "received": None,
            "message": "One host-authorized report assignment is missing.",
            "received_origin": "MODEL_OUTPUT",
            "code": "operation_invocation_missing",
            "parameter_owner": "COMPILER_ESTABLISHED_FACT",
            "disposition": "CORRECT_INVOCATION",
        }
        for handle in sorted(set(expected) - set(actual))
    )
    correction_used = False
    if issues:
        handles = tuple(dict.fromkeys(str(item["operation_handle"]) for item in issues))
        descriptors = {
            str(item["operation_handle"]): item
            for item in payload.get("operation_descriptors", ())
            if isinstance(item, Mapping)
        }
        if any(handle not in descriptors for handle in handles):
            return _sparse_report_failure_from_issue(
                issues[0],
                code="operation_descriptor_inconsistent",
                message="Host report descriptor set does not cover a correctable operation.",
            )
        correction_payload = {
            "authoritative_request": authoritative_request,
            "snapshot_id": operation_contract.snapshot_id,
            "operation_descriptors": [descriptors[handle] for handle in handles],
            "operation_issues": issues,
        }
        try:
            corrected = await backend.generate_structured(
                StructuredGenerationRequest(
                    system_prompt=(
                        "Correct only the listed report operation handles. Return exactly those "
                        "handles with empty arguments. The compiler owns every report value."
                    ),
                    user_prompt=_json_payload(correction_payload),
                    wire_schema=sparse_invocation_wire_schema(
                        correction_payload["operation_descriptors"]
                    ),
                    timeout_seconds=timeout_seconds,
                    temperature=temperature,
                    max_output_tokens=max_output_tokens,
                ),
                response_model=SparseOperationBatchResponse,
            )
        except ProviderRequestError:
            raise
        except ValidationError:
            return _sparse_report_failure_from_issue(
                issues[0],
                code="structured_schema_validation_failure",
                message="Localized report correction did not match its schema.",
                correction="FAIL",
            )
        correction = SparseOperationBatchResponse.model_validate(corrected.value)
        if correction.outcome != "invoke":
            return _sparse_report_failure_from_issue(
                issues[0],
                code="operation_correction_outcome_invalid",
                message="Localized report correction did not return invocations.",
                correction="FAIL",
            )
        corrected_values: dict[str, object] = {}
        for invocation in correction.invocations:
            handle = invocation.operation_handle
            if handle not in handles or handle in corrected_values:
                return _sparse_report_failure(
                    "operation_correction_scope_violation",
                    "Localized report correction changed or duplicated an operation handle.",
                    issue={
                        "operation_handle": _safe_operation_handle(handle),
                        "parameter_path": "operation_handle",
                        "received": handle,
                        "received_origin": "MODEL_OUTPUT",
                        "code": "operation_correction_scope_violation",
                        "parameter_owner": "MODEL_OUTPUT",
                        "disposition": "FAIL_CLOSED",
                    },
                    correction="FAIL",
                )
            if invocation.arguments.model_fields_set:
                return _sparse_report_failure(
                    "operation_correction_parameter_violation",
                    "Localized report correction supplied an unauthorized parameter.",
                    issue={
                        "operation_handle": _safe_operation_handle(handle),
                        "parameter_path": "arguments",
                        "received": invocation.arguments.model_dump(
                            mode="json", exclude_unset=True
                        ),
                        "received_origin": "MODEL_OUTPUT",
                        "code": "operation_correction_parameter_violation",
                        "parameter_owner": "COMPILER_ESTABLISHED_FACT",
                        "disposition": "FAIL_CLOSED",
                    },
                    correction="FAIL",
                )
            corrected_values[handle] = invocation
        if set(corrected_values) != set(handles):
            return _sparse_report_failure_from_issue(
                issues[0],
                code="operation_correction_incomplete",
                message="Localized report correction omitted a required handle.",
                correction="FAIL",
            )
        actual.update(corrected_values)
        correction_used = True

    if set(actual) != set(expected):
        return _sparse_report_failure(
            "report_operation_coverage_incomplete",
            "Report invocation set does not cover every compiled operation.",
            issue={
                "operation_handle": None,
                "parameter_path": "invocations",
                "received": sorted(actual),
                "received_origin": "MODEL_OUTPUT",
                "code": "report_operation_coverage_incomplete",
                "parameter_owner": "COMPILER_ESTABLISHED_FACT",
                "disposition": "FAIL_CLOSED",
            },
            correction="PASS" if correction_used else "NOT_REACHED",
        )

    if report_context.model_copy(update={"metadata_bindings": None}) != inspect_report_context(
        document, report_context.snapshot_id
    ):
        return _sparse_report_failure(
            "report_operation_snapshot_stale",
            "Report document snapshot changed before materialization.",
            issue={
                "operation_handle": None,
                "parameter_path": "snapshot_id",
                "received": report_context.snapshot_id,
                "received_origin": "HOST_CONTRACT",
                "code": "report_operation_snapshot_stale",
                "parameter_owner": "HOST_IDENTITY",
                "disposition": "INVALIDATE_CONTEXT",
            },
            correction="PASS" if correction_used else "NOT_REACHED",
        )
    try:
        # The existing compiled-requirement applier creates the complete typed
        # response. model_construct is only the empty internal accumulator.
        response = ReportSemanticResponse.model_construct()
        response = _apply_compiled_report_requirements(
            response, report_context, task.obligations, metadata
        )
        validate_report_obligations(response, task.obligations)
        _validate_report_operation_contract(response, operation_contract)
        intent = _lower_report(response, report_context)
    except (ValidationError, ValueError):
        return _sparse_report_failure(
            "report_host_materialization_failure",
            "Compiler-owned report operations failed existing report validation.",
            issue={
                "operation_handle": None,
                "parameter_path": "compiled_report",
                "received": None,
                "received_origin": "HOST_CONTRACT",
                "code": "report_host_materialization_failure",
                "parameter_owner": "HOST_CONTRACT",
                "disposition": "HOST_FAILURE",
            },
            correction="PASS" if correction_used else "NOT_REACHED",
        )
    return CanonicalWorkerResult(
        success=True,
        intent_fragment=intent,
        diagnostics=(),
        metrics=SemanticMetrics(),
        stage_evidence=SemanticStageEvidence(
            provider_wire="PASS",
            python_validation="PASS",
            worker_obligation="PASS",
            semantic_lowering="PASS",
            correction="PASS" if correction_used else "NOT_REACHED",
        ),
    )


def _sparse_report_failure(
    code: str,
    message: str,
    *,
    issue: Mapping[str, object],
    correction: str = "NOT_REACHED",
) -> CanonicalWorkerResult:
    """Return report invocation diagnostics through the established result type."""
    safe_issue = {
        "operation_handle": _safe_operation_handle(issue.get("operation_handle")),
        "parameter_path": _safe_diagnostic_value(issue.get("parameter_path")),
        "received": _safe_diagnostic_value(issue.get("received")),
        "received_origin": _safe_diagnostic_value(issue.get("received_origin")),
        "code": _safe_diagnostic_value(issue.get("code")),
        "parameter_owner": _safe_diagnostic_value(issue.get("parameter_owner")),
        "disposition": _safe_diagnostic_value(issue.get("disposition")),
    }
    for key in ("message", "constraint", "admissible"):
        if key in issue:
            safe_issue[key] = _safe_diagnostic_value(issue[key])
    return CanonicalWorkerResult(
        success=False,
        intent_fragment=None,
        diagnostics=(
            SemanticDiagnostic(
                stage="semantic_worker",
                code=code,
                message=message,
                remediation_hint="Correct only the affected report invocation or stop.",
                operation_issue=safe_issue,
            ),
        ),
        metrics=SemanticMetrics(),
        stage_evidence=SemanticStageEvidence(
            provider_wire="PASS",
            python_validation="PASS",
            worker_obligation="FAIL",
            correction=correction,
        ),
    )


def _sparse_report_failure_from_issue(
    issue: Mapping[str, object],
    *,
    code: str | None = None,
    message: str | None = None,
    correction: str = "NOT_REACHED",
) -> CanonicalWorkerResult:
    """Retain one structured report operation issue without raw provider data."""
    return _sparse_report_failure(
        code or str(issue["code"]),
        message or "A sparse report operation did not satisfy its contract.",
        issue=issue,
        correction=correction,
    )


def _lower_report(
    response: ReportSemanticResponse,
    context: ReportContext,
) -> AuthoringDocumentIntent:
    """Lower report values after checking host-approved slot ownership."""
    allowed = {slot.slot_id: slot for slot in context.header_slots}
    general_ids = set(context.general_slot_ids)
    service_title_ids = set(context.service_title_slot_ids)
    detail_ids = set(context.detail_slot_ids)
    if not (general_ids or service_title_ids or detail_ids):
        general_ids = {
            slot.slot_id for slot in context.header_slots if slot.slot_id.startswith("general.")
        }
        service_title_ids = {
            slot.slot_id
            for slot in context.header_slots
            if slot.slot_id.startswith("service_title")
        }
        detail_ids = {
            slot.slot_id for slot in context.header_slots if slot.slot_id.startswith("detail.")
        }
    assignments: set[str] = set()
    fields: list[AuthoringHeaderFieldIntent] = []
    for values, prefix in (
        (response.general_fields, "general."),
        (response.detail_fields, "detail."),
    ):
        for value in values:
            slot_ids = general_ids if prefix == "general." else detail_ids
            if value.slot_id not in slot_ids or value.slot_id not in allowed:
                raise ValueError("Report selected an invalid host-approved slot.")
            if value.slot_id in assignments:
                raise ValueError("Report assigned one slot more than once.")
            assignments.add(value.slot_id)
            slot = allowed[value.slot_id]
            report_value = {
                "value": str(value.value),
                "provenance": "user",
                "availability": "available",
            }
            if value.unit is not None:
                report_value["unit"] = value.unit
            field_values: dict[str, object] = {
                "slot_id": value.slot_id,
                "value": AuthoringReportValueIntent(**report_value),
            }
            if slot.key is not None:
                field_values["key"] = slot.key
            if slot.label is not None:
                field_values["label"] = slot.label
            fields.append(AuthoringHeaderFieldIntent(**field_values))
    service_titles: list[AuthoringServiceTitleIntent] = []
    for value in response.service_titles:
        if value.slot_id not in service_title_ids or value.slot_id not in allowed:
            raise ValueError("Report selected an invalid service-title slot.")
        if value.slot_id in assignments:
            raise ValueError("Report assigned one slot more than once.")
        assignments.add(value.slot_id)
        report_value = {
            "value": str(value.value),
            "provenance": "user",
            "availability": "available",
        }
        if value.unit is not None:
            report_value["unit"] = value.unit
        service_titles.append(
            AuthoringServiceTitleIntent(
                slot_id=value.slot_id,
                value=AuthoringReportValueIntent(**report_value),
            )
        )
    header = None
    if fields or service_titles:
        header_values: dict[str, object] = {}
        general_fields = [item for item in fields if item.slot_id in general_ids]
        detail_fields = [item for item in fields if item.slot_id in detail_ids]
        if general_fields:
            header_values["general_fields"] = general_fields
        if detail_fields:
            header_values["detail_fields"] = detail_fields
        if service_titles:
            header_values["service_titles"] = service_titles
        header = AuthoringHeaderIntent(**header_values)
    remarks: list[AuthoringRemarkIntent] = []
    for index, item in enumerate(response.remarks):
        remark_values: dict[str, object] = {
            "remark_id": f"semantic-remark-{index + 1}",
            "alignment": item.alignment,
        }
        if item.title is not None:
            remark_values["title"] = item.title
        if item.text is not None:
            remark_values["text"] = item.text
        else:
            remark_values["lines"] = list(item.lines)
        remarks.append(AuthoringRemarkIntent(**remark_values))
    values: dict[str, object] = {}
    for name, value in (("title", response.title), ("subtitle", response.subtitle)):
        if value is not None:
            values[name] = value
    if header is not None:
        values["header"] = header
    if remarks:
        values["remarks"] = remarks
    page_values: dict[str, object] = {}
    if response.page_size is not None:
        page_values["size"] = response.page_size
    if response.page_orientation is not None:
        page_values["orientation"] = response.page_orientation
    if page_values:
        values["page"] = AuthoringPageIntent(**page_values)
    depth_values: dict[str, object] = {}
    if response.depth_unit is not None:
        depth_values["unit"] = response.depth_unit
    if response.depth_scale is not None:
        depth_values["scale"] = response.depth_scale
    if depth_values:
        values["depth"] = AuthoringDepthIntent(**depth_values)
    if response.tail_enabled is not None:
        values["tail"] = AuthoringTailIntent(enabled=response.tail_enabled)
    return AuthoringDocumentIntent(**values)


def _validate_report_operation_contract(
    response: ReportSemanticResponse,
    contract: ReportOperationContract,
) -> None:
    """Require an exact effect set and verify every contracted target/value."""

    def effect_for_target(target: str) -> tuple[str, str]:
        if target.startswith("general."):
            return "general_fields", target.removeprefix("general.")
        if target.startswith("detail."):
            return "detail_fields", target.removeprefix("detail.")
        if target.startswith("service_title."):
            return "service_titles", target.removeprefix("service_title.")
        if target.startswith("remark."):
            index_text = target.rsplit(".", maxsplit=1)[-1]
            try:
                index = int(index_text)
            except ValueError as error:
                raise ValueError("Report operation has an invalid remark target.") from error
            if index < 1:
                raise ValueError("Report operation has an invalid remark target.")
            return "remarks", str(index - 1)
        if target.startswith("report."):
            return "report", target.removeprefix("report.")
        raise ValueError("Report operation target is not a supported report slot.")

    authorized_effects = {
        effect_for_target(entry.target) for entry in contract.entries if entry.field != "NO_OP"
    }
    actual_effects = {
        ("report", name)
        for name in (
            "title",
            "subtitle",
            "page_size",
            "page_orientation",
            "depth_unit",
            "depth_scale",
            "tail_enabled",
        )
        if getattr(response, name) is not None
    }
    actual_effects.update(("general_fields", item.slot_id) for item in response.general_fields)
    actual_effects.update(("service_titles", item.slot_id) for item in response.service_titles)
    actual_effects.update(("detail_fields", item.slot_id) for item in response.detail_fields)
    actual_effects.update(("remarks", str(index)) for index, _item in enumerate(response.remarks))
    if actual_effects - authorized_effects:
        raise ValueError("Report response contains an unauthorized effect.")

    ranks: dict[str, int] = {}
    for entry in contract.entries:
        if entry.field == "NO_OP":
            continue
        target = entry.target
        actual: object | None
        if target.startswith("general."):
            slot_id = target.removeprefix("general.")
            actual = next(
                (item.value for item in response.general_fields if item.slot_id == slot_id), None
            )
        elif target.startswith("detail."):
            slot_id = target.removeprefix("detail.")
            actual = next(
                (item.value for item in response.detail_fields if item.slot_id == slot_id), None
            )
        elif target.startswith("service_title."):
            slot_id = target.removeprefix("service_title.")
            if entry.order_index is not None:
                ranks[entry.operation_ref] = entry.order_index
            actual = next(
                (item.value for item in response.service_titles if item.slot_id == slot_id), None
            )
        elif target.startswith("remark."):
            try:
                index = int(target.rsplit(".", maxsplit=1)[-1]) - 1
            except ValueError as error:
                raise ValueError("Report operation has an invalid remark target.") from error
            if entry.order_index is not None:
                ranks[entry.operation_ref] = entry.order_index
            actual = response.remarks[index] if 0 <= index < len(response.remarks) else None
            if actual is not None:
                expected = json.loads(str(entry.value))
                if (
                    actual.title != expected.get("title")
                    or actual.text != expected.get("text")
                    or actual.lines
                    or actual.alignment != "left"
                ):
                    raise ValueError("Report operation remark differs from its request contract.")
                continue
        elif target.startswith("report."):
            field_name = target.removeprefix("report.")
            if field_name not in ReportSemanticResponse.model_fields:
                raise ValueError("Report operation references an unsupported report field.")
            actual = getattr(response, field_name)
        else:
            raise ValueError("Report operation target is not a supported report slot.")

        if actual is None or str(actual) != str(entry.value):
            raise ValueError("Report operation value is absent or differs from its contract.")

    response_slots = (
        *response.general_fields,
        *response.service_titles,
        *response.detail_fields,
    )
    if any(item.unit is not None for item in response_slots):
        raise ValueError("Report response contains an unauthorized unit mutation.")

    for item_ref, relation, anchor_ref in contract.ordering_constraints:
        if item_ref not in ranks or anchor_ref not in ranks:
            raise ValueError("Report operation order cannot be grounded to ordered targets.")
        item_rank = ranks[item_ref]
        anchor_rank = ranks[anchor_ref]
        if (relation == "before" and item_rank >= anchor_rank) or (
            relation == "after" and item_rank <= anchor_rank
        ):
            raise ValueError("Report operation order differs from its contract.")


def _normalize_report_slot_groups(
    response: ReportSemanticResponse,
    context: ReportContext,
    *,
    authoritative_request: str = "",
    task_requirements: tuple[str, ...] = (),
) -> ReportSemanticResponse:
    """Route model aliases and explicit request values to host-owned slots."""
    response = _apply_explicit_report_request(
        response,
        context,
        authoritative_request=authoritative_request,
        task_requirements=task_requirements,
    )
    slots = {slot.slot_id: slot for slot in context.header_slots}
    general_ids = set(context.general_slot_ids)
    service_title_ids = set(context.service_title_slot_ids)
    detail_ids = set(context.detail_slot_ids)
    detail_aliases: dict[str, list[str]] = {}
    for slot_id in context.detail_slot_ids:
        slot = slots.get(slot_id)
        if slot is None:
            continue
        for alias in (slot.key, slot.label):
            if alias:
                normalized = _slot_alias(alias)
                detail_aliases.setdefault(normalized, []).append(slot_id)

    general_fields: list[ReportSlotValue] = []
    detail_fields = list(response.detail_fields)
    explicit_detail_values = {value.slot_id: value for value in detail_fields}
    for value in response.general_fields:
        if value.slot_id in general_ids:
            general_fields.append(value)
            continue
        detail_slot_id = _detail_slot_alias(value.slot_id, detail_aliases, detail_ids)
        if detail_slot_id is None:
            if value.slot_id not in service_title_ids:
                raise _ReportCorrectionRequired(f"Unknown general report slot {value.slot_id!r}.")
            general_fields.append(value)
            continue
        existing_detail = explicit_detail_values.get(detail_slot_id)
        if existing_detail is not None:
            if existing_detail.value != value.value or existing_detail.unit != value.unit:
                raise ValueError("Report assigned conflicting values to one detail slot.")
            continue
        detail_fields.append(value.model_copy(update={"slot_id": detail_slot_id}))
        explicit_detail_values[detail_slot_id] = value
    return response.model_copy(
        update={
            "general_fields": tuple(general_fields),
            "detail_fields": tuple(detail_fields),
        }
    )


def _apply_compiled_report_requirements(
    response: ReportSemanticResponse,
    context: ReportContext,
    obligations: tuple[RequestObligation, ...],
    metadata: tuple[ReportMetadataBinding, ...],
) -> ReportSemanticResponse:
    """Apply host-compiled report values without reparsing request or planner prose."""
    updates: dict[str, object] = {}
    if metadata:
        allowed_general = {item.slot_id for item in metadata if item.group == "general"}
        allowed_detail = {item.slot_id for item in metadata if item.group == "detail"}
        if any(
            item.slot_id not in allowed_general
            and item.slot_id not in context.service_title_slot_ids
            for item in response.general_fields
        ) or any(item.slot_id not in allowed_detail for item in response.detail_fields):
            raise ValueError(
                "Report worker proposed a metadata destination outside its host binding."
            )
        general: dict[str, ReportSlotValue] = {}
        detail: dict[str, ReportSlotValue] = {}
        for item in metadata:
            assert item.slot_id is not None
            target = general if item.group == "general" else detail
            target[item.slot_id] = ReportSlotValue(slot_id=item.slot_id, value=str(item.fact.value))
        updates["general_fields"] = (
            *general.values(),
            *(
                item
                for item in response.general_fields
                if item.slot_id in context.service_title_slot_ids
            ),
        )
        updates["detail_fields"] = tuple(detail.values())

    service_items = sorted(
        (
            item
            for item in obligations
            if item.owner_kind is OwnerKind.REPORT
            and item.field == "service_title"
            and item.state is ObligationState.SET
        ),
        key=lambda item: int((item.slot_key or "").rsplit(".", maxsplit=1)[-1]),
    )
    if service_items:
        if len(service_items) != len(context.service_title_slot_ids):
            raise ValueError("Compiled service-title count does not match inspected slots.")
        updates["service_titles"] = tuple(
            ReportSlotValue(slot_id=slot_id, value=str(item.value))
            for slot_id, item in zip(context.service_title_slot_ids, service_items, strict=True)
        )

    remark_items = sorted(
        (
            item
            for item in obligations
            if item.owner_kind is OwnerKind.REPORT
            and item.field == "remark"
            and item.state is ObligationState.SET
        ),
        key=lambda item: item.slot_key or "",
    )
    if remark_items:
        remarks: list[ReportRemark] = []
        for index, item in enumerate(remark_items, start=1):
            value = json.loads(str(item.value))
            remarks.append(
                ReportRemark(
                    semantic_id=f"request-remark-{index}",
                    title=value["title"],
                    text=value["text"],
                )
            )
        updates["remarks"] = tuple(remarks)

    tail_items = [
        item
        for item in obligations
        if item.owner_kind is OwnerKind.REPORT and item.field == "tail_enabled"
    ]
    if tail_items:
        updates["tail_enabled"] = tail_items[-1].value is True

    page_allowed = any(
        item.field == "page_presentation_allowed" and item.value is True for item in obligations
    )
    depth_allowed = any(
        item.field == "depth_presentation_allowed" and item.value is True for item in obligations
    )
    if not page_allowed:
        updates["page_size"] = None
        updates["page_orientation"] = None
    if not depth_allowed:
        updates["depth_unit"] = None
        updates["depth_scale"] = None
    return response.model_copy(update=updates) if updates else response


def _apply_explicit_report_request(
    response: ReportSemanticResponse,
    context: ReportContext,
    *,
    authoritative_request: str,
    task_requirements: tuple[str, ...],
) -> ReportSemanticResponse:
    """Prefer explicit report clauses over ambiguous model slot synonyms."""
    response = _preserve_unrequested_report_depth(response, authoritative_request)
    response = _preserve_unrequested_report_presentation(response, authoritative_request)
    services: str | None = None
    remark_parts: list[str] = []
    if task_requirements:
        _, services, requirement_remarks = _report_requirement_fragments(task_requirements)
        remark_parts.extend(requirement_remarks)
    _, request_services, request_remarks = _generic_report_request_fragments(authoritative_request)
    if services is None:
        services = request_services
    if request_remarks:
        remark_parts = list(request_remarks)
    remarks = "\n".join(f"{index}. {value}" for index, value in enumerate(remark_parts, 1)) or None
    tail_requested = _explicit_tail_requested(authoritative_request)
    if services is None and remarks is None and not tail_requested:
        return response

    service_titles = _explicit_service_titles(services, context.service_title_slot_ids)
    parsed_remarks = _explicit_remarks(remarks)
    updates: dict[str, object] = {}
    if service_titles:
        updates["service_titles"] = service_titles
    if parsed_remarks:
        updates["remarks"] = parsed_remarks
    if tail_requested:
        updates["tail_enabled"] = True
    return response.model_copy(update=updates) if updates else response


def _preserve_unrequested_report_depth(
    response: ReportSemanticResponse,
    authoritative_request: str,
) -> ReportSemanticResponse:
    """Ignore model depth mutations unless the request names report depth settings."""
    if re.search(
        r"\bdepth\s+(?:axis|scale|unit)\b|\bscale\s+ratio\b",
        authoritative_request,
        flags=re.IGNORECASE,
    ):
        return response
    if response.depth_unit is None and response.depth_scale is None:
        return response
    return response.model_copy(update={"depth_unit": None, "depth_scale": None})


def _preserve_unrequested_report_presentation(
    response: ReportSemanticResponse,
    authoritative_request: str,
) -> ReportSemanticResponse:
    """Ignore model page mutations unless page presentation is explicitly requested."""
    if re.search(
        r"\b(?:page|paper)\s+(?:size|orientation)\b|\b(?:a4|portrait|landscape)\b",
        authoritative_request,
        flags=re.IGNORECASE,
    ):
        return response
    if response.page_size is None and response.page_orientation is None:
        return response
    return response.model_copy(update={"page_size": None, "page_orientation": None})


def _report_requirement_fragments(
    requirements: tuple[str, ...],
) -> tuple[tuple[str, ...], str | None, tuple[str, ...]]:
    """Extract normalized report labels from planner-owned requirements."""
    metadata: list[str] = []
    services: str | None = None
    remarks: list[str] = []
    for requirement in requirements:
        if "\n" in requirement:
            continue
        label, separator, value = requirement.partition(":")
        normalized_label = _slot_alias(label)
        if separator and normalized_label in {"servicetitles", "servicetitle"}:
            services = value.strip()
        elif separator and re.fullmatch(r"remark\d+", normalized_label):
            remarks.append(value.strip())
        else:
            metadata.append(requirement.strip())
    return (
        tuple(item for item in metadata if item),
        services,
        tuple(item for item in remarks if item),
    )


def _generic_report_request_fragments(
    request: str,
) -> tuple[tuple[str, ...], str | None, tuple[str, ...]]:
    """Read generic labeled fragments and bounded report prose blocks."""
    if not request:
        return (), None, ()
    metadata: list[str] = []
    services: str | None = None
    remarks: list[str] = []
    structured_spans: list[tuple[int, int]] = []

    def capture(pattern: str) -> list[str]:
        matches = list(re.finditer(pattern, request, flags=re.IGNORECASE | re.DOTALL))
        for match in matches:
            structured_spans.append(match.span())
        return [re.sub(r"\s+", " ", match.group("body")).strip() for match in matches]

    metadata.extend(
        capture(
            r"\bSet\s+the\s+report\s+metadata\s+to\s*:\s*"
            r"(?P<body>.*?)(?=\n\s*\n|\n\s*(?:Include|For each|On)\b|\Z)"
        )
    )
    service_values = capture(
        r"\bUse\s+these\s+service\s+titles\s*,?\s*in\s+order\s*:\s*"
        r"(?P<body>.*?)(?=\n\s*\n|\n\s*(?:Set|Include|For each|On)\b|\Z)"
    )
    if service_values:
        services = service_values[-1]
    for remark_block in capture(
        r"\bInclude\s+(?:three|the)\s+remarks?\s*:\s*"
        r"(?P<body>.*?)(?=\n\s*\n|\n\s*(?:For each|On)\b|\Z)"
    ):
        numbered = re.findall(
            r"(?:^|\s)\d+\.\s*(.*?)(?=\s+\d+\.\s|\Z)",
            remark_block,
            flags=re.DOTALL,
        )
        remarks.extend(numbered or (remark_block,))

    residual = request
    for start, end in sorted(structured_spans, reverse=True):
        residual = residual[:start] + "\n" + residual[end:]
    for fragment in re.split(r"[;\n]", residual):
        fragment = fragment.strip()
        if not fragment:
            continue
        label, separator, value = fragment.partition(":")
        if not separator:
            continue
        normalized_label = _slot_alias(label)
        value = value.strip()
        if normalized_label in {"servicetitles", "servicetitle"}:
            services = value
        elif re.fullmatch(r"remark\d+", normalized_label):
            remarks.append(value)
        elif re.fullmatch(r"[a-z][a-z _-]*", normalized_label):
            metadata.append(f"{label.strip()}: {value}")
    return tuple(metadata), services, tuple(remarks)


def _explicit_service_titles(
    services: str | None,
    slot_ids: tuple[str, ...],
) -> tuple[ReportSlotValue, ...]:
    """Map quoted service titles to the stable host-owned title slots."""
    if services is None:
        return ()
    titles = tuple(re.findall(r'"([^"]+)"', services))
    if not titles:
        titles = tuple(item.strip() for item in services.split(",") if item.strip())
    return tuple(
        ReportSlotValue(slot_id=slot_id, value=value)
        for slot_id, value in zip(slot_ids, titles, strict=False)
    )


def _explicit_remarks(remarks: str | None) -> tuple[ReportRemark, ...]:
    """Preserve numbered request remarks as bounded canonical remark values."""
    if remarks is None:
        return ()
    pattern = re.compile(
        r"(?:^|\s)\d+\.\s*(?P<title>[^—\n]+?)\s+—\s*"
        r"(?P<text>.*?)(?=\s+\d+\.\s|\Z)",
        flags=re.IGNORECASE | re.DOTALL,
    )
    matches = list(pattern.finditer(remarks))
    if not matches:
        matches = list(
            re.finditer(
                r"^\s*Remark\s+\d+\s*:\s*(?P<title>[^—\n]+?)\s+—\s*(?P<text>.*)$",
                remarks,
                flags=re.IGNORECASE | re.MULTILINE,
            )
        )
    parsed: list[ReportRemark] = []
    for index, match in enumerate(matches, start=1):
        title = " ".join(match.group("title").split())
        text = match.group("text").strip()
        if text:
            parsed.append(
                ReportRemark(
                    semantic_id=f"request-remark-{index}",
                    title=title,
                    text=text,
                )
            )
    return tuple(parsed)


def _explicit_tail_requested(request: str) -> bool:
    """Recognize an affirmative request to preserve the existing report tail."""
    flat = " ".join(request.split())
    if re.search(r"\b(?:without|exclude|omit|disable)\b[^.]*\btail\b", flat, re.I):
        return False
    return bool(
        re.search(
            r"\b(?:limit\s+the\s+report\s+to|include|retain|keep|preserve)\b"
            r"[^.]*\btail\b",
            flat,
            re.I,
        )
    )


def _detail_slot_alias(
    slot_id: str,
    aliases: dict[str, list[str]],
    detail_ids: set[str],
) -> str | None:
    """Resolve one unambiguous model alias to a host-owned detail slot."""
    if slot_id in detail_ids:
        return slot_id
    if not slot_id.startswith("general."):
        return None
    requested = _slot_alias(slot_id.removeprefix("general."))
    exact = aliases.get(requested, [])
    if len(exact) == 1:
        return exact[0]
    candidates = {
        detail_id
        for alias, detail_ids_for_alias in aliases.items()
        if requested in alias or alias in requested
        for detail_id in detail_ids_for_alias
    }
    if not candidates:
        requested_tokens = set(re.findall(r"[a-z0-9]+", requested))
        candidates = {
            detail_id
            for alias, detail_ids_for_alias in aliases.items()
            if requested_tokens.intersection(re.findall(r"[a-z0-9]+", alias))
            for detail_id in detail_ids_for_alias
        }
    return next(iter(candidates)) if len(candidates) == 1 else None


def _slot_alias(value: str) -> str:
    """Normalize a bounded slot key or label for deterministic alias matching."""
    return "".join(character for character in value.casefold() if character.isalnum())


def _report_slots(
    context: ReportContext,
    slot_ids: tuple[str, ...],
) -> list[dict[str, str]]:
    """Project grouped slot identities with labels but no current values."""
    slots = {slot.slot_id: slot for slot in context.header_slots}
    return [
        {
            "slot_id": slot_id,
            "key": slots[slot_id].key or "",
            "label": slots[slot_id].label or "",
        }
        for slot_id in slot_ids
        if slot_id in slots
    ]


def _section_context(context: ResolvedSectionContext) -> dict[str, object]:
    """Expose bounded source facts and request-local existing-curve handles."""
    return {
        "target": {"kind": "existing" if context.section_id else "new"},
        "sources": [
            {
                "candidate_id": source.candidate_id,
                "channels": [
                    {"mnemonic": channel.mnemonic, "kind": channel.kind, "unit": channel.unit}
                    for channel in source.channels
                ],
            }
            for source in context.sources
        ],
        "existing_curves": [
            {
                "handle": f"curve-{index}",
                "track_title": curve.track_title,
                "track_kind": curve.track_kind,
                "channel": curve.channel,
                "label": curve.label,
                "scale_kind": curve.scale_kind,
                "scale_minimum": curve.scale_minimum,
                "scale_maximum": curve.scale_maximum,
                "reverse": curve.reverse,
            }
            for index, curve in enumerate(context.existing_curves, start=1)
        ],
    }


def _failure(code: str, message: str) -> CanonicalWorkerResult:
    """Create bounded sanitized semantic failure evidence."""
    return CanonicalWorkerResult(
        success=False,
        intent_fragment=None,
        diagnostics=(
            SemanticDiagnostic(
                stage="semantic_worker",
                code=code,
                message=message,
                remediation_hint="Return one valid canonical semantic action.",
            ),
        ),
        metrics=SemanticMetrics(),
    )


def _json_payload(value: object) -> str:
    """Serialize provider input without paths or generated payload retention."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


__all__ = [
    "CanonicalReportWorker",
    "CanonicalWorkerResult",
    "ReportRemark",
    "ReportSemanticResponse",
    "ReportSlotValue",
    "SectionSemanticActionResponse",
]
