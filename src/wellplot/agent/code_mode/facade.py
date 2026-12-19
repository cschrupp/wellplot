"""Internal async host facade for the Code Mode v2 compile graph."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Literal

from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ...model.authoring import AuthoringDocumentSpec
from ...model.intent import AuthoringDocumentIntent
from ...semantic_catalog import SemanticCatalogTrustError, SemanticPublicationContract
from ..providers.base import (
    ProviderFailureCategory,
    ProviderRequestError,
    StructuredGenerationRequest,
    StructuredGenerationResult,
)
from ..providers.response_diagnostics import (
    ProviderResponseFailureReason,
    StructuredResponseProviderError,
)
from ..semantic_runtime import SemanticDiagnostic, SemanticMetrics, SemanticStageEvidence
from .capability_safety import (
    CapabilitySafetyEvidence,
    CapabilitySafetyFailure,
)
from .enrichment import (
    EnrichedSemanticContext,
    EnrichmentWarning,
    SemanticEnrichmentError,
    SourceCandidate,
)
from .obligations import RequestCompilationResult, RequestObligation, ScopeBindingResult
from .planner import CompilationMode, PlannerHostRejection, PlannerSemanticFailure, SemanticPlan
from .report_boundary_safety import (
    ReportBoundarySafetyEvidence,
    ReportBoundarySafetyFailure,
)
from .section_leaf_safety import (
    SectionLeafSafetyEvidence,
    SectionLeafSafetyFailure,
)
from .state import (
    CodeModeGraphState,
    ConditionalOmissionEvidence,
    SemanticReleaseCustody,
    WorkerOutcome,
)
from .worker_contracts import SectionWorkContractError
from .workflow import CodeModeGraphDependencies, build_compile_graph


class _CompileModel(BaseModel):
    """Strict immutable configuration for the internal compile result."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class CompileDiagnosticSeverity(StrEnum):
    """Severity for graph-level compile diagnostics."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class CompileDiagnostic(_CompileModel):
    """Safe graph-level diagnostic independent of program-kernel semantics."""

    stage: str = Field(min_length=1)
    code: str = Field(min_length=1)
    message: str = Field(min_length=1)
    operation_issue: dict[str, object] | None = None
    physical_choices: tuple[dict[str, object], ...] = ()
    candidate_details: tuple[dict[str, object], ...] = ()
    severity: CompileDiagnosticSeverity = CompileDiagnosticSeverity.ERROR
    failure_owner: (
        Literal[
            "planner",
            "inspection",
            "worker_schema",
            "worker_semantics",
            "lowering",
            "reconciliation",
            "executor",
            "persistence",
            "provider",
            "host_safety",
        ]
        | None
    ) = None
    retryable: bool | None = None
    worker_kind: Literal["report", "section"] | None = None
    plan_order: int | None = Field(default=None, ge=0)


class CompileWorkerEvidence(_CompileModel):
    """Stable outward evidence for one dispatched worker."""

    kind: Literal["report", "section"]
    plan_order: int = Field(ge=0)
    success: bool
    diagnostics: tuple[CompileDiagnostic, ...] = ()
    metrics: SemanticMetrics = Field(default_factory=SemanticMetrics)
    stage_evidence: SemanticStageEvidence = Field(default_factory=SemanticStageEvidence)
    conditional_omissions: tuple[ConditionalOmissionEvidence, ...] = ()

    @model_validator(mode="before")
    @classmethod
    def normalize_compatible_metrics(cls, value: object) -> object:
        """Accept historical metric models without making them runtime dependencies."""
        if not isinstance(value, Mapping):
            return value
        metrics = value.get("metrics")
        model_dump = getattr(metrics, "model_dump", None)
        if isinstance(metrics, SemanticMetrics) or not callable(model_dump):
            return value
        normalized = dict(value)
        normalized["metrics"] = model_dump(mode="json")
        return normalized


class CompileMetrics(_CompileModel):
    """Aggregate measured work from completed Code Mode workers."""

    worker_count: int = Field(ge=0)
    successful_workers: int = Field(ge=0)
    failed_workers: int = Field(ge=0)
    total_program_chars: int = Field(ge=0)
    total_ast_nodes: int = Field(ge=0)
    total_statements: int = Field(ge=0)
    total_calls: int = Field(ge=0)
    total_repairs: int = Field(ge=0)
    total_loop_iterations: int = Field(ge=0)
    total_created_objects: int = Field(ge=0)
    max_nesting_depth: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_worker_counts(self) -> CompileMetrics:
        """Keep aggregate success and failure counts consistent."""
        if self.successful_workers + self.failed_workers != self.worker_count:
            raise ValueError("Compile worker counts must add up to worker_count.")
        return self


class CodeModeCompileResult(_CompileModel):
    """Stable host result for one internal v2 graph compilation."""

    success: bool
    merged_intent: AuthoringDocumentIntent | None = None
    diagnostics: tuple[CompileDiagnostic, ...] = ()
    workers: tuple[CompileWorkerEvidence, ...] = ()
    metrics: CompileMetrics
    obligations: tuple[RequestObligation, ...] = ()
    inspection_context: EnrichedSemanticContext | None = Field(default=None, exclude=True)
    requirement_compilation: RequestCompilationResult | None = Field(default=None, exclude=True)
    scope_binding: ScopeBindingResult | None = Field(default=None, exclude=True)
    semantic_publication_contract: SemanticPublicationContract | None = Field(
        default=None,
        exclude=True,
    )

    @model_validator(mode="after")
    def validate_result_evidence(self) -> CodeModeCompileResult:
        """Prevent success or partial intent from being inferred by callers."""
        if self.success:
            if self.merged_intent is None:
                raise ValueError("Successful compilation requires a merged intent.")
            if not self.workers or any(not worker.success for worker in self.workers):
                raise ValueError("Successful compilation requires all workers to succeed.")
        elif self.merged_intent is not None:
            raise ValueError("Failed compilation cannot expose a merged intent.")
        return self


@dataclass(frozen=True, slots=True)
class CodeModeCompileFacade:
    """Own graph construction, invocation, and stable result projection."""

    dependencies: CodeModeGraphDependencies
    result_callback: Callable[[CodeModeCompileResult], None] | None = None
    _graph: CompiledStateGraph = field(init=False, repr=False)

    def __post_init__(self) -> None:
        """Build one private graph owned by this internal facade."""
        object.__setattr__(self, "_graph", build_compile_graph(self.dependencies))

    async def generate_structured(
        self,
        request: StructuredGenerationRequest,
        *,
        response_model: type[BaseModel],
    ) -> StructuredGenerationResult[BaseModel]:
        """Generate through the same provider backend already bound to the planner."""
        return await self.dependencies.planner.backend.generate_structured(
            request,
            response_model=response_model,
        )

    async def compile(
        self,
        *,
        request: str,
        mode: CompilationMode,
        document: AuthoringDocumentSpec,
        source_candidates: Sequence[SourceCandidate],
        timeout_seconds: float,
        planner_temperature: float | None = 0.0,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        semantic_publication_contract: SemanticPublicationContract | None = None,
    ) -> CodeModeCompileResult:
        """Invoke the v2 graph natively from an async host."""
        state: CodeModeGraphState = {
            "request": request,
            "mode": mode,
            "document": document.model_dump(mode="json"),
            "source_candidates": [
                candidate.model_dump(mode="json") for candidate in source_candidates
            ],
            "timeout_seconds": timeout_seconds,
            "planner_temperature": planner_temperature,
            "temperature": temperature,
            "max_output_tokens": max_output_tokens,
            "worker_outcomes": [],
            "diagnostics": [],
            "merged_intent": {},
        }
        custody = SemanticReleaseCustody(hashlib.sha256(request.encode("utf-8")).hexdigest())
        try:
            result = await self._graph.ainvoke(state, context=custody)
            projected_result = _project_graph_result(result, custody=custody)
            retained = projected_result.semantic_publication_contract
            if (
                semantic_publication_contract is not None
                and (retained is not None or semantic_publication_contract.expected_bindings)
                and retained != semantic_publication_contract
            ):
                raise SemanticCatalogTrustError("semantic_release_custody_mismatch")
        except SemanticCatalogTrustError as error:
            return self._observe_result(
                _failure_result(
                    (
                        CompileDiagnostic(
                            stage="semantic_publication",
                            code=error.code,
                            message="Original semantic release authority could not be retained.",
                        ),
                    )
                )
            )
        except ProviderRequestError as error:
            return self._observe_result(_failure_result((_provider_diagnostic(error),)))
        except PlannerSemanticFailure as error:
            return self._observe_result(_failure_result((_planner_diagnostic(error),)))
        except CapabilitySafetyFailure as error:
            return self._observe_result(
                _failure_result((_capability_safety_failure_diagnostic(error),))
            )
        except ReportBoundarySafetyFailure as error:
            return self._observe_result(
                _failure_result((_report_boundary_safety_failure_diagnostic(error),))
            )
        except SectionLeafSafetyFailure as error:
            return self._observe_result(
                _failure_result((_section_leaf_safety_failure_diagnostic(error),))
            )
        except SectionWorkContractError as error:
            return self._observe_result(
                _failure_result((_section_work_contract_failure_diagnostic(error),))
            )
        except SemanticEnrichmentError as error:
            return self._observe_result(_failure_result((_enrichment_diagnostic(error),)))
        projected = projected_result.model_copy(
            update={
                "semantic_publication_contract": (
                    retained if retained is not None else semantic_publication_contract
                )
            }
        )
        return self._observe_result(projected)

    def _observe_result(self, result: CodeModeCompileResult) -> CodeModeCompileResult:
        """Expose the same safe result to opt-in diagnostics, then return it unchanged."""
        if self.result_callback is not None:
            self.result_callback(result)
        return result


def _project_graph_result(
    state: dict[str, object],
    *,
    custody: SemanticReleaseCustody | None = None,
) -> CodeModeCompileResult:
    """Project validated graph state into the stable host-facing result."""
    plan = SemanticPlan.model_validate(state["plan"])
    enriched_context = EnrichedSemanticContext.model_validate(state["enriched_context"])
    semantic_payload = state.get("semantic_publication_contract")
    try:
        semantic_contract = (
            None
            if semantic_payload is None or semantic_payload == {}
            else SemanticPublicationContract.model_validate(semantic_payload)
        )
    except ValueError as error:
        raise SemanticCatalogTrustError("semantic_release_custody_mismatch") from error
    if custody is not None:
        request = state.get("request")
        semantic_contract = custody.restore(
            semantic_contract, request if isinstance(request, str) else ""
        )
    elif semantic_contract is not None:
        raise SemanticCatalogTrustError("semantic_original_release_missing")
    outcomes = tuple(
        WorkerOutcome.model_validate(json.loads(payload))
        for payload in state.get("worker_outcomes", [])
    )
    _validate_projected_work_units(outcomes, plan)
    omitted_requirement_ids = {
        requirement_id
        for outcome in outcomes
        for omission in outcome.conditional_omissions
        for requirement_id in omission.requirement_ids
    }
    known_requirement_ids = {item.requirement_id for item in plan.obligations}
    if not omitted_requirement_ids <= known_requirement_ids:
        raise ValueError("Conditional omission references an unknown request obligation.")
    remaining_obligations = tuple(
        item for item in plan.obligations if item.requirement_id not in omitted_requirement_ids
    )
    workers = tuple(
        _worker_evidence(outcome) for outcome in sorted(outcomes, key=lambda item: item.plan_order)
    )
    metrics = _aggregate_metrics(workers)
    diagnostics = _capability_safety_warning_diagnostics(state)
    diagnostics += _report_boundary_safety_warning_diagnostics(state)
    diagnostics += _section_leaf_safety_warning_diagnostics(state)
    diagnostics += tuple(
        _enrichment_warning_diagnostic(warning) for warning in enriched_context.warnings
    )
    diagnostics += tuple(diagnostic for worker in workers for diagnostic in worker.diagnostics)
    if any(not worker.success for worker in workers):
        return CodeModeCompileResult(
            success=False,
            diagnostics=diagnostics,
            workers=workers,
            metrics=metrics,
            obligations=remaining_obligations,
            inspection_context=enriched_context,
            semantic_publication_contract=semantic_contract,
        )

    merged_payload = state.get("merged_intent")
    has_verified_noop = bool(omitted_requirement_ids)
    if not isinstance(merged_payload, dict) or (not merged_payload and not has_verified_noop):
        raise ValueError("Successful Code Mode graph completed without merged intent.")
    merged_intent = AuthoringDocumentIntent.model_validate(merged_payload)
    return CodeModeCompileResult(
        success=True,
        merged_intent=merged_intent,
        requirement_compilation=plan.requirement_compilation,
        scope_binding=plan.scope_binding,
        obligations=remaining_obligations,
        diagnostics=diagnostics,
        workers=workers,
        metrics=metrics,
        inspection_context=enriched_context,
        semantic_publication_contract=semantic_contract,
    )


def _worker_evidence(outcome: WorkerOutcome) -> CompileWorkerEvidence:
    """Project one internal outcome without exposing its intent fragment."""
    return CompileWorkerEvidence(
        kind=outcome.kind,
        plan_order=outcome.plan_order,
        success=outcome.success,
        diagnostics=tuple(
            _semantic_diagnostic(
                diagnostic,
                worker_kind=outcome.kind,
                plan_order=outcome.plan_order,
                stage_evidence=outcome.stage_evidence,
            )
            for diagnostic in outcome.diagnostics
        ),
        metrics=outcome.metrics,
        stage_evidence=outcome.stage_evidence,
        conditional_omissions=outcome.conditional_omissions,
    )


def _semantic_diagnostic(
    diagnostic: SemanticDiagnostic,
    *,
    worker_kind: Literal["report", "section"],
    plan_order: int,
    stage_evidence: SemanticStageEvidence,
) -> CompileDiagnostic:
    """Project a worker program diagnostic into the generic host contract."""
    retryable = None
    if diagnostic.code is not None and diagnostic.code.startswith("provider."):
        retryable = diagnostic.code.removeprefix("provider.") in {
            "timeout",
            "rate_limit",
            "transport",
        }
    return CompileDiagnostic(
        stage=diagnostic.stage,
        code=diagnostic.code or "program.unknown",
        operation_issue=diagnostic.operation_issue,
        physical_choices=diagnostic.physical_choices,
        message=diagnostic.message,
        severity=CompileDiagnosticSeverity(diagnostic.severity.value),
        failure_owner=_semantic_failure_owner(diagnostic.stage, stage_evidence),
        retryable=retryable,
        worker_kind=worker_kind,
        plan_order=plan_order,
    )


def _semantic_failure_owner(
    stage: str,
    evidence: SemanticStageEvidence,
) -> Literal["worker_schema", "worker_semantics", "lowering", "provider"]:
    """Classify worker failures using the stage evidence already recorded."""
    if stage == "provider":
        return "provider"
    if evidence.semantic_lowering == "FAIL":
        return "lowering"
    if evidence.worker_obligation == "FAIL":
        return "worker_schema"
    return "worker_semantics"


def _provider_diagnostic(error: ProviderRequestError) -> CompileDiagnostic:
    """Project only explicitly safe provider failure fields."""
    if isinstance(error, StructuredResponseProviderError):
        if error.response_reason is ProviderResponseFailureReason.SCHEMA_VALIDATION:
            code = "structured_schema_validation_failure"
        else:
            code = "structured_output_decode_failure"
    elif error.category is ProviderFailureCategory.TRANSPORT:
        code = "provider_transport_failure"
    else:
        code = f"provider.{error.category.value}"
    return CompileDiagnostic(
        stage="planner",
        code=code,
        message=error.safe_message,
        failure_owner="provider",
        retryable=error.retryable,
    )


def _enrichment_diagnostic(error: SemanticEnrichmentError) -> CompileDiagnostic:
    """Project the stable enrichment category without raw exception details."""
    return CompileDiagnostic(
        stage="enrichment",
        code=f"enrichment.{error.code.value}",
        message=str(error),
        candidate_details=error.candidate_details,
        failure_owner="inspection",
    )


def _enrichment_warning_diagnostic(warning: EnrichmentWarning) -> CompileDiagnostic:
    """Project safe non-fatal enrichment evidence into the compile result."""
    return CompileDiagnostic(
        stage="enrichment",
        code=f"enrichment.{warning.code}",
        message=warning.message,
        severity=CompileDiagnosticSeverity.WARNING,
        retryable=False,
    )


def _planner_diagnostic(error: PlannerSemanticFailure) -> CompileDiagnostic:
    """Project the bounded final semantic planner failure."""
    return CompileDiagnostic(
        stage="planner",
        code=f"planner.{error.code}",
        message=error.safe_message,
        failure_owner="host_safety" if isinstance(error, PlannerHostRejection) else "planner",
        retryable=False,
    )


def _capability_safety_failure_diagnostic(error: CapabilitySafetyFailure) -> CompileDiagnostic:
    """Project a deterministic safety rejection into the host contract."""
    return CompileDiagnostic(
        stage="capability_safety",
        code=f"capability_safety.{error.code}",
        message=error.safe_message,
        failure_owner="host_safety",
        retryable=False,
    )


def _capability_safety_warning_diagnostics(
    state: dict[str, object],
) -> tuple[CompileDiagnostic, ...]:
    """Project one bounded warning for each deterministic safety action."""
    payload = state.get("capability_safety")
    if not isinstance(payload, dict):
        return ()
    evidence = CapabilitySafetyEvidence.model_validate(payload)
    diagnostics: list[CompileDiagnostic] = []
    for action in evidence.actions:
        if action.kind.value == "remove_reference":
            code = "capability_safety.reference_removed"
            message = (
                "An unrequested reference-track capability was removed before semantic enrichment."
            )
        else:
            code = "capability_safety.reference_replaced_with_normal"
            message = (
                "A reference-track capability was replaced with a normal track before "
                "semantic enrichment."
            )
        diagnostics.append(
            CompileDiagnostic(
                stage="capability_safety",
                code=code,
                message=message,
                severity=CompileDiagnosticSeverity.WARNING,
                retryable=False,
                worker_kind="section",
                plan_order=action.section_index + 1,
            )
        )
    return tuple(diagnostics)


def _report_boundary_safety_failure_diagnostic(
    error: ReportBoundarySafetyFailure,
) -> CompileDiagnostic:
    """Project a deterministic report-boundary rejection into the host contract."""
    return CompileDiagnostic(
        stage="report_boundary_safety",
        code=f"report_boundary_safety.{error.code}",
        message=error.safe_message,
        failure_owner="host_safety",
        retryable=False,
    )


def _report_boundary_safety_warning_diagnostics(
    state: dict[str, object],
) -> tuple[CompileDiagnostic, ...]:
    """Project one bounded warning for each report-boundary safety action."""
    payload = state.get("report_boundary_safety")
    if not isinstance(payload, dict):
        return ()
    evidence = ReportBoundarySafetyEvidence.model_validate(payload)
    diagnostics: list[CompileDiagnostic] = []
    for action in evidence.actions:
        if action.kind.value == "add_report_standard":
            code = "report_boundary_safety.report_standard_added"
            message = (
                "A missing report capability was added to an explicitly requested report "
                "task before semantic enrichment."
            )
        else:
            code = "report_boundary_safety.unrequested_report_task_removed"
            message = "An unrequested report task was removed before semantic enrichment."
        diagnostics.append(
            CompileDiagnostic(
                stage="report_boundary_safety",
                code=code,
                message=message,
                severity=CompileDiagnosticSeverity.WARNING,
                retryable=False,
                worker_kind="report" if action.kind.value == "add_report_standard" else None,
                plan_order=0 if action.kind.value == "add_report_standard" else None,
            )
        )
    return tuple(diagnostics)


def _section_leaf_safety_failure_diagnostic(
    error: SectionLeafSafetyFailure,
) -> CompileDiagnostic:
    """Project a deterministic section-leaf rejection into the host contract."""
    return CompileDiagnostic(
        stage="section_leaf_safety",
        code=f"section_leaf_safety.{error.code}",
        message=error.safe_message,
        failure_owner="host_safety",
        retryable=False,
    )


_SECTION_WORK_CONTRACT_MESSAGES = {
    "semantic_catalog_unavailable": "The trusted semantic catalog release is unavailable.",
    "semantic_binding_scope_missing": "The semantic binding scope could not be established.",
    "section_target_missing": "The requested section target is unavailable.",
    "section_target_ambiguous": "The requested section target is ambiguous.",
    "track_target_missing": "The requested track target is unavailable.",
    "track_target_ambiguous": "The requested track target is ambiguous.",
    "track_target_incompatible": "The requested track target is incompatible.",
    "section_work_source_missing": "The requested source target is unavailable.",
    "section_work_source_ambiguous": "The requested source target is ambiguous.",
    "binding_cardinality_unsupported": "The request requires an unsupported binding cardinality.",
}


def _section_work_contract_failure_diagnostic(
    error: SectionWorkContractError,
) -> CompileDiagnostic:
    """Project host contract failures without exposing exception text."""
    return CompileDiagnostic(
        stage="semantic_publication",
        code=f"host_contract.{error.code}",
        message=_SECTION_WORK_CONTRACT_MESSAGES.get(
            error.code,
            "The host semantic work contract could not be established.",
        ),
        failure_owner="host_safety",
        retryable=False,
    )


def _section_leaf_safety_warning_diagnostics(
    state: dict[str, object],
) -> tuple[CompileDiagnostic, ...]:
    """Project one bounded warning for each section-leaf safety action."""
    payload = state.get("section_leaf_safety")
    if not isinstance(payload, dict):
        return ()
    evidence = SectionLeafSafetyEvidence.model_validate(payload)
    diagnostics: list[CompileDiagnostic] = []
    for action in evidence.actions:
        if action.kind.value == "remove_raster_only_curve_binding":
            code = "section_leaf_safety.raster_only_curve_binding_removed"
            message = (
                "An unsupported curve-binding capability was removed from an explicitly "
                "raster-only section request before semantic enrichment."
            )
        else:
            code = "section_leaf_safety.report_note_annotation_removed"
            message = (
                "Section annotation capabilities derived from report-note semantics were "
                "removed before semantic enrichment."
            )
        diagnostics.append(
            CompileDiagnostic(
                stage="section_leaf_safety",
                code=code,
                message=message,
                severity=CompileDiagnosticSeverity.WARNING,
                retryable=False,
                worker_kind="section",
                plan_order=action.section_index + 1,
            )
        )
    return tuple(diagnostics)


def _failure_result(diagnostics: tuple[CompileDiagnostic, ...]) -> CodeModeCompileResult:
    """Build a bounded failure result before any worker has run."""
    return CodeModeCompileResult(
        success=False,
        diagnostics=diagnostics,
        metrics=_empty_metrics(),
    )


def _empty_metrics() -> CompileMetrics:
    """Return the measured-zero aggregate for a graph with no workers."""
    return CompileMetrics(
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
    )


def _aggregate_metrics(workers: Sequence[CompileWorkerEvidence]) -> CompileMetrics:
    """Aggregate measured worker metrics without inventing provider metrics."""
    metrics = [worker.metrics for worker in workers]
    return CompileMetrics(
        worker_count=len(workers),
        successful_workers=sum(worker.success for worker in workers),
        failed_workers=sum(not worker.success for worker in workers),
        total_program_chars=sum(item.program_chars for item in metrics),
        total_ast_nodes=sum(item.program_ast_nodes for item in metrics),
        total_statements=sum(item.program_statements for item in metrics),
        total_calls=sum(item.program_calls for item in metrics),
        total_repairs=sum(item.program_repairs for item in metrics),
        total_loop_iterations=sum(item.program_loop_iterations for item in metrics),
        total_created_objects=sum(item.created_objects for item in metrics),
        max_nesting_depth=max((item.program_nesting_depth for item in metrics), default=0),
    )


def _validate_projected_work_units(
    outcomes: Sequence[WorkerOutcome],
    plan: SemanticPlan,
) -> None:
    """Keep the facade's worker projection aligned with graph dispatch."""
    expected = {("report", 0)} if plan.report_task is not None else set()
    expected.update(("section", index + 1) for index in range(len(plan.section_tasks)))
    actual = {(outcome.kind, outcome.plan_order) for outcome in outcomes}
    if actual != expected or len(actual) != len(outcomes):
        raise ValueError("Code Mode worker outcomes do not exactly match graph dispatch.")


__all__ = [
    "CodeModeCompileFacade",
    "CodeModeCompileResult",
    "CompileDiagnostic",
    "CompileDiagnosticSeverity",
    "CompileMetrics",
    "CompileWorkerEvidence",
]
