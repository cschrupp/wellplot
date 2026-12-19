"""CM-41 tests for deterministic semantic-plan enrichment."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pytest
from pydantic import ValidationError

from wellplot.agent.code_mode.enrichment import (
    ChannelContext,
    EnrichmentErrorCode,
    LoadedSource,
    SemanticEnricher,
    SemanticEnrichmentError,
    SourceCandidate,
    SourceMetadata,
    _NormalizedCandidate,
    _select_sources,
    reconciliation_channels,
    semantic_source_bindings,
    validate_enriched_snapshot,
)
from wellplot.agent.code_mode.obligations import compile_request_contract
from wellplot.agent.code_mode.planner import (
    SectionTask,
    SemanticOperation,
    SemanticPlan,
    _attach_compiled_requirements,
)
from wellplot.authoring_context import resolve_authoring_context
from wellplot.file_revision import file_revision_token
from wellplot.model.authoring import AuthoringDocumentSpec
from wellplot.model.intent import AuthoringDocumentIntent
from wellplot.semantic_catalog import ExpectedSemanticBinding


def test_sparse_source_selection_is_host_owned_and_does_not_trust_hints() -> None:
    """A unique source is inherited; planner hints cannot choose among multiple sources."""

    def candidate(name: str, handle: str) -> _NormalizedCandidate:
        return _NormalizedCandidate(
            candidate_id=handle,
            handle=handle,
            path=Path(f"/authorized/{name}"),
            source_format=None,
            inspection_state="inspected",
            labels=(name,),
            source_basename=name,
        )

    first = candidate("main.las", "candidate-main")
    second = candidate("repeat.las", "candidate-repeat")
    operation = SemanticOperation(
        local_ref="add_gr",
        scope_ref="main_log",
        verb="CREATE",
        object_kind="binding",
        semantic_ref="new_gr",
    )
    unique_task = SectionTask(
        goal="Add GR to the existing track.",
        capability_ids=("section.log_plot", "binding.curve"),
        scope_ref="main_log",
        operations=(operation,),
    )
    selected = _select_sources(
        unique_task,
        (first,),
        task_index=0,
        section_id=None,
        document=_document(),
    )
    assert selected == (first,)

    unsolicited_hint = unique_task.model_copy(update={"source_hints": ("repeat.las",)})
    with pytest.raises(SemanticEnrichmentError) as unauthorized:
        _select_sources(
            unsolicited_hint,
            (first, second),
            task_index=0,
            section_id=None,
            document=_document(),
        )
    assert unauthorized.value.code is EnrichmentErrorCode.SOURCE_SELECTOR_UNAUTHORIZED
    assert {item["candidate_id"] for item in unauthorized.value.candidate_details} == {
        "candidate-main",
        "candidate-repeat",
    }

    ambiguous = unique_task.model_copy(update={"source_hints": ()})
    with pytest.raises(SemanticEnrichmentError) as unresolved:
        _select_sources(
            ambiguous,
            (first, second),
            task_index=0,
            section_id=None,
            document=_document(),
        )
    assert unresolved.value.code is EnrichmentErrorCode.SOURCE_AMBIGUOUS


def test_delegated_reconstruction_preserves_existing_source_hint_selection() -> None:
    """The sparse source guard does not replace reconstruction's source semantics."""
    candidates = tuple(
        _NormalizedCandidate(
            candidate_id=name,
            handle=name,
            path=Path(f"/authorized/{name}"),
            source_format="las",
            inspection_state="inspected",
            labels=(name,),
            source_basename=name,
        )
        for name in ("main.las", "repeat.las")
    )
    task = SectionTask(
        goal="Reconstruct the resolved section.",
        capability_ids=("section.log_plot",),
        existing_section_hint="Main Pass",
        source_hints=("repeat.las",),
        scope_ref="main_pass",
        operations=(
            SemanticOperation(
                local_ref="ensure_main_pass",
                scope_ref="main_pass",
                verb="ENSURE",
                object_kind="section",
                semantic_ref="main_pass",
            ),
        ),
    )

    selected = _select_sources(
        task,
        candidates,
        task_index=0,
        section_id="main",
        document=_document(),
        mode="reconstruct",
    )

    assert tuple(item.candidate_id for item in selected) == ("repeat.las",)
    with pytest.raises(SemanticEnrichmentError) as sparse_rejection:
        _select_sources(
            task,
            candidates,
            task_index=0,
            section_id="main",
            document=_document(),
            mode="revise",
        )
    assert sparse_rejection.value.code is EnrichmentErrorCode.SOURCE_SELECTOR_UNAUTHORIZED


@dataclass
class _Loader:
    """Fake source loader returning bounded semantic metadata."""

    calls: list[tuple[Path, str]] = field(default_factory=list)

    def load(self, path: Path, source_format: str) -> LoadedSource:
        """Record the canonical load and return metadata without samples."""
        self.calls.append((path, source_format))
        return LoadedSource(
            dataset_name=path.stem,
            well_metadata=(SourceMetadata(key="WELL", value="CM-41"),),
            channels=(
                ChannelContext(
                    mnemonic="GR",
                    kind="scalar",
                    unit="gAPI",
                    shape=(),
                    description="Gamma ray",
                    physical_identity={"format": "LAS", "curve_index": 0},
                ),
                ChannelContext(
                    mnemonic="VDL",
                    kind="array",
                    unit="mV",
                    shape=(64,),
                    physical_identity={"format": "LAS", "curve_index": 1},
                ),
            ),
        )


def _document(*, duplicate_titles: bool = False) -> AuthoringDocumentSpec:
    """Build a document with general, service-title, and detail slots."""
    second_title = "Main Pass" if duplicate_titles else "Repeat Pass"
    return AuthoringDocumentSpec(
        name="cm-41",
        title="CM-41",
        header={
            "general_fields": [{"slot_id": "well", "key": "well", "label": "Well Name"}],
            "service_titles": [{"slot_id": "service"}],
            "detail": {
                "kind": "open_hole",
                "rows": [
                    {
                        "row_id": "location",
                        "key": "location",
                        "label": "Location",
                        "values": [{"slot_id": "location-value"}],
                    },
                    {
                        "row_id": "elevation",
                        "keys": ["kb", "gl"],
                        "label_cells": ["KB", "GL"],
                        "columns": [
                            {"cells": [{"slot_id": "elevation-kb"}]},
                            {"cells": [{"slot_id": "elevation-gl"}]},
                        ],
                    },
                ],
            },
        },
        sections=[
            {
                "id": "main",
                "title": "Main Pass",
                "subtitle": "CBL presentation",
                "tracks": [
                    {
                        "id": "combo",
                        "title": "Combo",
                        "kind": "normal",
                        "width_mm": 20,
                    }
                ],
            },
            {
                "id": "repeat",
                "title": second_title,
                "subtitle": "Repeat presentation",
                "tracks": [
                    {
                        "id": "combo",
                        "title": "Repeat Combo",
                        "kind": "normal",
                        "width_mm": 20,
                    }
                ],
            },
        ],
    )


def _plan(
    *,
    hint: str | None = None,
    source_hints: tuple[str, ...] = (),
    duplicate_titles: bool = False,
) -> SemanticPlan:
    """Build one semantic plan for enrichment tests."""
    plan = SemanticPlan(
        summary="Prepare a section context.",
        section_tasks=(
            SectionTask(
                goal="Prepare the CBL section.",
                capability_ids=("section.log_plot",),
                existing_section_hint=hint,
                source_hints=source_hints,
            ),
        ),
    )
    selector = " ".join(hint.split()) if hint else None
    request = (
        f"In {selector} section, prepare the requested source."
        if selector
        else "Create a section for the requested source."
    )
    return _attach_compiled_requirements(plan, compile_request_contract(request))


def _candidate(
    root: Path,
    *,
    name: str = "main.las",
    labels: tuple[str, ...] = ("main",),
    declared_section_ids: tuple[str, ...] = (),
    expected_revision_token: str | None = None,
) -> SourceCandidate:
    """Create one explicit candidate under the test root."""
    return SourceCandidate(
        candidate_id=name,
        root_id="input",
        path=name,
        labels=labels,
        declared_section_ids=declared_section_ids,
        expected_revision_token=expected_revision_token,
    )


def _document_with_declared_sources() -> AuthoringDocumentSpec:
    """Assign each existing pass its canonical section-local LAS source."""
    payload = _document().model_dump(mode="json")
    for section, source in zip(payload["sections"], ("main.las", "repeat.las"), strict=True):
        section["data_source"] = {"source_path": source, "source_format": "las"}
    return AuthoringDocumentSpec.model_validate(payload)


def _enricher(root: Path, loader: _Loader | None = None) -> tuple[SemanticEnricher, _Loader]:
    """Build an enricher with one declared host root."""
    effective_loader = loader or _Loader()
    enricher = SemanticEnricher(loader=effective_loader, allowed_roots={"input": root})
    return enricher, effective_loader


@pytest.mark.parametrize(
    ("filename", "source_format"),
    (("main.las", "las"), ("repeat.dlis", "dlis")),
)
def test_explicit_sources_are_normalized_and_formats_are_inferred(
    tmp_path: Path,
    filename: str,
    source_format: str,
) -> None:
    """Known LAS/DLIS suffixes resolve under the declared root only."""
    (tmp_path / filename).write_text("source", encoding="utf-8")
    enricher, loader = _enricher(tmp_path)
    plan = _plan(source_hints=(Path(filename).stem,))
    candidate = _candidate(tmp_path, name=filename, labels=())

    result = enricher.enrich(
        plan=plan,
        document=_document(),
        source_candidates=(candidate,),
    )

    source = result.sections[0].sources[0]
    assert source.canonical_path == str((tmp_path / filename).resolve())
    assert source.source_format == source_format
    assert source.inspection_state == "inspected"
    assert source.handle == "source-1"
    assert loader.calls == [(Path(source.canonical_path), source_format)]


def test_format_label_does_not_match_unrelated_filename_hint(tmp_path: Path) -> None:
    """Generic source-format metadata cannot satisfy a missing source hint."""
    (tmp_path / "fixture.las").write_text("source", encoding="utf-8")
    enricher, loader = _enricher(tmp_path)
    candidate = SourceCandidate(
        candidate_id="source-1",
        root_id="input",
        path="fixture.las",
        labels=("fixture.las", "fixture", "las"),
        trusted_format="las",
    )

    with pytest.raises(SemanticEnrichmentError) as caught:
        enricher.enrich(
            plan=_plan(source_hints=("missing.las",)),
            document=_document(),
            source_candidates=(candidate,),
        )

    assert caught.value.code is EnrichmentErrorCode.SOURCE_MISSING
    assert loader.calls == []


def test_source_selection_is_bounded_to_explicit_candidates(tmp_path: Path) -> None:
    """A matching filename outside the candidate list is never discovered."""
    (tmp_path / "hidden.dlis").write_text("source", encoding="utf-8")
    enricher, loader = _enricher(tmp_path)

    with pytest.raises(SemanticEnrichmentError) as caught:
        enricher.enrich(
            plan=_plan(source_hints=("hidden",)),
            document=_document(),
            source_candidates=(),
        )

    assert caught.value.code is EnrichmentErrorCode.SOURCE_MISSING
    assert loader.calls == []


def test_single_explicit_source_is_selected_without_a_source_hint(tmp_path: Path) -> None:
    """One host-approved source is deterministic even when the planner omits a hint."""
    (tmp_path / "main.las").write_text("source", encoding="utf-8")
    enricher, loader = _enricher(tmp_path)

    result = enricher.enrich(
        plan=_plan(),
        document=_document(),
        source_candidates=(_candidate(tmp_path),),
    )

    assert [source.candidate_id for source in result.sections[0].sources] == ["main.las"]
    assert len(loader.calls) == 1


@pytest.mark.parametrize(
    ("section_title", "section_id", "source_name"),
    (
        ("Main Pass", "main", "main.las"),
        ("Repeat Pass", "repeat", "repeat.las"),
    ),
)
def test_resolved_section_inherits_its_declared_source_without_a_hint(
    tmp_path: Path,
    section_title: str,
    section_id: str,
    source_name: str,
) -> None:
    """Resolved existing sections select their source from canonical ownership."""
    main_path = tmp_path / "main.las"
    repeat_path = tmp_path / "repeat.las"
    main_path.write_text("main", encoding="utf-8")
    repeat_path.write_text("repeat", encoding="utf-8")
    enricher, loader = _enricher(tmp_path)

    result = enricher.enrich(
        plan=_plan(hint=section_title),
        document=_document_with_declared_sources(),
        source_candidates=(
            _candidate(
                tmp_path,
                name="main.las",
                labels=("main",),
                declared_section_ids=("main",),
                expected_revision_token=file_revision_token(main_path),
            ),
            _candidate(
                tmp_path,
                name="repeat.las",
                labels=("repeat",),
                declared_section_ids=("repeat",),
                expected_revision_token=file_revision_token(repeat_path),
            ),
        ),
    )

    (source,) = result.sections[0].sources
    expected_path = tmp_path / source_name
    expected_revision = file_revision_token(expected_path)
    assert source.candidate_id == source_name
    assert source.canonical_path == str(expected_path.resolve())
    assert source.revision_token == expected_revision
    assert source.declared_section_ids == (section_id,)
    assert loader.calls == [(expected_path.resolve(), "las")]


def test_explicit_source_hint_is_preserved_when_it_matches_section_ownership(
    tmp_path: Path,
) -> None:
    """A matching explicit selector follows the same canonical source custody."""
    (tmp_path / "main.las").write_text("main", encoding="utf-8")
    (tmp_path / "repeat.las").write_text("repeat", encoding="utf-8")
    enricher, loader = _enricher(tmp_path)
    candidates = (
        _candidate(
            tmp_path,
            name="main.las",
            labels=("main",),
            declared_section_ids=("main",),
        ),
        _candidate(
            tmp_path,
            name="repeat.las",
            labels=("repeat",),
            declared_section_ids=("repeat",),
        ),
    )

    result = enricher.enrich(
        plan=_plan(hint="Main Pass", source_hints=("main.las",)),
        document=_document_with_declared_sources(),
        source_candidates=candidates,
    )

    assert [source.candidate_id for source in result.sections[0].sources] == ["main.las"]
    assert loader.calls == [(tmp_path / "main.las", "las")]


def test_explicit_source_hint_conflicting_with_section_ownership_fails_closed(
    tmp_path: Path,
) -> None:
    """A planner cannot redirect an existing section away from its source."""
    (tmp_path / "main.las").write_text("main", encoding="utf-8")
    (tmp_path / "repeat.las").write_text("repeat", encoding="utf-8")
    enricher, loader = _enricher(tmp_path)
    candidates = (
        _candidate(
            tmp_path,
            name="main.las",
            labels=("main",),
            declared_section_ids=("main",),
        ),
        _candidate(
            tmp_path,
            name="repeat.las",
            labels=("repeat",),
            declared_section_ids=("repeat",),
        ),
    )

    with pytest.raises(SemanticEnrichmentError) as caught:
        enricher.enrich(
            plan=_plan(hint="Main Pass", source_hints=("repeat.las",)),
            document=_document_with_declared_sources(),
            source_candidates=candidates,
        )

    assert caught.value.code is EnrichmentErrorCode.SOURCE_SECTION_MISMATCH
    assert {item["source_basename"] for item in caught.value.candidate_details} == {
        "main.las",
        "repeat.las",
    }
    assert str(tmp_path) not in repr(caught.value.candidate_details)
    assert loader.calls == []


def test_multiple_sources_for_one_section_remain_ambiguous_with_safe_details(
    tmp_path: Path,
) -> None:
    """Canonical ownership narrows source choices but never hides true ambiguity."""
    (tmp_path / "main-a.las").write_text("main a", encoding="utf-8")
    (tmp_path / "main-b.las").write_text("main b", encoding="utf-8")
    enricher, loader = _enricher(tmp_path)

    with pytest.raises(SemanticEnrichmentError) as caught:
        enricher.enrich(
            plan=_plan(hint="Main Pass"),
            document=_document_with_declared_sources(),
            source_candidates=(
                _candidate(
                    tmp_path,
                    name="main-a.las",
                    declared_section_ids=("main",),
                ),
                _candidate(
                    tmp_path,
                    name="main-b.las",
                    declared_section_ids=("main",),
                ),
            ),
        )

    assert caught.value.code is EnrichmentErrorCode.SOURCE_AMBIGUOUS
    assert {item["source_basename"] for item in caught.value.candidate_details} == {
        "main-a.las",
        "main-b.las",
    }
    assert str(tmp_path) not in repr(caught.value.candidate_details)
    assert loader.calls == []


def test_multiple_explicit_sources_without_a_hint_fail_as_ambiguous(tmp_path: Path) -> None:
    """Host code never guesses among multiple candidates without a semantic hint."""
    (tmp_path / "main.las").write_text("source", encoding="utf-8")
    (tmp_path / "repeat.las").write_text("source", encoding="utf-8")
    enricher, loader = _enricher(tmp_path)

    with pytest.raises(SemanticEnrichmentError) as caught:
        enricher.enrich(
            plan=_plan(),
            document=_document(),
            source_candidates=(
                _candidate(tmp_path, name="main.las"),
                _candidate(tmp_path, name="repeat.las", labels=("repeat",)),
            ),
        )

    assert caught.value.code is EnrichmentErrorCode.SOURCE_AMBIGUOUS
    assert caught.value.candidates == ("main.las", "repeat.las")
    assert {item["source_basename"] for item in caught.value.candidate_details} == {
        "main.las",
        "repeat.las",
    }
    assert str(tmp_path) not in repr(caught.value.candidate_details)
    assert loader.calls == []


def test_structural_task_does_not_parse_declared_source(tmp_path: Path) -> None:
    """A task with no source-dependent operation leaves declared data unopened."""
    (tmp_path / "main.las").write_text("source", encoding="utf-8")
    enricher, loader = _enricher(tmp_path)
    structural_plan = _plan()
    task = structural_plan.section_tasks[0].model_copy(
        update={"capability_ids": ("track.normal",), "source_hints": ()}
    )
    plan = structural_plan.model_copy(update={"section_tasks": (task,)})

    result = enricher.enrich(
        plan=plan,
        document=_document(),
        source_candidates=(_candidate(tmp_path),),
    )

    assert result.sections[0].sources == ()
    assert loader.calls == []


def test_only_source_selected_by_hint_is_inspected(tmp_path: Path) -> None:
    """A declared but unselected DLIS candidate is never sent to the loader."""
    (tmp_path / "main.las").write_text("las", encoding="utf-8")
    (tmp_path / "repeat.dlis").write_bytes(b"dlis")
    enricher, loader = _enricher(tmp_path)
    candidates = (
        _candidate(tmp_path, name="main.las", labels=("main",)),
        _candidate(tmp_path, name="repeat.dlis", labels=("repeat",)),
    )

    result = enricher.enrich(
        plan=_plan(source_hints=("main",)),
        document=_document(),
        source_candidates=candidates,
    )

    assert [source.candidate_id for source in result.sections[0].sources] == ["main.las"]
    assert loader.calls == [(tmp_path / "main.las", "las")]


@pytest.mark.parametrize(
    "candidate_path",
    ("../outside.las",),
)
def test_source_traversal_is_rejected(tmp_path: Path, candidate_path: str) -> None:
    """Relative traversal cannot escape the declared host root."""
    root = tmp_path / "input"
    root.mkdir()
    (tmp_path / "outside.las").write_text("outside", encoding="utf-8")
    enricher, _ = _enricher(root)
    candidate = SourceCandidate(
        candidate_id="outside",
        root_id="input",
        path=candidate_path,
        labels=("outside",),
    )

    with pytest.raises(SemanticEnrichmentError) as caught:
        enricher.enrich(
            plan=_plan(source_hints=("outside",)),
            document=_document(),
            source_candidates=(candidate,),
        )

    assert caught.value.code is EnrichmentErrorCode.SOURCE_OUTSIDE_ROOT
    assert str(tmp_path) not in str(caught.value)


def test_symlink_escape_is_rejected(tmp_path: Path) -> None:
    """A symlink resolving outside the declared root cannot be loaded."""
    root = tmp_path / "input"
    root.mkdir()
    outside = tmp_path / "outside.las"
    outside.write_text("outside", encoding="utf-8")
    link = root / "link.las"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("Symlinks are unavailable in this test environment.")

    enricher, _ = _enricher(root)
    with pytest.raises(SemanticEnrichmentError) as caught:
        enricher.enrich(
            plan=_plan(source_hints=("link",)),
            document=_document(),
            source_candidates=(
                SourceCandidate(
                    candidate_id="link",
                    root_id="input",
                    path="link.las",
                ),
            ),
        )

    assert caught.value.code is EnrichmentErrorCode.SOURCE_OUTSIDE_ROOT


def test_missing_directory_and_unknown_format_fail_without_loader_call(tmp_path: Path) -> None:
    """Missing, directory, and unknown-format candidates are rejected early."""
    root = tmp_path / "input"
    root.mkdir()
    (root / "folder").mkdir()
    enricher, loader = _enricher(root)

    cases = (
        ("missing.las", EnrichmentErrorCode.SOURCE_MISSING),
        ("folder", EnrichmentErrorCode.SOURCE_MISSING),
        ("unknown.txt", EnrichmentErrorCode.SOURCE_FORMAT_UNKNOWN),
    )
    for filename, expected_code in cases:
        if filename == "unknown.txt":
            (root / filename).write_text("source", encoding="utf-8")
        with pytest.raises(SemanticEnrichmentError) as caught:
            enricher.enrich(
                plan=_plan(source_hints=(Path(filename).stem,)),
                document=_document(),
                source_candidates=(
                    SourceCandidate(
                        candidate_id=Path(filename).stem,
                        root_id="input",
                        path=filename,
                    ),
                ),
            )
        assert caught.value.code is expected_code
    assert loader.calls == []


def test_trusted_format_can_resolve_unknown_suffix_but_conflicts_are_rejected(
    tmp_path: Path,
) -> None:
    """Trusted host metadata may resolve an unknown suffix but not contradict LAS/DLIS."""
    (tmp_path / "staged.data").write_text("source", encoding="utf-8")
    enricher, loader = _enricher(tmp_path)
    result = enricher.enrich(
        plan=_plan(source_hints=("staged",)),
        document=_document(),
        source_candidates=(
            SourceCandidate(
                candidate_id="staged",
                root_id="input",
                path="staged.data",
                trusted_format="dlis",
            ),
        ),
    )
    assert result.sections[0].sources[0].source_format == "dlis"
    assert loader.calls[0][1] == "dlis"

    (tmp_path / "conflict.las").write_text("source", encoding="utf-8")
    with pytest.raises(SemanticEnrichmentError) as caught:
        enricher.enrich(
            plan=_plan(source_hints=("conflict",)),
            document=_document(),
            source_candidates=(
                SourceCandidate(
                    candidate_id="conflict",
                    root_id="input",
                    path="conflict.las",
                    trusted_format="dlis",
                ),
            ),
        )
    assert caught.value.code is EnrichmentErrorCode.SOURCE_FORMAT_CONFLICT


def test_equivalent_paths_are_loaded_once_and_channels_are_semantic_only(tmp_path: Path) -> None:
    """Canonical-path caching deduplicates equivalent candidates per call."""
    data = tmp_path / "data"
    data.mkdir()
    source = data / "same.dlis"
    source.write_text("source", encoding="utf-8")
    enricher, loader = _enricher(tmp_path)
    plan = _plan(source_hints=("first", "second"))
    candidates = (
        SourceCandidate(
            candidate_id="first",
            root_id="input",
            path="data/same.dlis",
        ),
        SourceCandidate(
            candidate_id="second",
            root_id="input",
            path="data/../data/same.dlis",
        ),
    )

    result = enricher.enrich(plan=plan, document=_document(), source_candidates=candidates)

    assert loader.calls == [(source.resolve(), "dlis")]
    assert len(result.sections[0].sources) == 2
    assert result.sections[0].sources[0].channels[0].shape == ()
    assert result.sections[0].sources[0].channels[1].shape == (64,)
    assert "values" not in result.sections[0].sources[0].model_dump(mode="json")


def test_section_hint_resolution_is_exact_then_lexical_and_preserves_plan(tmp_path: Path) -> None:
    """Only deterministic title/subtitle matching resolves existing sections."""
    (tmp_path / "main.las").write_text("source", encoding="utf-8")
    enricher, loader = _enricher(tmp_path)
    plan = _plan(hint="  MAIN   PASS  ", source_hints=("main",))

    result = enricher.enrich(
        plan=plan,
        document=_document(),
        source_candidates=(_candidate(tmp_path),),
    )

    assert result.plan == plan
    assert result.sections[0].section_id == "main"
    assert result.sections[0].sources[0].labels == ("main",)
    assert {slot.slot_id for slot in result.report.header_slots} == {
        "well",
        "service",
        "location-value",
        "elevation-kb",
        "elevation-gl",
    }
    assert result.report.general_slot_ids == ("well",)
    assert result.report.service_title_slot_ids == ("service",)
    assert result.report.detail_slot_ids == (
        "location-value",
        "elevation-kb",
        "elevation-gl",
    )


def test_detail_column_slots_retain_row_ownership_for_report_workers(tmp_path: Path) -> None:
    """Expose row keys on value cells without assigning ownership to unit cells."""
    enricher, loader = _enricher(tmp_path)
    (tmp_path / "main.las").write_text("source", encoding="utf-8")
    document = AuthoringDocumentSpec(
        name="cm-41",
        header={
            "general_fields": [{"slot_id": "well", "key": "well", "label": "Well"}],
            "detail": {
                "kind": "cased_hole",
                "rows": [
                    {
                        "row_id": "depth",
                        "key": "driller_depth",
                        "label": "Driller Depth",
                        "columns": [
                            {
                                "cells": [
                                    {"slot_id": "depth-value"},
                                    {"slot_id": "depth-unit"},
                                ]
                            }
                        ],
                    }
                ],
            },
        },
        sections=[
            {
                "id": "main",
                "title": "Main Pass",
                "tracks": [{"id": "combo", "title": "Combo", "kind": "normal", "width_mm": 20}],
            }
        ],
    )

    result = enricher.enrich(
        plan=_plan(hint="Main Pass", source_hints=("main",)),
        document=document,
        source_candidates=(_candidate(tmp_path),),
    )

    slots = {slot.slot_id: slot for slot in result.report.header_slots}
    assert slots["depth-value"].key == "driller_depth"
    assert slots["depth-value"].label == "Driller Depth"
    assert slots["depth-unit"].key is None
    assert slots["depth-unit"].label is None


def test_section_hint_containment_requires_one_match(tmp_path: Path) -> None:
    """Containment resolves, while an unresolved reconstruction hint downgrades."""
    enricher, _ = _enricher(tmp_path)
    (tmp_path / "main.las").write_text("source", encoding="utf-8")

    contained = enricher.enrich(
        plan=_plan(hint="CBL presentation"),
        document=_document(),
        source_candidates=(),
    )
    assert contained.sections[0].section_id == "main"

    advisory_plan = _plan().model_copy(
        update={
            "section_tasks": (
                _plan()
                .section_tasks[0]
                .model_copy(update={"existing_section_hint": "Gamma ray only"}),
            )
        }
    )
    unresolved = enricher.enrich(
        plan=advisory_plan,
        document=_document(),
        source_candidates=(),
        mode="reconstruct",
    )
    assert unresolved.sections[0].section_id is None
    assert unresolved.warnings[0].code == "section_hint_unresolved_downgraded"
    assert "Gamma ray only" not in unresolved.warnings[0].message

    with pytest.raises(SemanticEnrichmentError) as revise_unresolved:
        enricher.enrich(
            plan=advisory_plan,
            document=_document(),
            source_candidates=(),
            mode="revise",
        )
    assert revise_unresolved.value.code is EnrichmentErrorCode.SECTION_HINT_UNRESOLVED

    with pytest.raises(SemanticEnrichmentError) as ambiguous:
        enricher.enrich(
            plan=_plan(hint="Main Pass", duplicate_titles=True),
            document=_document(duplicate_titles=True),
            source_candidates=(),
        )
    assert ambiguous.value.code is EnrichmentErrorCode.SECTION_HINT_AMBIGUOUS
    assert ambiguous.value.candidates == ("main", "repeat")

    for mode in ("reconstruct", "revise"):
        with pytest.raises(SemanticEnrichmentError) as ambiguous_mode:
            enricher.enrich(
                plan=_plan(hint="Main Pass", duplicate_titles=True),
                document=_document(duplicate_titles=True),
                source_candidates=(),
                mode=mode,
            )
        assert ambiguous_mode.value.code is EnrichmentErrorCode.SECTION_HINT_AMBIGUOUS


def test_blank_section_labels_do_not_supply_containment_evidence(tmp_path: Path) -> None:
    """A blank subtitle cannot resolve an unknown hint or make a valid hint ambiguous."""
    enricher, _ = _enricher(tmp_path)
    document = _document()
    document.sections[1].subtitle = None
    resolved = enricher.enrich(
        plan=_plan(hint="Extended CBL presentation"),
        document=document,
        source_candidates=(),
        mode="revise",
    )
    assert resolved.sections[0].section_id == "main"
    for hint in ("Unknown pass", "   "):
        task = _plan().section_tasks[0].model_copy(update={"existing_section_hint": hint})
        with pytest.raises(SemanticEnrichmentError) as failure:
            enricher.enrich(
                plan=_plan().model_copy(update={"section_tasks": (task,)}),
                document=document,
                source_candidates=(),
                mode="revise",
            )
        assert failure.value.code is EnrichmentErrorCode.SECTION_HINT_UNRESOLVED
    document.sections[1].subtitle = "CBL comparison"
    with pytest.raises(SemanticEnrichmentError) as ambiguous:
        enricher.enrich(
            plan=_plan(hint="CBL"),
            document=document,
            source_candidates=(),
            mode="revise",
        )
    assert ambiguous.value.code is EnrichmentErrorCode.SECTION_HINT_AMBIGUOUS


def test_new_section_has_no_allocated_id_and_existing_channels_use_facade(tmp_path: Path) -> None:
    """New tasks remain unresolved while existing tasks receive canonical projections."""
    (tmp_path / "main.las").write_text("source", encoding="utf-8")
    loader = _Loader()
    enricher = SemanticEnricher(loader=loader, allowed_roots={"input": tmp_path})
    plan = SemanticPlan(
        summary="Prepare existing and new work.",
        section_tasks=(
            SectionTask(
                goal="Update the existing pass.",
                capability_ids=("section.log_plot",),
                existing_section_hint="Main Pass",
                source_hints=("main",),
                scope_id="existing:main_pass",
            ),
            SectionTask(
                goal="Prepare a new pass.",
                capability_ids=("section.log_plot",),
                existing_section_hint=None,
                source_hints=("main",),
                scope_id="new:repeat_pass",
            ),
        ),
    )

    result = enricher.enrich(
        plan=plan,
        document=_document(),
        source_candidates=(_candidate(tmp_path),),
    )

    assert result.sections[0].section_id == "main"
    assert result.sections[0].channels[0].mnemonic == "GR"
    assert result.sections[1].section_id is None


def test_duplicate_existing_section_targets_fail_before_source_loading(tmp_path: Path) -> None:
    """Two semantic tasks cannot independently mutate one host section target."""
    enricher, loader = _enricher(tmp_path)
    plan = SemanticPlan(
        summary="Duplicate revision targets.",
        section_tasks=(
            SectionTask(
                goal="Revise the main pass title.",
                capability_ids=("section.log_plot",),
                existing_section_hint="Main Pass",
            ),
            SectionTask(
                goal="Revise the main pass depth.",
                capability_ids=("section.log_plot",),
                existing_section_hint="Main Pass",
            ),
        ),
    )

    with pytest.raises(SemanticEnrichmentError) as duplicate:
        enricher.enrich(plan=plan, document=_document(), source_candidates=())

    assert duplicate.value.code is EnrichmentErrorCode.SECTION_TARGET_DUPLICATE
    assert duplicate.value.task_index == 1
    assert loader.calls == []


def test_snapshot_identity_is_shared_and_stable_across_section_tasks(tmp_path: Path) -> None:
    """Sibling tasks share one deterministic document/source revision identity."""
    source_path = tmp_path / "main.las"
    source_path.write_text("source", encoding="utf-8")
    enricher, loader = _enricher(tmp_path)
    task = _plan().section_tasks[0]
    plan = SemanticPlan(
        summary="Two independent sections.",
        section_tasks=(
            task.model_copy(update={"scope_id": "new:first", "source_hints": ("main",)}),
            task.model_copy(update={"scope_id": "new:second", "source_hints": ("main",)}),
        ),
    )
    document = _document()
    original_document = document.model_dump(mode="json")

    candidates = (_candidate(tmp_path),)
    first = enricher.enrich(plan=plan, document=document, source_candidates=candidates)
    second = enricher.enrich(plan=plan, document=document, source_candidates=candidates)

    assert first.snapshot is not None
    assert first.snapshot.snapshot_id == second.snapshot.snapshot_id
    assert {section.snapshot_id for section in first.sections} == {first.snapshot.snapshot_id}
    assert first.report.snapshot_id == first.snapshot.snapshot_id
    assert [section.sources[0].handle for section in first.sections] == ["source-1", "source-1"]
    assert first.snapshot_bytes > 0
    assert loader.calls == [(source_path.resolve(), "las"), (source_path.resolve(), "las")]
    assert source_path.read_text(encoding="utf-8") == "source"
    assert document.model_dump(mode="json") == original_document


def test_snapshot_rejects_changed_document_or_source(tmp_path: Path) -> None:
    """Optimistic validation rejects document and source changes after inspection."""
    source_path = tmp_path / "main.las"
    source_path.write_text("source", encoding="utf-8")
    enricher, _ = _enricher(tmp_path)
    context = enricher.enrich(
        plan=_plan(source_hints=("main",)),
        document=_document(),
        source_candidates=(_candidate(tmp_path),),
    )
    assert context.snapshot is not None

    changed_document = _document().model_copy(update={"title": "Changed outside snapshot"})
    with pytest.raises(SemanticEnrichmentError) as stale_document:
        enricher.validate_snapshot(context, changed_document)
    assert stale_document.value.code is EnrichmentErrorCode.SNAPSHOT_STALE

    source_path.write_text("changed source bytes", encoding="utf-8")
    with pytest.raises(SemanticEnrichmentError) as stale_source:
        enricher.validate_snapshot(context, _document())
    assert stale_source.value.code is EnrichmentErrorCode.SNAPSHOT_STALE

    with pytest.raises(SemanticEnrichmentError) as stale_publication:
        validate_enriched_snapshot(context, _document())
    assert stale_publication.value.code is EnrichmentErrorCode.SNAPSHOT_STALE


def test_snapshot_rejects_missing_snapshot_and_inspected_source_identity(tmp_path: Path) -> None:
    """An absent snapshot or incomplete private source identity is never a pass."""
    source_path = tmp_path / "main.las"
    source_path.write_text("source", encoding="utf-8")
    enricher, _loader = _enricher(tmp_path)
    context = enricher.enrich(
        plan=_plan(source_hints=("main",)),
        document=_document(),
        source_candidates=(_candidate(tmp_path),),
    )

    with pytest.raises(SemanticEnrichmentError) as missing_snapshot:
        enricher.validate_snapshot(context.model_copy(update={"snapshot": None}), _document())
    assert missing_snapshot.value.code is EnrichmentErrorCode.SNAPSHOT_STALE

    section = context.sections[0]
    source = section.sources[0].model_copy(update={"canonical_path": None})
    incomplete = context.model_copy(
        update={"sections": (section.model_copy(update={"sources": (source,)}),)}
    )
    with pytest.raises(SemanticEnrichmentError) as missing_path:
        enricher.validate_snapshot(incomplete, _document())
    assert missing_path.value.code is EnrichmentErrorCode.SNAPSHOT_STALE

    source = section.sources[0].model_copy(update={"revision_token": None})
    incomplete = context.model_copy(
        update={"sections": (section.model_copy(update={"sources": (source,)}),)}
    )
    with pytest.raises(SemanticEnrichmentError) as missing_token:
        enricher.validate_snapshot(incomplete, _document())
    assert missing_token.value.code is EnrichmentErrorCode.SNAPSHOT_STALE


def test_snapshot_rejects_tampered_snapshot_payload(tmp_path: Path) -> None:
    """A snapshot digest must bind the exact document and source identity tuple."""
    source_path = tmp_path / "main.las"
    source_path.write_text("source", encoding="utf-8")
    enricher, _loader = _enricher(tmp_path)
    context = enricher.enrich(
        plan=_plan(source_hints=("main",)),
        document=_document(),
        source_candidates=(_candidate(tmp_path),),
    )
    assert context.snapshot is not None
    changed_snapshot = context.snapshot.model_copy(
        update={"sources": ()},
    )
    changed_context = context.model_copy(update={"snapshot": changed_snapshot})

    with pytest.raises(SemanticEnrichmentError) as caught:
        validate_enriched_snapshot(changed_context, _document())

    assert caught.value.code is EnrichmentErrorCode.SNAPSHOT_STALE


def test_reconciliation_uses_the_inspected_physical_channel_projection(tmp_path: Path) -> None:
    """Canonical reconciliation receives the same exact metadata projection."""
    source_path = tmp_path / "main.las"
    source_path.write_text("source", encoding="utf-8")
    enricher, _loader = _enricher(tmp_path)
    context = enricher.enrich(
        plan=_plan(source_hints=("main",)),
        document=_document(),
        source_candidates=(_candidate(tmp_path),),
    )
    intent = AuthoringDocumentIntent(
        sections=[
            {
                "section_id": "main",
                "data_source": {"source_path": str(source_path)},
                "tracks": [
                    {
                        "track_id": "gamma",
                        "kind": "normal",
                        "bindings": [{"kind": "curve", "binding_id": "gr", "channel": "GR"}],
                    }
                ],
            }
        ]
    )

    projected = reconciliation_channels(context, intent)
    resolution = resolve_authoring_context(intent, available_channels=projected)

    assert set(projected) == {"main"}
    assert resolution.ready is True
    assert resolution.resolved_intent.sections[0].tracks[0].bindings[0].channel == "GR"
    gamma = next(channel for channel in projected["main"] if channel.mnemonic == "GR")
    assert gamma.kind == "scalar"
    assert gamma.unit == "gAPI"
    assert gamma.source_path == str(source_path.resolve())
    assert gamma.source_candidate_id == context.sections[0].sources[0].candidate_id
    assert gamma.source_handle == context.sections[0].sources[0].handle
    assert gamma.inspection_snapshot_id == context.snapshot.snapshot_id
    assert gamma.source_revision == context.sections[0].sources[0].revision_token

    expected = ExpectedSemanticBinding(
        request_kind="SEMANTIC_FAMILY",
        requirement_id="requirement-1",
        request_sha256="a" * 64,
        scope_key="existing:main",
        track_scope="curves",
        binding_slot="curves.binding.1",
        requested_term="Gamma Ray",
        source_candidate_id=context.sections[0].sources[0].candidate_id,
        source_handle=context.sections[0].sources[0].handle,
        inspection_snapshot_id=context.snapshot.snapshot_id,
        source_revision=context.sections[0].sources[0].revision_token,
        task_index=0,
        section_id="main",
        track_id="gamma",
        binding_id="gr",
    )
    source_bindings = semantic_source_bindings(context, (expected,))
    assert len(source_bindings) == 1
    assert source_bindings[0].scope_key == expected.scope_key
    assert source_bindings[0].candidate_id == expected.source_candidate_id
    assert source_bindings[0].source_handle == expected.source_handle
    assert source_bindings[0].inspection_snapshot_id == expected.inspection_snapshot_id


def test_document_revision_mismatch_fails_before_source_loading(tmp_path: Path) -> None:
    """A stale planner snapshot is rejected before any source is opened."""
    (tmp_path / "main.las").write_text("source", encoding="utf-8")
    enricher, loader = _enricher(tmp_path)

    with pytest.raises(SemanticEnrichmentError) as caught:
        enricher.enrich(
            plan=_plan(source_hints=("main",)),
            document=_document(),
            source_candidates=(_candidate(tmp_path),),
            expected_document_revision="0" * 64,
        )

    assert caught.value.code is EnrichmentErrorCode.SNAPSHOT_STALE
    assert loader.calls == []


def test_unavailable_and_inspected_empty_sources_remain_distinct(tmp_path: Path) -> None:
    """Unavailable is retained without loading; inspected-empty is authoritative."""
    missing_loader = _Loader()
    unavailable_enricher, _ = _enricher(tmp_path, missing_loader)
    unavailable = SourceCandidate(
        candidate_id="main-source",
        root_id="input",
        path="missing.las",
        labels=("main",),
        inspection_state="unavailable",
    )
    unavailable_context = unavailable_enricher.enrich(
        plan=_plan(source_hints=("main",)),
        document=_document(),
        source_candidates=(unavailable,),
    )
    unavailable_source = unavailable_context.sections[0].sources[0]
    assert unavailable_source.inspection_state == "unavailable"
    assert unavailable_source.channels == ()
    assert unavailable_context.snapshot is not None
    assert unavailable_context.snapshot.sources[0].inspection_state == "unavailable"
    assert missing_loader.calls == []

    class EmptyLoader:
        """Return a successfully inspected source with no channels."""

        def load(self, path: Path, source_format: str) -> LoadedSource:
            return LoadedSource(dataset_name=path.stem)

    (tmp_path / "empty.las").write_text("empty", encoding="utf-8")
    empty_enricher = SemanticEnricher(loader=EmptyLoader(), allowed_roots={"input": tmp_path})
    empty_context = empty_enricher.enrich(
        plan=_plan(source_hints=("empty",)),
        document=_document(),
        source_candidates=(_candidate(tmp_path, name="empty.las", labels=("empty",)),),
    )
    empty_source = empty_context.sections[0].sources[0]
    assert empty_source.inspection_state == "inspected"
    assert empty_source.channels == ()


def test_context_size_budget_fails_with_stable_enrichment_code(tmp_path: Path) -> None:
    """Oversized serialized inspection context fails before worker dispatch."""
    (tmp_path / "main.las").write_text("source", encoding="utf-8")
    enricher = SemanticEnricher(
        loader=_Loader(),
        allowed_roots={"input": tmp_path},
        max_context_bytes=1,
    )

    with pytest.raises(SemanticEnrichmentError) as caught:
        enricher.enrich(
            plan=_plan(source_hints=("main",)),
            document=_document(),
            source_candidates=(_candidate(tmp_path),),
        )

    assert caught.value.code is EnrichmentErrorCode.INSPECTION_CONTEXT_LIMIT


def test_enrichment_models_reject_extras_and_are_immutable() -> None:
    """Transient context contracts remain strict and frozen."""
    with pytest.raises(ValidationError):
        SourceCandidate(
            candidate_id="main",
            root_id="input",
            path="main.las",
            section_id="main",  # type: ignore[call-arg]
        )

    candidate = SourceCandidate(candidate_id="main", root_id="input", path="main.las")
    with pytest.raises(ValidationError):
        candidate.path = "other.las"  # type: ignore[misc]
