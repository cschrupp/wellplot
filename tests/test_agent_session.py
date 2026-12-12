"""Tests for the direct Code Mode v2 Python session boundary."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import NoReturn

import pytest

import wellplot
from wellplot.agent import (
    AgentDiagnostic,
    AgentSession,
    AgentSessionConfig,
    AgentSourceConfig,
)
from wellplot.agent.code_mode.facade import (
    CodeModeCompileResult,
    CompileDiagnostic,
    CompileMetrics,
    CompileWorkerEvidence,
    _semantic_diagnostic,
)
from wellplot.agent.mcp import LocalStdioMcpRuntime
from wellplot.agent.semantic_runtime import SemanticDiagnostic, SemanticStageEvidence
from wellplot.authoring_program.models import ProgramMetrics
from wellplot.model.authoring import AuthoringDocumentSpec
from wellplot.model.intent import AuthoringDocumentIntent
from wellplot.semantic_catalog import SemanticPublicationContract


def _document() -> AuthoringDocumentSpec:
    """Build a minimal canonical document for direct session calls."""
    return AuthoringDocumentSpec(
        name="session-test",
        title="Current report",
        sections=[
            {
                "id": "existing",
                "title": "Existing section",
                "tracks": [
                    {
                        "id": "track",
                        "title": "Track",
                        "kind": "normal",
                        "width_mm": 20,
                    }
                ],
            }
        ],
    )


def _metrics(*, workers: int = 1, failed: int = 0) -> CompileMetrics:
    """Build deterministic aggregate compile metrics."""
    return CompileMetrics(
        worker_count=workers,
        successful_workers=workers - failed,
        failed_workers=failed,
        total_program_chars=20,
        total_ast_nodes=3,
        total_statements=1,
        total_calls=1,
        total_repairs=0,
        total_loop_iterations=0,
        total_created_objects=1,
        max_nesting_depth=1,
    )


def _success_result() -> CodeModeCompileResult:
    """Build a successful internal facade result."""
    worker = CompileWorkerEvidence(
        kind="report",
        plan_order=0,
        success=True,
        metrics=ProgramMetrics(),
    )
    return CodeModeCompileResult(
        success=True,
        merged_intent=AuthoringDocumentIntent(title="Generated report"),
        workers=(worker,),
        metrics=_metrics(),
    )


def _failure_result() -> CodeModeCompileResult:
    """Build a bounded internal facade failure without an intent."""
    diagnostic = CompileDiagnostic(
        stage="planner",
        code="provider.timeout",
        message="Provider request timed out.",
        retryable=True,
    )
    worker = CompileWorkerEvidence(
        kind="report",
        plan_order=0,
        success=False,
        diagnostics=(diagnostic,),
        metrics=ProgramMetrics(),
    )
    return CodeModeCompileResult(
        success=False,
        diagnostics=(diagnostic,),
        workers=(worker,),
        metrics=_metrics(failed=1),
    )


@dataclass
class _Compiler:
    """Structural fake for the host-injected compiler contract."""

    result: CodeModeCompileResult
    calls: list[dict[str, object]] = field(default_factory=list)

    async def compile(self, **kwargs: object) -> CodeModeCompileResult:
        """Record the direct session call and return bounded evidence."""
        self.calls.append(kwargs)
        return self.result


def _run(awaitable: object) -> object:
    """Run one public async call in a fresh event loop."""
    return asyncio.run(awaitable)  # type: ignore[arg-type]


def test_public_imports_are_additive_and_do_not_touch_top_level_wellplot() -> None:
    """CM-50 exposes only the new session types from the agent package."""
    from wellplot.agent import AgentSessionResult

    assert AgentSessionResult is not None
    assert not hasattr(wellplot, "AgentSession")


def test_build_uses_reconstruct_mode_and_preserves_host_inputs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Build delegates directly without applying or retaining canonical state."""
    compiler = _Compiler(_success_result())
    session = AgentSession(
        compiler=compiler,
        config=AgentSessionConfig(
            timeout_seconds=15,
            temperature=0.2,
            max_output_tokens=800,
        ),
    )
    document = _document()
    before = document.model_dump(mode="python")
    sources = (
        AgentSourceConfig(
            candidate_id="source-1",
            root_id="project",
            path="data/example.las",
            labels=("primary",),
            trusted_format="las",
        ),
    )

    def fail_if_mcp_is_used(*_args: object, **_kwargs: object) -> NoReturn:
        raise AssertionError("direct AgentSession must not open an MCP session")

    monkeypatch.setattr(LocalStdioMcpRuntime, "open_session", fail_if_mcp_is_used)
    result = _run(
        session.build(
            request="  Build this report. ",
            document=document,
            sources=sources,
        )
    )

    assert result.success is True
    assert result.intent == AuthoringDocumentIntent(title="Generated report")
    assert document.model_dump(mode="python") == before
    assert len(compiler.calls) == 1
    call = compiler.calls[0]
    assert call["request"] == "Build this report."
    assert call["mode"] == "reconstruct"
    assert call["document"] is document
    assert call["timeout_seconds"] == 15
    assert call["temperature"] == 0.2
    assert call["max_output_tokens"] == 800
    source = call["source_candidates"][0]
    assert source.path == "data/example.las"
    assert source.trusted_format == "las"


def test_revise_uses_revise_mode_and_projects_bounded_inspection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Revision maps only to revise mode and exposes no raw execution material."""
    compiler = _Compiler(_success_result())
    session = AgentSession(compiler=compiler)

    def fail_if_mcp_is_used(*_args: object, **_kwargs: object) -> NoReturn:
        raise AssertionError("direct AgentSession must not open an MCP session")

    monkeypatch.setattr(LocalStdioMcpRuntime, "open_session", fail_if_mcp_is_used)
    result = _run(session.revise(request="Change the title.", document=_document()))

    assert result.mode == "revise"
    assert compiler.calls[0]["mode"] == "revise"
    inspection = result.inspection()
    assert inspection["intent_present"] is True
    assert inspection["request_sha256"] == hashlib.sha256(b"Change the title.").hexdigest()
    result_digest = inspection.pop("result_sha256")
    assert (
        result_digest
        == hashlib.sha256(
            json.dumps(
                inspection, sort_keys=True, separators=(",", ":"), ensure_ascii=True
            ).encode()
        ).hexdigest()
    )
    assert inspection["workers"][0]["stage_evidence"]["provider_wire"] == "NOT_REACHED"
    serialized = repr(inspection)
    assert "raw provider response" not in serialized
    assert "wp.report" not in serialized
    assert "generated authoring source" not in serialized
    assert "LangGraph" not in serialized
    assert "data/example" not in serialized


def test_semantic_publication_contract_is_transported_to_host_result() -> None:
    """The host contract reaches the result projection as a distinct input."""
    contract = SemanticPublicationContract()
    compiler = _Compiler(_success_result())
    result = _run(
        AgentSession(compiler=compiler).build(
            request="Build.",
            document=_document(),
            semantic_publication_contract=contract,
        )
    )

    assert compiler.calls[0]["semantic_publication_contract"] is contract
    assert result.semantic_publication_contract is contract


def test_failed_compilation_projects_without_intent() -> None:
    """Facade failures remain bounded public failures and never expose intent."""
    compiler = _Compiler(_failure_result())
    result = _run(AgentSession(compiler=compiler).build(request="Build.", document=_document()))

    assert result.success is False
    assert result.intent is None
    assert result.diagnostics[0].code == "provider.timeout"
    assert result.workers[0].success is False
    assert result.metrics.failed_workers == 1


def test_safe_source_candidate_diagnostics_reach_public_session_result() -> None:
    """Enrichment ambiguity details survive the public diagnostic projection."""
    details = (
        {
            "candidate_id": "source-1",
            "source_basename": "CBL_Main.dlis",
            "source_format": "dlis",
            "inspection_state": "not_inspected",
            "declared_section_ids": ["main_pass"],
        },
    )
    diagnostic = CompileDiagnostic(
        stage="enrichment",
        code="enrichment.source_ambiguous",
        message="Multiple explicit source candidates require a source hint.",
        candidate_details=details,
        failure_owner="inspection",
    )
    compiler = _Compiler(
        CodeModeCompileResult(
            success=False,
            diagnostics=(diagnostic,),
            metrics=_metrics(workers=0),
        )
    )

    result = _run(AgentSession(compiler=compiler).build(request="Build.", document=_document()))

    assert result.diagnostics[0].candidate_details == details
    assert "/" not in json.dumps(result.diagnostics[0].candidate_details)


def test_session_configuration_rejects_invalid_limits() -> None:
    """Public execution limits follow the provider request validation rules."""
    with pytest.raises(ValueError):
        AgentSessionConfig(timeout_seconds=0)
    with pytest.raises(ValueError):
        AgentSessionConfig(temperature=-0.1)
    with pytest.raises(ValueError):
        AgentSessionConfig(max_output_tokens=0)
    with pytest.raises((TypeError, ValueError)):
        AgentSessionConfig(timeout_seconds=True)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"timeout_seconds": math.inf},
        {"timeout_seconds": -math.inf},
        {"timeout_seconds": math.nan},
        {"temperature": math.inf},
        {"temperature": -math.inf},
        {"temperature": math.nan},
        {"timeout_seconds": "15"},
        {"temperature": "0.2"},
        {"max_output_tokens": "800"},
        {"max_output_tokens": 800.0},
    ],
)
def test_session_configuration_rejects_nonfinite_and_coercible_values(
    kwargs: dict[str, object],
) -> None:
    """Session settings must match the provider contract without coercion."""
    with pytest.raises((TypeError, ValueError)):
        AgentSessionConfig(**kwargs)


def test_c2_session_uses_exact_stripped_compiler_bytes() -> None:
    """Strip only outer whitespace and retain the compilation byte identity."""
    import hashlib

    from wellplot.agent.code_mode.obligations import compile_request_contract

    canonical = "Plot physical GR.  Then split the GR curve fill at baseline 0."
    compilation = compile_request_contract(canonical)
    compiler = _Compiler(
        _success_result().model_copy(update={"requirement_compilation": compilation})
    )
    session = AgentSession(compiler=compiler)
    result = asyncio.run(
        session.build(request=f"\u2003{canonical}\n", document=_document(), sources=())
    )
    assert compiler.calls[0]["request"] == canonical
    assert result.request_sha256 == hashlib.sha256(canonical.encode()).hexdigest()
    assert result.requirement_compilation == compilation


def test_empty_request_is_rejected_before_compiler_call() -> None:
    """The public boundary does not dispatch blank requests."""
    compiler = _Compiler(_success_result())
    with pytest.raises(ValueError, match="non-empty"):
        _run(AgentSession(compiler=compiler).build(request=" \n ", document=_document()))
    assert compiler.calls == []


def test_public_diagnostic_model_accepts_only_safe_fields() -> None:
    """The additive public models remain strict and immutable."""
    diagnostic = AgentDiagnostic(stage="provider", code="provider.timeout", message="timeout")
    with pytest.raises(ValueError):
        AgentDiagnostic.model_validate(
            {
                **diagnostic.model_dump(),
                "provider_object": object(),
            }
        )


@pytest.mark.parametrize(
    ("stage", "evidence", "expected_owner"),
    [
        ("provider", SemanticStageEvidence(), "provider"),
        ("semantic_worker", SemanticStageEvidence(worker_obligation="FAIL"), "worker_schema"),
        ("semantic_worker", SemanticStageEvidence(semantic_lowering="FAIL"), "lowering"),
        ("semantic_worker", SemanticStageEvidence(), "worker_semantics"),
    ],
)
def test_failure_owner_comes_from_reached_worker_stage(
    stage: str,
    evidence: SemanticStageEvidence,
    expected_owner: str,
) -> None:
    """Worker attribution distinguishes schema, semantics, and lowering boundaries."""
    diagnostic = _semantic_diagnostic(
        SemanticDiagnostic(stage=stage, code="bounded_failure", message="safe"),
        worker_kind="section",
        plan_order=0,
        stage_evidence=evidence,
    )
    assert diagnostic.failure_owner == expected_owner
