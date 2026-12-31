"""Provider-free qualification of canonical section-template fragments."""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import yaml
from pydantic import ValidationError
from tests._mcp_fixtures import REPO_ROOT, create_mcp_fixture_paths

from dlis_synthetic import build as build_dlis
from wellplot.agent.code_mode.planner import _PlannerWirePlan
from wellplot.agent.code_mode.section_templates import (
    SectionTemplateEnvelope,
    SectionTemplateError,
    SectionTemplateSelection,
    instantiate_section_template,
    load_section_template,
)
from wellplot.agent.code_mode.semantic_actions import SparseOperationBatchResponse
from wellplot.agent.composition import create_canonical_compile_facade
from wellplot.agent.direct_notebook import DirectNotebookSession, _load_document_context
from wellplot.agent.providers.base import ProviderMetrics, StructuredGenerationResult
from wellplot.agent.providers.response_diagnostics import (
    ProviderResponseFailureReason,
    StructuredResponseProviderError,
)
from wellplot.agent.session import AgentSession, AgentSessionConfig
from wellplot.logfile import load_datasets_for_logfile, load_logfile
from wellplot.mcp import service as mcp_service
from wellplot.model.channels import LASChannelAddress


def _scale_plan() -> dict[str, object]:
    """Return the ordinary planner operation for a later CBL scale edit."""
    scope = "main_pass"
    return {
        "version": "wellplot.semantic-plan.v2",
        "summary": "Set the CBL curve scale in Main Pass.",
        "section_tasks": [
            {
                "goal": "Set the requested scale on the existing CBL binding.",
                "capability_ids": ["section.log_plot", "track.normal", "binding.curve"],
                "existing_section_hint": "Main Pass",
                "requirements": [],
                "constraints": [],
                "scope_ref": scope,
                "operations": [
                    {
                        "local_ref": "set_cbl_scale",
                        "scope_ref": scope,
                        "verb": "SET",
                        "object_kind": "binding",
                        "target_clue": "CBL",
                        "field_values": [
                            {"field": "scale_kind", "state": "SET", "value": "linear"}
                        ],
                    }
                ],
            }
        ],
    }


def _selection(
    *,
    section_slot: str = "main",
    role_channels: dict[str, str] | None = None,
    template_id: str = "wellplot.cbl.section.v1",
) -> dict[str, object]:
    """Return one sparse worker-facing template choice."""
    return {
        "action": "reconstruct",
        "section": {
            "template_id": template_id,
            "section_slot": section_slot,
            "role_channels": role_channels or {"cbl_amplitude": "CBL"},
        },
    }


def _creation_request(source_name: str = "fixture.las") -> str:
    """Return the explicit scientific roles exercised by the CBL fragment."""
    return (
        "Create a cement-bond logging section named Main Pass from "
        f"{source_name} with a depth reference track and a CBL amplitude curve."
    )


def _compact_creation_plan(
    *, include_reference: bool = True, include_curve: bool = True
) -> dict[str, object]:
    objectives = []
    if include_reference:
        objectives.append({"kind": "reference_track", "evidence": "depth reference track"})
    if include_curve:
        objectives.append(
            {"kind": "scalar_curve", "channel": "CBL", "evidence": "CBL amplitude curve"}
        )
    objectives.append(
        {"kind": "include_channel", "channel": "VDL", "evidence": "Use the VDL channel."}
    )
    return {
        "version": "wellplot.semantic-plan.v2",
        "summary": "Create the requested section.",
        "section_tasks": [
            {
                "goal": "Create the requested section.",
                "existing_section_hint": None,
                "composition_intent": {"objectives": objectives},
            }
        ],
    }


def _creation_plan(
    source_name: str = "fixture.las",
    *,
    include_reference: bool = True,
    include_vdl: bool = False,
) -> dict[str, object]:
    """Construct the new wire form; source and capabilities are host-owned."""
    del source_name, include_vdl
    plan = _compact_creation_plan(include_reference=include_reference)
    objectives = plan["section_tasks"][0]["composition_intent"]["objectives"]
    objectives[:] = [item for item in objectives if item["kind"] != "include_channel"]
    return plan


def _captured_option_b_response(filename: str, expected_sha256: str) -> dict[str, object]:
    """Load an assistant-content fixture and verify its captured live digest."""
    path = REPO_ROOT / "tests/fixtures/s06_pq" / filename
    response = json.loads(path.read_text(encoding="utf-8"))
    compact = json.dumps(response, separators=(",", ":")).encode()
    assert hashlib.sha256(compact).hexdigest() == expected_sha256
    return response


class _TemplateNotebookBackend:
    """Mock provider responses while preserving the canonical notebook call path."""

    def __init__(
        self,
        plans: list[dict[str, object]],
        selections: list[dict[str, object]],
        *,
        before_section_response: Callable[[], None] | None = None,
    ) -> None:
        self.plans = plans
        self.selections = selections
        self.before_section_response = before_section_response
        self.calls: list[tuple[str, str]] = []
        self.plan_index = 0

    async def generate_structured(
        self, request: object, *, response_model: type[Any]
    ) -> StructuredGenerationResult[Any]:
        """Return typed mock output for planner, reconstruct, and sparse workers."""
        model_name = response_model.__name__
        self.calls.append((model_name, request.user_prompt))
        if response_model is _PlannerWirePlan:
            raw = self.plans[self.plan_index]
            self.plan_index += 1
        elif model_name == "ReconstructSectionAction":
            if self.before_section_response is not None:
                self.before_section_response()
            raw = self.selections.pop(0)
            prompt = json.loads(request.user_prompt)
            assert prompt["section_templates"][0]["template_id"] == ("wellplot.cbl.section.v1")
            assert prompt["section_templates"][0]["roles"][0]["role_id"] == ("cbl_amplitude")
            assert "source_path" not in json.dumps(prompt["section_templates"])
        elif response_model is SparseOperationBatchResponse:
            payload = json.loads(request.user_prompt)
            raw = {
                "outcome": "invoke",
                "invocations": [
                    {
                        "operation_handle": item["operation_handle"],
                        "arguments": {},
                    }
                    for item in payload["operation_descriptors"]
                ],
            }
        else:
            raise AssertionError(f"Unexpected canonical worker model: {model_name}")
        try:
            value = response_model.model_validate(raw)
        except ValidationError as error:
            raise StructuredResponseProviderError(
                "Mock response did not validate.",
                response_reason=ProviderResponseFailureReason.SCHEMA_VALIDATION,
            ) from error
        return StructuredGenerationResult(value=value, metrics=ProviderMetrics())


def _notebook(backend: _TemplateNotebookBackend) -> DirectNotebookSession:
    """Build the existing canonical notebook composition with a mocked backend."""
    return DirectNotebookSession(
        session=AgentSession(
            compiler=create_canonical_compile_facade(backend=backend, server_root=REPO_ROOT),
            config=AgentSessionConfig(
                timeout_seconds=30,
                temperature=0,
                max_output_tokens=4096,
            ),
        ),
        provider="provider-free-test-double",
        model="provider-free-test-double",
        credential_source=None,
        server_root=REPO_ROOT,
    )


@pytest.fixture
def repo_tmp_root() -> Path:
    """Keep notebook sources and outputs under the canonical test root."""
    with tempfile.TemporaryDirectory(dir=REPO_ROOT, prefix="section-template-") as directory:
        yield Path(directory)


def _copy_seed(source: Path) -> Path:
    """Make a private candidate document beside its relative source asset."""
    output = source.parent / "candidate.log.yaml"
    shutil.copyfile(source, output)
    return output


@pytest.mark.parametrize(
    (
        "planner_reference",
        "planner_curve",
        "worker_reference",
        "worker_curve",
        "expected",
        "vdl_kind",
    ),
    [
        (True, True, True, True, True, "array"),
        (True, True, False, True, False, "array"),
        (True, True, True, False, False, "array"),
        # The compiler does not independently discover the omitted curve.
        (True, False, True, False, True, "array"),
        (True, True, True, True, True, "scalar"),
    ],
)
def test_compact_composition_notebook(
    repo_tmp_root: Path,
    planner_reference: bool,
    planner_curve: bool,
    worker_reference: bool,
    worker_curve: bool,
    expected: bool,
    vdl_kind: str,
) -> None:
    """Use the canonical notebook transaction with inspected physical channels."""
    fixture = create_mcp_fixture_paths(repo_tmp_root / "compact-composition")
    source_path = fixture.fixture_dir / "CBL_Main.dlis"
    vdl_values = (
        [[1.0, 2.0, 3.0, 4.0], [5.0, 6.0, 7.0, 8.0], [9.0, 10.0, 11.0, 12.0]]
        if vdl_kind == "array"
        else [11.0, 12.0, 13.0]
    )
    source_path.write_bytes(
        build_dlis(
            [
                (
                    "PASS",
                    0,
                    [
                        ("DEPTH", 0, 1, [1000.0, 1001.0, 1002.0]),
                        ("CBL", 0, 1, [42.0, 41.0, 40.0]),
                        (
                            "VDL",
                            0,
                            4 if vdl_kind == "array" else 1,
                            vdl_values,
                        ),
                        ("GR", 0, 1, [80.0, 81.0, 82.0]),
                        ("CALI", 0, 1, [8.0, 8.1, 8.2]),
                        ("RT", 0, 1, [2.0, 2.1, 2.2]),
                    ],
                )
            ]
        )
    )
    mapping = yaml.safe_load(fixture.single_logfile.read_text(encoding="utf-8"))
    source = mapping["document"]["layout"]["log_sections"][0]["data"]
    source.update({"source_path": "./CBL_Main.dlis", "source_format": "dlis"})
    mapping["document"]["bindings"]["channels"] = [
        item for item in mapping["document"]["bindings"]["channels"] if item["channel"] != "VDL"
    ]
    fixture.single_logfile.write_text(yaml.safe_dump(mapping, sort_keys=False), encoding="utf-8")
    output = fixture.fixture_dir / "candidate.log.yaml"
    before = _seed_output(output, fixture.single_logfile)
    original = _load_document_context(output, root=REPO_ROOT).document
    tracks = [
        {
            "semantic_id": "vdl-track",
            "kind": "array" if vdl_kind == "array" else "normal",
            "title": "VDL",
            "width_mm": 28.0,
            "bindings": [
                {
                    "semantic_id": "vdl-binding",
                    "kind": "raster" if vdl_kind == "array" else "curve",
                    "channel": "VDL",
                }
            ],
        }
    ]
    if worker_curve:
        tracks.insert(
            0,
            {
                "semantic_id": "amplitude",
                "kind": "normal",
                "title": "Amplitude",
                "width_mm": 43.0,
                "bindings": [{"semantic_id": "curve", "kind": "curve", "channel": "CBL"}],
            },
        )
    if worker_reference:
        tracks.insert(
            0,
            {
                "semantic_id": "reference",
                "kind": "reference",
                "title": "Depth",
                "width_mm": 12.0,
                "bindings": [],
            },
        )
    selection = {
        "action": "reconstruct",
        "section": {
            "title": "Main Pass",
            "source_candidate": "source-1",
            "tracks": tracks,
        },
    }
    backend = _TemplateNotebookBackend(
        [_compact_creation_plan(include_reference=planner_reference, include_curve=planner_curve)],
        [selection],
    )
    publications: list[Path] = []
    persist = mcp_service.persist_authoring_document

    def observe(*args: object, logfile_path: Path, **kwargs: object) -> object:
        result = persist(*args, logfile_path=logfile_path, **kwargs)
        publications.append(logfile_path)
        return result

    with patch.object(mcp_service, "persist_authoring_document", observe):
        result = asyncio.run(
            _notebook(backend).run(
                goal=_creation_request("CBL_Main.dlis") + " Use the VDL channel.",
                source_logfile_path=fixture.single_logfile,
                output_logfile=output,
            )
        )
    assert result.report_facts["success"] is expected, json.dumps(result.report_facts, indent=2)
    if not expected:
        assert publications == []
        assert output.read_bytes() == before
        return
    assert publications == [output]
    assert result.report_facts["host_stage_evidence"]["reload"] == "PASS"
    assert result.report_facts["host_stage_evidence"]["render"] == "PASS"
    worker_payload = json.loads(backend.calls[1][1])
    capabilities = worker_payload["section_task"]["capability_ids"]
    assert ("binding.raster" in capabilities) is (vdl_kind == "array")
    document = _load_document_context(output, root=REPO_ROOT).document
    assert _without_legacy_mnemonic_migration(
        document.sections[0]
    ) == _without_legacy_mnemonic_migration(original.sections[0])
    section = _new_section(document, "Main Pass")
    bindings = {binding.channel: binding for track in section.tracks for binding in track.bindings}
    assert set(bindings) == ({"CBL", "VDL"} if worker_curve else {"VDL"})
    assert all(binding.physical_ref is not None for binding in bindings.values())
    assert all(
        binding.physical_ref.source_sha256 == hashlib.sha256(source_path.read_bytes()).hexdigest()
        for binding in bindings.values()
    )
    loaded = load_logfile(output, allowed_root=REPO_ROOT)
    datasets, _ = load_datasets_for_logfile(loaded, base_dir=output.parent, allowed_root=REPO_ROOT)
    for name, values in (
        ("CBL", [42.0, 41.0, 40.0]),
        ("VDL", vdl_values),
    ):
        if name in bindings:
            assert (
                datasets[section.id].get_channel(bindings[name].physical_ref).values.tolist()
                == values
            )


def _seed_output(output: Path, source: Path) -> bytes:
    """Prepare the same deterministic seed that the public run method replaces."""
    mcp_service.create_logfile_draft(
        str(output),
        source_logfile_path=str(source),
        overwrite=True,
        root=REPO_ROOT,
    )
    return output.read_bytes()


def _new_section(document: object, title: str) -> object:
    """Select the newly created section by its stable user-visible title."""
    matches = [section for section in document.sections if section.title == title]
    assert len(matches) == 1
    return matches[0]


def _without_legacy_mnemonic_migration(section: object) -> dict[str, object]:
    """Project canonical content while excluding the serializer's compatibility marker."""
    payload = section.model_dump(mode="json")
    for track in payload["tracks"]:
        for binding in track.get("bindings", []):
            compatibility = binding.get("extensions", {}).get("compatibility", {})
            legacy_binding = compatibility.get("legacy_binding")
            if isinstance(legacy_binding, dict):
                legacy_binding.pop("legacy_mnemonic", None)
    return payload


def test_cbl_fragment_loads_and_expands_to_source_independent_semantics() -> None:
    """The packaged fragment carries structure and roles, not source or style data."""
    template = load_section_template("wellplot.cbl.section.v1")
    descriptor = template.worker_descriptor()

    assert len(template.content_sha256) == 64
    assert template.envelope.fragment.section_id == "template-local-section"
    assert template.envelope.fragment.data_source is None
    assert template.envelope.fragment.title is None
    assert descriptor["section_slots"] == [
        {"slot_id": "main", "label": "Main Pass", "required": True},
        {"slot_id": "repeat", "label": "Repeat Pass", "required": False},
    ]
    assert descriptor["relationships"] == [
        {
            "source_slot": "repeat",
            "relation": "repeat_of",
            "target_slot": "main",
            "persistence": "transient",
        }
    ]
    descriptor_text = json.dumps(descriptor)
    assert "canonical_path" not in descriptor_text
    assert "physical_ref" not in descriptor_text
    assert "source_path" not in descriptor_text
    assert all(track.width_mm is None for track in template.envelope.fragment.tracks)
    assert all(
        binding.channel is None and binding.physical_ref is None
        for track in template.envelope.fragment.tracks
        for binding in track.bindings or ()
    )

    main = instantiate_section_template(
        SectionTemplateSelection(
            template_id="wellplot.cbl.section.v1",
            section_slot="main",
            role_channels={"cbl_amplitude": "CBL"},
        ),
        source_handle="source-main",
        source_format="LAS",
    )
    assert main.source_candidate == "source-main"
    assert main.title == "Main Pass"
    assert [(track.kind, track.title) for track in main.tracks] == [
        ("reference", "Reference Depth"),
        ("normal", "CBL"),
    ]
    assert main.tracks[0].width_mm == 16.0
    assert main.tracks[1].width_mm == 28.0
    assert [binding.channel for track in main.tracks for binding in track.bindings] == ["CBL"]
    assert all(
        not hasattr(binding, "physical_ref") for track in main.tracks for binding in track.bindings
    )

    repeat = instantiate_section_template(
        SectionTemplateSelection(
            template_id="wellplot.cbl.section.v1",
            section_slot="repeat",
            role_channels={"cbl_amplitude": "CBL"},
        ),
        source_handle="source-repeat",
        source_format="dlis",
    )
    assert repeat.title == "Repeat Pass"
    assert repeat.source_candidate == "source-repeat"

    titled_main = instantiate_section_template(
        SectionTemplateSelection(
            template_id="wellplot.cbl.section.v1",
            section_slot="main",
            role_channels={"cbl_amplitude": "CBL"},
            title="Main Pass",
        ),
        source_handle="source-main",
        source_format="las",
        authorized_title="Main Pass",
    )
    assert titled_main.title == "Main Pass"

    with_vdl = instantiate_section_template(
        SectionTemplateSelection(
            template_id="wellplot.cbl.section.v1",
            section_slot="main",
            role_channels={
                "cbl_amplitude": "CBL",
                "vdl_waveform": "VDL",
            },
        ),
        source_handle="source-main",
        source_format="las",
        authorized_optional_channels=frozenset({"VDL"}),
    )
    array_track = with_vdl.tracks[-1]
    assert array_track.kind == "array"
    assert array_track.width_mm == 28.0
    assert array_track.x_scale is None
    assert array_track.bindings[0].channel == "VDL"
    assert array_track.bindings[0].profile == "vdl"
    assert array_track.bindings[0].colormap == "gray_r"


@pytest.mark.parametrize(
    ("selection", "source_format", "authorized_optional", "expected_code"),
    [
        (
            {"template_id": "missing", "section_slot": "main", "role_channels": {"x": "CBL"}},
            "las",
            frozenset(),
            "template_unknown",
        ),
        (
            {
                "template_id": "wellplot.cbl.section.v1",
                "section_slot": "correlation",
                "role_channels": {"cbl_amplitude": "CBL"},
            },
            "las",
            frozenset(),
            "template_section_slot_unsupported",
        ),
        (
            {
                "template_id": "wellplot.cbl.section.v1",
                "section_slot": "main",
                "role_channels": {"vdl_waveform": "VDL"},
            },
            "las",
            frozenset(),
            "template_required_role_missing",
        ),
        (
            {
                "template_id": "wellplot.cbl.section.v1",
                "section_slot": "main",
                "role_channels": {
                    "cbl_amplitude": "CBL",
                    "vdl_waveform": "VDL",
                },
            },
            "las",
            frozenset(),
            "template_optional_role_not_requested",
        ),
        (
            {
                "template_id": "wellplot.cbl.section.v1",
                "section_slot": "main",
                "role_channels": {"cbl_amplitude": "CBL"},
            },
            "other",
            frozenset(),
            "template_source_format_unsupported",
        ),
    ],
)
def test_cbl_fragment_rejects_unsupported_or_incomplete_selections(
    selection: dict[str, object],
    source_format: str,
    authorized_optional: frozenset[str],
    expected_code: str,
) -> None:
    """Template selection cannot invent role, slot, format, or optional work."""
    with pytest.raises(SectionTemplateError) as error:
        instantiate_section_template(
            SectionTemplateSelection.model_validate(selection),
            source_handle="source-1",
            source_format=source_format,
            authorized_optional_channels=authorized_optional,
        )
    assert error.value.code == expected_code


def test_cbl_fragment_rejects_embedded_document_and_source_identity() -> None:
    """Invalid resources cannot claim runtime section or source identity."""
    payload = load_section_template("wellplot.cbl.section.v1").envelope.model_dump(
        mode="python", exclude_unset=True
    )
    payload["fragment"]["section_id"] = "persisted-section"
    with pytest.raises(ValidationError, match="need a local id"):
        SectionTemplateEnvelope.model_validate(payload)

    payload = load_section_template("wellplot.cbl.section.v1").envelope.model_dump(
        mode="python", exclude_unset=True
    )
    payload["fragment"]["extensions"] = {"source": "/private/source.dlis"}
    with pytest.raises(ValidationError, match="document-specific data"):
        SectionTemplateEnvelope.model_validate(payload)

    payload = load_section_template("wellplot.cbl.section.v1").envelope.model_dump(
        mode="python", exclude_unset=True
    )
    payload["fragment"]["tracks"][0]["track_header"] = {}
    with pytest.raises(ValidationError, match="materialized presentation state"):
        SectionTemplateEnvelope.model_validate(payload)

    payload = load_section_template("wellplot.cbl.section.v1").envelope.model_dump(
        mode="python", exclude_unset=True
    )
    payload["roles"][0]["track_local_id"] = "template-local-unknown"
    with pytest.raises(ValidationError, match="unknown track-local id"):
        SectionTemplateEnvelope.model_validate(payload)

    payload = load_section_template("wellplot.cbl.section.v1").envelope.model_dump(
        mode="python", exclude_unset=True
    )
    payload["policy_references"] = [{"role_id": "vdl_waveform", "policy_id": "reference_depth"}]
    with pytest.raises(ValidationError, match="incompatible with its measurement role"):
        SectionTemplateEnvelope.model_validate(payload)

    payload = load_section_template("wellplot.cbl.section.v1").envelope.model_dump(
        mode="python", exclude_unset=True
    )
    payload["fragment"]["tracks"][2]["bindings"][0]["binding_id"] = payload["fragment"]["tracks"][
        1
    ]["bindings"][0]["binding_id"]
    with pytest.raises(ValidationError, match="binding-local ids must be unique"):
        SectionTemplateEnvelope.model_validate(payload)


def test_template_title_override_must_match_exact_compiled_value() -> None:
    """A template cannot widen or alter the request-owned title obligation."""
    selection = SectionTemplateSelection(
        template_id="wellplot.cbl.section.v1",
        section_slot="main",
        role_channels={"cbl_amplitude": "CBL"},
        title="Other Pass",
    )
    with pytest.raises(SectionTemplateError) as error:
        instantiate_section_template(
            selection,
            source_handle="source-main",
            source_format="las",
            authorized_title="Main Pass",
        )
    assert error.value.code == "template_override_unsupported"


def test_cbl_template_runs_through_canonical_notebook_and_remains_editable(
    repo_tmp_root: Path,
) -> None:
    """Instantiate, persist, reload, render, then edit by ordinary scale authoring."""
    fixture = create_mcp_fixture_paths(repo_tmp_root / "unique")
    output = fixture.fixture_dir / "candidate.log.yaml"
    _seed_output(output, fixture.single_logfile)
    original = _load_document_context(output, root=REPO_ROOT).document
    backend = _TemplateNotebookBackend(
        [_creation_plan(), _scale_plan()],
        [_selection()],
    )
    notebook = _notebook(backend)
    publications: list[Path] = []
    persist = mcp_service.persist_authoring_document

    def observe_persist(*args: object, logfile_path: Path, **kwargs: object) -> object:
        result = persist(*args, logfile_path=logfile_path, **kwargs)
        publications.append(logfile_path)
        return result

    with patch.object(mcp_service, "persist_authoring_document", observe_persist):
        created = asyncio.run(
            notebook.run(
                goal=_creation_request(),
                source_logfile_path=fixture.single_logfile,
                output_logfile=output,
            )
        )
        assert created.report_facts["success"] is True, json.dumps(
            created.report_facts, indent=2, default=str
        )
        assert created.report_facts["changed"] is True
        assert created.response_agent_status == "not_requested"
        assert created.report_preview_png.startswith(b"\x89PNG\r\n\x1a\n")
        assert created.section_preview_png.startswith(b"\x89PNG\r\n\x1a\n")
        assert created.report_facts["host_stage_evidence"]["persistence"] == "PASS"
        assert created.report_facts["host_stage_evidence"]["reload"] == "PASS"
        assert created.report_facts["host_stage_evidence"]["render"] == "PASS"

        after_create = _load_document_context(output, root=REPO_ROOT).document
        assert len(after_create.sections) == len(original.sections) + 1
        section = _new_section(after_create, "Main Pass")
        assert [(track.kind, track.title) for track in section.tracks] == [
            ("reference", "Reference Depth"),
            ("normal", "CBL"),
        ]
        assert section.tracks[0].bindings == []
        assert [track.width_mm for track in section.tracks] == [16.0, 28.0]
        created_bindings = [binding for track in section.tracks for binding in track.bindings]
        assert {binding.channel for binding in created_bindings} == {"CBL"}
        assert all(binding.physical_ref is not None for binding in created_bindings)
        source_digest = hashlib.sha256(fixture.las_path.read_bytes()).hexdigest()
        assert all(
            binding.physical_ref.source_sha256 == source_digest for binding in created_bindings
        )
        assert created_bindings[0].physical_ref.address == LASChannelAddress(curve_index=1)
        assert Path(created_bindings[0].physical_ref.source_id).resolve() == (
            fixture.las_path.resolve()
        )
        assert created_bindings[0].physical_ref.address == LASChannelAddress(curve_index=1)
        preserved = next(
            item for item in after_create.sections if item.id == original.sections[0].id
        )
        assert _without_legacy_mnemonic_migration(preserved) == _without_legacy_mnemonic_migration(
            original.sections[0]
        )
        assert section.id != "template-local-section"
        assert "wellplot.cbl.section.v1" not in output.read_text(encoding="utf-8")

        loaded = load_logfile(output, allowed_root=REPO_ROOT)
        datasets, _ = load_datasets_for_logfile(
            loaded, base_dir=output.parent, allowed_root=REPO_ROOT
        )
        dataset = datasets[section.id]
        expected_depth = [1000.0 + 2.0 * index for index in range(11)]
        expected_cbl = [48.0 - 0.5 * index for index in range(11)]
        for binding, expected in zip(created_bindings, (expected_cbl,), strict=True):
            channel = dataset.get_channel(binding.physical_ref)
            assert channel.depth.tolist() == expected_depth
            assert channel.values.tolist() == expected

        physical_refs = {binding.channel: binding.physical_ref for binding in created_bindings}
        edited = asyncio.run(
            notebook.revise(
                feedback="Set CBL scale to linear 0 to 100 in Main Pass.",
                logfile_path=output,
            )
        )
        assert edited.report_facts["success"] is True, json.dumps(
            edited.report_facts.get("compilation", {}).get("diagnostics", []), indent=2
        )
        assert edited.report_facts["host_stage_evidence"]["render"] == "PASS"
        final_document = _load_document_context(output, root=REPO_ROOT).document
        final_section = _new_section(final_document, "Main Pass")
        final_bindings = {
            binding.channel: binding for track in final_section.tracks for binding in track.bindings
        }
        assert final_bindings["CBL"].physical_ref == physical_refs["CBL"]
        assert final_bindings["CBL"].scale.minimum == 0.0
        assert final_bindings["CBL"].scale.maximum == 100.0

    assert publications == [output, output]
    assert [name for name, _ in backend.calls] == [
        "_PlannerWirePlan",
        "ReconstructSectionAction",
        "_PlannerWirePlan",
        "SparseOperationBatchResponse",
    ]


def test_revision_preserves_named_repeat_section_without_planner_task(
    repo_tmp_root: Path,
) -> None:
    """Run a Main Pass edit while the unchanged Repeat Pass stays outside execution scope."""
    fixture = create_mcp_fixture_paths(repo_tmp_root / "preservation")
    output = fixture.fixture_dir / "candidate.log.yaml"
    _seed_output(output, fixture.multi_logfile)
    original = _load_document_context(output, root=REPO_ROOT).document
    original_repeat = next(section for section in original.sections if section.id == "repeat_pass")
    original_repeat_projection = _without_legacy_mnemonic_migration(original_repeat)
    backend = _TemplateNotebookBackend([_scale_plan()], [])
    notebook = _notebook(backend)
    publications: list[Path] = []
    persist = mcp_service.persist_authoring_document

    def observe_persist(*args: object, logfile_path: Path, **kwargs: object) -> object:
        result = persist(*args, logfile_path=logfile_path, **kwargs)
        publications.append(logfile_path)
        return result

    with patch.object(mcp_service, "persist_authoring_document", observe_persist):
        result = asyncio.run(
            notebook.revise(
                feedback=(
                    "In the Main Pass, set CBL curve scale to a linear 0 to 100 scale. "
                    "Leave the Repeat Pass and all other content unchanged."
                ),
                logfile_path=output,
            )
        )

    assert result.report_facts["success"] is True, json.dumps(result.report_facts, indent=2)
    assert result.report_facts["host_stage_evidence"]["preservation"] == "PASS"
    assert result.report_facts["host_stage_evidence"]["persistence"] == "PASS"
    assert result.report_facts["host_stage_evidence"]["reload"] == "PASS"
    assert result.report_facts["host_stage_evidence"]["render"] == "PASS"
    assert result.report_preview_png.startswith(b"\x89PNG\r\n\x1a\n")
    assert result.section_preview_png.startswith(b"\x89PNG\r\n\x1a\n")
    assert publications == [output]

    saved = _load_document_context(output, root=REPO_ROOT).document
    saved_main = next(section for section in saved.sections if section.id == "main_pass")
    saved_repeat = next(section for section in saved.sections if section.id == "repeat_pass")
    assert _without_legacy_mnemonic_migration(saved_repeat) == original_repeat_projection
    original_main = next(section for section in original.sections if section.id == "main_pass")
    before_cbl = next(
        binding
        for track in original_main.tracks
        for binding in track.bindings
        if binding.channel == "CBL"
    )
    after_cbl = next(
        binding
        for track in saved_main.tracks
        for binding in track.bindings
        if binding.channel == "CBL"
    )
    assert after_cbl.binding_id == before_cbl.binding_id
    assert after_cbl.physical_ref == before_cbl.physical_ref
    assert after_cbl.scale.kind == "linear"
    assert after_cbl.scale.minimum == 0.0
    assert after_cbl.scale.maximum == 100.0
    assert [model for model, _ in backend.calls] == [
        "_PlannerWirePlan",
        "SparseOperationBatchResponse",
    ]


def test_conflicting_section_rewrite_does_not_publish(repo_tmp_root: Path) -> None:
    """A whole-section preservation conflict stops the canonical transaction unchanged."""
    fixture = create_mcp_fixture_paths(repo_tmp_root / "conflict")
    output = fixture.fixture_dir / "candidate.log.yaml"
    _seed_output(output, fixture.multi_logfile)
    before = output.read_bytes()
    backend = _TemplateNotebookBackend([], [])
    notebook = _notebook(backend)
    publications: list[Path] = []
    persist = mcp_service.persist_authoring_document

    def observe_persist(*args: object, logfile_path: Path, **kwargs: object) -> object:
        result = persist(*args, logfile_path=logfile_path, **kwargs)
        publications.append(logfile_path)
        return result

    with patch.object(mcp_service, "persist_authoring_document", observe_persist):
        result = asyncio.run(
            notebook.revise(
                feedback=(
                    "In the Main Pass, set CBL curve scale to a linear 0 to 100 scale. "
                    "Leave the Main Pass unchanged."
                ),
                logfile_path=output,
            )
        )

    assert result.report_facts["success"] is False
    assert "request_compilation_conflicting" in json.dumps(result.report_facts)
    assert output.read_bytes() == before
    assert not publications
    assert not backend.calls


def test_cbl_template_optional_vdl_role_uses_canonical_raster_path(
    repo_tmp_root: Path,
) -> None:
    """An authorized VDL role persists exact array identity with no invented axis."""
    fixture = create_mcp_fixture_paths(repo_tmp_root / "vdl")
    source_path = fixture.fixture_dir / "fixture.dlis"
    depth = [1000.0, 1001.0, 1002.0]
    cbl = [42.0, 41.0, 40.0]
    vdl = [
        [1.0, 2.0, 3.0, 4.0],
        [5.0, 6.0, 7.0, 8.0],
        [9.0, 10.0, 11.0, 12.0],
    ]
    source_path.write_bytes(
        build_dlis(
            [
                (
                    "CBL-PASS",
                    0,
                    [
                        ("DEPTH", 0, 1, depth),
                        ("CBL", 0, 1, cbl),
                        ("VDL", 0, 1, [12.0, 11.0, 10.0]),
                        ("GR", 0, 1, [80.0, 81.0, 82.0]),
                        ("CALI", 0, 1, [8.0, 8.1, 8.2]),
                        ("RT", 0, 1, [2.0, 2.1, 2.2]),
                        ("WAVE", 0, 4, vdl),
                    ],
                )
            ]
        )
    )
    mapping = yaml.safe_load(fixture.single_logfile.read_text(encoding="utf-8"))
    mapping["document"]["layout"]["log_sections"][0]["data"]["source_path"] = "./fixture.dlis"
    mapping["document"]["layout"]["log_sections"][0]["data"]["source_format"] = "dlis"
    fixture.single_logfile.write_text(yaml.safe_dump(mapping, sort_keys=False), encoding="utf-8")
    output = fixture.fixture_dir / "candidate.log.yaml"
    _seed_output(output, fixture.single_logfile)
    backend = _TemplateNotebookBackend(
        [_creation_plan("fixture.dlis", include_vdl=True)],
        [_selection(role_channels={"cbl_amplitude": "CBL", "vdl_waveform": "WAVE"})],
    )
    publications: list[Path] = []
    persist = mcp_service.persist_authoring_document

    def observe_persist(*args: object, logfile_path: Path, **kwargs: object) -> object:
        result = persist(*args, logfile_path=logfile_path, **kwargs)
        publications.append(logfile_path)
        return result

    with patch.object(mcp_service, "persist_authoring_document", observe_persist):
        result = asyncio.run(
            _notebook(backend).run(
                goal=(f"{_creation_request('fixture.dlis')} Use the WAVE channel."),
                source_logfile_path=fixture.single_logfile,
                output_logfile=output,
            )
        )
    validation = mcp_service.validate_logfile(str(output), root=REPO_ROOT, level="render")
    assert validation.valid, validation.message
    assert result.report_facts["success"] is True, json.dumps(
        {
            "report_facts": result.report_facts,
            "why_not": result.user_report.why_not,
            "validation_message": validation.message,
        },
        indent=2,
    )
    assert result.report_facts["host_stage_evidence"]["reload"] == "PASS"
    assert result.report_facts["host_stage_evidence"]["render"] == "PASS"
    assert publications == [output]
    document = _load_document_context(output, root=REPO_ROOT).document
    section = _new_section(document, "Main Pass")
    raster_tracks = [track for track in section.tracks if track.kind == "array"]
    assert len(raster_tracks) == 1
    raster_track = raster_tracks[0]
    assert raster_track.x_scale is None
    assert len(raster_track.bindings) == 1
    raster_binding = raster_track.bindings[0]
    assert raster_binding.channel == "WAVE"
    assert raster_binding.profile == "vdl"
    assert raster_binding.style.colormap == "gray_r"
    assert raster_binding.physical_ref is not None
    assert (
        raster_binding.physical_ref.source_sha256
        == hashlib.sha256(source_path.read_bytes()).hexdigest()
    )
    loaded = load_logfile(output, allowed_root=REPO_ROOT)
    datasets, _ = load_datasets_for_logfile(loaded, base_dir=output.parent, allowed_root=REPO_ROOT)
    channel = datasets[section.id].get_channel(raster_binding.physical_ref)
    assert channel.depth.tolist() == depth
    assert channel.values.tolist() == vdl


@pytest.mark.parametrize(
    ("planner_form", "missing_role"),
    [
        ("captured-ensure", None),
        ("compact-grounded", None),
        ("captured-reclassification", None),
        ("native-recovery", None),
        ("native-recovery", "erase-outcomes"),
        ("native-recovery", "unchanged"),
        ("native-recovery", "source-changed"),
        ("native-recovery", "scope-changed"),
        ("live-option-b", None),
        ("live-option-b", "conflicting-title"),
        ("fixture-create", None),
        ("fixture-create", "vdl"),
        ("fixture-create", "cbl"),
        ("fixture-create", "vdl-only"),
        ("empty-inventory", "vdl-only"),
        ("fixture-create", "depth"),
        ("fixture-create", "generic-complete"),
        ("fixture-create", "non-cbl"),
        ("fixture-create", "ungrounded"),
    ],
    ids=[
        "captured-ensure-prose-only",
        "compact-grounded-complete",
        "captured-reclassification",
        "native-recovery",
        "native-recovery-erasure-rejected",
        "native-recovery-unchanged-rejected",
        "native-recovery-source-rejected",
        "native-recovery-scope-rejected",
        "live-option-b-captured-response",
        "live-option-b-conflicting-title-rejected",
        "fixture-create-complete",
        "fixture-create-missing-vdl",
        "fixture-create-missing-cbl",
        "fixture-create-vdl-only",
        "empty-inventory-does-not-detect-planner-omission",
        "fixture-create-missing-depth",
        "fixture-create-generic-complete",
        "fixture-create-non-cbl",
        "fixture-create-ungrounded",
    ],
)
def test_captured_new_section_delegation_uses_canonical_template(
    repo_tmp_root: Path, missing_role: str | None, planner_form: str
) -> None:
    """Replay the actual planner content with independently grounded synthetic data."""
    captured = (
        (REPO_ROOT / "tests/fixtures/s06_pq/integrated_routine_composition_planner_response.json")
        .read_text(encoding="utf-8")
        .rstrip("\n")
    )
    assert hashlib.sha256(captured.encode()).hexdigest() == (
        "414fadbc109870dc286112b6f09dd4a7a92a974b47b7ca04aad5f21887e8e363"
    )
    request = (
        "Create a cement-bond logging section named Main Pass from CBL_Main.dlis "
        "with a depth reference track and a CBL amplitude curve. Use the VDL channel."
    )
    assert hashlib.sha256(request.encode()).hexdigest() == (
        "2f26c39aeacc451b6cb6130acbc477b743f548fb93ee23024c4406217ce2c759"
    )
    scalar_channel = "GR" if missing_role == "non-cbl" else "CBL"
    if missing_role == "non-cbl":
        request = (
            "Create a formation logging section named Main Pass from CBL_Main.dlis "
            "with a depth reference track and a GR curve."
        )
    fixture = create_mcp_fixture_paths(repo_tmp_root / "captured-delegation")
    source_path = fixture.fixture_dir / "CBL_Main.dlis"
    depth = [1000.0, 1001.0, 1002.0]
    cbl = [42.0, 41.0, 40.0]
    vdl = [[1.0, 2.0, 3.0, 4.0], [5.0, 6.0, 7.0, 8.0], [9.0, 10.0, 11.0, 12.0]]
    source_path.write_bytes(
        build_dlis(
            [
                (
                    "CBL-PASS",
                    0,
                    [
                        ("DEPTH", 0, 1, depth),
                        ("CBL", 0, 1, cbl),
                        ("VDL", 0, 4, vdl),
                        ("GR", 0, 1, [80.0, 81.0, 82.0]),
                        ("CALI", 0, 1, [8.0, 8.1, 8.2]),
                        ("RT", 0, 1, [2.0, 2.1, 2.2]),
                    ],
                )
            ]
        )
    )
    mapping = yaml.safe_load(fixture.single_logfile.read_text(encoding="utf-8"))
    source = mapping["document"]["layout"]["log_sections"][0]["data"]
    source["source_path"] = "./CBL_Main.dlis"
    source["source_format"] = "dlis"
    bindings = mapping["document"]["bindings"]["channels"]
    mapping["document"]["bindings"]["channels"] = [
        binding for binding in bindings if binding["channel"] != "VDL"
    ]
    fixture.single_logfile.write_text(yaml.safe_dump(mapping, sort_keys=False), encoding="utf-8")
    output = fixture.fixture_dir / "candidate.log.yaml"
    before = _seed_output(output, fixture.single_logfile)
    original = _load_document_context(output, root=REPO_ROOT).document
    roles = {}
    if missing_role not in {"cbl", "vdl-only"}:
        roles["cbl_amplitude"] = "CBL"
    if missing_role != "vdl":
        roles["vdl_waveform"] = "VDL"
    selection = _selection(role_channels=roles)
    if planner_form == "live-option-b":
        selection = _captured_option_b_response(
            "integrated_routine_option_b_section_worker_response.json",
            "dfd73dfa258d0777fe472694915894044a0c85880bb3a4f53601f770f3a9afbf",
        )
        if missing_role == "conflicting-title":
            selection["section"]["title"] = "Repeat Pass"
    if missing_role in {"vdl-only", "depth", "generic-complete", "non-cbl"}:
        selection = {
            "action": "reconstruct",
            "section": {
                "title": "Main Pass",
                "source_candidate": "source-1",
                "tracks": [
                    {
                        "semantic_id": "vdl-track",
                        "kind": "array",
                        "title": "VDL",
                        "width_mm": 28.0,
                        "bindings": [
                            {"semantic_id": "vdl-binding", "kind": "raster", "channel": "VDL"}
                        ],
                    }
                ],
            },
        }
        tracks = selection["section"]["tracks"]
        if missing_role != "vdl-only":
            tracks.insert(
                0,
                {
                    "semantic_id": "amplitude",
                    "kind": "normal",
                    "title": "Acoustic amplitude",
                    "width_mm": 43.0,
                    "bindings": [
                        {
                            "semantic_id": "amplitude-curve",
                            "kind": "curve",
                            "channel": scalar_channel,
                        }
                    ],
                },
            )
        if missing_role in {"generic-complete", "non-cbl"}:
            tracks.insert(
                0,
                {
                    "semantic_id": "depth-reference",
                    "kind": "reference",
                    "title": "Depth",
                    "width_mm": 12.0,
                    "bindings": [],
                },
            )
        if missing_role == "non-cbl":
            tracks.pop()
    if planner_form == "live-option-b":
        plan = _captured_option_b_response(
            "integrated_routine_option_b_planner_response.json",
            "5dded14e0f814878994bfea02103d2fde0e38e3c7f9cdb5119883dc785fcc3f6",
        )
    elif planner_form == "captured-ensure":
        plan = json.loads(captured)
    else:
        plan = _creation_plan()
    objectives = plan["section_tasks"][0].get("composition_intent", {}).get("objectives", [])
    if missing_role == "ungrounded":
        objectives[1]["channel"] = "GR"
    if planner_form == "empty-inventory":
        objectives.clear()
    if missing_role == "non-cbl":
        objectives[1] = {
            "kind": "scalar_curve",
            "channel": "GR",
            "evidence": "GR curve",
        }
    plans = [plan]
    if planner_form == "captured-reclassification":
        # Assistant content from routine 0c27db4b784f4773a9864606bfed9598.
        plans = [
            _captured_option_b_response(
                "option_b_outcome_attempt_1.json",
                "17da57a25ebd801919e34a3d279854ec5ad5dea6f8d4abf77b21dd3ac5f42029",
            ),
            _captured_option_b_response(
                "option_b_outcome_attempt_2.json",
                "2b42670fa87af55725807418d3374383adbed97b3382f97e1b9c0230dffb87ca",
            ),
        ]
    elif planner_form == "native-recovery":
        wire = (
            REPO_ROOT / "tests/fixtures/s06_pq/integrated_routine_ungrounded_planner_response.json"
        ).read_bytes()
        assert hashlib.sha256(wire).hexdigest() == (
            "02307691e9d56b0a81d210cc56755f0bb52b36aba694210d6b08f8d5c6ed8448"
        )
        captured_outcomes = json.loads(wire)["section_tasks"][0]["scientific_outcomes"]
        initial = _creation_plan()
        initial["section_tasks"][0]["composition_intent"]["objectives"] = captured_outcomes
        corrected = json.loads(json.dumps(initial))
        task = corrected["section_tasks"][0]
        corrected_outcomes = task["composition_intent"]["objectives"]
        if missing_role != "unchanged":
            corrected_outcomes.pop()
            corrected_outcomes[1]["channel"] = "CBL"
        if missing_role == "erase-outcomes":
            corrected_outcomes.clear()
        if missing_role == "source-changed":
            task["source_hints"] = ["another.dlis"]
        if missing_role == "scope-changed":
            task["scope_ref"] = "other"
        plans = [initial, corrected]
        plan = corrected
    elif missing_role == "ungrounded":
        plans.append(plan)
    backend = _TemplateNotebookBackend(plans, [selection])
    publications: list[Path] = []
    persist = mcp_service.persist_authoring_document

    def observe_persist(*args: object, logfile_path: Path, **kwargs: object) -> object:
        result = persist(*args, logfile_path=logfile_path, **kwargs)
        publications.append(logfile_path)
        return result

    with patch.object(mcp_service, "persist_authoring_document", observe_persist):
        result = asyncio.run(
            _notebook(backend).run(
                goal=request,
                source_logfile_path=fixture.single_logfile,
                output_logfile=output,
            )
        )

    if planner_form == "native-recovery":
        assert [name for name, _ in backend.calls[:2]] == ["_PlannerWirePlan"] * 2
        correction = json.loads(backend.calls[1][1].split("Correction context:\n", 1)[1])
        assert (
            correction["diagnostic"]["rejected_outcomes"][1]["rejected_outcome"]["evidence"]
            == "Use the VDL channel."
        )
        assert (
            len(correction["previous_plan"]["section_tasks"][0]["composition_intent"]["objectives"])
            == 3
        )
        if missing_role is not None:
            assert len(backend.calls) == 2
            assert not publications
            assert output.read_bytes() == before
            diagnostics = result.report_facts["compilation"]["diagnostics"]
            if missing_role in {"source-changed", "scope-changed"}:
                assert any(
                    item["code"] == "structured_schema_validation_failure" for item in diagnostics
                )
            else:
                assert any(
                    item["code"] == "planner.unauthorized_correction_change" for item in diagnostics
                )
            return
    if planner_form == "captured-ensure" or missing_role == "ungrounded":
        assert [name for name, _ in backend.calls] == ["_PlannerWirePlan"] * len(plans)
        assert not publications
        assert output.read_bytes() == before
        assert result.report_facts["success"] is False
        return

    worker_index = len(plans)
    assert [name for name, _ in backend.calls][worker_index - 1 : worker_index + 1] == [
        "_PlannerWirePlan",
        "ReconstructSectionAction",
    ], json.dumps(result.report_facts["compilation"]["diagnostics"])
    worker_prompt = json.loads(backend.calls[worker_index][1])
    assert worker_prompt["authoritative_request"] == request
    if planner_form == "captured-reclassification":
        correction = json.loads(backend.calls[1][1].split("Correction context:\n", 1)[1])
        diagnostic = correction["diagnostic"]
        assert (
            diagnostic["affected_paths"]
            == diagnostic["authorized_repair_scope"]
            == ["/section_tasks/0/composition_intent/objectives/2"]
        )
        assert diagnostic["rejected_outcomes"][0]["allow_include_channel"]
    if planner_form in {"captured-reclassification", "native-recovery"}:
        assert worker_prompt["section_task"]["goal"] == request
    else:
        assert worker_prompt["section_task"]["goal"] == plan["section_tasks"][0]["goal"]
    assert worker_prompt["section_work_contract"]["target"]["kind"] == "new_section"
    assert worker_prompt["section_work_contract"]["target"]["title"] == "Main Pass"
    assert worker_prompt["section_work_contract"]["source_handle"] == "source-1"
    assert worker_prompt["section_work_contract"]["snapshot_id"]
    if planner_form == "empty-inventory":
        # The host can enforce represented outcomes, not discover planner omissions.
        assert result.report_facts["success"] is True
        assert publications == [output]
        document = _load_document_context(output, root=REPO_ROOT).document
        section = _new_section(document, "Main Pass")
        assert [track.kind for track in section.tracks] == ["array"]
        assert [binding.channel for track in section.tracks for binding in track.bindings] == [
            "VDL"
        ]
        return
    if missing_role not in {None, "generic-complete", "non-cbl"}:
        assert publications == []
        assert output.read_bytes() == before
        assert result.report_facts["success"] is False
        if missing_role == "conflicting-title":
            diagnostics = result.report_facts["compilation"]["diagnostics"]
            assert "template_override_unsupported" in {item["code"] for item in diagnostics}
        return

    assert result.report_facts["success"] is True, json.dumps(result.report_facts, indent=2)
    assert publications == [output]
    assert result.report_facts["host_stage_evidence"]["reload"] == "PASS"
    assert result.report_facts["host_stage_evidence"]["render"] == "PASS"
    document = _load_document_context(output, root=REPO_ROOT).document
    preserved = next(
        section for section in document.sections if section.id == original.sections[0].id
    )
    assert _without_legacy_mnemonic_migration(preserved) == _without_legacy_mnemonic_migration(
        original.sections[0]
    )
    section = _new_section(document, "Main Pass")
    expected_tracks = ["reference", "normal"]
    expected_channels = [(scalar_channel, cbl)]
    if missing_role == "non-cbl":
        expected_channels = [("GR", [80.0, 81.0, 82.0])]
    else:
        expected_tracks.append("array")
        expected_channels.append(("VDL", vdl))
    assert [track.kind for track in section.tracks] == expected_tracks
    bindings = {binding.channel: binding for track in section.tracks for binding in track.bindings}
    assert set(bindings) == {name for name, _ in expected_channels}
    loaded = load_logfile(output, allowed_root=REPO_ROOT)
    datasets, _ = load_datasets_for_logfile(loaded, base_dir=output.parent, allowed_root=REPO_ROOT)
    for channel_name, expected in expected_channels:
        reference = bindings[channel_name].physical_ref
        assert reference is not None
        assert reference.source_sha256 == hashlib.sha256(source_path.read_bytes()).hexdigest()
        selected = datasets[section.id].get_channel(reference)
        assert selected.depth.tolist() == depth
        assert selected.values.tolist() == expected


@pytest.mark.parametrize(
    ("bad_selection", "expected_code"),
    [
        (_selection(template_id="unknown.template"), "template_unknown"),
        (_selection(role_channels={"vdl_waveform": "VDL"}), "template_required_role_missing"),
        (
            _selection(role_channels={"cbl_amplitude": "MISSING"}),
            "worker_obligation_unsatisfied",
        ),
        (
            _selection(
                role_channels={
                    "cbl_amplitude": "CBL",
                    "vdl_waveform": "VDL",
                }
            ),
            "template_optional_role_not_requested",
        ),
    ],
)
def test_rejected_template_selection_does_not_publish(
    repo_tmp_root: Path,
    bad_selection: dict[str, object],
    expected_code: str,
) -> None:
    """Invalid template identity or roles fail before document publication."""
    fixture = create_mcp_fixture_paths(repo_tmp_root / expected_code)
    output = fixture.fixture_dir / "candidate.log.yaml"
    before = _seed_output(output, fixture.single_logfile)
    backend = _TemplateNotebookBackend([_creation_plan()], [bad_selection])
    notebook = _notebook(backend)
    publications: list[Path] = []
    persist = mcp_service.persist_authoring_document

    def observe_persist(*args: object, logfile_path: Path, **kwargs: object) -> object:
        publications.append(logfile_path)
        return persist(*args, logfile_path=logfile_path, **kwargs)

    with patch.object(mcp_service, "persist_authoring_document", observe_persist):
        result = asyncio.run(
            notebook.run(
                goal=_creation_request(),
                source_logfile_path=fixture.single_logfile,
                output_logfile=output,
            )
        )

    assert result.report_facts["success"] is False
    assert expected_code in {
        item["code"] for item in result.report_facts["compilation"]["diagnostics"]
    }
    assert publications == []
    assert output.read_bytes() == before


def test_ambiguous_template_role_uses_existing_clarification_without_publication(
    repo_tmp_root: Path,
) -> None:
    """A duplicate physical role remains ambiguous in the canonical transaction."""
    fixture = create_mcp_fixture_paths(repo_tmp_root / "ambiguous")
    source_path = fixture.fixture_dir / "ambiguous.dlis"
    source_path.write_bytes(
        build_dlis(
            [
                (
                    "10B",
                    0,
                    [
                        ("DEPT", 0, 1, [100.0, 101.0]),
                        ("CBL", 0, 1, [10.0, 11.0]),
                        ("GR", 0, 1, [20.0, 21.0]),
                        ("VDL", 0, 1, [30.0, 31.0]),
                        ("CALI", 0, 1, [8.0, 8.1]),
                        ("RT", 0, 1, [2.0, 2.1]),
                    ],
                ),
                (
                    "60B",
                    1,
                    [
                        ("DEPT", 1, 1, [100.0, 101.0]),
                        ("CBL", 1, 1, [60.0, 61.0]),
                        ("GR", 1, 1, [22.0, 23.0]),
                        ("VDL", 1, 1, [32.0, 33.0]),
                        ("CALI", 1, 1, [8.2, 8.3]),
                        ("RT", 1, 1, [2.2, 2.3]),
                    ],
                ),
            ]
        )
    )
    mapping = yaml.safe_load(fixture.single_logfile.read_text(encoding="utf-8"))
    section = mapping["document"]["layout"]["log_sections"][0]
    section["data"]["source_path"] = "./ambiguous.dlis"
    section["data"]["source_format"] = "dlis"
    fixture.single_logfile.write_text(yaml.safe_dump(mapping, sort_keys=False), encoding="utf-8")
    output = fixture.fixture_dir / "candidate.log.yaml"
    before = _seed_output(output, fixture.single_logfile)
    backend = _TemplateNotebookBackend(
        [_creation_plan("ambiguous.dlis")],
        [_selection()],
    )
    notebook = _notebook(backend)
    publications: list[Path] = []
    persist = mcp_service.persist_authoring_document

    def observe_persist(*args: object, logfile_path: Path, **kwargs: object) -> object:
        publications.append(logfile_path)
        return persist(*args, logfile_path=logfile_path, **kwargs)

    with patch.object(mcp_service, "persist_authoring_document", observe_persist):
        result = asyncio.run(
            notebook.run(
                goal=_creation_request("ambiguous.dlis"),
                source_logfile_path=fixture.single_logfile,
                output_logfile=output,
            )
        )

    assert result.needs_clarification, json.dumps(
        result.report_facts["compilation"]["diagnostics"], indent=2
    )
    payload = json.dumps(result.needs_clarification)
    assert "CBL" in payload
    assert "10B" in payload and "60B" in payload
    candidate_handles = {
        item["handle"]
        for group in result.needs_clarification
        for slot in group["slots"]
        for item in slot["candidates"]
    }
    assert len(candidate_handles) == 2
    assert publications == []
    assert output.read_bytes() == before


def test_template_composition_cannot_exceed_planned_capabilities(repo_tmp_root: Path) -> None:
    """A template cannot restore track capabilities removed from planner scope."""
    fixture = create_mcp_fixture_paths(repo_tmp_root / "capability")
    output = fixture.fixture_dir / "candidate.log.yaml"
    before = _seed_output(output, fixture.single_logfile)
    backend = _TemplateNotebookBackend(
        [_creation_plan(include_reference=False)],
        [_selection()],
    )
    notebook = _notebook(backend)
    publications: list[Path] = []
    persist = mcp_service.persist_authoring_document

    def observe_persist(*args: object, logfile_path: Path, **kwargs: object) -> object:
        result = persist(*args, logfile_path=logfile_path, **kwargs)
        publications.append(logfile_path)
        return result

    with patch.object(mcp_service, "persist_authoring_document", observe_persist):
        result = asyncio.run(
            notebook.run(
                goal=_creation_request(),
                source_logfile_path=fixture.single_logfile,
                output_logfile=output,
            )
        )

    diagnostics = result.report_facts["compilation"]["diagnostics"]
    assert result.report_facts["success"] is False
    assert "worker_contract_capability_mismatch" in {item["code"] for item in diagnostics}
    assert publications == []
    assert output.read_bytes() == before


def test_stale_template_source_fails_without_publication(repo_tmp_root: Path) -> None:
    """Source freshness is still enforced at the canonical publication boundary."""
    fixture = create_mcp_fixture_paths(repo_tmp_root / "stale")
    output = fixture.fixture_dir / "candidate.log.yaml"
    before = _seed_output(output, fixture.single_logfile)

    def mutate_source() -> None:
        source_text = fixture.las_path.read_text(encoding="utf-8")
        fixture.las_path.write_text(source_text + "\n", encoding="utf-8")

    backend = _TemplateNotebookBackend(
        [_creation_plan()],
        [_selection()],
        before_section_response=mutate_source,
    )
    notebook = _notebook(backend)
    publications: list[Path] = []
    persist = mcp_service.persist_authoring_document

    def observe_persist(*args: object, logfile_path: Path, **kwargs: object) -> object:
        publications.append(logfile_path)
        return persist(*args, logfile_path=logfile_path, **kwargs)

    with patch.object(mcp_service, "persist_authoring_document", observe_persist):
        result = asyncio.run(
            notebook.run(
                goal=_creation_request(),
                source_logfile_path=fixture.single_logfile,
                output_logfile=output,
            )
        )

    assert result.report_facts["success"] is False
    assert publications == []
    assert output.read_bytes() == before
