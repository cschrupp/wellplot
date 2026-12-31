"""Provider-free canonical notebook qualification for discovered operations."""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import tempfile
from collections.abc import Iterator
from dataclasses import asdict
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import yaml
from pydantic import BaseModel, ValidationError
from tests._mcp_fixtures import REPO_ROOT, create_mcp_fixture_paths

from wellplot.agent.code_mode.canonical_workers import _sparse_report_failure
from wellplot.agent.code_mode.enrichment import (
    ExistingCurveContext,
    ExistingTrackContext,
    ResolvedSectionContext,
    SourceContext,
)
from wellplot.agent.code_mode.planner import SectionTask, SemanticOperation, _PlannerWirePlan
from wellplot.agent.code_mode.section_semantics import SemanticScale
from wellplot.agent.code_mode.semantic_actions import (
    SparseOperationBatchResponse,
    SparseOperationInvocation,
)
from wellplot.agent.code_mode.source_loader import LogfileSourceLoader
from wellplot.agent.code_mode.typed_section_worker import (
    CanonicalSectionWorker,
    _materialize_sparse_action,
    _sparse_operation_failure_from_issues,
    _sparse_operation_issue,
)
from wellplot.agent.code_mode.worker_contracts import (
    SectionOperationContract,
    SectionWorkContract,
    SectionWorkScale,
    SectionWorkTarget,
    WorkerOperationContractEntry,
    project_section_operation_descriptors,
)
from wellplot.agent.composition import create_canonical_compile_facade
from wellplot.agent.direct_notebook import DirectNotebookSession, _load_document_context
from wellplot.agent.providers.base import (
    ProviderMetrics,
    StructuredGenerationRequest,
    StructuredGenerationResult,
)
from wellplot.agent.session import AgentSession, AgentSessionConfig
from wellplot.file_revision import file_revision_token
from wellplot.logfile import load_datasets_for_logfile, load_logfile
from wellplot.mcp import service as mcp_service
from wellplot.model.authoring import AuthoringDocumentSpec
from wellplot.model.channels import DLISChannelAddress, LASChannelAddress, PhysicalChannelRef


class _SparseNotebookBackend:
    """Return a fixed planner proposal and invoke every supplied operation handle."""

    def __init__(
        self,
        planner_response: dict[str, object],
        *,
        arguments_by_family: dict[str, dict[str, object]] | None = None,
        arguments_by_family_sequence: dict[str, list[dict[str, dict[str, object]]]] | None = None,
        arguments_by_invocation_sequence: list[list[dict[str, object]]] | None = None,
        sparse_response_overrides: list[dict[str, object]] | None = None,
    ) -> None:
        self.planner_response = planner_response
        self.arguments_by_family = arguments_by_family or {}
        self.arguments_by_family_sequence = arguments_by_family_sequence or {}
        self.arguments_by_invocation_sequence = arguments_by_invocation_sequence or []
        self.sparse_response_overrides = sparse_response_overrides or []
        self.family_call_counts: dict[str, int] = {}
        self.sparse_call_count = 0
        self.calls: list[tuple[StructuredGenerationRequest, type[BaseModel]]] = []
        self.responses: list[dict[str, object]] = []

    async def generate_structured(
        self,
        request: StructuredGenerationRequest,
        *,
        response_model: type[BaseModel],
    ) -> StructuredGenerationResult[BaseModel]:
        self.calls.append((request, response_model))
        if response_model is _PlannerWirePlan:
            raw: dict[str, Any] = self.planner_response
        elif response_model is SparseOperationBatchResponse:
            payload = json.loads(request.user_prompt)
            descriptors = payload["operation_descriptors"]
            families = {str(item["family"]) for item in descriptors}
            if len(families) != 1:
                raise AssertionError(
                    f"A sparse worker batch mixed operation families: {families!r}"
                )
            family = next(iter(families))
            family_index = self.family_call_counts.get(family, 0)
            self.family_call_counts[family] = family_index + 1
            sparse_index = self.sparse_call_count
            self.sparse_call_count += 1
            sequence = self.arguments_by_family_sequence.get(family, [])
            batch_arguments = (
                sequence[min(family_index, len(sequence) - 1)]
                if sequence
                else self.arguments_by_family.get(family, {})
            )
            raw = {
                "outcome": "invoke",
                "invocations": [
                    {
                        "operation_handle": item["operation_handle"],
                        "arguments": batch_arguments.get(
                            str(
                                item.get("inspected_target", {}).get("channel")
                                if isinstance(item.get("inspected_target"), dict)
                                else next(
                                    (
                                        parameter.get("value")
                                        for parameter in item.get("parameters", [])
                                        if parameter.get("name") == "channel"
                                    ),
                                    "",
                                )
                            ),
                            {},
                        ),
                    }
                    for item in descriptors
                ],
            }
            if sparse_index < len(self.arguments_by_invocation_sequence):
                arguments = self.arguments_by_invocation_sequence[sparse_index]
                raw["invocations"] = [
                    {
                        "operation_handle": item["operation_handle"],
                        "arguments": arguments.get(index, {}),
                    }
                    for index, item in enumerate(descriptors)
                ]
            if sparse_index < len(self.sparse_response_overrides):
                raw = self.sparse_response_overrides[sparse_index]
                if raw.get("test_duplicate_first_handle") is True:
                    handle = descriptors[0]["operation_handle"]
                    raw = {
                        "outcome": "invoke",
                        "invocations": [
                            {"operation_handle": handle, "arguments": {}},
                            {"operation_handle": handle, "arguments": {}},
                        ],
                    }
                elif raw.get("test_handle_from_stale_snapshot") is True:
                    descriptor = descriptors[0]
                    operation_ref = self.planner_response["section_tasks"][0]["operations"][0][
                        "local_ref"
                    ]
                    stale_identity = (
                        f"{descriptor['scope_handle']}:{descriptor['request_sha256']}:"
                        f"{'0' * 64}:{operation_ref}"
                    )
                    raw = {
                        "outcome": "invoke",
                        "invocations": [
                            {
                                "operation_handle": hashlib.sha256(
                                    stale_identity.encode()
                                ).hexdigest()[:24],
                            }
                        ],
                    }
        else:
            raise AssertionError(f"Unexpected canonical response schema: {response_model.__name__}")
        self.responses.append(raw)
        return StructuredGenerationResult(
            value=response_model.model_validate(raw),
            metrics=ProviderMetrics(input_tokens=10, output_tokens=5, total_tokens=15),
        )


def _plan(
    *,
    section_operations: list[dict[str, object]],
    report_delegation: bool = False,
    source_hints: list[str] | None = None,
) -> dict[str, object]:
    """Build a provider-shaped mixed-role plan for the focused fixture request."""
    result: dict[str, object] = {
        "version": "wellplot.semantic-plan.v2",
        "summary": "Apply the compiled report and section objectives.",
        "section_tasks": [
            {
                "goal": "Apply the requested operations in Main Log.",
                "capability_ids": ["section.log_plot", "track.normal", "binding.curve"],
                "existing_section_hint": "Main Log",
                **({"source_hints": source_hints} if source_hints is not None else {}),
                "requirements": [],
                "constraints": [],
                "scope_ref": "main_log",
                "operations": section_operations,
            }
        ],
    }
    if report_delegation:
        result["report_task"] = {
            "goal": "Set the compiled report metadata.",
            "capability_ids": ["report.standard"],
            "requirements": [],
            "constraints": [],
            "delegation": "compiled_obligations",
            "operations": [],
            "presentation_constraints": [],
        }
    return result


@pytest.fixture
def repo_tmp_root() -> Iterator[Path]:
    """Place all notebook fixtures beneath the approved repository root."""
    with tempfile.TemporaryDirectory(dir=REPO_ROOT, prefix="compiled-operations-") as temp_dir:
        yield Path(temp_dir)


def _new_output_path(fixture_path: Path) -> Path:
    """Keep the copied document adjacent to its relative LAS source."""
    output = fixture_path.parent / "notebook-output.log.yaml"
    shutil.copyfile(fixture_path, output)
    return output


def _document(path: Path) -> AuthoringDocumentSpec:
    """Reload a document through the existing notebook context loader."""
    return _load_document_context(path, root=REPO_ROOT).document


def _binding_signatures(document: object) -> dict[str, tuple[object, ...]]:
    """Project physical and presentation identity while intentionally omitting scales."""
    signatures: dict[str, tuple[object, ...]] = {}
    for section in document.sections:
        for track in section.tracks:
            for binding in track.bindings:
                physical_ref = (
                    None if binding.physical_ref is None else asdict(binding.physical_ref)
                )
                signatures[binding.binding_id] = (
                    section.id,
                    track.id,
                    binding.channel,
                    physical_ref,
                    # Canonical YAML serialization normalizes an omitted
                    # display label to the physical channel mnemonic.
                    binding.label or binding.channel,
                    binding.style.model_dump(mode="json", exclude_unset=True),
                )
    return signatures


def test_scoped_scalar_addition_keeps_track_target_out_of_section_scope() -> None:
    """Compile a scoped scalar addition as one section task and one track target."""
    from wellplot.agent.code_mode.obligations import OwnerKind, compile_request_contract

    request = "In Main Pass, add ECGR_STGC to the CBL track."
    compilation = compile_request_contract(request)

    assert compilation.status.value == "EXTRACTION_COMPLETE"
    assert compilation.diagnostic_codes == ()
    assert [scope.selector_text for scope in compilation.requirements.scopes.scopes] == [
        "Main Pass"
    ]
    assert [
        (item.owner_kind, item.owner_ref, item.field, item.value)
        for item in compilation.requirements.requirements
    ] == [
        (OwnerKind.SECTION, "Main Pass", "target", "Main Pass"),
        (OwnerKind.BINDING, "CBL", "channel", "ECGR_STGC"),
        (OwnerKind.TRACK, "CBL", "target", "CBL"),
    ]
    assert [(item.kind, item.field, item.text) for item in compilation.anchors] == [
        ("scope", "target", "Main Pass"),
        ("explicit", "channel", "ECGR_STGC"),
        ("target", "target", "CBL"),
    ]


@pytest.mark.parametrize("compact", [False, True])
def test_notebook_sparse_scalar_addition_uses_compiler_owned_facts(
    repo_tmp_root: Path,
    compact: bool,
) -> None:
    """Use the public notebook path to add a physical GR binding exactly once."""
    fixture = create_mcp_fixture_paths(repo_tmp_root / "fixture")
    source_mapping = yaml.safe_load(fixture.single_logfile.read_text(encoding="utf-8"))
    source_mapping["document"]["layout"]["log_sections"][0]["tracks"][0]["title"] = "Main"
    source_mapping["document"]["bindings"]["channels"] = [
        item
        for item in source_mapping["document"]["bindings"]["channels"]
        if item["channel"] != "GR"
    ]
    fixture.single_logfile.write_text(
        yaml.safe_dump(source_mapping, sort_keys=False), encoding="utf-8"
    )
    source_bytes = fixture.single_logfile.read_bytes()
    output = _new_output_path(fixture.single_logfile)
    before = _document(fixture.single_logfile)
    request = "Add GR to Main."
    planner = _plan(
        section_operations=[
            {
                "local_ref": "add_gr",
                "scope_ref": "main_log",
                "verb": "CREATE",
                "object_kind": "binding",
                "semantic_ref": "new_gr_binding",
                "target_clue": "Main",
                "field_values": [],
            }
        ]
    )
    if compact:
        planner["section_tasks"] = [
            {
                "goal": "Add GR to Main.",
                "existing_section_hint": "Main Log",
                "scalar_intent": {
                    "action": "plot_curve",
                    "channel_kind": "physical",
                    "channel_clue": "GR",
                    "target_clue": "Main",
                },
            }
        ]
    backend = _SparseNotebookBackend(
        planner,
        arguments_by_family_sequence={"add_scalar_curve": [{"GR": {"minimum": 0.0}}, {"GR": {}}]},
    )
    compile_results: list[object] = []
    facade = create_canonical_compile_facade(
        backend=backend,
        server_root=REPO_ROOT,
        result_callback=compile_results.append,
    )
    notebook = DirectNotebookSession(
        session=AgentSession(
            compiler=facade,
            config=AgentSessionConfig(timeout_seconds=30, temperature=0, max_output_tokens=4096),
        ),
        provider="provider-free-test-double",
        model="provider-free-test-double",
        credential_source=None,
        server_root=REPO_ROOT,
    )
    persisted: list[Path] = []
    persist = mcp_service.persist_authoring_document

    def observe_persist(*args: object, logfile_path: Path, **kwargs: object) -> object:
        result = persist(*args, logfile_path=logfile_path, **kwargs)
        persisted.append(logfile_path)
        return result

    with patch.object(mcp_service, "persist_authoring_document", observe_persist):
        result = asyncio.run(
            notebook.revise(
                feedback=request,
                logfile_path=output,
            )
        )

    assert result.report_facts["success"] is True, json.dumps(result.report_facts, indent=2)
    assert result.report_facts["changed"] is True
    assert persisted == [output]
    assert [model.__name__ for _, model in backend.calls] == [
        "_PlannerWirePlan",
        "SparseOperationBatchResponse",
        "SparseOperationBatchResponse",
    ]
    assert result.response_agent_status == "not_requested"
    assert result.report_preview_png.startswith(b"\x89PNG\r\n\x1a\n")
    assert result.section_preview_png.startswith(b"\x89PNG\r\n\x1a\n")
    assert result.report_facts["host_stage_evidence"]["persistence"] == "PASS"
    assert result.report_facts["host_stage_evidence"]["reload"] == "PASS"
    assert result.report_facts["host_stage_evidence"]["render"] == "PASS"
    assert result.report_facts["host_stage_evidence"]["preservation"] == "PASS"
    assert fixture.single_logfile.read_bytes() == source_bytes

    after = _document(output)
    added = [
        binding
        for section in after.sections
        for track in section.tracks
        for binding in track.bindings
        if binding.channel == "GR"
    ]
    assert len(added) == 1
    binding = added[0]
    assert binding.physical_ref is not None
    assert binding.physical_ref.address.curve_index == 3
    assert (
        binding.physical_ref.source_sha256
        == hashlib.sha256(fixture.las_path.read_bytes()).hexdigest()
    )
    assert binding.style.color.casefold() == "#008000"
    before_signatures = _binding_signatures(before)
    after_signatures = _binding_signatures(after)
    assert before_signatures == {
        key: value for key, value in after_signatures.items() if key in before_signatures
    }

    sparse_payload = json.loads(backend.calls[1][0].user_prompt)
    (descriptor,) = sparse_payload["operation_descriptors"]
    assert descriptor["family"] == "add_scalar_curve"
    parameters = {item["name"]: item for item in descriptor["parameters"]}
    assert parameters["channel"]["owner"] == "COMPILER_ESTABLISHED_FACT"
    assert parameters["style.color"]["owner"] == "APPROVED_HOST_POLICY"
    assert parameters["style.color"]["value"] == "#008000"
    assert parameters["style.color"]["provenance"] == "family_archetype:gamma_ray"
    assert parameters["scale"]["value"] == {
        "kind": "linear",
        "minimum": 0.0,
        "maximum": 150.0,
    }
    assert parameters["scale"]["provenance"] == "family_archetype:gamma_ray"
    correction_payload = json.loads(backend.calls[2][0].user_prompt)
    assert len(correction_payload["operation_descriptors"]) == 1
    assert correction_payload["operation_issues"][0]["code"] == (
        "operation_parameter_not_authorized"
    )
    assert correction_payload["operation_issues"][0]["parameter_path"] == "minimum"
    assert backend.responses[1]["invocations"][0]["arguments"] == {"minimum": 0.0}
    assert backend.responses[2]["invocations"][0]["arguments"] == {}
    assert str(REPO_ROOT) not in backend.calls[1][0].user_prompt
    assert "/private/" not in backend.calls[1][0].user_prompt


def test_scoped_scalar_addition_uses_existing_track_and_publishes_once(
    repo_tmp_root: Path,
) -> None:
    """Use the established scalar-add operation for one scoped existing track."""
    fixture = create_mcp_fixture_paths(repo_tmp_root / "scoped-add")
    source_mapping = yaml.safe_load(fixture.single_logfile.read_text(encoding="utf-8"))
    section = source_mapping["document"]["layout"]["log_sections"][0]
    section["title"] = "Main Pass"
    source_mapping["document"]["bindings"]["channels"] = [
        item
        for item in source_mapping["document"]["bindings"]["channels"]
        if item["channel"] != "GR"
    ]
    fixture.single_logfile.write_text(
        yaml.safe_dump(source_mapping, sort_keys=False), encoding="utf-8"
    )
    source_bytes = fixture.single_logfile.read_bytes()
    output = _new_output_path(fixture.single_logfile)
    before = _document(fixture.single_logfile)
    request = "In Main Pass, add GR to the CBL track."

    planner = _plan(
        section_operations=[
            {
                "local_ref": "add_gr_to_cbl",
                "scope_ref": "main_pass",
                "verb": "CREATE",
                "object_kind": "binding",
                "semantic_ref": "new_gr_on_cbl",
                "target_clue": "CBL",
                "field_values": [],
            }
        ]
    )
    task = planner["section_tasks"][0]
    task["scope_ref"] = "main_pass"
    task["existing_section_hint"] = "Main Pass"
    backend = _SparseNotebookBackend(planner)
    notebook = DirectNotebookSession(
        session=AgentSession(
            compiler=create_canonical_compile_facade(backend=backend, server_root=REPO_ROOT),
            config=AgentSessionConfig(timeout_seconds=30, temperature=0, max_output_tokens=4096),
        ),
        provider="provider-free-test-double",
        model="provider-free-test-double",
        credential_source=None,
        server_root=REPO_ROOT,
    )
    publications: list[Path] = []
    persist = mcp_service.persist_authoring_document

    def observe_persist(*args: object, logfile_path: Path, **kwargs: object) -> object:
        result = persist(*args, logfile_path=logfile_path, **kwargs)
        publications.append(logfile_path)
        return result

    with patch.object(mcp_service, "persist_authoring_document", observe_persist):
        result = asyncio.run(notebook.revise(feedback=request, logfile_path=output))

    assert result.report_facts["success"] is True, json.dumps(result.report_facts, indent=2)
    assert result.report_facts["changed"] is True
    assert publications == [output]
    assert [model.__name__ for _, model in backend.calls] == [
        "_PlannerWirePlan",
        "SparseOperationBatchResponse",
    ]
    assert result.response_agent_status == "not_requested"
    assert result.report_preview_png.startswith(b"\x89PNG\r\n\x1a\n")
    assert result.section_preview_png.startswith(b"\x89PNG\r\n\x1a\n")
    assert result.report_facts["host_stage_evidence"]["persistence"] == "PASS"
    assert result.report_facts["host_stage_evidence"]["reload"] == "PASS"
    assert result.report_facts["host_stage_evidence"]["render"] == "PASS"
    assert result.report_facts["host_stage_evidence"]["preservation"] == "PASS"
    assert fixture.single_logfile.read_bytes() == source_bytes

    after = _document(output)
    (created_section, created_track, added) = next(
        (section, track, binding)
        for section in after.sections
        for track in section.tracks
        for binding in track.bindings
        if binding.channel == "GR"
    )
    assert (created_section.title, created_track.title) == ("Main Pass", "CBL")
    assert added.physical_ref is not None
    assert added.physical_ref.address == LASChannelAddress(curve_index=3)
    assert Path(added.physical_ref.source_id).resolve() == fixture.las_path.resolve()
    assert (
        added.physical_ref.source_sha256
        == hashlib.sha256(fixture.las_path.read_bytes()).hexdigest()
    )

    before_signatures = _binding_signatures(before)
    after_signatures = _binding_signatures(after)
    assert before_signatures == {
        key: value for key, value in after_signatures.items() if key in before_signatures
    }

    loaded = load_logfile(output, allowed_root=REPO_ROOT)
    datasets, _ = load_datasets_for_logfile(loaded, base_dir=output.parent, allowed_root=REPO_ROOT)
    selected = datasets[created_section.id].get_channel(added.physical_ref)
    assert selected.depth.tolist() == [1000.0 + 2.0 * index for index in range(11)]
    assert selected.values.tolist() == [70.0 + 2.0 * index for index in range(11)]

    sparse_payload = json.loads(backend.calls[1][0].user_prompt)
    (descriptor,) = sparse_payload["operation_descriptors"]
    (invocation,) = backend.responses[1]["invocations"]
    assert descriptor["family"] == "add_scalar_curve"
    assert invocation["operation_handle"] == descriptor["operation_handle"]
    assert invocation["arguments"] == {}


def test_scoped_scalar_addition_rejects_ambiguous_track_without_publication(
    repo_tmp_root: Path,
) -> None:
    """Ambiguous existing track identity fails closed before specialist work."""
    fixture = create_mcp_fixture_paths(repo_tmp_root / "scoped-add-ambiguous")
    source_mapping = yaml.safe_load(fixture.single_logfile.read_text(encoding="utf-8"))
    section = source_mapping["document"]["layout"]["log_sections"][0]
    section["title"] = "Main Pass"
    section["tracks"][0]["title"] = "CBL"
    source_mapping["document"]["bindings"]["channels"] = [
        item
        for item in source_mapping["document"]["bindings"]["channels"]
        if item["channel"] != "GR"
    ]
    fixture.single_logfile.write_text(
        yaml.safe_dump(source_mapping, sort_keys=False), encoding="utf-8"
    )
    source_bytes = fixture.single_logfile.read_bytes()
    output = _new_output_path(fixture.single_logfile)
    request = "In Main Pass, add GR to the CBL track."
    planner = _plan(
        section_operations=[
            {
                "local_ref": "add_gr_to_cbl",
                "scope_ref": "main_pass",
                "verb": "CREATE",
                "object_kind": "binding",
                "semantic_ref": "new_gr_on_cbl",
                "target_clue": "CBL",
                "field_values": [],
            }
        ]
    )
    task = planner["section_tasks"][0]
    task["scope_ref"] = "main_pass"
    task["existing_section_hint"] = "Main Pass"
    backend = _SparseNotebookBackend(planner)
    notebook = DirectNotebookSession(
        session=AgentSession(
            compiler=create_canonical_compile_facade(backend=backend, server_root=REPO_ROOT),
            config=AgentSessionConfig(timeout_seconds=30, temperature=0, max_output_tokens=4096),
        ),
        provider="provider-free-test-double",
        model="provider-free-test-double",
        credential_source=None,
        server_root=REPO_ROOT,
    )
    publications: list[Path] = []
    persist = mcp_service.persist_authoring_document

    def observe_persist(*args: object, logfile_path: Path, **kwargs: object) -> object:
        result = persist(*args, logfile_path=logfile_path, **kwargs)
        publications.append(logfile_path)
        return result

    with patch.object(mcp_service, "persist_authoring_document", observe_persist):
        result = asyncio.run(notebook.revise(feedback=request, logfile_path=output))

    assert result.report_facts["success"] is False
    assert [item["code"] for item in result.report_facts["compilation"]["diagnostics"]] == [
        "track_target_ambiguous"
    ]
    assert [model.__name__ for _, model in backend.calls] == ["_PlannerWirePlan"]
    assert publications == []
    assert fixture.single_logfile.read_bytes() == source_bytes
    assert output.read_bytes() == source_bytes


def test_sparse_ambiguous_dlis_add_clarifies_then_persists_exact_choice(
    repo_tmp_root: Path,
) -> None:
    """The sparse add path preserves ambiguity handles through public continuation."""
    from dlis_synthetic import build

    fixture = create_mcp_fixture_paths(repo_tmp_root / "ambiguous-source")
    source_path = fixture.fixture_dir / "ambiguous.dlis"
    source_path.write_bytes(
        build(
            [
                (
                    "10B",
                    0,
                    [
                        ("DEPTH", 0, 1, [100.0, 101.0]),
                        ("TENS", 0, 1, [10.0, 11.0]),
                    ],
                ),
                (
                    "60B",
                    1,
                    [
                        ("DEPTH", 1, 1, [100.0, 101.0]),
                        ("TENS", 1, 1, [60.0, 61.0]),
                    ],
                ),
            ]
        )
    )
    mapping = yaml.safe_load(fixture.single_logfile.read_text(encoding="utf-8"))
    section = mapping["document"]["layout"]["log_sections"][0]
    section["tracks"][0]["title"] = "Main"
    section["data"]["source_path"] = "./ambiguous.dlis"
    section["data"]["source_format"] = "dlis"
    mapping["document"]["bindings"]["channels"] = []
    fixture.single_logfile.write_text(yaml.safe_dump(mapping, sort_keys=False), encoding="utf-8")
    output = _new_output_path(fixture.single_logfile)
    before_bytes = output.read_bytes()
    backend = _SparseNotebookBackend(
        _plan(
            section_operations=[
                {
                    "local_ref": "add_tens",
                    "scope_ref": "main_log",
                    "verb": "CREATE",
                    "object_kind": "binding",
                    "semantic_ref": "new_tens_binding",
                    "target_clue": "Main",
                    "field_values": [],
                }
            ]
        )
    )
    notebook = DirectNotebookSession(
        session=AgentSession(
            compiler=create_canonical_compile_facade(backend=backend, server_root=REPO_ROOT),
            config=AgentSessionConfig(timeout_seconds=30, temperature=0, max_output_tokens=4096),
        ),
        provider="provider-free-test-double",
        model="provider-free-test-double",
        credential_source=None,
        server_root=REPO_ROOT,
    )
    persisted: list[Path] = []
    persist = mcp_service.persist_authoring_document

    def observe_persist(*args: object, logfile_path: Path, **kwargs: object) -> object:
        result = persist(*args, logfile_path=logfile_path, **kwargs)
        persisted.append(logfile_path)
        return result

    with patch.object(mcp_service, "persist_authoring_document", observe_persist):
        clarified = asyncio.run(notebook.revise(feedback="Add TENS to Main.", logfile_path=output))
        assert clarified.needs_clarification
        (group,) = clarified.needs_clarification
        (slot,) = group["slots"]
        assert len(slot["candidates"]) == 2
        assert {item["frame"] for item in slot["candidates"]} == {"10B", "60B"}
        assert not persisted
        assert output.read_bytes() == before_bytes

        completed = asyncio.run(
            notebook.continue_clarification(logfile_path=output, selections="Use 60B.")
        )

    assert completed.report_facts["success"] is True, completed.report_facts
    assert completed.report_facts["changed"] is True
    assert persisted == [output]
    assert completed.report_preview_png.startswith(b"\x89PNG\r\n\x1a\n")
    assert completed.section_preview_png.startswith(b"\x89PNG\r\n\x1a\n")

    spec = load_logfile(output, allowed_root=REPO_ROOT)
    datasets, _ = load_datasets_for_logfile(spec, base_dir=output.parent, allowed_root=REPO_ROOT)
    saved = _document(output)
    (binding,) = [
        item
        for section in saved.sections
        for track in section.tracks
        for item in track.bindings
        if item.channel == "TENS"
    ]
    assert binding.physical_ref is not None
    assert isinstance(binding.physical_ref.address, DLISChannelAddress)
    assert binding.physical_ref.address.frame_fingerprint == "T.FRAME-I.60B-O.1-C.1"
    assert (
        binding.physical_ref.source_sha256 == hashlib.sha256(source_path.read_bytes()).hexdigest()
    )
    selected = datasets[saved.sections[0].id].get_channel(binding.physical_ref)
    assert selected.depth.tolist() == [100.0, 101.0]
    assert selected.values.tolist() == [60.0, 61.0]


@pytest.mark.parametrize("mixed_disposition", [False, True])
def test_sparse_batch_preserves_all_physical_clarifications(
    repo_tmp_root: Path,
    mixed_disposition: bool,
) -> None:
    """Keep all physical choices when a sparse batch contains multiple slot failures."""
    from dlis_synthetic import build

    fixture = create_mcp_fixture_paths(repo_tmp_root / f"ambiguous-batch-{mixed_disposition}")
    source_path = fixture.fixture_dir / "ambiguous.dlis"
    source_path.write_bytes(
        build(
            [
                (
                    "10B",
                    0,
                    [
                        ("DEPTH", 0, 1, [100.0, 101.0]),
                        ("TENS", 0, 1, [10.0, 11.0]),
                    ],
                ),
                (
                    "60B",
                    1,
                    [
                        ("DEPTH", 1, 1, [100.0, 101.0]),
                        ("TENS", 1, 1, [60.0, 61.0]),
                    ],
                ),
            ]
        )
    )
    mapping = yaml.safe_load(fixture.single_logfile.read_text(encoding="utf-8"))
    section = mapping["document"]["layout"]["log_sections"][0]
    section["tracks"][0]["title"] = "Main"
    section["data"]["source_path"] = "./ambiguous.dlis"
    section["data"]["source_format"] = "dlis"
    mapping["document"]["bindings"]["channels"] = []
    fixture.single_logfile.write_text(yaml.safe_dump(mapping, sort_keys=False), encoding="utf-8")
    document = _document(fixture.single_logfile)
    source_digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    loaded = LogfileSourceLoader(runtime_root=REPO_ROOT).load(source_path, "dlis")
    source = SourceContext(
        candidate_id="ambiguous-source",
        handle="source-1",
        labels=(source_path.name,),
        canonical_path=str(source_path),
        source_format="dlis",
        inspection_state="inspected",
        revision_token=file_revision_token(source_path),
        source_content_sha256=source_digest,
        channels=loaded.channels,
        dlis_frames=loaded.dlis_frames,
        dlis_logical_files=loaded.dlis_logical_files,
    )
    section_spec = document.sections[0]
    track_spec = section_spec.tracks[0]
    snapshot_id = "c" * 64
    section_context = ResolvedSectionContext(
        task_index=0,
        section_id=section_spec.id,
        section_handle="section-main",
        snapshot_id=snapshot_id,
        sources=(source,),
        existing_tracks=(
            ExistingTrackContext(
                handle="track-main",
                track_id=track_spec.id,
                title="Main",
                kind="normal",
            ),
        ),
    )
    operations = tuple(
        SemanticOperation(
            local_ref=f"add_tens_{index}",
            scope_ref="main_log",
            verb="CREATE",
            object_kind="binding",
            semantic_ref=f"main_binding_{index}",
            target_clue="Main",
        )
        for index in (1, 2)
    )
    task = SectionTask(
        goal="Add two request-owned TENS bindings.",
        capability_ids=("section.log_plot", "track.normal", "binding.curve"),
        existing_section_hint="Main Log",
        scope_ref="main_log",
        operations=operations,
    )
    entries = tuple(
        WorkerOperationContractEntry(
            operation_id=f"{index:024x}",
            operation_ref=f"add_tens_{index}",
            operation_type="ADD_BINDING",
            scope_ref="main_log",
            target_handle="track-main",
            binding_handle=f"main.binding.{index}",
            binding_id=f"host-binding-{index}",
            requested_channel="TENS",
            source_handle="source-1",
            requirement_ids=(f"{index + 10:024x}",),
        )
        for index in (1, 2)
    )
    operation_contract = SectionOperationContract(
        request_sha256="a" * 64,
        scope_ref="main_log",
        snapshot_id=snapshot_id,
        operations=entries,
        operation_schema_sha256="b" * 64,
    )
    invocations = {
        entry.operation_id: SparseOperationInvocation(
            operation_handle=entry.operation_id,
            arguments={"minimum": 0.0} if mixed_disposition and index == 1 else {},
        )
        for index, entry in enumerate(entries, start=1)
    }
    worker = CanonicalSectionWorker(backend=_SparseNotebookBackend(_plan(section_operations=[])))

    staged, issues = worker._materialize_sparse_invocations(
        invocations,
        expected={entry.operation_id: entry for entry in entries},
        task=task,
        task_index=0,
        section_context=section_context,
        document=document,
        work_contract=SectionWorkContract(
            snapshot_id=snapshot_id,
            target=SectionWorkTarget(
                kind="existing_section",
                title="Main Log",
                handle="section-main",
            ),
            required_action="add_binding",
        ),
        operation_contract=operation_contract,
        logical_call_index=1,
        attempt=1,
    )
    result = _sparse_operation_failure_from_issues(issues)

    assert staged == []
    assert len(issues) == (3 if mixed_disposition else 2)
    assert len(result.diagnostics) == len(issues)
    choices = [slot for diagnostic in result.diagnostics for slot in diagnostic.physical_choices]
    assert len(choices) == 2
    assert len({slot["binding"] for slot in choices}) == 2
    assert all({item["frame"] for item in slot["candidates"]} == {"10B", "60B"} for slot in choices)
    if mixed_disposition:
        assert [issue["disposition"] for issue in issues] == [
            "CORRECT_INVOCATION",
            "CLARIFY_USER",
            "CLARIFY_USER",
        ]
        assert result.diagnostics[0].physical_choices == ()


def test_sparse_batch_response_schema_does_not_advertise_discovery() -> None:
    """Proactive descriptors are the only supported sparse worker response mode."""
    schema = SparseOperationBatchResponse.model_json_schema()

    assert schema["properties"]["outcome"]["const"] == "invoke"
    assert "requested_family" not in schema["properties"]
    with pytest.raises(ValidationError):
        SparseOperationBatchResponse.model_validate(
            {
                "outcome": "discover",
                "requested_family": "add_scalar_curve",
                "invocations": [],
            }
        )


@pytest.mark.parametrize(
    ("residual_clause", "model_owned"),
    [
        ("widen the scale by 25%", True),
        ("expanded by approximately 25% on either side of its current midpoint", True),
        ("increase its line width by 25%", False),
        ("set its opacity to 25%", False),
        ("widen it by 25%", False),
    ],
)
def test_percentage_scale_interpretation_requires_a_grounded_scale_object(
    residual_clause: str,
    model_owned: bool,
) -> None:
    """Only a percentage explicitly related to scale can authorize endpoints."""
    from wellplot.agent.code_mode.obligations import (
        ObligationState,
        compile_request_contract,
        model_interpreted_scale_endpoint_ids,
    )

    request = f"In Main Log, change the GR curve scale to linear, {residual_clause}."
    compilation = compile_request_contract(request)
    endpoint_ids = model_interpreted_scale_endpoint_ids(compilation.requirements.requirements)

    expected_status = "EXTRACTION_COMPLETE" if model_owned else "UNRESOLVED_SUPPORTED"
    assert compilation.status.value == expected_status
    endpoint_obligations = tuple(
        item
        for item in compilation.requirements.requirements
        if item.field in {"scale_minimum", "scale_maximum"}
        and item.state is ObligationState.UNRESOLVED
    )
    if model_owned:
        assert len(endpoint_ids) == 2
        assert {item.field for item in endpoint_obligations} == {
            "scale_minimum",
            "scale_maximum",
        }
        assert all(
            item.requirement_id in endpoint_ids
            and item.provenance[0].derivation == "MODEL_SCIENTIFIC_INTERPRETATION"
            for item in endpoint_obligations
        )
    else:
        assert not endpoint_ids
        assert len(endpoint_obligations) == 2
        assert all(item.provenance[0].derivation == "DIRECT" for item in endpoint_obligations)


def test_sparse_report_failure_redacts_untrusted_operation_identity() -> None:
    """Public sparse report diagnostics never echo arbitrary operation handles."""
    result = _sparse_report_failure(
        "operation_handle_unauthorized",
        "Rejected an operation identity.",
        issue={
            "operation_handle": "/private/well/report-op",
            "parameter_path": "operation_handle",
            "received": "/private/well/report-op",
            "received_origin": "MODEL_OUTPUT",
            "code": "operation_handle_unauthorized",
            "parameter_owner": "MODEL_OUTPUT",
            "disposition": "FAIL_CLOSED",
        },
    )

    issue = result.diagnostics[0].operation_issue
    assert issue is not None
    assert issue["operation_handle"] == "[redacted-operation-handle]"
    assert issue["received"] == "[redacted]"
    assert "/private/" not in json.dumps(issue)


def test_sparse_operation_diagnostics_are_bounded_and_label_value_origin() -> None:
    """Diagnostics expose only safe values and distinguish host facts from model output."""
    entry = WorkerOperationContractEntry(
        operation_id="x" * 64,
        operation_ref="scale_update",
        operation_type="UPDATE_CURVE_SCALE",
        scope_ref="main_log",
        target_handle="curve-1",
        requested_scale=SectionWorkScale(kind="linear", minimum=0, maximum=100),
        requirement_ids=("a" * 24,),
    )
    host_issue = _sparse_operation_issue(
        entry,
        code="operation_contract_invalid",
        message="Host validation rejected the operation.",
        parameter_path="scale.minimum",
        received={
            "minimum": 5,
            "private_path": "/private/well/secret.dlis",
            "physical_ref": {"source_id": "/private/source.dlis"},
        },
        received_origin="HOST_CONTRACT",
        parameter_owner="HOST_CONTRACT",
        disposition="HOST_FAILURE",
    )
    model_issue = _sparse_operation_issue(
        entry,
        code="scale_endpoint_invalid",
        message="Model value rejected.",
        parameter_path="scale.minimum",
        received=0,
        received_origin="MODEL_OUTPUT",
        parameter_owner="MODEL_SCIENTIFIC_ARGUMENT",
        disposition="CORRECT_INVOCATION",
    )
    choice_issue = _sparse_operation_issue(
        entry,
        code="physical_channel_clarification",
        message="Select one representation.",
        parameter_path="channel",
        received="TENS",
        received_origin="COMPILER_ESTABLISHED_FACT",
        parameter_owner="COMPILER_ESTABLISHED_FACT",
        disposition="CLARIFY_USER",
        physical_choices=(
            {
                "section": "Main",
                "source": "/private/well/CBL_Main.dlis",
                "track": "track_main",
                "binding": "binding_tens",
                "channel": "TENS",
                "candidates": [
                    {
                        "handle": "b" * 64,
                        "unit": "mV",
                        "frame": "60B",
                        "logical_file": 0,
                        "channel_object": "T.CHANNEL-I.TENS-O.1-C.1",
                        "physical_ref": "/private/well/physical-ref",
                    }
                ],
            },
        ),
    )
    encoded = json.dumps(host_issue)

    assert host_issue["received"] == {"minimum": 5}
    assert host_issue["received_origin"] == "HOST_CONTRACT"
    assert host_issue["operation_handle"] == "[redacted-operation-handle]"
    assert "/private/" not in encoded
    assert "physical_ref" not in encoded
    assert model_issue["received_origin"] == "MODEL_OUTPUT"
    projected_choice = choice_issue["physical_choices"][0]
    assert "source" not in projected_choice
    candidate = projected_choice["candidates"][0]
    assert candidate == {
        "handle": "b" * 64,
        "unit": "mV",
        "frame": "60B",
        "logical_file": 0,
    }
    assert "physical_ref" not in json.dumps(choice_issue)
    assert "channel_object" not in json.dumps(choice_issue)
    assert "/private/" not in json.dumps(choice_issue)


def test_notebook_mixed_report_delegation_and_sparse_scale_updates(
    repo_tmp_root: Path,
) -> None:
    """Compile, apply, persist, reload, and render a mixed report/scale request."""
    fixture = create_mcp_fixture_paths(repo_tmp_root / "fixture")
    source_mapping = yaml.safe_load(fixture.single_logfile.read_text(encoding="utf-8"))
    source_mapping["document"]["layout"]["heading"] = {
        "enabled": True,
        "general_fields": [{"key": "company", "label": "Company", "value": "Original Company"}],
    }
    fixture.single_logfile.write_text(
        yaml.safe_dump(source_mapping, sort_keys=False), encoding="utf-8"
    )
    source_bytes = fixture.single_logfile.read_bytes()
    output = _new_output_path(fixture.single_logfile)
    before = _document(fixture.single_logfile)
    request = (
        "Set the report metadata to:\nCompany: Compiler Lab.\n\n"
        "In Main Log, set the GR curve scale to linear 5 to 125. "
        "On Main Log, set the CALI curve scale to linear 0 to 10."
    )
    planner = _plan(
        report_delegation=True,
        section_operations=[
            {
                "local_ref": "set_gr_scale",
                "scope_ref": "main_log",
                "verb": "SET",
                "object_kind": "binding",
                "target_clue": "GR",
                "field_values": [{"field": "scale_minimum", "state": "SET", "value": 5.0}],
            },
            {
                "local_ref": "set_cali_scale",
                "scope_ref": "main_log",
                "verb": "SET",
                "object_kind": "binding",
                "target_clue": "CALI",
                "field_values": [{"field": "scale_minimum", "state": "SET", "value": 0.0}],
            },
        ],
    )
    backend = _SparseNotebookBackend(
        planner,
        arguments_by_family_sequence={
            "update_curve_scale": [
                {"GR": {"minimum": 0.0}, "CALI": {}},
                {"GR": {}},
            ]
        },
    )
    compile_results: list[object] = []
    facade = create_canonical_compile_facade(
        backend=backend,
        server_root=REPO_ROOT,
        result_callback=compile_results.append,
    )
    notebook = DirectNotebookSession(
        session=AgentSession(
            compiler=facade,
            config=AgentSessionConfig(timeout_seconds=30, temperature=0, max_output_tokens=4096),
        ),
        provider="provider-free-test-double",
        model="provider-free-test-double",
        credential_source=None,
        server_root=REPO_ROOT,
    )
    persisted: list[Path] = []
    persist = mcp_service.persist_authoring_document

    def observe_persist(*args: object, logfile_path: Path, **kwargs: object) -> object:
        result = persist(*args, logfile_path=logfile_path, **kwargs)
        persisted.append(logfile_path)
        return result

    with patch.object(mcp_service, "persist_authoring_document", observe_persist):
        result = asyncio.run(
            notebook.revise(
                feedback=request,
                logfile_path=output,
            )
        )

    assert result.report_facts["success"] is True, result.report_facts["compilation"]
    assert persisted == [output]
    assert [model.__name__ for _, model in backend.calls] == [
        "_PlannerWirePlan",
        "SparseOperationBatchResponse",
        "SparseOperationBatchResponse",
        "SparseOperationBatchResponse",
    ]
    assert result.response_agent_status == "not_requested"
    assert result.report_preview_png.startswith(b"\x89PNG\r\n\x1a\n")
    assert result.section_preview_png.startswith(b"\x89PNG\r\n\x1a\n")
    assert result.report_facts["host_stage_evidence"]["persistence"] == "PASS"
    assert result.report_facts["host_stage_evidence"]["reload"] == "PASS"
    assert result.report_facts["host_stage_evidence"]["render"] == "PASS"

    after = _document(output)
    company = next(item for item in after.header.general_fields if item.key == "company")
    assert company.value.value == "Compiler Lab"
    assert _binding_signatures(before) == _binding_signatures(after)
    scales = {
        binding.channel: binding.scale
        for section in after.sections
        for track in section.tracks
        for binding in track.bindings
        if binding.channel in {"GR", "CALI"}
    }
    assert scales["GR"].kind.value == "linear"
    assert (scales["GR"].minimum, scales["GR"].maximum) == (5.0, 125.0)
    assert scales["CALI"].kind.value == "linear"
    assert (scales["CALI"].minimum, scales["CALI"].maximum) == (0.0, 10.0)
    assert fixture.single_logfile.read_bytes() == source_bytes

    assert len(compile_results) == 1
    assert [model.__name__ for _, model in backend.calls].count("SparseOperationBatchResponse") == 3
    sparse_payloads = [
        json.loads(request_item.user_prompt) for request_item, _ in backend.calls[1:]
    ]
    report_prompt = next(item for item in sparse_payloads if "report_scope" in item)
    section_prompt = next(item for item in sparse_payloads if "section_scope" in item)
    correction_prompt = next(item for item in sparse_payloads if "operation_issues" in item)
    (report_descriptor,) = report_prompt["operation_descriptors"]
    assert report_descriptor["family"] == "set_report_metadata"
    assert report_descriptor["parameters"][0]["name"] == "metadata"
    assert report_descriptor["parameters"][0]["value"] == "Compiler Lab"
    assert report_descriptor["parameters"][0]["owner"] == "COMPILER_ESTABLISHED_FACT"
    assert "delegation" not in json.dumps(report_prompt)
    report_call_index = next(
        index
        for index, (request_item, model) in enumerate(backend.calls)
        if model is SparseOperationBatchResponse
        if "report_scope" in json.loads(request_item.user_prompt)
    )
    assert backend.responses[report_call_index]["invocations"] == [
        {
            "operation_handle": report_descriptor["operation_handle"],
            "arguments": {},
        }
    ]
    assert {item["family"] for item in section_prompt["operation_descriptors"]} == {
        "update_curve_scale"
    }
    assert len(section_prompt["operation_descriptors"]) == 2
    section_descriptors = section_prompt["operation_descriptors"]
    section_handle_channels = {
        item["operation_handle"]: item["inspected_target"]["channel"]
        for item in section_descriptors
    }
    assert len(section_handle_channels) == 2
    assert set(section_handle_channels.values()) == {"GR", "CALI"}
    assert len(report_prompt["operation_descriptors"]) == 1
    assert len(correction_prompt["operation_descriptors"]) == 1
    assert len(correction_prompt["operation_issues"]) == 1
    issue = correction_prompt["operation_issues"][0]
    assert issue["parameter_path"] == "scale.minimum"
    assert issue["parameter_owner"] == "COMPILER_ESTABLISHED_FACT"
    assert issue["received_origin"] == "MODEL_OUTPUT"
    assert issue["received"] == 0.0
    assert issue["disposition"] == "CORRECT_INVOCATION"
    initial_handles = {item["operation_handle"] for item in section_prompt["operation_descriptors"]}
    (corrected_descriptor,) = correction_prompt["operation_descriptors"]
    assert corrected_descriptor["operation_handle"] == issue["operation_handle"]
    assert corrected_descriptor["operation_handle"] in initial_handles
    assert corrected_descriptor["inspected_target"]["channel"] == "GR"
    assert len(initial_handles - {corrected_descriptor["operation_handle"]}) == 1
    section_call_index = next(
        index
        for index, (request_item, model) in enumerate(backend.calls)
        if model is SparseOperationBatchResponse
        if "section_scope" in json.loads(request_item.user_prompt)
    )
    section_response = backend.responses[section_call_index]
    from jsonschema import Draft202012Validator

    wire_schema = backend.calls[section_call_index][0].wire_schema
    assert wire_schema is not None
    Draft202012Validator.check_schema(wire_schema)
    validator = Draft202012Validator(wire_schema)
    assert not validator.is_valid(section_response)
    valid_invocations = [
        {key: value for key, value in invocation.items() if key != "arguments"}
        if invocation["operation_handle"] == corrected_descriptor["operation_handle"]
        else invocation
        for invocation in section_response["invocations"]
    ]
    assert validator.is_valid({"outcome": "invoke", "invocations": valid_invocations})
    assert {item["operation_handle"] for item in section_response["invocations"]} == set(
        section_handle_channels
    )
    first_pass_arguments = {
        section_handle_channels[invocation["operation_handle"]]: invocation["arguments"]
        for invocation in section_response["invocations"]
    }
    assert first_pass_arguments == {"GR": {"minimum": 0.0}, "CALI": {}}
    correction_call_index = next(
        index
        for index, (request_item, model) in enumerate(backend.calls)
        if model is SparseOperationBatchResponse
        if "operation_issues" in json.loads(request_item.user_prompt)
    )
    assert backend.responses[correction_call_index]["invocations"][0]["arguments"] == {}
    correction_schema = backend.calls[correction_call_index][0].wire_schema
    assert correction_schema is not None
    correction_validator = Draft202012Validator(correction_schema)
    assert correction_validator.is_valid(backend.responses[correction_call_index])
    assert not correction_validator.is_valid(
        {
            "outcome": "invoke",
            "invocations": [
                {"operation_handle": next(iter(initial_handles - {issue["operation_handle"]}))}
            ],
        }
    )

    actual_user_prompt_sizes = {
        "report": len(
            next(
                request_item.user_prompt
                for request_item, _ in backend.calls[1:]
                if "report_scope" in json.loads(request_item.user_prompt)
            ).encode("utf-8")
        ),
        "section": len(
            next(
                request_item.user_prompt
                for request_item, _ in backend.calls[1:]
                if "section_scope" in json.loads(request_item.user_prompt)
            ).encode("utf-8")
        ),
    }
    assert actual_user_prompt_sizes["report"] > 0
    assert actual_user_prompt_sizes["section"] > 0


@pytest.mark.parametrize(
    "case",
    [
        "valid",
        "conflicting_parent",
        "invalid",
        "zero",
        "out_of_bounds",
        "wrong_target",
        "stale",
        "stale_curve",
    ],
)
def test_notebook_scale_descriptor_retains_model_owned_interpretation(
    repo_tmp_root: Path,
    case: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unresolved scale interpretation is model-owned only within its host scope."""
    fixture = create_mcp_fixture_paths(repo_tmp_root / "scale-fixture")
    source_digest = hashlib.sha256(fixture.las_path.read_bytes()).hexdigest()
    mapping = yaml.safe_load(fixture.single_logfile.read_text(encoding="utf-8"))
    mapping["version"] = 2
    column_by_channel = {"CBL": 1, "VDL": 2, "GR": 3, "CALI": 4, "RT": 5}
    for binding in mapping["document"]["bindings"]["channels"]:
        binding["physical_ref"] = asdict(
            PhysicalChannelRef(
                str(fixture.las_path),
                LASChannelAddress(column_by_channel[binding["channel"]]),
                source_digest,
            )
        )
    gr_binding = next(
        item for item in mapping["document"]["bindings"]["channels"] if item["channel"] == "GR"
    )
    gr_binding["scale"] = {
        "kind": "linear",
        "min": 0.0,
        "max": 100.0,
    }
    gr_binding["physical_ref"] = asdict(
        PhysicalChannelRef(
            str(fixture.las_path),
            LASChannelAddress(3),
            source_digest,
        )
    )
    fixture.single_logfile.write_text(yaml.safe_dump(mapping, sort_keys=False), encoding="utf-8")
    source_bytes = fixture.single_logfile.read_bytes()
    output = _new_output_path(fixture.single_logfile)
    before = _document(fixture.single_logfile)
    gr_before = next(
        binding
        for section in before.sections
        for track in section.tracks
        for binding in track.bindings
        if binding.channel == "GR"
    )
    request = (
        "In Main Log, set the GR curve to a linear scale expanded by "
        "approximately 25% on either side of its current midpoint."
    )
    from wellplot.agent.code_mode.obligations import (
        ObligationState,
        compile_request_contract,
        model_interpreted_scale_endpoint_ids,
    )

    compiled_request = compile_request_contract(request)
    interpreted_endpoint_ids = model_interpreted_scale_endpoint_ids(
        compiled_request.requirements.requirements
    )
    assert compiled_request.status.value == "EXTRACTION_COMPLETE"
    assert len(interpreted_endpoint_ids) == 2
    assert {
        item.field
        for item in compiled_request.requirements.requirements
        if item.requirement_id in interpreted_endpoint_ids
    } == {"scale_minimum", "scale_maximum"}
    assert all(
        item.state is ObligationState.UNRESOLVED
        for item in compiled_request.requirements.requirements
        if item.requirement_id in interpreted_endpoint_ids
    )
    planner = _plan(
        section_operations=[
            {
                "local_ref": "expand_gamma_ray_scale",
                "scope_ref": "main_log",
                "verb": "SET",
                "object_kind": "binding",
                "target_clue": "GR",
                "field_values": [{"field": "scale_kind", "state": "SET", "value": "linear"}],
            }
        ]
    )
    backend = _SparseNotebookBackend(
        planner,
        arguments_by_family_sequence={
            "update_curve_scale": [
                {"GR": {"minimum": -25.0, "maximum": -25.0}},
                {"GR": {"minimum": -25.0, "maximum": 125.0}},
            ]
        },
    )
    planner["section_tasks"][0]["capability_ids"] = ["section.log_plot", "binding.curve"]
    if case == "conflicting_parent":
        planner["section_tasks"][0]["capability_ids"].append("track.reference")
    if case in {"invalid", "zero", "out_of_bounds", "wrong_target", "stale"}:
        from wellplot.agent.code_mode import workflow

        build_contract = workflow.build_section_operation_contract

        def tamper_contract(task: object, context: object, **kwargs: object) -> object:
            contract = build_contract(task, context, **kwargs)
            if case == "stale":
                return contract.model_copy(update={"snapshot_id": "stale-snapshot"})
            handles = {
                "invalid": "curve-bad",
                "zero": "curve-0",
                "out_of_bounds": "curve-99999",
                "wrong_target": next(
                    f"curve-{index}"
                    for index in range(1, len(context.existing_curves) + 1)
                    if f"curve-{index}" != contract.operations[0].target_handle
                ),
            }
            entry = contract.operations[0].model_copy(update={"target_handle": handles[case]})
            return contract.model_copy(update={"operations": (entry,)})

        monkeypatch.setattr(workflow, "build_section_operation_contract", tamper_contract)
    if case == "stale_curve":
        from wellplot.agent.code_mode import workflow

        resolve_curve = workflow.resolve_existing_curve

        def stale_curve(selector: object, context: object) -> object:
            return resolve_curve(selector, context).model_copy(update={"snapshot_id": "stale"})

        monkeypatch.setattr(workflow, "resolve_existing_curve", stale_curve)
    compile_results: list[object] = []
    facade = create_canonical_compile_facade(
        backend=backend,
        server_root=REPO_ROOT,
        result_callback=compile_results.append,
    )
    notebook = DirectNotebookSession(
        session=AgentSession(
            compiler=facade,
            config=AgentSessionConfig(timeout_seconds=30, temperature=0, max_output_tokens=4096),
        ),
        provider="provider-free-test-double",
        model="provider-free-test-double",
        credential_source=None,
        server_root=REPO_ROOT,
    )
    output_bytes = output.read_bytes()
    publications: list[Path] = []
    persist = mcp_service.persist_authoring_document

    def observe_persist(*args: object, logfile_path: Path, **kwargs: object) -> object:
        result = persist(*args, logfile_path=logfile_path, **kwargs)
        publications.append(logfile_path)
        return result

    with patch.object(mcp_service, "persist_authoring_document", observe_persist):
        result = asyncio.run(notebook.revise(feedback=request, logfile_path=output))

    if case != "valid":
        assert result.report_facts["success"] is False
        expected = (
            "existing_curve_capability_parent_conflict"
            if case == "conflicting_parent"
            else "existing_curve_snapshot_stale"
            if case in {"stale", "stale_curve"}
            else "existing_curve_handle_invalid"
        )
        assert expected in {
            item["code"] for item in result.report_facts["compilation"]["diagnostics"]
        }
        assert len(backend.calls) == 1
        assert output.read_bytes() == output_bytes
        assert fixture.single_logfile.read_bytes() == source_bytes
        assert not publications
        return

    assert result.report_facts["success"] is True, json.dumps(result.report_facts, indent=2)
    assert result.response_agent_status == "not_requested"
    assert [model.__name__ for _, model in backend.calls] == [
        "_PlannerWirePlan",
        "SparseOperationBatchResponse",
        "SparseOperationBatchResponse",
    ]
    payload = json.loads(backend.calls[1][0].user_prompt)
    (descriptor,) = payload["operation_descriptors"]
    assert descriptor["family"] == "update_curve_scale"
    assert descriptor["arguments_schema"]["required"] == ["minimum", "maximum"]
    assert set(descriptor["arguments_schema"]["properties"]) == {"minimum", "maximum"}
    parameters = {item["name"]: item for item in descriptor["parameters"]}
    assert parameters["scale.kind"]["owner"] == "COMPILER_ESTABLISHED_FACT"
    assert parameters["scale.minimum"]["owner"] == "MODEL_SCIENTIFIC_ARGUMENT"
    assert parameters["scale.maximum"]["owner"] == "MODEL_SCIENTIFIC_ARGUMENT"
    for field_name in ("minimum", "maximum"):
        parameter = parameters[f"scale.{field_name}"]
        assert parameter["provenance"] == "MODEL_SCIENTIFIC_INTERPRETATION"
        assert parameter["required"] is True
        assert parameter["omission"] == "localized_correction"
        assert "value" not in parameter
    descriptor_minimum_ids = parameters["scale.minimum"]["requirement_ids"]
    expected_minimum_ids = sorted(
        item.requirement_id
        for item in compiled_request.requirements.requirements
        if item.field == "scale_minimum" and item.requirement_id in interpreted_endpoint_ids
    )
    assert len(descriptor_minimum_ids) == 1
    assert descriptor_minimum_ids[0].startswith(f"{expected_minimum_ids[0]}.")
    scale_properties = SemanticScale.model_json_schema()["properties"]
    assert descriptor["arguments_schema"]["properties"]["minimum"] == scale_properties["minimum"]
    assert descriptor["arguments_schema"]["properties"]["maximum"] == scale_properties["maximum"]
    assert "operation_descriptors" in backend.calls[1][0].user_prompt
    assert str(REPO_ROOT) not in backend.calls[1][0].user_prompt

    correction_payload = json.loads(backend.calls[2][0].user_prompt)
    assert len(correction_payload["operation_descriptors"]) == 1
    assert correction_payload["operation_issues"][0]["code"] == "scale_endpoints_equal"
    assert correction_payload["operation_issues"][0]["parameter_owner"] == (
        "MODEL_SCIENTIFIC_ARGUMENT"
    )
    assert backend.responses[1]["invocations"][0]["arguments"] == {
        "minimum": -25.0,
        "maximum": -25.0,
    }
    assert backend.responses[2]["invocations"][0]["arguments"] == {
        "minimum": -25.0,
        "maximum": 125.0,
    }

    after = _document(output)
    gr_after = next(
        binding
        for section in after.sections
        for track in section.tracks
        for binding in track.bindings
        if binding.binding_id == gr_before.binding_id
    )
    assert gr_after.binding_id == gr_before.binding_id
    assert gr_after.physical_ref is not None
    assert gr_after.physical_ref.address == LASChannelAddress(3)
    assert gr_after.physical_ref.source_sha256 == source_digest
    assert gr_after.scale is not None
    assert (gr_after.scale.minimum, gr_after.scale.maximum) == (-25.0, 125.0)
    assert fixture.single_logfile.read_bytes() == source_bytes
    assert result.report_preview_png.startswith(b"\x89PNG\r\n\x1a\n")
    assert result.section_preview_png.startswith(b"\x89PNG\r\n\x1a\n")


def test_notebook_scale_type_only_preserves_state_and_unit_origin(
    repo_tmp_root: Path,
) -> None:
    """Native source units are identified without claiming scale-unit persistence."""
    fixture = create_mcp_fixture_paths(repo_tmp_root / "preserved-scale")
    source_digest = hashlib.sha256(fixture.las_path.read_bytes()).hexdigest()
    mapping = yaml.safe_load(fixture.single_logfile.read_text(encoding="utf-8"))
    mapping["version"] = 2
    columns = {"CBL": 1, "VDL": 2, "GR": 3, "CALI": 4, "RT": 5}
    for binding in mapping["document"]["bindings"]["channels"]:
        binding["physical_ref"] = asdict(
            PhysicalChannelRef(
                str(fixture.las_path),
                LASChannelAddress(columns[binding["channel"]]),
                source_digest,
            )
        )
    gr = next(
        binding
        for binding in mapping["document"]["bindings"]["channels"]
        if binding["channel"] == "GR"
    )
    gr["scale"] = {"kind": "linear", "min": 5.0, "max": 125.0, "reverse": True}
    fixture.single_logfile.write_text(yaml.safe_dump(mapping, sort_keys=False), encoding="utf-8")
    output = _new_output_path(fixture.single_logfile)
    planner = _plan(
        section_operations=[
            {
                "local_ref": "change_gr_scale_type",
                "scope_ref": "main_log",
                "verb": "SET",
                "object_kind": "binding",
                "target_clue": "GR",
                "field_values": [{"field": "scale_kind", "state": "SET", "value": "log"}],
            }
        ]
    )
    backend = _SparseNotebookBackend(planner)
    notebook = DirectNotebookSession(
        session=AgentSession(
            compiler=create_canonical_compile_facade(backend=backend, server_root=REPO_ROOT),
            config=AgentSessionConfig(timeout_seconds=30, temperature=0, max_output_tokens=4096),
        ),
        provider="provider-free-test-double",
        model="provider-free-test-double",
        credential_source=None,
        server_root=REPO_ROOT,
    )

    result = asyncio.run(
        notebook.revise(
            feedback="In Main Log, change the GR curve scale to log.",
            logfile_path=output,
        )
    )

    assert result.report_facts["success"] is True, result.report_facts["compilation"]["diagnostics"]
    assert len(backend.calls) == 2
    payload = json.loads(backend.calls[1][0].user_prompt)
    (descriptor,) = payload["operation_descriptors"]
    parameters = {item["name"]: item for item in descriptor["parameters"]}
    assert parameters["scale.kind"]["owner"] == "COMPILER_ESTABLISHED_FACT"
    for name in ("scale.minimum", "scale.maximum", "scale.reverse"):
        assert parameters[name]["owner"] == "PRESERVED_EXISTING_STATE"
        assert parameters[name]["provenance"] == "PRESERVE_EXISTING_STATE"
    assert parameters["scale.unit"]["owner"] == "COMPILER_ESTABLISHED_FACT"
    assert parameters["scale.unit"]["provenance"] == "INSPECTED_SOURCE_UNIT"
    assert parameters["scale.unit"]["value"] == "gAPI"
    after = _document(output)
    saved_gr = next(
        binding
        for section in after.sections
        for track in section.tracks
        for binding in track.bindings
        if binding.channel == "GR"
    )
    assert saved_gr.scale is not None
    assert saved_gr.scale.kind.value == "log"
    # The current persisted AuthoringScale schema intentionally has no unit field.
    assert saved_gr.scale.unit is None
    assert (
        saved_gr.scale.minimum,
        saved_gr.scale.maximum,
        saved_gr.scale.reverse,
    ) == (5.0, 125.0, True)


@pytest.mark.parametrize(
    ("persisted_unit", "expected_owner", "expected_provenance"),
    [
        ("display-unit", "PRESERVED_EXISTING_STATE", "PRESERVE_EXISTING_STATE"),
        ("gAPI", "PRESERVED_EXISTING_STATE", "PRESERVE_EXISTING_STATE"),
    ],
)
def test_operation_descriptor_keeps_persisted_scale_unit_provenance(
    persisted_unit: str,
    expected_owner: str,
    expected_provenance: str,
) -> None:
    """Persisted scale state stays distinct even when it matches the source unit."""
    snapshot_id = "c" * 64
    target_curve = ExistingCurveContext(
        track_id="track-main",
        track_title="Main",
        track_kind="normal",
        binding_id="binding-gr",
        channel="GR",
        scale_kind="linear",
        scale_minimum=5.0,
        scale_maximum=125.0,
        reverse=True,
        scale_unit=persisted_unit,
        source_unit="gAPI",
    )
    section_context = ResolvedSectionContext(
        task_index=0,
        section_id="main",
        section_handle="section-main",
        snapshot_id=snapshot_id,
        existing_curves=(target_curve,),
    )
    requested_scale = SectionWorkScale(
        kind="log",
        minimum=5.0,
        maximum=125.0,
        reverse=True,
        unit=persisted_unit,
    )
    operation_contract = SectionOperationContract(
        request_sha256="a" * 64,
        scope_ref="main_log",
        snapshot_id=snapshot_id,
        operations=(
            WorkerOperationContractEntry(
                operation_id="1" * 24,
                operation_ref="revise_gr_scale",
                operation_type="UPDATE_CURVE_SCALE",
                scope_ref="main_log",
                target_handle="curve-1",
                requested_scale=requested_scale,
                requirement_ids=("2" * 24,),
            ),
        ),
        operation_schema_sha256="b" * 64,
    )
    work_contract = SectionWorkContract(
        snapshot_id=snapshot_id,
        target=SectionWorkTarget(kind="existing_section", handle="section-main"),
        required_action="update_curve_scale",
        required_scale=requested_scale,
    )

    (descriptor,) = project_section_operation_descriptors(
        work_contract,
        operation_contract,
        section_context=section_context,
    )
    parameters = {item["name"]: item for item in descriptor["parameters"]}

    assert parameters["scale.unit"]["owner"] == expected_owner
    assert parameters["scale.unit"]["provenance"] == expected_provenance
    assert parameters["scale.unit"]["value"] == persisted_unit
    assert descriptor["inspected_target"]["unit"] == "gAPI"


@pytest.mark.parametrize(
    ("stimulus", "clarification_kind"),
    [
        (
            "In Main Log, change the GR curve scale to log, widen it.",
            "scale_interpretation",
        ),
        (
            "In Main Log, change the GR curve scale to linear, increase its line width by 25%.",
            "scale_interpretation",
        ),
        (
            "In Main Log, change the GR curve scale to linear, set its opacity to 25%.",
            "scale_interpretation",
        ),
        (
            "In Main Log, change the GR curve scale to log, reverse its direction.",
            "scale_interpretation",
        ),
        (
            "In Main Log, set the GR curve scale to log 0 to 100.",
            "scale_values",
        ),
    ],
)
def test_notebook_unresolved_or_invalid_scale_request_clarifies_without_generation(
    repo_tmp_root: Path,
    stimulus: str,
    clarification_kind: str,
) -> None:
    """Unrecognized scale semantics and invalid explicit scales never silently preserve."""
    fixture = create_mcp_fixture_paths(repo_tmp_root / clarification_kind)
    output = _new_output_path(fixture.single_logfile)
    before_bytes = output.read_bytes()
    backend = _SparseNotebookBackend(_plan(section_operations=[]))
    notebook = DirectNotebookSession(
        session=AgentSession(
            compiler=create_canonical_compile_facade(backend=backend, server_root=REPO_ROOT),
            config=AgentSessionConfig(timeout_seconds=30, temperature=0, max_output_tokens=4096),
        ),
        provider="provider-free-test-double",
        model="provider-free-test-double",
        credential_source=None,
        server_root=REPO_ROOT,
    )

    result = asyncio.run(notebook.revise(feedback=stimulus, logfile_path=output))

    assert result.needs_clarification
    assert result.needs_clarification[0]["kind"] == clarification_kind
    assert backend.calls == []
    assert output.read_bytes() == before_bytes


@pytest.mark.parametrize(
    ("sparse_response", "expected_code"),
    [
        ({"outcome": "invoke", "invocations": []}, "operation_correction_incomplete"),
        ({"test_handle_from_stale_snapshot": True}, "operation_handle_unauthorized"),
        (
            {"test_duplicate_first_handle": True},
            "operation_handle_duplicate",
        ),
        (
            {
                "outcome": "invoke",
                "invocations": [{"operation_handle": "not-host-issued", "arguments": {}}],
            },
            "operation_handle_unauthorized",
        ),
    ],
)
def test_notebook_rejects_unauthorized_or_redundant_sparse_requests(
    repo_tmp_root: Path,
    sparse_response: dict[str, object],
    expected_code: str,
) -> None:
    """Duplicate and invalid host-operation handles fail before publication."""
    fixture = create_mcp_fixture_paths(repo_tmp_root / expected_code)
    source_mapping = yaml.safe_load(fixture.single_logfile.read_text(encoding="utf-8"))
    source_mapping["document"]["layout"]["log_sections"][0]["tracks"][0]["title"] = "Main"
    source_mapping["document"]["bindings"]["channels"] = [
        item
        for item in source_mapping["document"]["bindings"]["channels"]
        if item["channel"] != "GR"
    ]
    fixture.single_logfile.write_text(
        yaml.safe_dump(source_mapping, sort_keys=False), encoding="utf-8"
    )
    source_bytes = fixture.single_logfile.read_bytes()
    output = _new_output_path(fixture.single_logfile)
    output_bytes = output.read_bytes()
    planner = _plan(
        section_operations=[
            {
                "local_ref": "add_gr",
                "scope_ref": "main_log",
                "verb": "CREATE",
                "object_kind": "binding",
                "semantic_ref": "new_gr_binding",
                "target_clue": "Main",
                "field_values": [],
            }
        ]
    )
    backend = _SparseNotebookBackend(
        planner,
        sparse_response_overrides=[sparse_response, sparse_response],
    )
    facade = create_canonical_compile_facade(backend=backend, server_root=REPO_ROOT)
    notebook = DirectNotebookSession(
        session=AgentSession(
            compiler=facade,
            config=AgentSessionConfig(timeout_seconds=30, temperature=0, max_output_tokens=4096),
        ),
        provider="provider-free-test-double",
        model="provider-free-test-double",
        credential_source=None,
        server_root=REPO_ROOT,
    )
    publications: list[Path] = []
    persist = mcp_service.persist_authoring_document

    def observe_persist(*args: object, logfile_path: Path, **kwargs: object) -> object:
        result = persist(*args, logfile_path=logfile_path, **kwargs)
        publications.append(logfile_path)
        return result

    with patch.object(mcp_service, "persist_authoring_document", observe_persist):
        result = asyncio.run(notebook.revise(feedback="Add GR to Main.", logfile_path=output))

    assert result.report_facts["success"] is False
    assert expected_code in {
        item["code"] for item in result.report_facts["compilation"]["diagnostics"]
    }
    expected_models = [
        "_PlannerWirePlan",
        "SparseOperationBatchResponse",
    ]
    if expected_code == "operation_correction_incomplete":
        expected_models.append("SparseOperationBatchResponse")
        correction = json.loads(backend.calls[-1][0].user_prompt)
        assert correction["operation_issues"][0]["code"] == "operation_invocation_missing"
    assert [model.__name__ for _, model in backend.calls] == expected_models
    assert publications == []
    assert output.read_bytes() == output_bytes
    assert fixture.single_logfile.read_bytes() == source_bytes


@pytest.mark.parametrize(
    ("arguments", "expected_code", "disposition"),
    [
        (
            {"minimum": None, "maximum": 10.0},
            "operation_argument_null_unsupported",
            "CORRECT_INVOCATION",
        ),
        (
            {"minimum": 1.0, "maximum": 10.0},
            "operation_descriptor_inconsistent",
            "HOST_FAILURE",
        ),
    ],
)
def test_sparse_scale_provenance_distinguishes_null_from_host_failure(
    arguments: dict[str, object],
    expected_code: str,
    disposition: str,
) -> None:
    """Null is not a clear; inconsistent host ownership is never model-corrected."""
    entry = WorkerOperationContractEntry(
        operation_id="operation-scale-gr",
        operation_ref="scale_gr",
        operation_type="UPDATE_CURVE_SCALE",
        scope_ref="main_log",
        target_handle="curve-1",
        requested_scale=SectionWorkScale(kind="linear"),
        model_owned_parameters=("scale.minimum", "scale.maximum"),
        requirement_ids=("requirement-scale-gr",),
    )
    if expected_code == "operation_descriptor_inconsistent":
        entry = entry.model_copy(update={"model_owned_parameters": ("scale.minimum",)})
    invocation = SparseOperationInvocation(
        operation_handle=entry.operation_id,
        arguments=arguments,
    )

    action, issue = _materialize_sparse_action(entry, invocation)

    assert action is None
    assert issue is not None
    assert issue["code"] == expected_code
    assert issue["disposition"] == disposition
