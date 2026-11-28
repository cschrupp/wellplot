"""Provider-free S06 regressions for objective, source, and state safeguards."""

from __future__ import annotations

import asyncio
import hashlib
from unittest.mock import patch

import pytest

from wellplot.agent.code_mode.canonical_workers import SectionSpecialistObservation
from wellplot.agent.code_mode.enrichment import (
    ChannelContext,
    ExistingCurveContext,
    ExistingTrackContext,
    ResolvedSectionContext,
    SourceContext,
)
from wellplot.agent.code_mode.obligations import (
    ObligationKind,
    OwnerKind,
    RequestObligation,
    compile_request_contract,
    compile_semantic_publication_contract,
    validate_section_obligations,
    verify_anchor_coverage,
    verify_document_postconditions,
)
from wellplot.agent.code_mode.planner import (
    PlannerSemanticFailure,
    SectionTask,
    SemanticPlan,
    SemanticPlanner,
    _attach_compiled_requirements,
)
from wellplot.agent.code_mode.semantic_actions import (
    AddBindingAction,
    AddFillAction,
)
from wellplot.agent.code_mode.worker_contracts import (
    SectionWorkContractError,
    build_section_operation_contract,
    build_section_work_contract,
    validate_section_action_contract,
)
from wellplot.authoring_reconciler import (
    AuthoringOperation,
    AuthoringOperationAction,
    AuthoringOperationObjectKind,
    AuthoringOperationPhase,
)
from wellplot.capabilities import create_builtin_registry
from wellplot.model.authoring import AuthoringDocumentSpec
from wellplot.model.intent import AuthoringDocumentIntent
from wellplot.semantic_catalog import SemanticRequestClassification

S2_REQUEST = (
    "Add UPPER to the existing Bounds track. After UPPER is verified there with LOWER, "
    "shade blue between UPPER and LOWER. Preserve LOWER and do not add a fill before "
    "both curves are present on the same track."
)

S1_REQUEST = "Add the physical SAL curve to the Acoustics track."

S3_REQUEST = (
    "In Hydraulics, add physical FLOW from East Survey.las to the existing track. "
    "Keep its native gpm units, do not substitute PRES, and preserve all existing "
    "curves and presentation."
)


def _fact(
    request: str,
    *,
    owner_kind: OwnerKind,
    owner_ref: str,
    field: str,
    value: str | float | bool,
    span_text: str,
    kind: ObligationKind = ObligationKind.EXPLICIT_FIELD,
    scope_key: str,
    start_at: int = 0,
) -> RequestObligation:
    """Create test-only admitted facts with exact original UTF-8 provenance."""
    start_char = request.index(span_text, start_at)
    start_byte = len(request[:start_char].encode("utf-8"))
    end_byte = start_byte + len(span_text.encode("utf-8"))
    request_bytes = request.encode("utf-8")
    span = request_bytes[start_byte:end_byte]
    return RequestObligation(
        kind=kind,
        owner_kind=owner_kind,
        owner_ref=owner_ref,
        field=field,
        value=value,
        request_sha256=hashlib.sha256(request_bytes).hexdigest(),
        start_byte=start_byte,
        end_byte=end_byte,
        span_sha256=hashlib.sha256(span).hexdigest(),
        scope_key=scope_key,
    )


def _s2_attachment() -> tuple[SemanticPlan, tuple[RequestObligation, ...]]:
    """Compile and host-attach the complete frozen S2 request objective."""
    compilation = compile_request_contract(S2_REQUEST)
    proposed = SemanticPlan(
        summary="Add the requested dependent visualization.",
        section_tasks=(
            SectionTask(
                goal="Add UPPER and preserve the requested follow-up objective.",
                capability_ids=("section.log_plot", "binding.curve"),
                existing_section_hint="Incorrect planner hint",
            ),
        ),
    )
    attached = _attach_compiled_requirements(
        proposed,
        compilation,
        request=S2_REQUEST,
    )
    return attached, attached.obligations


def _s2_document(*, upper: bool, fill: dict[str, object] | None = None) -> AuthoringDocumentSpec:
    """Build one in-memory Bounds document with the requested LOWER baseline."""
    bindings: list[dict[str, object]] = [
        {
            "kind": "curve",
            "binding_id": "bounds.lower",
            "channel": "LOWER",
            "style": {"color": "#111111", "line_width": 0.75},
        }
    ]
    if upper:
        bindings.append(
            {
                "kind": "curve",
                "binding_id": "bounds.upper",
                "channel": "UPPER",
            },
        )
    return AuthoringDocumentSpec.model_validate(
        {
            "name": "S06 synthetic Bounds",
            "sections": [
                {
                    "id": "main",
                    "title": "Main",
                    "data_source": {
                        "source_path": "/fixture/Bounds.las",
                        "source_format": "las",
                    },
                    "tracks": [
                        {
                            "id": "bounds",
                            "title": "Bounds",
                            "kind": "normal",
                            "width_mm": 30,
                            "bindings": bindings,
                            "fills": [] if fill is None else [fill],
                        }
                    ],
                }
            ],
        }
    )


def _s2_fill_context(
    *,
    include_upper: bool,
    snapshot_id: str = "snapshot-refreshed",
    upper_snapshot_id: str | None = None,
    upper_track_id: str = "bounds",
    lower_unit: str = "psi",
    upper_unit: str = "psi",
) -> ResolvedSectionContext:
    """Return inspected source facts for one refreshed or stale Bounds snapshot."""
    source = SourceContext(
        candidate_id="bounds-source",
        handle="source-1",
        labels=("Bounds.las",),
        canonical_path="/fixture/Bounds.las",
        source_format="las",
        inspection_state="inspected",
        revision_token="bounds-revision-1",
        channels=(
            ChannelContext(
                mnemonic="UPPER",
                kind="scalar",
                unit=upper_unit,
                physical_identity={"format": "LAS", "curve_index": 1},
            ),
            ChannelContext(
                mnemonic="LOWER",
                kind="scalar",
                unit=lower_unit,
                physical_identity={"format": "LAS", "curve_index": 2},
            ),
        ),
    )
    curves = [
        ExistingCurveContext(
            track_id="bounds",
            track_title="Bounds",
            track_kind="normal",
            binding_id="bounds.lower",
            channel="LOWER",
            source_handle="source-1",
            source_revision="bounds-revision-1",
            snapshot_id=snapshot_id,
            physical_identity={"format": "LAS", "curve_index": 2},
        ),
    ]
    if include_upper:
        curves.insert(
            0,
            ExistingCurveContext(
                track_id=upper_track_id,
                track_title="Bounds" if upper_track_id == "bounds" else "Other",
                track_kind="normal",
                binding_id="bounds.upper",
                channel="UPPER",
                source_handle="source-1",
                source_revision="bounds-revision-1",
                snapshot_id=upper_snapshot_id or snapshot_id,
                physical_identity={"format": "LAS", "curve_index": 1},
            ),
        )
    return ResolvedSectionContext(
        task_index=0,
        section_id="main",
        snapshot_id=snapshot_id,
        sources=(source,),
        existing_tracks=(
            ExistingTrackContext(
                handle="bounds-track",
                track_id="bounds",
                title="Bounds",
                kind="normal",
            ),
        ),
        existing_curves=tuple(curves),
    )


def _operation(
    *,
    object_kind: AuthoringOperationObjectKind,
    object_id: str,
    payload_object: dict[str, object],
    track_id: str,
    section_id: str = "main",
) -> AuthoringOperation:
    """Build a create receipt for a synthetic private candidate only."""
    return AuthoringOperation(
        operation_id=f"create-{object_id}",
        phase=(
            AuthoringOperationPhase.BINDINGS
            if object_kind is AuthoringOperationObjectKind.CURVE_BINDING
            else AuthoringOperationPhase.PRESENTATION
        ),
        action=AuthoringOperationAction.CREATE,
        object_kind=object_kind,
        object_id=object_id,
        section_id=section_id,
        track_id=track_id,
        payload={"object": payload_object},
        reason="Provider-free S06 postcondition fixture.",
    )


def test_s2_compiles_and_attaches_the_complete_dependent_objective() -> None:
    """The task retains the exact dependent fill, not only its prerequisite."""
    compilation = compile_request_contract(S2_REQUEST)
    requirements = compilation.requirements
    fields = {(item.owner_kind, item.field, item.value) for item in requirements.requirements}

    assert compilation.status.value == "EXTRACTION_COMPLETE"
    assert len(requirements.dependencies) == 1
    assert requirements.dependencies[0].relation == "FILL_BETWEEN_CURVES_AFTER_BINDING"
    assert requirements.dependencies[0].predecessor_requirement_id == next(
        item.requirement_id
        for item in requirements.requirements
        if item.owner_kind is OwnerKind.BINDING and item.field == "channel"
    )
    assert (
        OwnerKind.TRACK,
        "target",
        "Bounds",
    ) in fields
    assert (OwnerKind.BINDING, "channel", "UPPER") in fields
    assert (OwnerKind.BINDING, "channel", "LOWER") in fields
    assert (OwnerKind.FILL, "target", "UPPER") in fields
    assert (OwnerKind.FILL, "other_binding", "LOWER") in fields
    assert (OwnerKind.FILL, "kind", "between_curves") in fields
    assert (OwnerKind.FILL, "color", "blue") in fields
    verify_anchor_coverage(S2_REQUEST, requirements, anchors=compilation.anchors)

    attached, attached_requirements = _s2_attachment()
    assert attached.scope_binding is not None
    assert attached.scope_binding.status.value == "BINDING_COMPLETE"
    assert attached.section_tasks[0].existing_section_hint is None
    assert len(attached_requirements) == len(requirements.requirements) == 7
    assert {item.field for item in attached.section_tasks[0].obligations} >= {
        "channel",
        "target",
        "other_binding",
        "kind",
        "color",
    }
    assert attached.requirement_compilation == compilation


def test_s2_dependency_and_anchor_custody_reject_tampering() -> None:
    """Missing endpoints or altered dependency provenance cannot pass coverage."""
    compilation = compile_request_contract(S2_REQUEST)
    dependency = compilation.requirements.dependencies[0]
    provenance = dependency.provenance[1]
    tampered_sets = (
        compilation.requirements.model_copy(update={"dependencies": ()}),
        compilation.requirements.model_copy(
            update={
                "dependencies": (
                    dependency.model_copy(
                        update={"predecessor_requirement_id": "forged-predecessor"}
                    ),
                )
            }
        ),
        compilation.requirements.model_copy(
            update={
                "dependencies": (
                    dependency.model_copy(
                        update={
                            "provenance": (
                                dependency.provenance[0],
                                provenance.model_copy(
                                    update={"start_byte": provenance.start_byte + 1}
                                ),
                            )
                        }
                    ),
                )
            }
        ),
    )

    for requirements in tampered_sets:
        with pytest.raises(ValueError):
            verify_anchor_coverage(S2_REQUEST, requirements)


@pytest.mark.parametrize("strip_dependency", [False, True])
def test_s2_planner_rejects_before_context_or_provider(
    monkeypatch: pytest.MonkeyPatch,
    strip_dependency: bool,
) -> None:
    """The new objective is represented but cannot reach planner generation."""
    from wellplot.agent.code_mode import planner as planner_module

    calls: list[object] = []

    class _NoCallBackend:
        async def generate_structured(self, request: object, **_kwargs: object) -> object:
            calls.append(request)
            raise AssertionError("S2 must be stopped before generation.")

    if strip_dependency:
        compiled = compile_request_contract(S2_REQUEST)
        stripped = compiled.model_copy(
            update={"requirements": compiled.requirements.model_copy(update={"dependencies": ()})}
        )
        monkeypatch.setattr(planner_module, "compile_request_contract", lambda _request: stripped)

    events: list[dict[str, object]] = []
    planner = SemanticPlanner(
        backend=_NoCallBackend(),
        registry=create_builtin_registry(),
        trace_callback=events.append,
    )
    with pytest.raises(PlannerSemanticFailure) as failure:
        asyncio.run(planner.plan(request=S2_REQUEST, mode="revise", timeout_seconds=1.0))

    assert failure.value.code == "dependency_execution_not_authorized"
    assert not calls
    event_names = [event["event"] for event in events]
    assert "REQUEST_COMPILATION_PASS" in event_names
    assert "PLANNER_CONTEXT" not in event_names
    assert "PLANNER_GENERATION_ENTER" not in event_names


def test_s2_private_apply_guard_stops_before_service_construction() -> None:
    """The dependency family cannot pass the private mutation boundary."""
    from wellplot.agent._private_apply import _apply_private_authoring

    document = _s2_document(upper=False)
    with patch("wellplot.agent._private_apply.AuthoringService") as service:
        result = _apply_private_authoring(
            document=document,
            intent=AuthoringDocumentIntent(title="Must not publish"),
            obligations=(),
            inspected=None,
            semantic_contract=None,
            request=S2_REQUEST,
        )
    assert result.candidate is None
    assert result.errors == ("dependency_execution_not_authorized",)
    service.assert_not_called()


def test_s2_incomplete_compound_variants_fail_without_partial_authority() -> None:
    """Unsupported geometry or altered endpoints cannot fall through to extraction."""
    candidates = (
        S2_REQUEST.replace("shade blue between", "shade blue as an overlay between"),
        S2_REQUEST.replace("between UPPER and LOWER", "between LOWER and UPPER"),
        S2_REQUEST.replace("Preserve LOWER and ", ""),
        S2_REQUEST.replace(
            "After UPPER is verified there with LOWER", "After UPPER is selected there with LOWER"
        ),
    )
    for candidate in candidates:
        result = compile_request_contract(candidate)
        assert result.status.value == "COVERAGE_FAILURE"
        assert result.diagnostic_codes == ("dependent_between_curves_coverage_failure",)
        assert not result.requirements.requirements
        assert not result.requirements.dependencies


def test_report_literal_containing_compound_words_uses_legacy_compiler() -> None:
    """A quoted report literal must not be intercepted as an S2 compound request."""
    literal = f'Set the report title to "{S2_REQUEST}".'
    result = compile_request_contract(literal)

    assert result.status.value == "EXTRACTION_COMPLETE"
    assert any(
        item.owner_kind is OwnerKind.TRACK and item.field == "target"
        for item in result.requirements.requirements
    )
    assert not any(item.owner_kind is OwnerKind.FILL for item in result.requirements.requirements)
    assert not result.requirements.dependencies


@pytest.mark.parametrize(
    "pending_objective",
    [None, "Fill later.", "Use a separate overlay instead."],
)
def test_s2_pending_prose_cannot_discharge_the_original_fill(
    pending_objective: str | None,
) -> None:
    """The full host objective remains outstanding after UPPER alone is added."""
    attached, requirements = _s2_attachment()
    original = _s2_document(upper=False)
    partial = _s2_document(upper=True)
    upper = next(
        binding for binding in partial.sections[0].tracks[0].bindings if binding.channel == "UPPER"
    )
    operation = _operation(
        object_kind=AuthoringOperationObjectKind.CURVE_BINDING,
        object_id=upper.binding_id,
        payload_object=upper.model_dump(mode="json"),
        track_id="bounds",
    )
    first_step = tuple(
        item
        for item in requirements
        if item.owner_kind is OwnerKind.TRACK
        or (item.owner_kind is OwnerKind.BINDING and item.field == "channel")
    )

    # A typed first-step observation's prose is not host evidence and cannot
    # replace the immutable original requirement set.
    observation = SectionSpecialistObservation(
        decision=AddBindingAction(
            action="add_binding",
            target={"handle": "bounds-track"},
            binding={"semantic_id": "bounds.upper", "channel": "UPPER"},
        ),
        rationale="The prerequisite binding is present.",
        pending_objective=pending_objective,
    )
    assert observation.pending_objective == pending_objective
    assert attached.requirement_compilation is not None
    assert len(attached.requirement_compilation.requirements.requirements) == 7

    # The prerequisite subset is satisfied, but the original full set is not.
    verify_document_postconditions(original, partial, first_step, (operation,))
    with pytest.raises(ValueError, match="Between-curves fill endpoints"):
        verify_document_postconditions(original, partial, requirements, (operation,))


def test_s2_refreshed_context_admits_only_exact_between_curves_fill() -> None:
    """A dependent fill needs both refreshed endpoints on the one required track."""
    attached, requirements = _s2_attachment()
    track_fact = next(
        item
        for item in requirements
        if item.owner_kind is OwnerKind.TRACK and item.field == "target"
    )
    fill_facts = tuple(item for item in requirements if item.owner_kind is OwnerKind.FILL)
    dependent_task = SectionTask(
        goal="Complete the preserved blue shading objective.",
        capability_ids=("section.log_plot", "binding.curve"),
        existing_section_hint=None,
        scope_ref="bounds-fill",
        obligations=(track_fact, *fill_facts),
    )

    with pytest.raises(SectionWorkContractError) as premature:
        build_section_work_contract(
            dependent_task,
            _s2_fill_context(include_upper=False),
        )
    assert premature.value.code == "section_work_fill_endpoint_unresolved"

    fresh_context = _s2_fill_context(include_upper=True)
    work = build_section_work_contract(dependent_task, fresh_context)
    assert work.required_action == "add_fill"
    assert work.target_handle == "curve-1"
    assert work.required_fill == {
        "kind": "between_curves",
        "color": "blue",
        "other_binding": "curve-2",
    }

    exact = AddFillAction(
        action="add_fill",
        target={"handle": "curve-1"},
        fill={
            "kind": "between_curves",
            "semantic_id": "bounds-fill",
            "target_binding": "curve-1",
            "other_binding": "curve-2",
            "color": "blue",
        },
    )
    validate_section_action_contract(exact, work)

    wrong_color = exact.model_copy(update={"fill": exact.fill.model_copy(update={"color": "red"})})
    with pytest.raises(SectionWorkContractError, match="Fill semantics"):
        validate_section_action_contract(wrong_color, work)

    wrong_geometry = exact.model_copy(
        update={"fill": exact.fill.model_copy(update={"kind": "between_instances"})}
    )
    with pytest.raises(SectionWorkContractError, match="Fill semantics"):
        validate_section_action_contract(wrong_geometry, work)

    wrong_endpoint = exact.model_copy(
        update={"fill": exact.fill.model_copy(update={"other_binding": "unrelated-binding"})}
    )
    with pytest.raises(SectionWorkContractError, match="Fill semantics"):
        validate_section_action_contract(wrong_endpoint, work)

    stale_context = _s2_fill_context(
        include_upper=True,
        snapshot_id="snapshot-new",
        upper_snapshot_id="snapshot-old",
    )
    with pytest.raises(SectionWorkContractError) as stale:
        build_section_work_contract(dependent_task, stale_context)
    assert stale.value.code == "section_work_fill_snapshot_stale"

    wrong_track_context = _s2_fill_context(
        include_upper=True,
        upper_track_id="another-track",
    )
    with pytest.raises(SectionWorkContractError) as wrong_track:
        build_section_work_contract(dependent_task, wrong_track_context)
    assert wrong_track.value.code == "section_work_fill_endpoint_unresolved"

    incompatible_units = _s2_fill_context(
        include_upper=True,
        lower_unit="psi",
        upper_unit="kPa",
    )
    with pytest.raises(SectionWorkContractError) as unit_mismatch:
        build_section_work_contract(dependent_task, incompatible_units)
    assert unit_mismatch.value.code == "section_work_fill_endpoints_incompatible"


def test_s2_full_postcondition_requires_exact_pair_geometry_color_and_preservation() -> None:
    """Only exact UPPER/LOWER same-track blue-between state completes S2."""
    attached, requirements = _s2_attachment()
    original = _s2_document(upper=False)
    complete = _s2_document(
        upper=True,
        fill={
            "kind": "between_curves",
            "fill_id": "bounds.upper-lower",
            "binding_id": "bounds.upper",
            "other_binding_id": "bounds.lower",
            "color": "blue",
        },
    )
    upper = next(
        binding for binding in complete.sections[0].tracks[0].bindings if binding.channel == "UPPER"
    )
    fill = complete.sections[0].tracks[0].fills[0]
    operations = (
        _operation(
            object_kind=AuthoringOperationObjectKind.CURVE_BINDING,
            object_id=upper.binding_id,
            payload_object=upper.model_dump(mode="json"),
            track_id="bounds",
        ),
        _operation(
            object_kind=AuthoringOperationObjectKind.FILL,
            object_id=fill.fill_id,
            payload_object=fill.model_dump(mode="json"),
            track_id="bounds",
        ),
    )
    verify_document_postconditions(original, complete, requirements, operations)

    wrong_color = _s2_document(
        upper=True,
        fill={
            "kind": "between_curves",
            "fill_id": "bounds.upper-lower",
            "binding_id": "bounds.upper",
            "other_binding_id": "bounds.lower",
            "color": "red",
        },
    )
    wrong_fill = wrong_color.sections[0].tracks[0].fills[0]
    wrong_operations = (
        *operations[:1],
        operations[1].model_copy(
            update={"payload": {"object": wrong_fill.model_dump(mode="json")}}
        ),
    )
    with pytest.raises(ValueError, match="Between-curves fill endpoints"):
        verify_document_postconditions(original, wrong_color, requirements, wrong_operations)

    with pytest.raises(ValueError, match="Between-curves fill endpoints"):
        verify_document_postconditions(original, complete, requirements, operations[:1])

    without_color = tuple(item for item in requirements if item.field != "color")
    with pytest.raises(ValueError, match="explicit color"):
        verify_document_postconditions(original, complete, without_color, operations)

    lower_removed = _s2_document(upper=True)
    lower_index = next(
        index
        for index, binding in enumerate(lower_removed.sections[0].tracks[0].bindings)
        if binding.channel == "LOWER"
    )
    lower_removed.sections[0].tracks[0].bindings.pop(lower_index)
    with pytest.raises(ValueError):
        verify_document_postconditions(original, lower_removed, requirements, operations[:1])

    changed_lower_style = _s2_document(
        upper=True,
        fill={
            "kind": "between_curves",
            "fill_id": "bounds.upper-lower",
            "binding_id": "bounds.upper",
            "other_binding_id": "bounds.lower",
            "color": "blue",
        },
    )
    changed_lower_style.sections[0].tracks[0].bindings[0].style.color = "#ff0000"
    with pytest.raises(ValueError, match="authorized reconciliation envelope"):
        verify_document_postconditions(original, changed_lower_style, requirements, operations)


def _s1_context() -> ResolvedSectionContext:
    """Two equally eligible inspected sources and one explicitly named track."""
    sources = tuple(
        SourceContext(
            candidate_id=f"sal-source-{index}",
            handle=f"source-{index}",
            labels=(f"Survey {index}.las",),
            canonical_path=f"/fixture/survey-{index}.las",
            source_format="las",
            inspection_state="inspected",
            revision_token=f"revision-{index}",
            channels=(
                ChannelContext(
                    mnemonic="SAL",
                    kind="scalar",
                    unit="us/ft",
                    physical_identity={"format": "LAS", "curve_index": 4},
                    addressability="ADDRESSABLE",
                ),
            ),
        )
        for index in (1, 2)
    )
    return ResolvedSectionContext(
        task_index=0,
        section_id="acoustics",
        snapshot_id="s1-snapshot",
        sources=sources,
        existing_tracks=(
            ExistingTrackContext(
                handle="acoustics-track",
                track_id="acoustics-track-id",
                title="Acoustics",
                kind="normal",
            ),
        ),
    )


def test_s1_two_eligible_physical_sources_without_discriminator_fail_closed() -> None:
    """An injected SAL assignment cannot choose among two admitted sources."""
    scope_key = "existing:acoustics"
    facts = (
        _fact(
            S1_REQUEST,
            owner_kind=OwnerKind.TRACK,
            owner_ref="Acoustics",
            field="target",
            value="Acoustics",
            span_text="Acoustics track",
            kind=ObligationKind.TARGET_REFERENCE,
            scope_key=scope_key,
        ),
        _fact(
            S1_REQUEST,
            owner_kind=OwnerKind.BINDING,
            owner_ref="Acoustics",
            field="channel",
            value="SAL",
            span_text="SAL",
            scope_key=scope_key,
        ),
    )
    task = SectionTask(
        goal="Add physical SAL to Acoustics.",
        capability_ids=("section.log_plot", "binding.curve"),
        existing_section_hint="Acoustics",
        scope_ref="acoustics",
        obligations=facts,
    )
    document = AuthoringDocumentSpec.model_validate(
        {
            "name": "S1 source ambiguity",
            "sections": [
                {
                    "id": "acoustics",
                    "title": "Acoustics",
                    "tracks": [
                        {
                            "id": "acoustics-track-id",
                            "title": "Acoustics",
                            "kind": "normal",
                            "width_mm": 30,
                            "bindings": [],
                        }
                    ],
                }
            ],
        }
    )
    before = document.model_dump(mode="json")

    with pytest.raises(SectionWorkContractError) as ambiguity:
        build_section_work_contract(task, _s1_context())

    assert ambiguity.value.code == "source_target_ambiguous"
    assert document.model_dump(mode="json") == before


def _s3_context() -> ResolvedSectionContext:
    """Admitted East Survey source plus a competing physical FLOW inventory."""
    east = SourceContext(
        candidate_id="east-survey",
        handle="source-1",
        labels=("East Survey", "East Survey.las"),
        canonical_path="/fixture/East Survey.las",
        source_format="las",
        inspection_state="inspected",
        revision_token="east-revision-1",
        source_content_sha256="a" * 64,
        channels=(
            ChannelContext(
                mnemonic="FLOW",
                kind="scalar",
                unit="gpm",
                physical_identity={"format": "LAS", "curve_index": 2},
                addressability="ADDRESSABLE",
            ),
            ChannelContext(
                mnemonic="PRES",
                kind="scalar",
                unit="psi",
                physical_identity={"format": "LAS", "curve_index": 3},
                addressability="ADDRESSABLE",
            ),
        ),
    )
    west = SourceContext(
        candidate_id="west-survey",
        handle="source-2",
        labels=("West Survey", "West Survey.las"),
        canonical_path="/fixture/West Survey.las",
        source_format="las",
        inspection_state="inspected",
        revision_token="west-revision-1",
        source_content_sha256="b" * 64,
        channels=(
            ChannelContext(
                mnemonic="FLOW",
                kind="scalar",
                unit="gpm",
                physical_identity={"format": "LAS", "curve_index": 5},
                addressability="ADDRESSABLE",
            ),
        ),
    )
    return ResolvedSectionContext(
        task_index=0,
        section_id="hydraulics",
        snapshot_id="s3-snapshot",
        sources=(east, west),
        existing_tracks=(
            ExistingTrackContext(
                handle="hydraulics-track",
                track_id="hydraulics-track-id",
                title="Hydraulics Track",
                kind="normal",
            ),
        ),
        existing_curves=(
            ExistingCurveContext(
                track_id="hydraulics-track-id",
                track_title="Hydraulics Track",
                track_kind="normal",
                binding_id="hydraulics.pres",
                channel="PRES",
                label="Pressure",
                source_handle="source-1",
                source_revision="east-revision-1",
                snapshot_id="s3-snapshot",
                physical_identity={"format": "LAS", "curve_index": 3},
                style_color="#264653",
                style_line_width=0.8,
            ),
        ),
    )


def test_s3_source_unit_channel_and_preservation_use_canonical_boundaries() -> None:
    """Exact source and channel are admitted while PRES/presentation stay intact."""
    facts = (
        _fact(
            S3_REQUEST,
            owner_kind=OwnerKind.SECTION,
            owner_ref="Hydraulics",
            field="target",
            value="Hydraulics",
            span_text="Hydraulics",
            kind=ObligationKind.TARGET_REFERENCE,
            scope_key="existing:hydraulics",
        ),
        _fact(
            S3_REQUEST,
            owner_kind=OwnerKind.BINDING,
            owner_ref="Hydraulics Track",
            field="channel",
            value="FLOW",
            span_text="FLOW",
            scope_key="existing:hydraulics",
        ),
        _fact(
            S3_REQUEST,
            owner_kind=OwnerKind.SOURCE,
            owner_ref="request",
            field="source",
            value="East Survey.las",
            span_text="East Survey.las",
            scope_key="existing:hydraulics",
        ),
        _fact(
            S3_REQUEST,
            owner_kind=OwnerKind.BINDING,
            owner_ref="Hydraulics Track",
            field="channel",
            value="PRES",
            span_text="PRES",
            kind=ObligationKind.PRESERVATION,
            scope_key="existing:hydraulics",
        ),
    )
    task = SectionTask(
        goal="Add the exact FLOW source binding and preserve existing presentation.",
        capability_ids=("section.log_plot", "binding.curve"),
        existing_section_hint="Hydraulics",
        scope_ref="hydraulics",
        operations=(
            {
                "local_ref": "add_flow",
                "scope_ref": "hydraulics",
                "verb": "CREATE",
                "object_kind": "binding",
                "semantic_ref": "request.flow",
                "target_clue": "Hydraulics Track",
                "field_values": [{"field": "channel", "state": "SET", "value": "FLOW"}],
            },
        ),
        obligations=facts,
    )
    context = _s3_context()
    work = build_section_work_contract(task, context)
    operation_contract = build_section_operation_contract(task, context)

    assert work.source_handle == "source-1"
    assert {source.handle for source in work.source_facts} == {"source-1", "source-2"}
    east_source = next(source for source in context.sources if source.handle == work.source_handle)
    flow = next(channel for channel in east_source.channels if channel.mnemonic == "FLOW")
    assert east_source.candidate_id == "east-survey"
    assert east_source.canonical_path == "/fixture/East Survey.las"
    assert east_source.source_content_sha256 == "a" * 64
    assert flow.unit == "gpm"
    assert flow.physical_identity == {"format": "LAS", "curve_index": 2}
    assert work.required_bindings[0].channel == "FLOW"
    assert work.required_bindings[0].scale is None
    assert work.required_bindings[0].color is None

    accepted = AddBindingAction(
        action="add_binding",
        target={"handle": "hydraulics-track"},
        binding={"semantic_id": work.required_bindings[0].handle, "channel": "FLOW"},
    )
    validate_section_action_contract(accepted, work, operation_contract)
    validate_section_obligations(
        accepted,
        facts,
        section_context=context,
        section_title="Hydraulics",
    )
    substituted = accepted.model_copy(
        update={"binding": accepted.binding.model_copy(update={"channel": "PRES"})}
    )
    with pytest.raises(SectionWorkContractError) as rejected:
        validate_section_action_contract(substituted, work, operation_contract)
    assert rejected.value.code == "worker_contract_binding_mismatch"

    before = AuthoringDocumentSpec.model_validate(
        {
            "name": "S3 source and preservation",
            "sections": [
                {
                    "id": "hydraulics",
                    "title": "Hydraulics",
                    "data_source": {
                        "source_path": "/fixture/East Survey.las",
                        "source_format": "las",
                    },
                    "tracks": [
                        {
                            "id": "hydraulics-track-id",
                            "title": "Hydraulics Track",
                            "kind": "normal",
                            "width_mm": 31,
                            "x_scale": {"kind": "linear", "minimum": 0, "maximum": 100},
                            "bindings": [
                                {
                                    "kind": "curve",
                                    "binding_id": "hydraulics.pres",
                                    "channel": "PRES",
                                    "label": "Pressure",
                                    "style": {"color": "#264653", "line_width": 0.8},
                                }
                            ],
                        }
                    ],
                }
            ],
        }
    )
    added = {
        "kind": "curve",
        "binding_id": work.required_bindings[0].host_binding_id,
        "channel": "FLOW",
    }
    after_data = before.model_dump(mode="json")
    after_data["sections"][0]["tracks"][0]["bindings"].append(added)
    after = AuthoringDocumentSpec.model_validate(after_data)
    flow_operation = _operation(
        object_kind=AuthoringOperationObjectKind.CURVE_BINDING,
        object_id=str(work.required_bindings[0].host_binding_id),
        payload_object=added,
        track_id="hydraulics-track-id",
        section_id="hydraulics",
    )
    verify_document_postconditions(before, after, facts, (flow_operation,))

    wrong_source_data = after.model_dump(mode="json")
    wrong_source_data["sections"][0]["data_source"]["source_path"] = "/fixture/West Survey.las"
    wrong_source = AuthoringDocumentSpec.model_validate(wrong_source_data)
    with pytest.raises(ValueError, match="source obligation"):
        verify_document_postconditions(before, wrong_source, facts, (flow_operation,))

    lost_preservation_data = after.model_dump(mode="json")
    lost_preservation_data["sections"][0]["tracks"][0]["bindings"][0]["channel"] = "OTHER"
    lost_preservation = AuthoringDocumentSpec.model_validate(lost_preservation_data)
    with pytest.raises(ValueError, match="Post-lowering channel obligation"):
        verify_document_postconditions(before, lost_preservation, facts, (flow_operation,))

    changed_presentation_data = after.model_dump(mode="json")
    changed_presentation_data["sections"][0]["tracks"][0]["bindings"][0]["style"]["color"] = (
        "#ff0000"
    )
    changed_presentation = AuthoringDocumentSpec.model_validate(changed_presentation_data)
    with pytest.raises(ValueError, match="authorized reconciliation envelope"):
        verify_document_postconditions(before, changed_presentation, facts, (flow_operation,))

    assert after.sections[0].tracks[0].bindings[0].channel == "PRES"
    assert after.sections[0].tracks[0].bindings[0].style.color == "#264653"
    assert after.sections[0].tracks[0].bindings[0].style.line_width == 0.8
    assert after.sections[0].tracks[0].x_scale == before.sections[0].tracks[0].x_scale
    assert after.sections[0].tracks[0].bindings[1].channel == "FLOW"
    assert after.sections[0].tracks[0].bindings[1].scale is None
    assert after.sections[0].tracks[0].bindings[1].style.color is None


def test_preserved_channel_is_not_a_new_semantic_selection() -> None:
    """A preservation fact remains verifiable without source-resolution authority."""
    flow = _fact(
        S3_REQUEST,
        owner_kind=OwnerKind.BINDING,
        owner_ref="Hydraulics Track",
        field="channel",
        value="FLOW",
        span_text="FLOW",
        scope_key="existing:hydraulics",
    )
    preserved = _fact(
        S3_REQUEST,
        owner_kind=OwnerKind.BINDING,
        owner_ref="Hydraulics Track",
        field="channel",
        value="PRES",
        span_text="PRES",
        kind=ObligationKind.PRESERVATION,
        scope_key="existing:hydraulics",
    )
    contract = compile_semantic_publication_contract(
        (flow, preserved),
        (
            SemanticRequestClassification(
                requirement_id=flow.requirement_id,
                request_kind="EXPLICIT_PHYSICAL",
            ),
        ),
    )

    assert contract.expected_bindings == ()
