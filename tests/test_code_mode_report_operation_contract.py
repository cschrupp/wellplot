"""Provider-free tests for host-compiled report operation ownership."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from wellplot.agent.code_mode.canonical_workers import (
    ReportSemanticResponse,
    ReportSlotValue,
    _validate_report_operation_contract,
)
from wellplot.agent.code_mode.enrichment import HeaderSlotInspectionSummary, ReportContext
from wellplot.agent.code_mode.obligations import (
    ObligationState,
    OwnerKind,
    RequestCompilationStatus,
    RequestObligation,
    SupportedAnchor,
    compile_request_contract,
)
from wellplot.agent.code_mode.planner import (
    _PLANNER_SYSTEM_PROMPT,
    PlannerSemanticError,
    PresentationConstraint,
    ReportTask,
    SemanticFieldValue,
    SemanticOperation,
    SemanticPlan,
    UnresolvedSemantic,
    _attach_compiled_requirements,
    _canonical_plan_from_wire,
    _PlannerWirePlan,
    _validate_extraction_coverage,
)
from wellplot.agent.code_mode.worker_contracts import (
    ReportOperationContract,
    ReportOperationContractEntry,
    SectionWorkContractError,
    build_report_operation_contract,
    resolve_report_metadata,
)


def _report_context_for_facts(
    facts: tuple[RequestObligation, ...],
    *,
    snapshot_id: str = "delegation-test-snapshot",
    detail_owners: tuple[str, ...] = (),
) -> ReportContext:
    """Build a small inspected report inventory for compiled request facts."""
    metadata_facts = [
        item for item in facts if item.owner_kind is OwnerKind.REPORT and item.field == "metadata"
    ]
    header_slots = tuple(
        HeaderSlotInspectionSummary(
            slot_id=f"header.{index}",
            key=item.owner_ref,
            label=item.owner_ref,
        )
        for index, item in enumerate(metadata_facts)
    )
    general_slot_ids = tuple(
        slot.slot_id
        for slot, item in zip(header_slots, metadata_facts, strict=True)
        if item.owner_ref not in detail_owners
    )
    detail_slot_ids = tuple(
        slot.slot_id
        for slot, item in zip(header_slots, metadata_facts, strict=True)
        if item.owner_ref in detail_owners
    )
    service_count = sum(
        item.owner_kind is OwnerKind.REPORT and item.field == "service_title" for item in facts
    )
    return ReportContext(
        snapshot_id=snapshot_id,
        header_slots=header_slots,
        general_slot_ids=general_slot_ids,
        service_title_slot_ids=tuple(
            f"service-slot.{index}" for index in range(1, service_count + 1)
        ),
        detail_slot_ids=detail_slot_ids,
    )


def _report_delegation_plan(
    *,
    requirements: tuple[str, ...] = (),
    constraints: tuple[str, ...] = (),
    presentation_constraints: tuple[PresentationConstraint, ...] = (),
    unresolved_semantics: tuple[UnresolvedSemantic, ...] = (),
    unresolved_requirements: tuple[str, ...] = (),
) -> SemanticPlan:
    """Create the minimal explicit report delegation form for unit tests."""
    report_task = ReportTask(
        goal="Apply fully compiled report facts.",
        capability_ids=("report.standard",),
        requirements=requirements,
        constraints=constraints,
        delegation="compiled_obligations",
        operations=(),
        presentation_constraints=presentation_constraints,
    )
    return SemanticPlan(
        summary="Apply fully compiled report facts.",
        report_task=report_task,
        unresolved_semantics=unresolved_semantics,
        unresolved_requirements=unresolved_requirements,
    )


def test_compound_prompt_example_report_can_be_grounded() -> None:
    """Check the actual example, including equal values with different owners."""
    example = _PLANNER_SYSTEM_PROMPT.split("Request (reconstruct):\n", 1)[1]
    request, response = example.split('\n{\n  "version"', 1)
    wire = _PlannerWirePlan.model_validate(
        json.loads('{\n  "version"' + response.split("\n\nRequest:", 1)[0])
    )
    assert wire.report_task is not None
    assert [task.scope_ref for task in wire.section_tasks] == ["east", "west"]
    assert all(len(task.operations) == 1 for task in wire.section_tasks)
    compilation = compile_request_contract(request)
    compiled = compilation.requirements
    assert [scope.selector_text for scope in compiled.scopes.scopes] == ["East", "West"]
    assert compiled.shared_scope_rules
    plan = _attach_compiled_requirements(
        _canonical_plan_from_wire(wire), compilation, request=request
    )
    _validate_extraction_coverage(plan)
    for task in plan.section_tasks:
        channels = [
            fact
            for fact in task.obligations
            if fact.owner_kind.value == "binding" and fact.field == "channel"
        ]
        assert [fact.value for fact in channels] == ["DTC", "DTC"]
        assert len({fact.slot_key for fact in channels}) == 2
    report = plan.report_task
    assert report is not None
    keys = ("well", "company", "field", "county", "service.1", "service.2")
    context = ReportContext(
        snapshot_id="example",
        header_slots=tuple(
            HeaderSlotInspectionSummary(slot_id=key, key=key, label=key) for key in keys
        ),
        general_slot_ids=keys[:4],
        service_title_slot_ids=keys[4:],
    )
    contract = build_report_operation_contract(report, context)
    assert len(contract.entries) == 8
    assert {entry.target for entry in contract.entries if entry.value == "Cedar"} == {
        "general.field",
        "general.county",
    }
    assert [entry.order_index for entry in contract.entries if entry.field == "service_title"] == [
        1,
        2,
    ]
    heading, field, county, *remaining = report.operations
    grouped = heading.model_copy(
        update={"field_values": heading.field_values + field.field_values + county.field_values}
    )
    with pytest.raises(SectionWorkContractError) as failure:
        build_report_operation_contract(
            report.model_copy(update={"operations": (grouped, *remaining)}), context
        )
    assert failure.value.code == "report_operation_fact_unresolved"


def test_compiled_report_delegation_materializes_exact_bounded_operations() -> None:
    """The existing operation contract receives host-built exact report effects."""
    request = (
        "Well: Demo\n"
        "Company: Cedar\n"
        "Field: Cedar\n"
        "County: Cedar\n"
        'Use these service titles, in order: "Survey", "Reference".\n'
        "Include the remarks:\n"
        "1. Review — Check calibration.\n"
        "Include the tail."
    )
    compilation = compile_request_contract(request)
    plan = _report_delegation_plan()

    materialized = _attach_compiled_requirements(plan, compilation, request=request)
    _validate_extraction_coverage(materialized)

    report = materialized.report_task
    assert report is not None
    assert report.delegation == "compiled_obligations"
    assert report.obligations == tuple(
        item
        for item in compilation.requirements.requirements
        if item.owner_kind is OwnerKind.REPORT
    )
    operations = report.operations
    assert len(operations) == 8
    assert len({item.local_ref for item in operations}) == len(operations)
    assert all(item.scope_ref == "report" for item in operations)

    grouped_metadata = [
        operation
        for operation in operations
        if operation.verb == "ENSURE" and operation.semantic_ref is not None
    ]
    assert len(grouped_metadata) == 1
    assert [(item.field, item.value) for item in grouped_metadata[0].field_values] == [
        ("metadata", "Demo")
    ]
    duplicate_owner_operations = [
        operation
        for operation in operations
        if operation.target_clue in {"company", "field", "county"}
    ]
    assert {operation.target_clue for operation in duplicate_owner_operations} == {
        "company",
        "field",
        "county",
    }
    assert all(operation.verb == "SET" for operation in duplicate_owner_operations)

    context = _report_context_for_facts(
        report.obligations,
        detail_owners=("field",),
    )
    contract = build_report_operation_contract(report, context)
    facts_by_id = {
        item.requirement_id: item
        for item in report.obligations
        if item.state is ObligationState.SET
    }
    assert len(contract.entries) == len(facts_by_id) == 8
    assert {item.requirement_id for item in contract.entries} == set(facts_by_id)
    assert all(item.value == facts_by_id[item.requirement_id].value for item in contract.entries)
    assert {item.target for item in contract.entries if item.value == "Cedar"} == {
        "general.header.1",
        "detail.header.2",
        "general.header.3",
    }
    assert [item.order_index for item in contract.entries if item.field == "service_title"] == [
        1,
        2,
    ]
    assert [item.order_index for item in contract.entries if item.field == "remark"] == [1]
    assert any(item.field == "tail_enabled" and item.value is True for item in contract.entries)
    assert "delegation" not in report.model_dump(mode="json")


@pytest.mark.parametrize(
    "failure",
    [
        "diagnostic",
        "incomplete_compilation",
        "missing_request",
        "stale_request",
        "stale_anchors",
        "dependencies",
        "residual_requirement",
        "residual_constraint",
        "unresolved_report_semantics",
        "unresolved_requirement",
        "conflicting_operations",
        "incompatible_presentation",
        "unsupported_clear",
        "unsupported_field",
        "duplicate_claim",
        "operation_limit",
        "missing_report_facts",
    ],
)
def test_compiled_report_delegation_fails_closed(failure: str) -> None:
    """Reject incomplete or unsupported delegation before operation dispatch."""
    request = "Company: Cedar"
    compilation = compile_request_contract(request)
    plan = _report_delegation_plan()
    actual_request: str | None = request

    if failure == "diagnostic":
        compilation = compilation.model_copy(update={"diagnostic_codes": ("warning",)})
    elif failure == "incomplete_compilation":
        compilation = compilation.model_copy(
            update={"status": RequestCompilationStatus.COVERAGE_FAILURE}
        )
    elif failure == "missing_request":
        actual_request = None
    elif failure == "stale_request":
        actual_request = "Company: Ceder"
    elif failure == "stale_anchors":
        compilation = compilation.model_copy(
            update={
                "anchors": (
                    SupportedAnchor(
                        text="stale value",
                        start_byte=0,
                        end_byte=1,
                        kind="explicit",
                        field="metadata",
                    ),
                )
            }
        )
    elif failure == "dependencies":
        actual_request = "Plot physical GR. Then split the GR curve fill at baseline 0."
        compilation = compile_request_contract(actual_request)
    elif failure == "residual_requirement":
        plan = _report_delegation_plan(requirements=("Add a logo.",))
    elif failure == "residual_constraint":
        plan = _report_delegation_plan(constraints=("Preserve the existing subtitle.",))
    elif failure == "unresolved_report_semantics":
        plan = _report_delegation_plan(
            unresolved_semantics=(
                UnresolvedSemantic(
                    local_ref="unresolved-report",
                    scope_ref="report",
                    question="Which report page should contain the mark?",
                ),
            )
        )
    elif failure == "unresolved_requirement":
        plan = _report_delegation_plan(unresolved_requirements=("Add a logo.",))
    elif failure == "conflicting_operations":
        operation = SemanticOperation(
            local_ref="model-set",
            scope_ref="report",
            verb="SET",
            object_kind="report_field",
            target_clue="company",
            field_values=(SemanticFieldValue(field="metadata", state="SET", value="Cedar"),),
        )
        plan = plan.model_copy(
            update={"report_task": plan.report_task.model_copy(update={"operations": (operation,)})}
        )
    elif failure == "incompatible_presentation":
        constraint = PresentationConstraint(
            scope_ref="report",
            item_ref="set-company",
            relation="before",
            anchor_ref="set-company",
        )
        plan = plan.model_copy(
            update={
                "report_task": plan.report_task.model_copy(
                    update={"presentation_constraints": (constraint,)}
                )
            }
        )
    elif failure == "unsupported_clear":
        facts = compilation.requirements.requirements
        cleared = facts[0].model_copy(update={"state": ObligationState.CLEAR, "value": None})
        requirements = compilation.requirements.model_copy(update={"requirements": (cleared,)})
        compilation = compilation.model_copy(update={"requirements": requirements})
    elif failure == "unsupported_field":
        facts = compilation.requirements.requirements
        unsupported = facts[0].model_copy(update={"field": "title"})
        requirements = compilation.requirements.model_copy(update={"requirements": (unsupported,)})
        compilation = compilation.model_copy(update={"requirements": requirements})
    elif failure == "duplicate_claim":
        fact = compilation.requirements.requirements[0]
        duplicate = fact.model_copy(update={"requirement_id": "duplicate-report-claim"})
        requirements = compilation.requirements.model_copy(
            update={"requirements": (fact, duplicate)}
        )
        compilation = compilation.model_copy(update={"requirements": requirements})
    elif failure == "operation_limit":
        labels = (
            "Company",
            "Well",
            "Field",
            "County",
            "State",
            "Section",
            "Township",
            "Range",
            "Footage",
            "Latitude",
            "Longitude",
            "Logging Date",
            "KB",
            "GL",
            "DF",
            "Drilling and Log Datum",
            "Top Log Interval",
            "Bottom Log Interval",
            "Fluid",
            "Run",
            "Driller Depth",
        )
        actual_request = "\n".join(f"{label}: Same" for label in labels)
        compilation = compile_request_contract(actual_request)
    elif failure == "missing_report_facts":
        actual_request = "Plot the CBL curve in Main Pass."
        compilation = compile_request_contract(actual_request)

    with pytest.raises((PlannerSemanticError, ValueError)):
        _attach_compiled_requirements(plan, compilation, request=actual_request)


def test_campaign_004_captured_report_plans_remain_unmarked_and_rejected() -> None:
    """Preserve both original planner outputs as negative contract evidence."""
    fixture_path = Path(__file__).parent / "fixtures/cbl_campaign_004_captured_report_tasks.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert fixture["source_model_io_sha256"] == (
        "06dc9961cae781abaf160773f3070563cad5cdc6d1514b487ca3f29a5a2a40f5"
    )
    repo_root = Path(__file__).resolve().parents[1]
    cases = json.loads(
        (repo_root / "tests/fixtures/nlp_d4_live_cases.json").read_text(encoding="utf-8")
    )["cases"]
    captured_case = next(case for case in cases if case["turn_id"] == "D4-C01:C01")
    request = captured_case["request"]
    assert captured_case["request_sha256"] == (
        "5ef3a1e528b2e539dcd895ec09767547151a7706eff911a99cc050c61d7d8f3c"
    )
    assert hashlib.sha256(request.encode("utf-8")).hexdigest() == captured_case["request_sha256"]
    compilation = compile_request_contract(request)
    report_facts = tuple(
        item
        for item in compilation.requirements.requirements
        if item.owner_kind is OwnerKind.REPORT
    )
    context = _report_context_for_facts(report_facts)

    for captured in fixture["responses"]:
        task_payload = captured["report_task"]
        assert "delegation" not in task_payload
        task = ReportTask.model_validate(task_payload).model_copy(
            update={"obligations": report_facts}
        )
        first_remark_operation = next(
            operation
            for operation in task.operations
            if any(item.field == "remark" for item in operation.field_values)
        )
        assert first_remark_operation.local_ref == "remark-1"
        proposed_remark = first_remark_operation.field_values[0].value
        expected_remark = next(item.value for item in report_facts if item.slot_key == "remark.1")
        assert proposed_remark != expected_remark
        with pytest.raises(SectionWorkContractError) as failure:
            build_report_operation_contract(task, context)
        assert failure.value.code == "report_operation_fact_unresolved"


@pytest.mark.parametrize(
    ("request_text", "keys", "expected"),
    [
        ("Country: USA", ("country",), {"country": ("resolved", "slot.0")}),
        (
            "State: Utah\nCountry: USA",
            ("state", "country"),
            {"state": ("resolved", "slot.0"), "country": ("resolved", "slot.1")},
        ),
        (
            "Country: USA\nState: Utah",
            ("state", "country"),
            {"state": ("resolved", "slot.0"), "country": ("resolved", "slot.1")},
        ),
        (
            "State: Utah\nCountry: USA",
            ("country",),
            {"state": ("absent", None), "country": ("resolved", "slot.0")},
        ),
        ("State: Utah", ("country",), {"state": ("absent", None)}),
        ("State: Utah", (), {"state": ("uninspected", None)}),
        ("State: Utah", ("state", "state"), {"state": ("ambiguous", None)}),
        (
            "Drilling and Log Datum: Kelly Bushing",
            ("log_measured_from",),
            {"measuredfrom": ("resolved", "slot.0")},
        ),
        ("KB: 1000", ("elevation_kb",), {"elevationkb": ("resolved", "slot.0")}),
    ],
)
def test_report_metadata_binding_retains_request_and_inspection_identity(
    request_text: str,
    keys: tuple[str, ...],
    expected: dict[str, tuple[str, str | None]],
) -> None:
    """Keep original facts while resolving only inspected canonical destinations."""
    facts = compile_request_contract(request_text).requirements.requirements
    slots = tuple(
        HeaderSlotInspectionSummary(
            slot_id=f"slot.{index}", key=key, label="State" if key == "country" else key
        )
        for index, key in enumerate(keys)
    )
    context = ReportContext(
        snapshot_id="snapshot",
        header_slots=slots,
        general_slot_ids=tuple(slot.slot_id for slot in slots),
    )

    bindings = resolve_report_metadata(facts, context)

    assert {item.semantic_field: (item.status, item.slot_id) for item in bindings} == expected
    assert tuple(item.fact for item in bindings) == facts
    assert all(item.fact.requirement_id and item.snapshot_id == "snapshot" for item in bindings)
    assert all(item.group == "general" for item in bindings if item.status == "resolved")


def test_report_metadata_rejects_unknown_fields_and_alias_collisions() -> None:
    """Reject incompatible alias claims and an unsupported metadata identity."""
    facts = compile_request_contract(
        "Drilling and Log Datum: Kelly Bushing\nMeasured From: Ground Level"
    ).requirements.requirements
    context = ReportContext(
        snapshot_id="snapshot",
        header_slots=(HeaderSlotInspectionSummary(slot_id="datum", key="measured_from"),),
        general_slot_ids=("datum",),
    )
    assert [item.status for item in resolve_report_metadata(facts, context)] == [
        "conflict",
        "conflict",
    ]
    unknown = facts[0].model_copy(update={"owner_ref": "unknown"})
    assert resolve_report_metadata((unknown,), context)[0].status == "unsupported"


def _report_contract_fixture() -> tuple[ReportTask, ReportContext]:
    """Build one request-backed metadata operation and inspected report slot."""
    request = "Set the report metadata to:\nCompany: University of Utah\n"
    requirements = compile_request_contract(request).requirements.requirements
    task = ReportTask(
        goal="Set report metadata.",
        capability_ids=("report.standard",),
        operations=(
            SemanticOperation(
                local_ref="set_company",
                scope_ref="report",
                verb="SET",
                object_kind="report_field",
                target_clue="company",
                field_values=(
                    SemanticFieldValue(
                        field="metadata",
                        state="SET",
                        value="University of Utah",
                    ),
                ),
            ),
        ),
        obligations=requirements,
    )
    context = ReportContext(
        snapshot_id="snapshot-report-test",
        header_slots=(
            HeaderSlotInspectionSummary(
                slot_id="general.company",
                key="company",
                label="Company",
            ),
        ),
        general_slot_ids=("general.company",),
    )
    return task, context


def test_report_operation_contract_binds_request_ref_to_existing_slot() -> None:
    """Bind a planner ref to its exact request-authoritative report slot."""
    task, context = _report_contract_fixture()

    contract = build_report_operation_contract(task, context)

    assert contract.scope_ref == "report"
    assert contract.snapshot_id == context.snapshot_id
    assert len(contract.entries) == 1
    entry = contract.entries[0]
    assert entry.operation_ref == "set_company"
    assert entry.field == "metadata"
    assert entry.target == "general.general.company"
    assert entry.value == "University of Utah"
    (binding,) = contract.metadata_bindings
    assert binding.fact.requirement_id == entry.requirement_id
    assert binding.slot_id == "general.company"
    assert ReportOperationContract.model_validate(contract.model_dump(mode="json")) == contract

    response = ReportSemanticResponse(
        general_fields=(ReportSlotValue(slot_id="general.company", value="University of Utah"),)
    )
    _validate_report_operation_contract(response, contract)


def test_report_operation_contract_rejects_missing_or_ambiguous_slot() -> None:
    """Fail closed when two inspected slots could own one metadata fact."""
    task, context = _report_contract_fixture()

    with pytest.raises(SectionWorkContractError, match="Multiple inspected slots") as error:
        build_report_operation_contract(
            task,
            context.model_copy(
                update={
                    "header_slots": (
                        *context.header_slots,
                        HeaderSlotInspectionSummary(
                            slot_id="general.company_alias",
                            key="company",
                            label="Company Name",
                        ),
                    ),
                    "general_slot_ids": (
                        "general.company",
                        "general.company_alias",
                    ),
                }
            ),
        )
    assert error.value.code == "report_metadata_ambiguous"


def test_report_operation_contract_rejects_stale_metadata_binding_snapshot() -> None:
    """Do not reuse a prior slot resolution against a changed inspection snapshot."""
    task, context = _report_contract_fixture()
    resolved = resolve_report_metadata(task.obligations, context)
    stale_context = context.model_copy(update={"metadata_bindings": ()})
    assert stale_context.snapshot_id == context.snapshot_id
    assert resolved

    with pytest.raises(SectionWorkContractError) as failure:
        build_report_operation_contract(task, stale_context)

    assert failure.value.code == "report_metadata_stale"


def test_report_operation_contract_rejects_output_value_drift() -> None:
    """Reject sparse report output that disagrees with a mapped request value."""
    task, context = _report_contract_fixture()
    contract = build_report_operation_contract(task, context)

    response = ReportSemanticResponse(
        general_fields=(ReportSlotValue(slot_id="general.company", value="Other company"),)
    )

    with pytest.raises(ValueError, match="differs from its contract"):
        _validate_report_operation_contract(response, contract)


@pytest.mark.parametrize(
    "response",
    (
        ReportSemanticResponse(
            title="Unrequested title",
            general_fields=(
                ReportSlotValue(slot_id="general.company", value="University of Utah"),
            ),
        ),
        ReportSemanticResponse(
            page_size="A4",
            general_fields=(
                ReportSlotValue(slot_id="general.company", value="University of Utah"),
            ),
        ),
        ReportSemanticResponse(
            general_fields=(
                ReportSlotValue(slot_id="general.company", value="University of Utah"),
                ReportSlotValue(slot_id="general.well", value="Test Well"),
            ),
        ),
    ),
)
def test_report_operation_contract_rejects_unrequested_effects(
    response: ReportSemanticResponse,
) -> None:
    """A valid requested value cannot authorize unrelated report mutations."""
    task, context = _report_contract_fixture()
    contract = build_report_operation_contract(task, context)

    with pytest.raises(ValueError, match="unauthorized effect"):
        _validate_report_operation_contract(response, contract)


def test_report_operation_contract_rejects_order_constraint_on_reversed_slots() -> None:
    """Reject request order constraints contradicted by resolved report positions."""
    contract = ReportOperationContract(
        request_sha256="0" * 64,
        snapshot_id="snapshot-report-test",
        entries=(
            ReportOperationContractEntry(
                operation_ref="first_title",
                field="service_title",
                target="service_title.service_title.2",
                value="First",
                order_index=2,
            ),
            ReportOperationContractEntry(
                operation_ref="second_title",
                field="service_title",
                target="service_title.service_title.1",
                value="Second",
                order_index=1,
            ),
        ),
        ordering_constraints=(("first_title", "before", "second_title"),),
    )
    response = ReportSemanticResponse(
        service_titles=(
            ReportSlotValue(slot_id="service_title.2", value="First"),
            ReportSlotValue(slot_id="service_title.1", value="Second"),
        )
    )

    with pytest.raises(ValueError, match="order differs"):
        _validate_report_operation_contract(response, contract)


def test_fieldless_ensure_is_not_accepted_as_an_unverified_noop() -> None:
    """ENSURE requires an inspectable postcondition instead of a fabricated no-op."""
    task, context = _report_contract_fixture()
    ensure = SemanticOperation(
        local_ref="ensure_company",
        scope_ref="report",
        verb="ENSURE",
        object_kind="report_field",
        semantic_ref="company",
    )

    with pytest.raises(SectionWorkContractError) as error:
        build_report_operation_contract(task.model_copy(update={"operations": (ensure,)}), context)
    assert error.value.code == "report_operation_fields_missing"


def test_report_operation_contract_requires_full_report_obligation_coverage() -> None:
    """A correct prefix cannot conceal an unrepresented report requirement."""
    task, context = _report_contract_fixture()
    existing = task.obligations[0]
    unrepresented = existing.model_copy(
        update={
            "owner_ref": "Field",
            "value": "Uinta Basin",
            "requirement_id": "unrepresented-report-field",
        }
    )
    task = task.model_copy(update={"obligations": (*task.obligations, unrepresented)})
    context = context.model_copy(
        update={
            "header_slots": (
                *context.header_slots,
                HeaderSlotInspectionSummary(slot_id="general.field", key="field", label="Field"),
            ),
            "general_slot_ids": (*context.general_slot_ids, "general.field"),
        }
    )

    with pytest.raises(SectionWorkContractError) as error:
        build_report_operation_contract(task, context)
    assert error.value.code == "report_operation_coverage_incomplete"
