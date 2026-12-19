"""Shared Code Mode composition root for every public authoring adapter."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Literal

from .code_mode.canonical_workers import CanonicalReportWorker
from .code_mode.enrichment import SemanticEnricher
from .code_mode.facade import CodeModeCompileFacade, CodeModeCompileResult
from .code_mode.planner import SemanticPlanner
from .code_mode.source_loader import LogfileSourceLoader
from .code_mode.typed_section_worker import CanonicalSectionWorker
from .code_mode.workflow import CodeModeGraphDependencies
from .providers._v2_client import is_loopback_url, load_api_key, load_async_openai_client

ProviderName = Literal["openai", "openai_compat"]
SECTION_SPECIALIST_MANUAL_PATH = Path("docs/research/WELLPLOT_V2_SPECIALIST_SECTION.md")
SECTION_SPECIALIST_MANUAL_SHA256 = (
    "d971d6a8fcfdbfe891b9c0073da95ba0709a6ef9aa390cd3c22209575e5c585c"
)


def _load_independent_section_manual(server_root: Path) -> str:
    """Load the accepted section manual only for the bounded opt-in path."""
    manual = (server_root / SECTION_SPECIALIST_MANUAL_PATH).read_bytes()
    if hashlib.sha256(manual).hexdigest() != SECTION_SPECIALIST_MANUAL_SHA256:
        raise ValueError("Accepted section-specialist manual identity does not match.")
    return manual.decode("utf-8")


def create_provider_backend(
    *,
    provider: ProviderName,
    model: str,
    server_root: Path,
    api_key: str | None,
    base_url: str | None,
    timeout: float | None,
    request_options: Mapping[str, object] | None = None,
    max_retries: int | None = None,
) -> object:
    """Construct the one provider-v2 backend used by all Code Mode adapters."""
    if provider == "openai":
        token = load_api_key(
            server_root=server_root,
            api_key=api_key,
            env_var_names=("OPENAI_API_KEY",),
            env_file_keys=("OPENAI_API_KEY",),
            text_file_names=("OPENAI_API_KEY.txt", "openai_api_key.txt"),
            missing_message=(
                "Set OPENAI_API_KEY, pass api_key=..., or create OPENAI_API_KEY.txt "
                "under the configured server root."
            ),
        )
        from .providers.openai_v2 import OpenAIBackendV2

        return OpenAIBackendV2(
            model=model,
            client=load_async_openai_client(
                api_key=token, timeout=timeout, max_retries=max_retries
            ),
        )

    if base_url is None or not base_url.strip():
        raise ValueError("provider='openai_compat' requires a non-empty base_url.")
    normalized_base_url = base_url.strip()
    try:
        token = load_api_key(
            server_root=server_root,
            api_key=api_key,
            env_var_names=("OPENAI_COMPAT_API_KEY", "OPENAI_API_KEY"),
            env_file_keys=("OPENAI_COMPAT_API_KEY", "OPENAI_API_KEY"),
            text_file_names=(
                "LLAMA_CPP_API_KEY.txt",
                "OPENAI_COMPAT_API_KEY.txt",
                "openai_compat_api_key.txt",
                "OPENAI_API_KEY.txt",
                "openai_api_key.txt",
            ),
            missing_message="OpenAI-compatible API key was not configured.",
        )
    except RuntimeError:
        if not is_loopback_url(normalized_base_url):
            raise RuntimeError(
                "Pass api_key=..., set OPENAI_COMPAT_API_KEY or OPENAI_API_KEY, or "
                "create an OpenAI-compatible key file under the configured server root."
            ) from None
        token = "wellplot-local-openai-compat"

    from .providers.openai_compat_v2 import OpenAICompatibleBackendV2

    return OpenAICompatibleBackendV2(
        model=model,
        client=load_async_openai_client(
            api_key=token,
            base_url=normalized_base_url,
            timeout=timeout,
            max_retries=max_retries,
        ),
        structured_output="json_schema",
        request_options=request_options,
    )


def create_canonical_dependencies(
    *,
    backend: object,
    server_root: Path,
    diagnostic_callback: Callable[[Mapping[str, Any]], None] | None = None,
    trace_callback: Callable[[Mapping[str, Any]], None] | None = None,
    section_action_callback: Callable[[Mapping[str, object]], None] | None = None,
    section_action_capture_mode: Literal["off", "diagnostics", "validated_dto"] = "off",
    independent_scalar_section_decision: bool = False,
) -> CodeModeGraphDependencies:
    """Build one worker composition shared by notebook, MCP, and experiments."""
    from ..capabilities import create_builtin_registry

    registry = create_builtin_registry()
    capability_descriptors = tuple(capability.planning_descriptor() for capability in registry)
    independent_manual = (
        _load_independent_section_manual(server_root)
        if independent_scalar_section_decision
        else None
    )
    section_capabilities = tuple(
        capability.capability_id
        for capability in registry
        if capability.category in {"section", "track", "binding", "fill", "annotation"}
    )
    return CodeModeGraphDependencies(
        planner=SemanticPlanner(
            backend=backend,
            registry=registry,
            trace_callback=trace_callback,
            independent_scalar_section_decision=independent_scalar_section_decision,
        ),
        enricher=SemanticEnricher(
            loader=LogfileSourceLoader(runtime_root=server_root),
            allowed_roots={"server": server_root},
        ),
        report_compiler=CanonicalReportWorker(
            backend=backend,
            capability_descriptors=capability_descriptors,
        ),
        section_compiler=CanonicalSectionWorker(
            backend=backend,
            independent_decision_manual=independent_manual,
            available_capability_ids=section_capabilities,
            capability_descriptors=capability_descriptors,
            action_observer=section_action_callback,
            action_capture_mode=section_action_capture_mode,
        ),
        diagnostic_callback=diagnostic_callback,
        trace_callback=trace_callback,
    )


def create_canonical_compile_facade(
    *,
    backend: object,
    server_root: Path,
    diagnostic_callback: Callable[[Mapping[str, Any]], None] | None = None,
    trace_callback: Callable[[Mapping[str, Any]], None] | None = None,
    result_callback: Callable[[CodeModeCompileResult], None] | None = None,
    section_action_callback: Callable[[Mapping[str, object]], None] | None = None,
    section_action_capture_mode: Literal["off", "diagnostics", "validated_dto"] = "off",
    independent_scalar_section_decision: bool = False,
) -> CodeModeCompileFacade:
    """Construct the shared planner, workers, workflow, and facade."""
    return CodeModeCompileFacade(
        dependencies=create_canonical_dependencies(
            backend=backend,
            server_root=server_root,
            diagnostic_callback=diagnostic_callback,
            trace_callback=trace_callback,
            section_action_callback=section_action_callback,
            section_action_capture_mode=section_action_capture_mode,
            independent_scalar_section_decision=independent_scalar_section_decision,
        ),
        result_callback=result_callback,
    )


__all__ = [
    "ProviderName",
    "create_canonical_compile_facade",
    "create_canonical_dependencies",
    "create_provider_backend",
]
