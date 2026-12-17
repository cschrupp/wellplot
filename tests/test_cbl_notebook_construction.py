"""Provider-free CBL construction through the public notebook transaction."""

import asyncio
import base64
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

import pytest
import yaml
from scripts import nlp_d4_live_acceptance as d4
from scripts.verify_cbl_packet import (
    _EXPECTED_CURVES,
    _EXPECTED_TRACKS,
    _inspect_physical_bindings,
    _values_for_header_key,
    verify_cbl_packet,
)
from tests._mcp_fixtures import REPO_ROOT

from wellplot.agent.code_mode.enrichment import inspect_report_context
from wellplot.agent.code_mode.obligations import compile_request_contract
from wellplot.agent.code_mode.source_loader import LogfileSourceLoader
from wellplot.agent.code_mode.worker_contracts import resolve_report_metadata
from wellplot.agent.composition import create_canonical_compile_facade
from wellplot.agent.direct_notebook import DirectNotebookSession
from wellplot.agent.providers.base import (
    ProviderMetrics,
    StructuredGenerationRequest,
    StructuredGenerationResult,
)
from wellplot.agent.session import AgentSession
from wellplot.authoring import load_authoring_document
from wellplot.mcp.service import create_logfile_draft


def test_cbl_verifier_rejects_filename_only_identity(tmp_path: Path) -> None:
    """Wrong bytes cannot satisfy source ownership by reusing a familiar name."""
    (tmp_path / "CBL_Main.dlis").write_bytes(b"not the qualified source")
    evidence, errors = _inspect_physical_bindings(
        {
            "sections": [
                {
                    "id": "main_pass",
                    "data_source": {"source_path": "CBL_Main.dlis", "source_format": "dlis"},
                }
            ]
        },
        tmp_path / "packet.log.yaml",
        tmp_path,
    )
    assert evidence == {}
    assert errors == ["main_pass: qualified DLIS source digest or format mismatch"]


def test_cbl_verifier_uses_exact_report_slot_owner() -> None:
    """Country and detail continuation cells cannot stand in for owned report values."""
    header = {
        "general_fields": [{"key": "country", "value": {"value": "Utah"}}],
        "detail": {
            "rows": [
                {
                    "key": "logged_depth",
                    "columns": [
                        {"cells": [{"slot_id": "primary", "value": {"value": "wrong"}}]},
                        {"cells": [{"slot_id": "secondary", "value": {"value": "TD Not Tag"}}]},
                    ],
                }
            ]
        },
    }
    assert _values_for_header_key(header, "state") == []
    assert _values_for_header_key(header, "logged_depth") == ["wrong"]


@pytest.mark.parametrize(
    "case",
    [
        "full_unaddressable",
        "full_confirmed",
        "addressable_subset",
        "invalid_repeat",
        "campaign_005_captured",
    ],
)
def test_cbl_notebook_construction(case: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise full-request denial, addressable construction and atomic rejection."""
    from wellplot.mcp import service

    published_paths = []
    persist = service.persist_authoring_document

    from wellplot.logfile import LogFileSpec

    def observe_publication(*args: object, logfile_path: Path, **kwargs: object) -> LogFileSpec:
        result = persist(*args, logfile_path=logfile_path, **kwargs)
        published_paths.append(logfile_path)
        return result

    monkeypatch.setattr(service, "persist_authoring_document", observe_publication)
    synthetic_source_case = case in {"full_unaddressable", "campaign_005_captured"}
    for name in () if synthetic_source_case else ("CBL_Main.dlis", "CBL_Repeat.dlis"):
        if not (
            REPO_ROOT / "workspace/tutorials/agent_cbl_log_example_from_prompt" / name
        ).is_file():
            pytest.skip(f"Declared CBL development source absent: {name}")
    request = next(
        row["request"] for row in d4.load_cases(REPO_ROOT) if row["turn_id"] == "D4-C01:C01"
    )
    captured = json.loads(
        (REPO_ROOT / "tests/fixtures/d5_5j_qwen_smoke_003_report_sections.json").read_text()
    )
    captured_campaign_005 = json.loads(
        (REPO_ROOT / "tests/fixtures/cbl_campaign_005_section_responses.json").read_text()
    )
    if case not in {"full_unaddressable", "full_confirmed", "campaign_005_captured"}:
        request = "\n".join(line for line in request.splitlines() if not line.startswith("TENS"))
        for section in captured["sections"]:
            for track in section["section"]["tracks"]:
                track["bindings"] = [
                    binding for binding in track.get("bindings", []) if binding["channel"] != "TENS"
                ]
    report_fields = json.loads(
        (REPO_ROOT / "tests/fixtures/agentic_cbl/construction_report_operations.json").read_text()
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
    section_caps = [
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
            "operations": [
                {
                    "local_ref": f"report-{index}",
                    "scope_ref": "report",
                    "verb": "SET",
                    "object_kind": "report_field",
                    "target_clue": target,
                    "field_values": [{"field": field, "state": "SET", "value": value}],
                }
                for index, (target, field, value) in enumerate(report_fields)
                if field != "metadata"
            ]
            + [
                {
                    "local_ref": "metadata",
                    "scope_ref": "report",
                    "verb": "ENSURE",
                    "object_kind": "report_field",
                    "semantic_ref": "metadata",
                    "field_values": [
                        {"field": field, "state": "SET", "value": value}
                        for _, field, value in report_fields
                        if field == "metadata"
                    ],
                }
            ],
        },
        "section_tasks": [
            {
                "goal": f"Construct the {name} pass.",
                "existing_section_hint": f"{name} Pass",
                "source_hints": [f"CBL_{name}.dlis"],
                "capability_ids": section_caps,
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
    calls = []

    class Backend:
        async def generate_structured(
            self, prompt: StructuredGenerationRequest, *, response_model: type[Any]
        ) -> StructuredGenerationResult[Any]:
            name = response_model.__name__
            calls.append(name)
            if name == "_PlannerWirePlan":
                response = plan
            elif name == "ReportSemanticResponse":
                response = report
            elif name == "ReconstructSectionAction":
                if case == "campaign_005_captured":
                    assert "section_host_default_line_style_claims" not in prompt.user_prompt
                    assert "host_default_line_style_obligation" not in prompt.user_prompt
                    assert "HOST_STRUCTURAL_DEFAULT" not in prompt.user_prompt
                context = json.loads(prompt.user_prompt)
                if case == "campaign_005_captured":
                    bindings_by_handle = {
                        item["handle"]: item
                        for item in context["section_work_contract"]["required_bindings"]
                    }
                    assert all(
                        bindings_by_handle[handle]["line_style"] == "solid"
                        for handle in (
                            "combo.binding.1",
                            "combo.binding.2",
                            "combo.binding.4",
                            "depth.binding.1",
                            "cbl.binding.1",
                        )
                    )
                is_repeat = "repeat" in context["section_task"]["goal"].casefold()
                if case == "campaign_005_captured":
                    phase = "repeat_pass" if is_repeat else "main_pass"
                    captured_response = captured_campaign_005[phase]
                    body = base64.b64decode(
                        captured_response["response_body_base64"], validate=True
                    )
                    assert hashlib.sha256(body).hexdigest() == captured_response["response_sha256"]
                    envelope = json.loads(body)
                    response = json.loads(envelope["choices"][0]["message"]["content"])
                else:
                    response = captured["sections"][int(is_repeat)]
                    response["section"]["title"] = "Repeat Pass" if is_repeat else "Main Pass"
                    contract = context["section_work_contract"]
                    response["section"]["source_candidate"] = contract["source_handle"]
                    for track, target in zip(
                        response["section"]["tracks"], contract["required_tracks"], strict=True
                    ):
                        track["semantic_id"] = target["handle"]
                        track_name = track["title"].lower()
                        track["width_mm"] = next(
                            width for name, _, width in _EXPECTED_TRACKS if name == track_name
                        )
                        expected = [
                            binding
                            for binding in contract["required_bindings"]
                            if binding["track_handle"] == target["handle"]
                        ]
                        for binding, slot in zip(track["bindings"], expected, strict=True):
                            assert binding["channel"] == slot["channel"]
                            binding["semantic_id"] = slot["handle"]
                        if track_name == "vdl":
                            track["x_scale"] = {
                                "kind": "linear",
                                "minimum": 200,
                                "maximum": 1200,
                            }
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
                        else:
                            curves = [
                                item
                                for item in _EXPECTED_CURVES[track_name]
                                if case in {"full_unaddressable", "full_confirmed"}
                                or item[0] != "TENS"
                            ]
                            for binding, spec in zip(track["bindings"], curves, strict=True):
                                _, label, minimum, maximum, reverse, color, style, width = spec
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
                                        "line_style": {
                                            "-": "solid",
                                            "--": "dashed",
                                            ":": "dotted",
                                        }[style],
                                        "line_width": width,
                                    },
                                )
                    if is_repeat and case == "invalid_repeat":
                        response["section"]["source_candidate"] = "source-1"
            else:
                pytest.fail(f"Unexpected provider call: {name}")
            return StructuredGenerationResult(
                value=response_model.model_validate(response), metrics=ProviderMetrics()
            )

    with tempfile.TemporaryDirectory(prefix="cbl-notebook-", dir=REPO_ROOT) as directory:
        root = Path(directory)
        scaffold, output = root / "scaffold.log.yaml", root / "packet.log.yaml"
        d4.D4CampaignAdapter(REPO_ROOT, root, None, None)._write_cbl_scaffold(scaffold)
        seed = yaml.safe_load(scaffold.read_text())
        if synthetic_source_case:
            from dlis_synthetic import build

            depth = [1000.0, 1001.0]
            for index, (section, name) in enumerate(
                zip(seed["document"]["layout"]["log_sections"], ("Main", "Repeat"), strict=True)
            ):
                source = root / f"CBL_{name}.dlis"
                source.write_bytes(
                    build(
                        [
                            (
                                "10B",
                                0,
                                [
                                    ("DEPTH", 0, 1, depth),
                                    ("TENS", 0, 1, depth),
                                    *[
                                        (mnemonic, 0, 1, depth)
                                        for mnemonic in (
                                            "ECGR_STGC",
                                            "TT",
                                            "MTEM",
                                            "STIT",
                                            "TDSP",
                                            "VSEC",
                                            "CBL",
                                        )
                                    ],
                                    ("VDL", 0, 2, [[1.0, 2.0], [3.0, 4.0]]),
                                ],
                            ),
                            (
                                "60B",
                                1,
                                [("DEPTH", 1, 1, depth), ("TENS", 1, 1, [10.0, 20.0 + index])],
                            ),
                        ]
                    )
                )
                section["data"]["source_path"] = source.name
        heading = seed["document"]["layout"]["heading"]
        heading["general_fields"] = [
            field for field in heading["general_fields"] if field["key"] != "log_measured_from"
        ] + [{"key": "state", "label": "State", "value": ""}]
        for field in heading["general_fields"]:
            if field["key"] == "country":
                field.pop("aliases", None)
        for row in heading["detail"]["rows"]:
            if row.get("key") == "bottom_temperature":
                row["key"], row["label"] = "maximum_temperature", "Maximum Temperature"
        scaffold.write_text(yaml.safe_dump(seed, sort_keys=False))
        declared = resolve_report_metadata(
            compile_request_contract(request).requirements.requirements,
            inspect_report_context(load_authoring_document(scaffold), "fixture"),
        )
        assert not [
            (entry.semantic_field, entry.status) for entry in declared if entry.status != "resolved"
        ]
        runtime_root = root if synthetic_source_case else REPO_ROOT
        notebook = DirectNotebookSession(
            session=AgentSession(
                compiler=create_canonical_compile_facade(
                    backend=Backend(), server_root=runtime_root
                )
            ),
            provider="test",
            model="test",
            credential_source=None,
            server_root=runtime_root,
        )
        result = asyncio.run(
            notebook.run(goal=request, output_logfile=output, source_logfile_path=scaffold)
        )
        if case == "full_confirmed":
            assert not result.report_facts["changed"]
            (clarification,) = result.needs_clarification
            assert {slot["section"] for slot in clarification["slots"]} == {
                "main_pass",
                "repeat_pass",
            }
            assert not published_paths
            result = asyncio.run(
                notebook.continue_clarification(
                    logfile_path=output,
                    selections="Use 60B for both passes.",
                )
            )
            assert published_paths == [output], result.report_facts
        elif case != "addressable_subset":
            assert not result.report_facts["success"]
            assert not result.report_facts["changed"]
            assert "ReportSemanticResponse" in calls, result.report_facts["compilation"]
            expected_count = 2
            assert calls.count("ReconstructSectionAction") == expected_count, calls
            assert result.report_facts["compilation"]["metrics"]["successful_workers"] == (
                1 if case in {"full_unaddressable", "campaign_005_captured"} else 2
            )
            codes = {item["code"] for item in result.report_facts["compilation"]["diagnostics"]}
            expected_diagnostic = (
                "physical_channel_clarification"
                if case in {"full_unaddressable", "campaign_005_captured"}
                else "worker_contract_source_mismatch"
            )
            assert expected_diagnostic in codes, result.report_facts["compilation"]["diagnostics"]
            if case in {"full_unaddressable", "campaign_005_captured"}:
                assert result.submitted_intent is None
                (clarification,) = result.needs_clarification
                slots = clarification["slots"]
                assert {slot["source"] for slot in slots} == {
                    "CBL_Main.dlis",
                    "CBL_Repeat.dlis",
                }, result.report_facts["compilation"]["diagnostics"]
                assert (
                    len({choice["handle"] for slot in slots for choice in slot["candidates"]}) == 4
                )
                assert str(root) not in json.dumps(clarification)
                if case == "campaign_005_captured":
                    diagnostics = result.report_facts["compilation"]["diagnostics"]
                    assert (
                        sum(
                            item["code"] == "physical_channel_clarification" for item in diagnostics
                        )
                        == 2
                    )
                    assert {slot["section"] for slot in slots} == {"main_pass", "repeat_pass"}
                    assert not published_paths
                    for slot in slots:
                        frames = {choice["frame"] for choice in slot["candidates"]}
                        assert len(frames) == 2
                        assert any("10B" in frame for frame in frames)
                        assert any("60B" in frame for frame in frames)
                else:
                    print(json.dumps(clarification))
                loader = LogfileSourceLoader(runtime_root=REPO_ROOT)
                for section in seed["document"]["layout"]["log_sections"]:
                    source = scaffold.parent / section["data"]["source_path"]
                    candidates = [
                        channel
                        for channel in loader.load(source, "dlis").channels
                        if channel.mnemonic == "TENS"
                    ]
                    assert len(candidates) == 2
                    assert {item.physical_identity["copy_number"] for item in candidates} == {0, 1}
            seed_copy = root / "expected-draft.log.yaml"
            create_logfile_draft(
                str(seed_copy), source_logfile_path=str(scaffold), overwrite=True, root=REPO_ROOT
            )
            before, after = map(load_authoring_document, (seed_copy, output))
            if case in {"full_unaddressable", "campaign_005_captured"}:
                assert output.read_bytes() == seed_copy.read_bytes()
            if case == "full_unaddressable":
                selections = [
                    next(
                        choice["handle"]
                        for choice in slot["candidates"]
                        if "-I.60B-" in choice["frame"]
                    )
                    for slot in result.needs_clarification[0]["slots"]
                ]
                with pytest.raises(ValueError, match="Unknown"):
                    asyncio.run(
                        notebook.continue_clarification(logfile_path=output, selections=["invalid"])
                    )
                for answer in ("Use 60B.", "Use absent for both passes.", "Use 10B or 60B."):
                    with pytest.raises(ValueError):
                        asyncio.run(
                            notebook.continue_clarification(logfile_path=output, selections=answer)
                        )
                    assert output.read_bytes() == seed_copy.read_bytes()

                failed_output = root / "failed-continuation-compilation.yaml"
                failed_prompt = asyncio.run(
                    notebook.run(
                        goal=request,
                        output_logfile=failed_output,
                        source_logfile_path=scaffold,
                    )
                )
                assert failed_prompt.needs_clarification
                failed_seed = failed_output.read_bytes()
                failed_pending = notebook._pending[failed_output]
                assert failed_pending.result.obligations
                original_build = AgentSession.build

                async def failed_recompile(_session: AgentSession, **_kwargs: object) -> object:
                    return failed_pending.result.model_copy(
                        update={"success": False, "intent": None, "obligations": ()}
                    )

                monkeypatch.setattr(AgentSession, "build", failed_recompile)
                failed_result = asyncio.run(
                    notebook.continue_clarification(
                        logfile_path=failed_output,
                        selections=[
                            failed_prompt.needs_clarification[0]["slots"][0]["candidates"][0][
                                "handle"
                            ]
                        ],
                    )
                )
                monkeypatch.setattr(AgentSession, "build", original_build)
                assert failed_result.report_facts["success"] is False
                assert failed_result.report_facts["changed"] is False
                assert failed_output.read_bytes() == failed_seed
                assert not published_paths

                async def submit_twice() -> list:
                    return await asyncio.gather(
                        notebook.continue_clarification(
                            logfile_path=output, selections="Use 60B for both passes."
                        ),
                        notebook.continue_clarification(logfile_path=output, selections=selections),
                        return_exceptions=True,
                    )

                resumed, duplicate = asyncio.run(submit_twice())
                assert isinstance(duplicate, ValueError) and "No pending" in str(duplicate)
                assert resumed.report_facts["success"], resumed.report_facts["compilation"]
                assert resumed.goal == request
                assert resumed.report_facts["changed"]
                assert resumed.report_facts["host_stage_evidence"]["persistence"] == "PASS"
                from wellplot.model import WellDataset

                saved = load_authoring_document(output)
                assert len(saved.remarks) == 3
                for index, section in enumerate(saved.sections):
                    (binding,) = [
                        binding
                        for track in section.tracks
                        for binding in track.bindings
                        if binding.channel == "TENS"
                    ]
                    ref = binding.physical_ref
                    assert "-I.60B-" in ref.address.frame_fingerprint
                    assert Path(ref.source_id).name == ("CBL_Main.dlis", "CBL_Repeat.dlis")[index]
                    dataset = WellDataset(
                        "samples", provenance={"source_path": ref.source_id, "format": "DLIS"}
                    )
                    assert dataset.get_channel(ref).values.tolist() == [10.0, 20.0 + index]
                published = output.read_bytes()
                with pytest.raises(ValueError, match="No pending"):
                    asyncio.run(
                        notebook.continue_clarification(logfile_path=output, selections=selections)
                    )
                assert output.read_bytes() == published

                from wellplot.agent.code_mode.section_semantics import physical_targets

                for guard_case in (
                    "changed_obligations",
                    "missing_target",
                    "duplicate_target",
                    "incorrect_target",
                ):
                    guarded_output = root / f"{guard_case}.yaml"
                    guarded_prompt = asyncio.run(
                        notebook.run(
                            goal=request,
                            output_logfile=guarded_output,
                            source_logfile_path=scaffold,
                        )
                    )
                    assert guarded_prompt.needs_clarification
                    guarded_seed = guarded_output.read_bytes()
                    guarded_pending = notebook._pending[guarded_output]
                    assert guarded_pending.result.obligations
                    guarded_build = AgentSession.build

                    async def tampered_recompile(
                        session: AgentSession,
                        *,
                        _guard_case: str = guard_case,
                        _guarded_build: object = guarded_build,
                        **kwargs: object,
                    ) -> object:
                        compiled = await _guarded_build(session, **kwargs)
                        if _guard_case == "changed_obligations":
                            return compiled.model_copy(update={"obligations": ()})
                        targets = physical_targets.get()
                        assert targets is not None and len(targets) == 2
                        slots = list(targets)
                        if _guard_case == "missing_target":
                            targets.clear()
                        elif _guard_case == "duplicate_target":
                            targets[slots[1]] = targets[slots[0]]
                        else:
                            targets[slots[0]] = (
                                "unassigned-section",
                                "unassigned-track",
                                "unassigned-binding",
                            )
                        return compiled

                    monkeypatch.setattr(AgentSession, "build", tampered_recompile)
                    message = (
                        "original request obligations"
                        if guard_case == "changed_obligations"
                        else "confirmed binding targets"
                    )
                    try:
                        asyncio.run(
                            notebook.continue_clarification(
                                logfile_path=guarded_output,
                                selections="Use 60B for both passes.",
                            )
                        )
                    except ValueError as error:
                        assert message in str(error)
                    else:
                        pytest.fail(f"{guard_case} continuation guard did not reject")
                    monkeypatch.setattr(AgentSession, "build", guarded_build)
                    assert guarded_output.read_bytes() == guarded_seed
                    assert guarded_pending.result.obligations
                multi = root / "multi-round.yaml"
                prompt = asyncio.run(
                    notebook.run(
                        goal=request,
                        output_logfile=multi,
                        source_logfile_path=scaffold,
                    )
                )
                main, repeat = prompt.needs_clarification[0]["slots"]
                initial = multi.read_bytes()
                next_prompt = asyncio.run(
                    notebook.continue_clarification(
                        logfile_path=multi,
                        selections=[main["candidates"][1]["handle"]],
                    )
                )
                assert multi.read_bytes() == initial
                assert next_prompt.needs_clarification, next_prompt.report_facts["compilation"]
                (remaining,) = next_prompt.needs_clarification[0]["slots"]
                assert remaining["section"] == repeat["section"]
                completed = asyncio.run(
                    notebook.continue_clarification(
                        logfile_path=multi,
                        selections="Use 60B.",
                    )
                )
                assert completed.report_facts["success"]
                for section in load_authoring_document(multi).sections:
                    (tension,) = [
                        binding
                        for track in section.tracks
                        for binding in track.bindings
                        if binding.channel == "TENS"
                    ]
                    assert "-I.60B-" in tension.physical_ref.address.frame_fingerprint

                for rejection in (
                    "cancelled",
                    "expired",
                    "document revision is stale",
                    "source changed",
                ):
                    another = root / f"{rejection}.yaml"
                    prompt = asyncio.run(
                        notebook.run(
                            goal=request,
                            output_logfile=another,
                            source_logfile_path=scaffold,
                        )
                    )
                    handles = [
                        slot["candidates"][0]["handle"]
                        for slot in prompt.needs_clarification[0]["slots"]
                    ]
                    if rejection == "cancelled":
                        notebook.cancel_clarification(logfile_path=another)
                    elif rejection == "expired":
                        from dataclasses import replace

                        notebook._pending[another] = replace(
                            notebook._pending[another], expires_at=0
                        )
                    elif rejection.startswith("document"):
                        another.write_bytes(another.read_bytes() + b"# concurrent edit\n")
                    else:
                        changed_source = root / "CBL_Main.dlis"
                        changed_source.write_bytes(changed_source.read_bytes() + b"\0")
                    retained = another.read_bytes()
                    with pytest.raises(
                        ValueError, match="No pending" if rejection == "cancelled" else rejection
                    ):
                        asyncio.run(
                            notebook.continue_clarification(
                                logfile_path=another, selections=handles
                            )
                        )
                    assert another.read_bytes() == retained
                assert published_paths == [output, multi]
            assert (after.header, after.remarks, after.sections) == (
                before.header,
                before.remarks,
                before.sections,
            )
            return

        assert result.report_facts["success"], json.dumps(
            result.report_facts["compilation"]["diagnostics"], indent=2
        )
        stages = result.report_facts["host_stage_evidence"]
        png = b"\x89PNG\r\n\x1a\n"
        assert result.report_preview_png.startswith(png)
        assert result.section_preview_png.startswith(png)
        evidence = verify_cbl_packet(
            output,
            inspection_root=REPO_ROOT,
            execution_evidence={
                "persisted": stages["persistence"] == stages["reload"] == "PASS",
                "rendered": stages["render"] == "PASS",
            },
        )
        evidence["notebook_result"] = result.report_facts
        evidence_root = os.environ.get("WELLPLOT_CBL_EVIDENCE_DIR")
        if evidence_root:
            destination = Path(evidence_root).resolve()
            destination.mkdir(mode=0o700, exist_ok=False)
            for artifact in (scaffold, output):
                shutil.copyfile(artifact, destination / artifact.name)
            (destination / "report-preview.png").write_bytes(result.report_preview_png)
            (destination / "section-preview.png").write_bytes(result.section_preview_png)
            (destination / "verification.json").write_text(
                json.dumps(evidence, indent=2, sort_keys=True) + "\n"
            )
        expected_failures = set() if case == "full_confirmed" else {"CBL-05", "CBL-08"}
        assert {
            row["id"] for row in evidence["requirements"] if row["status"] != "PASS"
        } == expected_failures, evidence["requirements"]
