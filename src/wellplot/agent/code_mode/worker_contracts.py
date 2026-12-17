"""Shared worker result contract for the canonical semantic graph."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator

from ...authoring_context import AuthoringChannelCandidate, source_bound_request_mnemonic
from ...authoring_defaults import inspect_curve_family_defaults
from ...model.intent import AuthoringDocumentIntent
from ...semantic_catalog import (
    ExpectedSemanticBinding,
    SemanticCatalogTrustError,
    SemanticPublicationContract,
    SemanticRequestClassification,
    load_deployed_catalog_release,
    normalize_request_term,
    revalidate_deployed_catalog_release,
)
from ..semantic_runtime import SemanticDiagnostic, SemanticMetrics, SemanticStageEvidence
from .enrichment import (
    ChannelContext,
    ExistingCurveContext,
    ReportContext,
    ResolvedSectionContext,
    SourceContext,
    bind_semantic_publication_sources,
)
from .obligations import (
    _REPORT_METADATA_LABELS,
    ObligationKind,
    ObligationState,
    OwnerKind,
    ReportMetadataBinding,
    RequestObligation,
    existing_curve_matches_source_obligations,
)
from .planner import (
    MAX_SEMANTIC_OPERATIONS,
    ReportTask,
    SectionTask,
    SemanticOperation,
)
from .section_semantics import SemanticScale


class SectionWorkContractError(ValueError):
    """Deterministic failure while projecting authoritative section work."""

    def __init__(
        self, code: str, message: str, *, details: dict[str, object] | None = None
    ) -> None:
        """Initialize the stable diagnostic code and safe message."""
        self.code = code
        self.details = details
        super().__init__(message)


def _handle_mismatch_details(
    classification: str,
    expected: list[str],
    actual: list[str],
    *,
    owners: dict[str, str] | None = None,
) -> dict[str, object]:
    """Bound untrusted handle evidence to counts and stable digests."""

    def digest(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8", errors="surrogatepass")).hexdigest()

    missing = sorted(set(expected) - set(actual))
    unexpected = sorted(set(actual) - set(expected))
    limit = 32
    result: dict[str, object] = {
        "stage": "section_work_contract",
        "classification": classification,
        "expected_count": len(expected),
        "actual_count": len(actual),
        "missing_count": len(missing),
        "unexpected_count": len(unexpected),
        "missing_handle_sha256": [digest(item) for item in missing[:limit]],
        "unexpected_handle_sha256": [digest(item) for item in unexpected[:limit]],
        "handles_truncated": len(missing) > limit or len(unexpected) > limit,
    }
    if owners is None:
        result["binding_validation"] = "NOT_EVALUATED"
    else:
        result["expected_ownership_sha256"] = [
            {"binding": digest(handle), "track": digest(owners[handle])}
            for handle in sorted(owners)[:limit]
        ]
        result["ownership_truncated"] = len(owners) > limit
    return result


class SectionWorkTarget(BaseModel):
    """Provider-safe target for one section-local task."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["existing_section", "new_section"]
    title: str | None = None
    handle: str | None = None


class SectionWorkScale(BaseModel):
    """Explicit scale values that are authoritative for one action."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: str | None = None
    minimum: float | None = None
    maximum: float | None = None
    reverse: bool | None = None
    unit: str | None = None


class SectionWorkTrack(BaseModel):
    """One required request-local track identity and its explicit semantics."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    handle: str = Field(min_length=1)
    title: str | None = None
    kind: str | None = None
    width_mm: float | None = None
    scale: SectionWorkScale | None = None
    vertical_main_visible: bool | None = None
    vertical_secondary_visible: bool | None = None


class SectionWorkBinding(BaseModel):
    """One required request-local binding identity and explicit semantics."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    handle: str = Field(min_length=1)
    track_handle: str = Field(min_length=1)
    requirement_id: str | None = Field(default=None, min_length=1)
    host_binding_id: str | None = Field(default=None, min_length=1)
    kind: Literal["curve", "raster"] = "curve"
    channel: str | None = None
    label: str | None = None
    scale: SectionWorkScale | None = None
    color: str | None = None
    line_width: float | None = None
    line_style: str | None = None
    alpha: float | None = None
    raster_profile: str | None = None
    raster_colormap: str | None = None
    colorbar_enabled: bool | None = None
    colorbar_label: str | None = None
    colorbar_position: str | None = None
    sample_axis_enabled: bool | None = None
    sample_axis_unit: str | None = None
    sample_axis_minimum: float | None = None
    sample_axis_maximum: float | None = None
    sample_axis_tick_count: int | None = None
    sample_axis_source_origin: float | None = None
    sample_axis_source_step: float | None = None
    _host_default_line_style_obligation: RequestObligation | None = PrivateAttr(default=None)


class SectionWorkChannel(BaseModel):
    """Safe source channel facts available to the section serializer."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    mnemonic: str = Field(min_length=1)
    request_mnemonic: str | None = None
    kind: str = Field(min_length=1)
    unit: str | None = None


class SectionWorkSource(BaseModel):
    """Opaque request-local source handle and its bounded channel inventory."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    handle: str = Field(min_length=1)
    name: str = Field(min_length=1)
    format: str | None = None
    inspection_state: Literal["inspected", "not_inspected", "unavailable"] = "inspected"
    channels: tuple[SectionWorkChannel, ...] = ()


class SectionWorkContract(BaseModel):
    """Deterministic, provider-neutral instructions for one section task."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal["wellplot.section-work.v1"] = "wellplot.section-work.v1"
    snapshot_id: str | None = None
    target: SectionWorkTarget
    required_action: Literal[
        "reconstruct", "add_track", "add_tracks", "update_curve_scale", "add_fill", "add_binding"
    ]
    required_tracks: tuple[SectionWorkTrack, ...] = ()
    required_bindings: tuple[SectionWorkBinding, ...] = ()
    source_handle: str | None = None
    target_handle: str | None = None
    required_scale: SectionWorkScale | None = None
    required_fill: dict[str, str | float | bool | None] | None = None
    source_facts: tuple[SectionWorkSource, ...] = ()
    preservation_rules: tuple[str, ...] = ()


class WorkerOperationContractEntry(BaseModel):
    """One planner operation grounded into its section-local host contract."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    operation_id: str = Field(min_length=1)
    operation_ref: str = Field(min_length=1)
    operation_type: Literal["ADD_TRACK", "ADD_BINDING", "UPDATE_CURVE_SCALE", "ADD_FILL"]
    scope_ref: str = Field(min_length=1)
    target_handle: str | None = None
    requested_scale: SectionWorkScale | None = None
    binding_id: str | None = Field(default=None, min_length=1)
    requested_channel: str | None = Field(default=None, min_length=1)
    source_handle: str | None = Field(default=None, min_length=1)
    parent_operation_id: str | None = None
    condition_predicate: str | None = None
    condition_result: Literal[
        "UNCONDITIONAL",
        "CONDITION_TRUE",
        "CONDITION_FALSE",
        "SOURCE_NOT_INSPECTED",
        "SOURCE_UNAVAILABLE",
    ] = "UNCONDITIONAL"
    condition_evidence: str | None = None
    condition_channel_clue: str | None = None
    requirement_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_operation_payload(self) -> WorkerOperationContractEntry:
        """Keep operation-specific target and scale evidence structurally complete."""
        if self.operation_type == "UPDATE_CURVE_SCALE":
            if self.target_handle is None or self.requested_scale is None:
                raise ValueError("Scale-update operations require a binding target and scale.")
            if not self.requirement_ids:
                raise ValueError("Scale-update operations require request evidence.")
        elif self.operation_type == "ADD_BINDING":
            if self.target_handle is None or self.binding_id is None:
                raise ValueError("Binding-create operations require a track and binding identity.")
            if self.requested_channel is None or self.source_handle is None:
                raise ValueError("Binding-create operations require channel and source evidence.")
            if not self.requirement_ids:
                raise ValueError("Binding-create operations require request evidence.")
            if self.requested_scale is not None:
                raise ValueError("Binding-create operations cannot carry presentation scale.")
        elif self.operation_type == "ADD_FILL":
            if (
                not all(
                    (
                        self.target_handle,
                        self.binding_id,
                        self.requested_channel,
                        self.source_handle,
                        self.requirement_ids,
                    )
                )
                or self.requested_scale is not None
            ):
                raise ValueError("Fill creation requires a scoped, source-bound curve target.")
        elif self.requested_scale is not None:
            raise ValueError("Only scale-update operations may carry a requested scale.")
        return self


class SectionOperationContract(BaseModel):
    """Exact host-owned operation inventory for one immutable section snapshot."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal["wellplot.section-operation-contract.v1"] = (
        "wellplot.section-operation-contract.v1"
    )
    request_sha256: str
    scope_ref: str = Field(min_length=1)
    snapshot_id: str = Field(min_length=1)
    operations: tuple[WorkerOperationContractEntry, ...]
    omitted_operations: tuple[WorkerOperationContractEntry, ...] = ()
    operation_schema_sha256: str
    ordering_constraints: tuple[tuple[str, str, str], ...] = ()


class ReportOperationContractEntry(BaseModel):
    """One report operation mapped to an existing report-owned output target."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    operation_ref: str = Field(min_length=1)
    field: str = Field(min_length=1)
    target: str = Field(min_length=1)
    value: str | float | int | bool | None = None
    requirement_id: str | None = None
    order_index: int | None = Field(default=None, ge=1)


class ReportOperationContract(BaseModel):
    """Host-owned binding from report planner refs to obligation-backed slots."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal["wellplot.report-operation-contract.v1"] = (
        "wellplot.report-operation-contract.v1"
    )
    request_sha256: str
    scope_ref: Literal["report"] = "report"
    snapshot_id: str = Field(min_length=1)
    entries: tuple[ReportOperationContractEntry, ...]
    ordering_constraints: tuple[tuple[str, str, str], ...] = ()
    metadata_bindings: tuple[ReportMetadataBinding, ...] = ()


# The planner and worker schema share this finite batch bound. It caps a
# provider response to a size already representable by one bounded section
# task; it is not a claim of compatibility for arbitrary providers.
MAX_SECTION_SEMANTIC_OPERATIONS = MAX_SEMANTIC_OPERATIONS


_BINDING_FIELDS = {
    "channel",
    "label",
    "scale_kind",
    "scale_minimum",
    "scale_maximum",
    "scale_reverse",
    "color",
    "line_width",
    "line_style",
    "alpha",
    "raster_profile",
    "raster_colormap",
    "colorbar_enabled",
    "colorbar_label",
    "colorbar_position",
    "sample_axis_enabled",
    "sample_axis_unit",
    "sample_axis_minimum",
    "sample_axis_maximum",
    "sample_axis_tick_count",
    "sample_axis_source_origin",
    "sample_axis_source_step",
}


def _work_handle(value: str) -> str:
    """Create the canonical exact-normalized request-local semantic handle."""
    return "_".join(re.findall(r"[a-z0-9]+", value.casefold()))


def _unique_value(items: list[RequestObligation], field: str) -> object | None:
    values = [item.value for item in items if item.field == field]
    if not values:
        return None
    normalized = {str(value).casefold() if isinstance(value, str) else value for value in values}
    if len(normalized) != 1:
        raise SectionWorkContractError(
            "section_work_contract_conflict", "Conflicting section work values were compiled."
        )
    return values[0]


def _scale_from_items(
    items: list[RequestObligation], *, prefix: str = "scale_"
) -> SectionWorkScale | None:
    fields = {
        "kind": prefix + "kind",
        "minimum": prefix + "minimum",
        "maximum": prefix + "maximum",
        "reverse": prefix + "reverse",
    }
    if prefix == "track_scale_":
        fields["unit"] = "track_scale_unit"
    values = {key: _unique_value(items, source) for key, source in fields.items()}
    if not any(value is not None for value in values.values()):
        return None
    return SectionWorkScale(**values)


def _track_handle_from_slot(slot_key: str | None, fallback_owner: str) -> str:
    """Project an obligation slot to its request-local track handle."""
    if slot_key and ".binding." in slot_key:
        return _work_handle(slot_key.split(".binding.", 1)[0])
    return _work_handle(fallback_owner)


def _is_host_default_solid_line_style(item: RequestObligation) -> bool:
    """Recognize only the compiler's span-bound omitted-style default."""
    return (
        item.kind is ObligationKind.EXPLICIT_FIELD
        and item.state is ObligationState.SET
        and item.owner_kind is OwnerKind.BINDING
        and item.field == "line_style"
        and item.value == "solid"
        and item.slot_key is not None
        and bool(item.provenance)
        and all(
            evidence.derivation == "HOST_STRUCTURAL_DEFAULT"
            and evidence.request_sha256 == item.request_sha256
            and evidence.start_byte == item.start_byte
            and evidence.end_byte == item.end_byte
            and evidence.span_sha256 == item.span_sha256
            for evidence in item.provenance
        )
    )


def _source_handle(
    requested_source: object | None,
    section_context: ResolvedSectionContext,
) -> str | None:
    """Resolve a requested source to one opaque handle without exposing its ID."""
    if not section_context.sources:
        raise SectionWorkContractError(
            "section_work_source_missing", "No inspected source is available for this task."
        )
    if requested_source is None:
        return section_context.sources[0].handle if len(section_context.sources) == 1 else None
    requested_name = re.split(r"[/\\]", str(requested_source))[-1]
    wanted = _work_handle(requested_name)
    matches: list[int] = []
    for index, source in enumerate(section_context.sources):
        identities = {_work_handle(_source_basename(source))}
        identities.update(_work_handle(re.split(r"[/\\]", label)[-1]) for label in source.labels)
        if wanted in identities:
            matches.append(index)
    if len(matches) != 1:
        code = "section_work_source_missing" if not matches else "section_work_source_ambiguous"
        raise SectionWorkContractError(code, "The requested source is not uniquely inspected.")
    source = section_context.sources[matches[0]]
    if source.inspection_state != "inspected":
        raise SectionWorkContractError(
            "section_work_source_unavailable",
            "The requested source does not have an inspected channel inventory.",
        )
    return source.handle


def _source_index(source_handle: str, section_context: ResolvedSectionContext) -> int:
    """Decode one already-resolved opaque source handle."""
    matches = [
        index
        for index, source in enumerate(section_context.sources)
        if source.handle == source_handle
    ]
    if len(matches) != 1:
        raise SectionWorkContractError(
            "section_work_source_missing", "The requested source handle is invalid."
        )
    return matches[0]


def _channel_kind(
    channel: object,
    section_context: ResolvedSectionContext,
    *,
    selected_source_index: int | None,
) -> str | None:
    """Resolve channel kind only from the selected or inventory-consistent sources."""
    if channel is None:
        return None
    mnemonic = str(channel).casefold()
    if selected_source_index is not None:
        if selected_source_index >= len(section_context.sources):
            raise SectionWorkContractError(
                "section_work_source_missing", "The selected source is not inspected."
            )
        matches = [
            item.kind
            for item in _matching_source_channels(
                section_context.sources[selected_source_index].channels,
                mnemonic,
            )
        ]
        if len(set(matches)) == 1:
            return matches[0]
        semantic_matches = _semantic_source_channel_kinds(
            mnemonic,
            section_context.sources[selected_source_index],
        )
        return semantic_matches[0] if len(semantic_matches) == 1 else None

    if not section_context.sources:
        return None
    source_kinds: list[str] = []
    for source in section_context.sources:
        matches = [item.kind for item in _matching_source_channels(source.channels, mnemonic)]
        if len(matches) != 1:
            raise SectionWorkContractError(
                "section_work_source_ambiguous",
                "Candidate source inventories disagree for a required channel.",
            )
        source_kinds.append(matches[0])
    if len(set(source_kinds)) != 1:
        raise SectionWorkContractError(
            "section_work_source_ambiguous",
            "Candidate source inventories disagree for a required channel.",
        )
    return source_kinds[0]


def _matching_source_channels(
    channels: tuple[ChannelContext, ...], mnemonic: str
) -> list[ChannelContext]:
    """Prefer exact physical names to the one host-approved request spelling."""
    exact = [item for item in channels if item.mnemonic.casefold() == mnemonic]
    if exact:
        return exact
    return [item for item in channels if _channel_request_mnemonic(item) == mnemonic]


def _semantic_source_channels(
    requested: str,
    source: object,
) -> tuple[ChannelContext, ...]:
    """Project one reviewed semantic term onto exact source channels."""
    try:
        release = load_deployed_catalog_release()
    except SemanticCatalogTrustError:
        return ()
    family_ids = {
        rule.family_id
        for rule in release.catalog.request_term_rules
        if rule.status == "reviewed"
        and any(
            normalize_request_term(term) == normalize_request_term(requested) for term in rule.terms
        )
    }
    if len(family_ids) != 1:
        return ()
    family_id = next(iter(family_ids))
    physical_rules = tuple(
        rule
        for rule in release.catalog.physical_channel_rules
        if rule.status == "reviewed" and rule.family_id == family_id
    )
    source_path = getattr(source, "canonical_path", None)
    matches: list[ChannelContext] = []
    for channel in getattr(source, "channels", ()):
        for rule in physical_rules:
            if (
                rule.matcher_kind != "exact_mnemonic"
                or rule.matcher_value.casefold() != channel.mnemonic.casefold()
            ):
                continue
            if rule.source_scope and (
                source_path is None
                or not any(
                    Path(source_path).expanduser().resolve(strict=False)
                    == Path(scope).expanduser().resolve(strict=False)
                    for scope in rule.source_scope
                )
            ):
                continue
            if rule.kind_constraints and channel.kind.casefold() not in {
                value.casefold() for value in rule.kind_constraints
            }:
                continue
            if rule.unit_constraints and (
                channel.unit is None
                or channel.unit.casefold()
                not in {value.casefold() for value in rule.unit_constraints}
            ):
                continue
            matches.append(channel)
            break
    return tuple(matches)


def _semantic_source_channel_kinds(
    requested: str,
    source: object,
) -> tuple[str, ...]:
    """Project one reviewed semantic term onto its exact source channel kind."""
    return tuple(channel.kind for channel in _semantic_source_channels(requested, source))


def _channel_request_mnemonic(channel: ChannelContext) -> str | None:
    """Expose only the source-bound request spelling approved by the host."""
    candidate = AuthoringChannelCandidate(
        mnemonic=channel.mnemonic,
        source_token=channel.source_token,
        kind=channel.kind,
        unit=channel.unit,
        physical_identity=channel.physical_identity,
        addressability=channel.addressability,
    )
    return source_bound_request_mnemonic(candidate)


def _source_name(source: object) -> str:
    """Project the canonical basename without exposing a source path."""
    basename = _source_basename(source)
    return basename or "source"


def _source_basename(source: object) -> str:
    """Return the canonical basename or a bounded non-path source identity."""
    canonical_path = getattr(source, "canonical_path", None)
    fallback = getattr(source, "name", None) or getattr(source, "candidate_id", "source")
    raw = Path(canonical_path).name if canonical_path else str(fallback)
    return re.split(r"[/\\]", raw)[-1].strip()


def _existing_curve_handle(
    owner: str,
    context: ResolvedSectionContext,
) -> str:
    """Resolve one existing curve by exact normalized title/label/channel identity."""
    identity = _work_handle(owner)
    matches = [
        index
        for index, curve in enumerate(context.existing_curves)
        if identity
        in {
            _work_handle(curve.track_title),
            _work_handle(curve.label or ""),
            _work_handle(curve.channel),
        }
    ]
    if len(matches) != 1:
        code = "section_work_target_missing" if not matches else "section_work_target_ambiguous"
        raise SectionWorkContractError(code, "Existing curve target is not uniquely grounded.")
    return f"curve-{matches[0] + 1}"


def _exact_existing_curve_handle(
    target: str,
    context: ResolvedSectionContext,
) -> str:
    """Resolve one scale target by exact identity in the bound document snapshot."""
    identity = " ".join(target.casefold().split())
    matches = [
        index
        for index, curve in enumerate(context.existing_curves)
        if identity
        in {
            " ".join(value.casefold().split())
            for value in (
                curve.binding_id,
                curve.track_id,
                curve.track_title,
                curve.channel,
                curve.label or "",
            )
            if value
        }
    ]
    if len(matches) != 1:
        code = "section_work_target_missing" if not matches else "section_work_target_ambiguous"
        raise SectionWorkContractError(code, "Existing curve target is not uniquely grounded.")
    return f"curve-{matches[0] + 1}"


def _baseline_fill_target(
    facts: Sequence[RequestObligation], context: ResolvedSectionContext
) -> tuple[str, ExistingCurveContext]:
    """Bind one explicit split fill to an exact inspected physical curve."""
    values = {item.field: item.value for item in facts}
    channel = values.get("target")
    if (
        len(facts) != 3
        or values.get("kind") != "baseline_split"
        or not isinstance(values.get("baseline"), (int, float))
        or not isinstance(channel, str)
    ):
        raise SectionWorkContractError(
            "section_operation_fill_unsupported",
            "Fill requires explicit split geometry and baseline.",
        )
    matches = [
        (index, curve)
        for index, curve in enumerate(context.existing_curves)
        if curve.channel == channel
    ]
    if len(matches) == 1:
        index, curve = matches[0]
        sources = [source for source in context.sources if source.handle == curve.source_handle]
        if (
            len(sources) == 1
            and context.section_id is not None
            and context.snapshot_id is not None
            and curve.snapshot_id == context.snapshot_id
        ):
            source = sources[0]
            channels = [item for item in source.channels if item.mnemonic == channel]
            if (
                source.inspection_state == "inspected"
                and source.revision_token is not None
                and source.revision_token == curve.source_revision
                and len(channels) == 1
                and channels[0].kind == "scalar"
                and channels[0].addressability == "ADDRESSABLE"
                and curve.physical_identity
                and channels[0].physical_identity == curve.physical_identity
            ):
                return f"curve-{index + 1}", curve
    raise SectionWorkContractError(
        "section_operation_fill_target_unresolved",
        "Split fill target is not one exact, inspected curve on the bound source snapshot.",
    )


def _between_curves_fill_targets(
    facts: Sequence[RequestObligation],
    track_facts: Sequence[RequestObligation],
    context: ResolvedSectionContext,
) -> tuple[str, str, str]:
    """Bind exact between-fill endpoints to refreshed, same-track source facts."""
    values = {item.field: item.value for item in facts}
    if (
        len(values) != len(facts)
        or values.get("kind") != "between_curves"
        or not isinstance(values.get("target"), str)
        or not isinstance(values.get("other_binding"), str)
        or values["target"] == values["other_binding"]
    ):
        raise SectionWorkContractError(
            "section_work_fill_unsupported",
            "Between-curves work requires two distinct explicit endpoints.",
        )
    track_targets = [
        item.value
        for item in track_facts
        if item.owner_kind is OwnerKind.TRACK and item.field == "target"
    ]
    if len(track_targets) != 1 or context.snapshot_id is None:
        raise SectionWorkContractError(
            "section_work_fill_scope_unresolved",
            "Between-curves work requires one track and a refreshed snapshot.",
        )
    target_track_handle = _existing_track_handle(str(track_targets[0]), context)
    target_track = next(
        track for track in context.existing_tracks if track.handle == target_track_handle
    )

    def resolve_endpoint(channel_name: str) -> tuple[int, ExistingCurveContext, str]:
        matches = [
            (index, curve)
            for index, curve in enumerate(context.existing_curves)
            if curve.channel == channel_name and curve.track_id == target_track.track_id
        ]
        if len(matches) != 1:
            raise SectionWorkContractError(
                "section_work_fill_endpoint_unresolved",
                "Between-curves endpoint is not uniquely present on the requested track.",
            )
        index, curve = matches[0]
        sources = [source for source in context.sources if source.handle == curve.source_handle]
        if (
            curve.snapshot_id != context.snapshot_id
            or len(sources) != 1
            or sources[0].inspection_state != "inspected"
            or not sources[0].revision_token
            or curve.source_revision != sources[0].revision_token
        ):
            raise SectionWorkContractError(
                "section_work_fill_snapshot_stale",
                "Between-curves endpoint is not bound to the refreshed source snapshot.",
            )
        source = sources[0]
        source_channels = [
            channel for channel in source.channels if channel.mnemonic == channel_name
        ]
        if (
            len(source_channels) != 1
            or source_channels[0].kind != "scalar"
            or source_channels[0].addressability != "ADDRESSABLE"
            or not curve.physical_identity
            or source_channels[0].physical_identity != curve.physical_identity
        ):
            raise SectionWorkContractError(
                "section_work_fill_endpoint_unverified",
                "Between-curves endpoint lacks exact inspected physical identity.",
            )
        return index, curve, source_channels[0].unit or ""

    target_index, target_curve, target_unit = resolve_endpoint(str(values["target"]))
    other_index, other_curve, other_unit = resolve_endpoint(str(values["other_binding"]))
    if (
        target_index == other_index
        or target_curve.binding_id == other_curve.binding_id
        or target_curve.track_id != other_curve.track_id
        or not target_unit
        or target_unit != other_unit
    ):
        raise SectionWorkContractError(
            "section_work_fill_endpoints_incompatible",
            "Between-curves endpoints must be distinct, co-located, and unit-compatible.",
        )
    return f"curve-{target_index + 1}", f"curve-{other_index + 1}", target_curve.track_id


def _binding_id_for_slot(
    request_sha256: str,
    requirement_id: str,
    section_id: str,
    track_id: str,
) -> str:
    """Derive a stable host-owned binding identity from immutable slot facts."""
    payload = "\x1f".join((request_sha256, requirement_id, section_id, track_id))
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]
    return f"binding-host-{digest}"


def _existing_track_handle(
    owner: str,
    context: ResolvedSectionContext,
) -> str:
    """Resolve one explicit track selector against the snapshot inventory."""
    ordinal = owner.strip().casefold()
    if ordinal in {"first", "second"}:
        index = 0 if ordinal == "first" else 1
        if index >= len(context.existing_tracks):
            raise SectionWorkContractError(
                "track_target_missing", "The requested ordinal track does not exist."
            )
        selected = context.existing_tracks[index]
        if selected.kind not in {"normal", "reference"}:
            raise SectionWorkContractError(
                "track_target_incompatible", "The requested track is not scalar-compatible."
            )
        return selected.handle
    identity = _work_handle(owner)
    matches = [
        track
        for track in context.existing_tracks
        if identity
        in {
            _work_handle(track.handle),
            _work_handle(track.track_id),
            _work_handle(track.title),
        }
    ]
    compatible = [track for track in matches if track.kind in {"normal", "reference"}]
    if not matches:
        raise SectionWorkContractError(
            "track_target_missing", "The explicit existing track target was not found."
        )
    if len(matches) != 1:
        raise SectionWorkContractError(
            "track_target_ambiguous", "The explicit existing track target is ambiguous."
        )
    if not compatible:
        raise SectionWorkContractError(
            "track_target_incompatible", "The explicit track is not scalar-compatible."
        )
    return compatible[0].handle


def _select_scalar_binding_track(
    task: SectionTask,
    context: ResolvedSectionContext,
) -> tuple[str, str]:
    """Select one existing scalar-compatible track without source-based fallback."""
    handle, track_id, create_next = _resolve_scalar_binding_track(task, context)
    if create_next or track_id is None:
        raise SectionWorkContractError(
            "track_prerequisite_required",
            "The requested immediately subsequent track does not exist yet.",
        )
    return handle, track_id


def _resolve_scalar_binding_track(
    task: SectionTask,
    context: ResolvedSectionContext,
) -> tuple[str, str | None, bool]:
    """Resolve a named or ordinal destination, allowing only the second-track prerequisite."""
    if context.section_id is None:
        raise SectionWorkContractError(
            "section_target_missing", "A sparse binding requires an existing section."
        )
    target_facts = tuple(
        item
        for item in task.obligations
        if item.owner_kind is OwnerKind.TRACK and item.field == "target"
    )
    if target_facts:
        values = tuple(dict.fromkeys(str(item.value) for item in target_facts))
        if len(values) != 1:
            raise SectionWorkContractError(
                "track_target_ambiguous", "The request identifies multiple track targets."
            )
        selector = values[0].strip().casefold()
        if selector in {"first", "second"}:
            index = 0 if selector == "first" else 1
            if selector == "second" and len(context.existing_tracks) == 1:
                if context.existing_tracks[0].kind != "normal":
                    raise SectionWorkContractError(
                        "track_target_incompatible",
                        "The prerequisite requires one existing normal track.",
                    )
                return "request.track.second", None, True
            if index >= len(context.existing_tracks):
                raise SectionWorkContractError(
                    "track_target_missing", "The requested ordinal track does not exist."
                )
            selected = context.existing_tracks[index]
            if selected.kind not in {"normal", "reference"}:
                raise SectionWorkContractError(
                    "track_target_incompatible", "The requested track cannot contain a curve."
                )
            return selected.handle, selected.track_id, False
        handle = _existing_track_handle(values[0], context)
    else:
        eligible = tuple(
            track for track in context.existing_tracks if track.kind in {"normal", "reference"}
        )
        if len(eligible) == 0:
            raise SectionWorkContractError(
                "track_target_missing", "No scalar-compatible existing track is available."
            )
        if len(eligible) != 1:
            raise SectionWorkContractError(
                "track_target_ambiguous", "Multiple scalar-compatible tracks require a target."
            )
        handle = eligible[0].handle
    track = next(track for track in context.existing_tracks if track.handle == handle)
    return handle, track.track_id, False


def _scalar_binding_facts(task: SectionTask) -> tuple[RequestObligation, ...]:
    """Return the one compiled channel plus supported explicit color constraint."""
    facts = tuple(
        item
        for item in task.obligations
        if item.owner_kind is OwnerKind.BINDING
        and item.field in {"channel", "color"}
        and item.state is ObligationState.SET
        and item.kind is not ObligationKind.PRESERVATION
    )
    channels = tuple(item for item in facts if item.field == "channel")
    colors = tuple(item for item in facts if item.field == "color")
    if len(channels) != 1 or len(colors) > 1 or len(facts) != len(channels) + len(colors):
        raise SectionWorkContractError(
            "binding_cardinality_unsupported",
            "Scalar binding work requires one channel and at most one explicit color.",
        )
    unsupported = tuple(
        item
        for item in task.obligations
        if item.owner_kind is OwnerKind.BINDING
        and item.kind is not ObligationKind.PRESERVATION
        and item.field not in {"channel", "color"}
    )
    if unsupported:
        raise SectionWorkContractError(
            "binding_presentation_unsupported",
            "This scalar action does not authorize the requested presentation fields.",
        )
    return facts


def _scalar_binding_source(
    fact: RequestObligation,
    task: SectionTask,
    context: ResolvedSectionContext,
) -> tuple[str, str]:
    """Resolve one source and verify the requested channel is its inspected scalar."""
    source_facts = tuple(item for item in task.obligations if item.owner_kind is OwnerKind.SOURCE)
    if source_facts:
        source_handle = _source_handle(str(source_facts[0].value), context)
    elif len(context.sources) == 1:
        source_handle = context.sources[0].handle
    else:
        source_handle = None
    if len(source_facts) > 1 or source_handle is None:
        raise SectionWorkContractError(
            "source_target_ambiguous", "A scalar binding requires one selected source."
        )
    channel_kind = _channel_kind(
        str(fact.value), context, selected_source_index=_source_index(source_handle, context)
    )
    if channel_kind != "scalar":
        raise SectionWorkContractError(
            "binding_kind_unsupported", "HOST-02 requires one inspected physical scalar channel."
        )
    return source_handle, channel_kind


def _resolve_scalar_binding_color(
    requested_color: str,
    *,
    mnemonic: str,
    unit: str | None,
) -> str:
    """Resolve the bounded standard-green phrase through approved GR defaults."""
    if requested_color.strip().casefold() != "standard green":
        return requested_color
    defaults = inspect_curve_family_defaults(mnemonic=mnemonic, unit=unit)
    style = defaults.get("defaults", {}).get("style", {})
    color = style.get("color") if isinstance(style, dict) else None
    if (
        defaults.get("status") != "matched"
        or defaults.get("family_id") != "gamma_ray"
        or not isinstance(color, str)
        or not color.strip()
    ):
        raise SectionWorkContractError(
            "binding_color_convention_unavailable",
            "The approved standard-green convention is unavailable for this inspected channel.",
        )
    return color


def _inspected_scalar_unit(
    mnemonic: str,
    context: ResolvedSectionContext,
    source_handle: str,
) -> str | None:
    """Return one exact inspected native unit for a selected physical channel."""
    source = context.sources[_source_index(source_handle, context)]
    matches = tuple(
        channel for channel in source.channels if channel.mnemonic.casefold() == mnemonic.casefold()
    )
    if len(matches) != 1 or not matches[0].physical_identity:
        raise SectionWorkContractError(
            "binding_color_source_unverified",
            "Color defaults require one inspected physical channel identity.",
        )
    return matches[0].unit


def _scalar_binding_next_track_slot(
    task: SectionTask,
    context: ResolvedSectionContext,
) -> tuple[RequestObligation, str, str]:
    """Build the one authorized second normal track containing the requested channel."""
    channel_facts = _scalar_binding_facts(task)
    fact = next(item for item in channel_facts if item.field == "channel")
    handle, _track_id, create_next = _resolve_scalar_binding_track(task, context)
    if not create_next:
        raise SectionWorkContractError(
            "track_prerequisite_not_required", "The requested track already exists."
        )
    source_handle, _ = _scalar_binding_source(fact, task, context)
    return fact, handle, source_handle


def build_scalar_binding_slot(
    task: SectionTask,
    section_context: ResolvedSectionContext,
) -> tuple[RequestObligation, str, str, str, str]:
    """Bind one scalar channel obligation to one existing host track and ID."""
    facts = _scalar_binding_facts(task)
    fact = next(item for item in facts if item.field == "channel")
    track_handle, track_id = _select_scalar_binding_track(task, section_context)
    source_handle, _ = _scalar_binding_source(fact, task, section_context)
    derived_binding_id = _binding_id_for_slot(
        fact.request_sha256,
        fact.requirement_id,
        section_context.section_id or "",
        track_id,
    )
    source = section_context.sources[_source_index(source_handle, section_context)]
    channel_matches = tuple(
        channel
        for channel in source.channels
        if channel.mnemonic.casefold() == str(fact.value).casefold()
    )
    same_objective = tuple(
        curve
        for curve in section_context.existing_curves
        if curve.track_id == track_id
        and curve.source_handle == source_handle
        and curve.channel.casefold() == str(fact.value).casefold()
    )
    binding_id = derived_binding_id
    if same_objective:
        if (
            len(same_objective) != 1
            or len(channel_matches) != 1
            or not _is_exact_scalar_binding_replay(
                same_objective[0],
                fact=fact,
                presentation_facts=facts,
                section_context=section_context,
                track_id=track_id,
                source=source,
                native_unit=channel_matches[0].unit,
            )
        ):
            raise SectionWorkContractError(
                "binding_identity_collision",
                "The existing binding does not already satisfy this scalar request.",
            )
        binding_id = same_objective[0].binding_id
    existing_by_id = tuple(
        curve for curve in section_context.existing_curves if curve.binding_id == binding_id
    )
    if existing_by_id and not same_objective:
        raise SectionWorkContractError(
            "binding_identity_collision",
            "The derived binding identity conflicts with an existing binding.",
        )
    if existing_by_id and (
        len(existing_by_id) != 1
        or not _is_exact_scalar_binding_replay(
            existing_by_id[0],
            fact=fact,
            presentation_facts=facts,
            section_context=section_context,
            track_id=track_id,
            source=source,
            native_unit=channel_matches[0].unit if len(channel_matches) == 1 else None,
        )
    ):
        raise SectionWorkContractError(
            "binding_identity_collision",
            "The derived binding identity conflicts with an existing binding.",
        )
    return fact, track_handle, track_id, source_handle, binding_id


def _is_exact_scalar_binding_replay(
    existing: ExistingCurveContext,
    *,
    fact: RequestObligation,
    presentation_facts: tuple[RequestObligation, ...],
    section_context: ResolvedSectionContext,
    track_id: str,
    source: SourceContext,
    native_unit: str | None,
) -> bool:
    """Require existing state to satisfy this exact objective before reusing it."""
    accepted_channels = {
        str(fact.value).casefold(),
        *(
            channel.mnemonic.casefold()
            for channel in _semantic_source_channels(str(fact.value), source)
        ),
    }
    physical_matches = tuple(
        channel
        for channel in source.channels
        if channel.mnemonic.casefold() == existing.channel.casefold()
    )
    expected_identity = physical_matches[0].physical_identity if len(physical_matches) == 1 else {}
    defaults = inspect_curve_family_defaults(
        mnemonic=existing.channel,
        unit=native_unit,
    )
    if defaults.get("status") != "matched":
        return False
    presentation = defaults.get("defaults", {})
    if not isinstance(presentation, dict):
        return False
    scale = presentation.get("scale", {})
    style = presentation.get("style", {})
    explicit_color = next(
        (str(item.value) for item in presentation_facts if item.field == "color"),
        None,
    )
    if explicit_color is not None:
        expected_color = _resolve_scalar_binding_color(
            explicit_color,
            mnemonic=existing.channel,
            unit=native_unit,
        )
    else:
        expected_color = style.get("color") if isinstance(style, dict) else None
    expected_width = style.get("line_width") if isinstance(style, dict) else None
    expected_label = presentation.get("label")
    checks = {
        "track": existing.track_id == track_id,
        "source": existing.source_handle == source.handle,
        "revision": existing.source_revision == source.revision_token,
        "snapshot": existing.snapshot_id == section_context.snapshot_id,
        "channel": existing.channel.casefold() in accepted_channels,
        "physical": not expected_identity or existing.physical_identity == expected_identity,
        "label": existing.label == expected_label,
        "scale_kind": existing.scale_kind
        == (scale.get("kind") if isinstance(scale, dict) else None),
        "scale_min": existing.scale_minimum
        == (scale.get("minimum") if isinstance(scale, dict) else None),
        "scale_max": existing.scale_maximum
        == (scale.get("maximum") if isinstance(scale, dict) else None),
        "reverse": existing.reverse in {None, False},
        "color": existing.style_color == expected_color,
        "line_style": existing.style_line_style in {None, "-"},
        "line_width": existing.style_line_width == expected_width,
        "alpha": existing.style_alpha in {None, 1.0},
    }
    return all(checks.values())


def build_preworker_semantic_publication_contract(
    plan: object,
    context: object,
) -> SemanticPublicationContract | None:
    """Build semantic expectations from host facts before any worker response."""
    section_tasks = tuple(getattr(plan, "section_tasks", ()))
    channel_items = tuple(
        item
        for task in section_tasks
        for item in task.obligations
        if item.owner_kind is OwnerKind.BINDING
        and item.field == "channel"
        and item.kind is not ObligationKind.PRESERVATION
    )
    if not any(not str(item.value).isupper() for item in channel_items):
        return None
    try:
        release = load_deployed_catalog_release()
    except SemanticCatalogTrustError as error:
        raise SectionWorkContractError(
            "semantic_catalog_unavailable",
            "Trusted semantic catalog release is unavailable.",
            details={"catalog_error": error.code},
        ) from error
    classifications: list[SemanticRequestClassification] = []
    expectations: list[ExpectedSemanticBinding] = []
    for task_index, task in enumerate(section_tasks):
        section_context = context.sections[task_index]
        for item in (
            item
            for item in task.obligations
            if item.owner_kind is OwnerKind.BINDING
            and item.field == "channel"
            and item.kind is not ObligationKind.PRESERVATION
        ):
            matches = tuple(
                rule
                for rule in release.catalog.request_term_rules
                if rule.status == "reviewed"
                and any(
                    normalize_request_term(term) == normalize_request_term(str(item.value))
                    for term in rule.terms
                )
            )
            if len(matches) != 1:
                classifications.append(
                    SemanticRequestClassification(
                        requirement_id=item.requirement_id,
                        request_kind="EXPLICIT_PHYSICAL"
                        if str(item.value).isupper()
                        else "UNRESOLVED",
                    )
                )
                continue
            fact, _track_handle, track_id, source_handle, binding_id = build_scalar_binding_slot(
                task, section_context
            )
            source = next(
                source for source in section_context.sources if source.handle == source_handle
            )
            scope_key = item.scope_key or task.scope_id
            if (
                scope_key is None
                or section_context.snapshot_id is None
                or source.revision_token is None
            ):
                raise SectionWorkContractError(
                    "semantic_binding_scope_missing",
                    "Semantic binding expectations require a bound scope and snapshot.",
                )
            expected = ExpectedSemanticBinding(
                request_kind="SEMANTIC_FAMILY",
                requirement_id=fact.requirement_id,
                request_sha256=fact.request_sha256,
                scope_key=scope_key,
                track_scope=fact.owner_ref,
                binding_slot=fact.slot_key or "request.binding.1",
                requested_term=str(fact.value),
                source_candidate_id=source.candidate_id,
                source_handle=source.handle,
                inspection_snapshot_id=section_context.snapshot_id,
                source_revision=source.revision_token,
                task_index=task_index,
                section_id=section_context.section_id or "",
                track_id=track_id,
                binding_id=binding_id,
            )
            classifications.append(
                SemanticRequestClassification(
                    requirement_id=fact.requirement_id,
                    request_kind="SEMANTIC_FAMILY",
                    expected_binding=expected,
                )
            )
            expectations.append(expected)
    if not expectations:
        return None
    contract = SemanticPublicationContract(
        expected_bindings=tuple(expectations),
        trusted_release=revalidate_deployed_catalog_release(release),
    )
    # Re-run the canonical compiler so its completeness and request-binding
    # checks remain the single semantic publication contract authority.
    from .obligations import compile_semantic_publication_contract

    compiled = compile_semantic_publication_contract(
        tuple(plan.obligations),
        tuple(classifications),
        trusted_release=contract.trusted_release,
    )
    return bind_semantic_publication_sources(compiled, context)


def _scale_target_identity(
    obligations: tuple[RequestObligation, ...],
    scale_owners: tuple[str, ...],
) -> str:
    """Keep request-owned scale evidence distinct from its target identity."""
    target_facts = tuple(
        item
        for item in obligations
        if item.owner_kind is OwnerKind.BINDING and item.field == "target"
    )
    if target_facts:
        if any(item.state is not ObligationState.SET for item in target_facts):
            raise SectionWorkContractError(
                "section_operation_target_unresolved",
                "Scale target evidence is unresolved or conflicting.",
            )
        values = tuple(dict.fromkeys(str(item.value) for item in target_facts))
        if len(values) != 1:
            raise SectionWorkContractError(
                "section_operation_target_ambiguous",
                "Scale target evidence identifies multiple bindings.",
            )
        return values[0]
    if len(scale_owners) == 1 and scale_owners[0].casefold() != "request":
        return scale_owners[0]
    raise SectionWorkContractError(
        "section_operation_target_unresolved",
        "Scale request has no independently grounded binding target.",
    )


def build_section_work_contract(
    task: SectionTask,
    section_context: ResolvedSectionContext,
    *,
    reconstruct_existing: bool = False,
) -> SectionWorkContract:
    """Project task obligations and host context into one deterministic contract."""
    obligations = tuple(task.obligations)
    invalid = [item for item in obligations if item.state is not ObligationState.SET]
    if invalid:
        raise SectionWorkContractError(
            "section_work_contract_unresolved",
            "Section work contract requires resolved explicit obligations.",
        )

    track_owner_names = tuple(
        dict.fromkeys(
            item.owner_ref
            for item in obligations
            if item.owner_kind in {OwnerKind.TRACK, OwnerKind.ARRAY_TRACK}
            and item.field != "target"
        )
    )
    handles: dict[str, str] = {}
    for owner in track_owner_names:
        handle = _work_handle(owner)
        previous = handles.get(handle)
        if not handle or previous is not None and previous != owner:
            raise SectionWorkContractError(
                "section_work_handle_collision",
                "Distinct request objects share one normalized semantic handle.",
            )
        handles[handle] = owner
    owner_order = sorted(
        track_owner_names,
        key=lambda owner: min(
            (item.start_byte for item in obligations if item.owner_ref == owner),
            default=0,
        ),
    )
    source_obligation = next(
        (item for item in obligations if item.owner_kind is OwnerKind.SOURCE),
        None,
    )
    selected_source_handle = (
        _source_handle(source_obligation.value, section_context)
        if source_obligation is not None
        else section_context.sources[0].handle
        if len(section_context.sources) == 1
        else None
    )
    selected_source_index = (
        _source_index(selected_source_handle, section_context)
        if selected_source_handle is not None
        else (0 if len(section_context.sources) == 1 else None)
    )
    work_tracks: list[SectionWorkTrack] = []
    work_bindings: list[SectionWorkBinding] = []
    for owner in owner_order:
        handle = _work_handle(owner)
        owned_tracks = [item for item in obligations if item.owner_ref == owner]
        track_kind = _unique_value(owned_tracks, "kind")
        if track_kind is None:
            track_kind = (
                "array"
                if any(item.owner_kind is OwnerKind.ARRAY_TRACK for item in owned_tracks)
                else None
            )
        if track_kind not in {"normal", "reference", "array"}:
            raise SectionWorkContractError(
                "section_work_track_kind_missing",
                "A required track kind is not determined by compiled obligations.",
            )
        explicit_title = _unique_value(owned_tracks, "title")
        track = SectionWorkTrack(
            handle=handle,
            title=str(explicit_title) if explicit_title is not None else None,
            kind=track_kind,
            width_mm=_unique_value(owned_tracks, "width_mm"),
            scale=_scale_from_items(owned_tracks, prefix="track_scale_"),
            vertical_main_visible=_unique_value(owned_tracks, "vertical_main_visible"),
            vertical_secondary_visible=_unique_value(owned_tracks, "vertical_secondary_visible"),
        )
        work_tracks.append(track)

        binding_facts = [
            item
            for item in obligations
            if item.owner_kind is OwnerKind.BINDING
            and item.kind is not ObligationKind.PRESERVATION
            and _track_handle_from_slot(item.slot_key, item.owner_ref) == handle
        ]
        slot_facts_by_key: dict[str, list[RequestObligation]] = {}
        for fact in binding_facts:
            if fact.slot_key is not None:
                slot_facts_by_key.setdefault(fact.slot_key, []).append(fact)
        unscoped = [fact for fact in binding_facts if fact.slot_key is None]
        if unscoped:
            channel_facts = [fact for fact in unscoped if fact.field == "channel"]
            if len(channel_facts) > 1:
                raise SectionWorkContractError(
                    "section_work_binding_ambiguous",
                    "Repeated channels require explicit ordered binding slots.",
                )
            if not slot_facts_by_key:
                owner_groups = {_work_handle(fact.owner_ref) for fact in unscoped}
                if len(owner_groups) > 1:
                    raise SectionWorkContractError(
                        "section_work_binding_ambiguous",
                        "Unslotted binding obligations do not identify one local binding.",
                    )
                slot_facts_by_key[f"{handle}.binding.1"] = unscoped
            elif channel_facts and len(unscoped) == 1:
                for slot_facts in slot_facts_by_key.values():
                    slot_facts.extend(channel_facts)
            elif len(slot_facts_by_key) == 1:
                next(iter(slot_facts_by_key.values())).extend(unscoped)
            else:
                raise SectionWorkContractError(
                    "section_work_binding_ambiguous",
                    "Unslotted obligations cannot be assigned across multiple bindings.",
                )
        slots = tuple(
            sorted(
                slot_facts_by_key,
                key=lambda slot: (
                    int(slot.rsplit(".binding.", 1)[-1])
                    if slot.rsplit(".binding.", 1)[-1].isdigit()
                    else 0,
                    slot,
                ),
            )
        )
        for index, slot in enumerate(slots, start=1):
            slot_facts = slot_facts_by_key[slot]
            values = {field: _unique_value(slot_facts, field) for field in _BINDING_FIELDS}
            channel = values.pop("channel")
            channel_kind = _channel_kind(
                channel,
                section_context,
                selected_source_index=selected_source_index,
            )
            if channel is None or channel_kind is None:
                raise SectionWorkContractError(
                    "section_work_channel_missing",
                    "A required binding channel is not present in inspected sources.",
                )
            scale = SectionWorkScale(
                kind=values.pop("scale_kind"),
                minimum=values.pop("scale_minimum"),
                maximum=values.pop("scale_maximum"),
                reverse=values.pop("scale_reverse"),
            )
            if not any(value is not None for value in scale.model_dump().values()):
                scale = None
            color = values.pop("color")
            if color is not None and str(color).strip().casefold() == "standard green":
                if selected_source_handle is None:
                    raise SectionWorkContractError(
                        "binding_color_source_unverified",
                        "Color defaults require one selected inspected source.",
                    )
                color = _resolve_scalar_binding_color(
                    str(color),
                    mnemonic=str(channel),
                    unit=_inspected_scalar_unit(
                        str(channel), section_context, selected_source_handle
                    ),
                )
            line_style_facts = [item for item in slot_facts if item.field == "line_style"]
            host_default_claims = [
                item
                for item in line_style_facts
                if any(
                    evidence.derivation == "HOST_STRUCTURAL_DEFAULT" for evidence in item.provenance
                )
            ]
            if host_default_claims and (
                len(host_default_claims) != 1
                or len(line_style_facts) != 1
                or channel_kind != "scalar"
                or not _is_host_default_solid_line_style(host_default_claims[0])
            ):
                raise SectionWorkContractError(
                    "section_work_default_ambiguous",
                    "A host line-style default is duplicated, conflicting, or not a curve slot.",
                )
            binding = SectionWorkBinding(
                handle=f"{handle}.binding.{index}",
                track_handle=handle,
                kind="raster" if channel_kind == "array" else "curve",
                channel=channel,
                label=values.pop("label"),
                scale=scale,
                color=color,
                line_width=values.pop("line_width"),
                line_style=values.pop("line_style"),
                alpha=values.pop("alpha"),
                raster_profile=values.pop("raster_profile"),
                raster_colormap=values.pop("raster_colormap"),
                colorbar_enabled=values.pop("colorbar_enabled"),
                colorbar_label=values.pop("colorbar_label"),
                colorbar_position=values.pop("colorbar_position"),
                sample_axis_enabled=values.pop("sample_axis_enabled"),
                sample_axis_unit=values.pop("sample_axis_unit"),
                sample_axis_minimum=values.pop("sample_axis_minimum"),
                sample_axis_maximum=values.pop("sample_axis_maximum"),
                sample_axis_tick_count=values.pop("sample_axis_tick_count"),
                sample_axis_source_origin=values.pop("sample_axis_source_origin"),
                sample_axis_source_step=values.pop("sample_axis_source_step"),
            )
            if host_default_claims:
                binding._host_default_line_style_obligation = host_default_claims[0]
            work_bindings.append(binding)
        if not slots:
            raise SectionWorkContractError(
                "section_work_binding_missing",
                "A required track has no compiled binding slot.",
            )

    scalar_binding: tuple[RequestObligation, str, str, str, str] | None = None
    scalar_track_creation: tuple[RequestObligation, str, str] | None = None
    if not work_tracks and any(
        item.owner_kind is OwnerKind.BINDING
        and item.field == "channel"
        and item.kind is not ObligationKind.PRESERVATION
        for item in obligations
    ):
        _track_handle, _track_id, create_next = _resolve_scalar_binding_track(task, section_context)
        if create_next:
            scalar_track_creation = _scalar_binding_next_track_slot(task, section_context)
            fact, track_handle, selected_source_handle = scalar_track_creation
            work_tracks.append(SectionWorkTrack(handle=track_handle, kind="normal"))
            explicit_color = _unique_value(list(task.obligations), "color")
            if explicit_color is not None:
                explicit_color = _resolve_scalar_binding_color(
                    str(explicit_color),
                    mnemonic=str(fact.value),
                    unit=_inspected_scalar_unit(
                        str(fact.value), section_context, selected_source_handle
                    ),
                )
            work_bindings.append(
                SectionWorkBinding(
                    handle="request.binding.1",
                    track_handle=track_handle,
                    requirement_id=fact.requirement_id,
                    kind="curve",
                    channel=str(fact.value),
                    color=str(explicit_color) if explicit_color is not None else None,
                )
            )
        else:
            scalar_binding = build_scalar_binding_slot(task, section_context)
            fact, track_handle, _track_id, selected_source_handle, host_binding_id = scalar_binding
            target_handle = track_handle
            explicit_color = _unique_value(list(task.obligations), "color")
            if explicit_color is not None:
                explicit_color = _resolve_scalar_binding_color(
                    str(explicit_color),
                    mnemonic=str(fact.value),
                    unit=_inspected_scalar_unit(
                        str(fact.value), section_context, selected_source_handle
                    ),
                )
            work_bindings.append(
                SectionWorkBinding(
                    handle=fact.slot_key or "request.binding.1",
                    track_handle=track_handle,
                    requirement_id=fact.requirement_id,
                    host_binding_id=host_binding_id,
                    kind="curve",
                    channel=str(fact.value),
                    color=str(explicit_color) if explicit_color is not None else None,
                )
            )

    fill_facts = [item for item in obligations if item.owner_kind is OwnerKind.FILL]
    scale_only = bool(obligations) and all(
        (
            item.owner_kind is OwnerKind.BINDING
            and item.field in {"scale_kind", "scale_minimum", "scale_maximum", "scale_reverse"}
        )
        or (item.owner_kind is OwnerKind.BINDING and item.field == "target")
        or (item.owner_kind is OwnerKind.SECTION and item.field == "target")
        or (item.owner_kind is OwnerKind.SOURCE and item.field == "source")
        for item in obligations
    )
    if fill_facts:
        required_action: Literal[
            "reconstruct",
            "add_track",
            "add_tracks",
            "update_curve_scale",
            "add_fill",
            "add_binding",
        ] = "add_fill"
    elif scalar_track_creation is not None:
        required_action = "add_track"
    elif scalar_binding is not None:
        required_action = "add_binding"
    elif scale_only and section_context.section_id is not None:
        required_action = "update_curve_scale"
    elif reconstruct_existing and work_tracks:
        required_action = "reconstruct"
    elif section_context.section_id is not None and len(work_tracks) == 1:
        required_action = "add_track"
    elif section_context.section_id is not None and len(work_tracks) > 1:
        required_action = "add_tracks"
    elif work_tracks:
        required_action = "reconstruct"
    else:
        raise SectionWorkContractError(
            "section_work_action_ambiguous", "Section task shape does not select one safe action."
        )

    target_obligation = next(
        (
            item
            for item in obligations
            if item.owner_kind is OwnerKind.SECTION and item.field == "target"
        ),
        None,
    )
    target_title = (
        str(target_obligation.value)
        if target_obligation is not None
        else task.existing_section_hint
    )
    target = SectionWorkTarget(
        kind="existing_section" if section_context.section_id is not None else "new_section",
        title=target_title,
        handle=section_context.section_handle,
    )
    target_handle = None
    if scalar_binding is not None:
        target_handle = scalar_binding[1]
    elif scalar_track_creation is not None:
        target_handle = scalar_track_creation[1]
    required_scale = None
    required_fill = None
    if required_action == "update_curve_scale":
        scale_fields = {"scale_kind", "scale_minimum", "scale_maximum", "scale_reverse"}
        owner_names = tuple(
            dict.fromkeys(
                item.owner_ref
                for item in obligations
                if item.owner_kind is OwnerKind.BINDING and item.field in scale_fields
            )
        )
        if len(owner_names) != 1:
            raise SectionWorkContractError(
                "section_work_target_ambiguous", "Scale update must identify one existing curve."
            )
        target_identity = _scale_target_identity(tuple(obligations), owner_names)
        target_handle = _exact_existing_curve_handle(target_identity, section_context)
        curve_index = int(target_handle.removeprefix("curve-")) - 1
        if not existing_curve_matches_source_obligations(
            section_context.existing_curves[curve_index], obligations, section_context
        ):
            raise SectionWorkContractError(
                "section_work_scale_source_mismatch",
                "Requested scale source does not match the inspected existing curve.",
            )
        required_scale = _scale_from_items(list(obligations))
        if (
            required_scale is None
            or required_scale.minimum is None
            or required_scale.maximum is None
        ):
            raise SectionWorkContractError(
                "section_work_scale_incomplete", "Scale update lacks explicit numeric bounds."
            )
    elif required_action == "add_fill":
        if any(item.field == "baseline" for item in fill_facts):
            target_handle, _ = _baseline_fill_target(fill_facts, section_context)
            required_fill = {
                item.field: item.value for item in fill_facts if item.field != "target"
            }
        elif any(item.field == "other_binding" for item in fill_facts):
            target_handle, other_handle, _ = _between_curves_fill_targets(
                fill_facts, obligations, section_context
            )
            required_fill = {
                item.field: item.value
                for item in fill_facts
                if item.field in {"kind", "color", "alpha"}
            }
            required_fill["other_binding"] = other_handle
        else:
            target_obligation = next(
                (
                    item
                    for item in obligations
                    if item.owner_kind is OwnerKind.BINDING and item.field == "target"
                ),
                None,
            )
            if target_obligation is None:
                if len(section_context.existing_curves) != 1:
                    raise SectionWorkContractError(
                        "section_work_target_ambiguous",
                        "Fill target is not uniquely grounded by the existing context.",
                    )
                target_handle = "curve-1"
            else:
                target_handle = _existing_curve_handle(
                    str(target_obligation.value), section_context
                )
            required_fill = {
                item.field: item.value for item in fill_facts if item.field in {"color", "alpha"}
            }

    source_handle = (
        selected_source_handle
        if required_action in {"reconstruct", "add_track", "add_tracks", "add_binding"}
        else None
    )

    sources = tuple(
        SectionWorkSource(
            handle=source.handle,
            name=_source_name(source),
            format=source.source_format,
            inspection_state=source.inspection_state,
            channels=tuple(
                SectionWorkChannel(
                    mnemonic=channel.mnemonic,
                    request_mnemonic=_channel_request_mnemonic(channel),
                    kind=channel.kind,
                    unit=channel.unit,
                )
                for channel in source.channels
            ),
        )
        for index, source in enumerate(section_context.sources)
    )
    preservation_rules = (
        ("preserve_existing_section_identity", "preserve_unrequested_existing_tracks")
        if section_context.section_id is not None
        else ()
    )
    return SectionWorkContract(
        snapshot_id=section_context.snapshot_id,
        target=target,
        required_action=required_action,
        required_tracks=tuple(work_tracks),
        required_bindings=tuple(work_bindings),
        source_handle=source_handle,
        target_handle=target_handle,
        required_scale=required_scale,
        required_fill=required_fill,
        source_facts=sources,
        preservation_rules=preservation_rules,
    )


def build_section_operation_contract(
    task: SectionTask,
    section_context: ResolvedSectionContext,
) -> SectionOperationContract:
    """Ground the planner inventory against request facts and one snapshot."""
    if not section_context.snapshot_id:
        raise SectionWorkContractError(
            "section_operation_snapshot_missing", "Operation contract requires a bound snapshot."
        )
    if not task.scope_ref:
        raise SectionWorkContractError(
            "section_operation_scope_missing", "Operation contract requires a declared scope."
        )
    if not task.operations:
        raise SectionWorkContractError(
            "section_operation_inventory_missing", "Section task has no semantic operations."
        )
    if len(task.operations) > MAX_SECTION_SEMANTIC_OPERATIONS:
        raise SectionWorkContractError(
            "section_operation_budget_exceeded",
            "Section operation inventory exceeds the bounded contract limit.",
        )
    if len({item.local_ref for item in task.operations}) != len(task.operations):
        raise SectionWorkContractError(
            "section_operation_duplicate_ref",
            "Section operation refs must be unique.",
        )

    obligations = tuple(task.obligations)
    if any(item.state is not ObligationState.SET for item in obligations):
        raise SectionWorkContractError(
            "section_operation_requirements_unresolved",
            "Operation contract requires resolved explicit request facts.",
        )
    request_hashes = {item.request_sha256 for item in obligations}
    if len(request_hashes) != 1:
        raise SectionWorkContractError(
            "section_operation_request_identity_invalid",
            "Section requirements do not share one authoritative request identity.",
        )
    request_sha256 = next(iter(request_hashes))
    track_owners = tuple(
        dict.fromkeys(
            item.owner_ref
            for item in obligations
            if item.owner_kind in {OwnerKind.TRACK, OwnerKind.ARRAY_TRACK}
            and item.field != "target"
        )
    )
    scale_fields = {"scale_kind", "scale_minimum", "scale_maximum", "scale_reverse"}
    scale_only = bool(obligations) and all(
        (item.owner_kind is OwnerKind.BINDING and item.field in scale_fields)
        or (item.owner_kind is OwnerKind.BINDING and item.field == "target")
        or (item.owner_kind is OwnerKind.SECTION and item.field == "target")
        or (item.owner_kind is OwnerKind.SOURCE and item.field == "source")
        for item in obligations
    )
    scale_facts = tuple(
        item
        for item in obligations
        if scale_only and item.owner_kind is OwnerKind.BINDING and item.field in scale_fields
    )
    scale_owners = tuple(dict.fromkeys(item.owner_ref for item in scale_facts))
    if scale_owners and (len(scale_owners) != 1 or track_owners):
        raise SectionWorkContractError(
            "section_operation_combination_unsupported",
            "Scale updates must target one existing binding without track operations.",
        )

    def field_matches(left: object, right: object) -> bool:
        if isinstance(left, str) and isinstance(right, str):
            return left.casefold().strip() == right.casefold().strip()
        return left == right

    def track_owner(operation: SemanticOperation) -> str | None:
        candidates = {
            _work_handle(value)
            for value in (operation.semantic_ref, operation.target_clue)
            if value
        }
        exact = [owner for owner in track_owners if _work_handle(owner) in candidates]
        if len(exact) == 1:
            return exact[0]
        title_values = [item.value for item in operation.field_values if item.field == "title"]
        if len(title_values) == 1:
            titled = [
                owner
                for owner in track_owners
                if any(
                    item.owner_ref == owner
                    and item.field == "title"
                    and field_matches(item.value, title_values[0])
                    for item in obligations
                )
            ]
            if len(titled) == 1:
                return titled[0]
        return None

    operation_ids = {
        item.local_ref: hashlib.sha256(f"{task.scope_ref}:{item.local_ref}".encode()).hexdigest()[
            :24
        ]
        for item in task.operations
    }
    semantic_operation_ids = {
        item.semantic_ref: operation_ids[item.local_ref]
        for item in task.operations
        if item.semantic_ref is not None
    }
    entries: list[WorkerOperationContractEntry] = []
    assigned_track_owners: set[str] = set()
    assigned_scale_owners: set[str] = set()
    assigned_scale_targets: set[str] = set()
    fill_facts = [item for item in obligations if item.owner_kind is OwnerKind.FILL]
    for operation in task.operations:
        if operation.scope_ref != task.scope_ref:
            raise SectionWorkContractError(
                "section_operation_scope_mismatch",
                "Operation inventory crosses its declared section scope.",
            )

        operation_type = _section_operation_type(operation)
        scalar_track_creation = False
        owner: str | None = None
        requested_scale: SectionWorkScale | None = None
        target_handle: str | None = None
        binding_id: str | None = None
        requested_channel: str | None = None
        source_handle: str | None = None
        operation_facts: list[RequestObligation] = []
        if operation_type == "ADD_FILL":
            if len(task.operations) != 1 or operation.parent_ref is not None:
                raise SectionWorkContractError(
                    "section_operation_unsupported",
                    "A split fill must target one existing curve.",
                )
            target_handle, curve = _baseline_fill_target(fill_facts, section_context)
            if operation.target_clue is not None and operation.target_clue != curve.channel:
                raise SectionWorkContractError(
                    "section_operation_fill_target_unresolved",
                    "Fill proposal differs from the request's exact curve target.",
                )
            binding_id, requested_channel, source_handle = (
                curve.binding_id,
                curve.channel,
                curve.source_handle,
            )
            operation_facts = fill_facts
        elif operation_type == "ADD_BINDING":
            if len(task.operations) != 1:
                raise SectionWorkContractError(
                    "binding_cardinality_unsupported",
                    "HOST-02 admits exactly one sparse binding operation.",
                )
            _handle, _track_id, create_next = _resolve_scalar_binding_track(task, section_context)
            if create_next:
                fact, target_handle, source_handle = _scalar_binding_next_track_slot(
                    task, section_context
                )
                operation_type = "ADD_TRACK"
                scalar_track_creation = True
                operation_facts = list(_scalar_binding_facts(task))
            else:
                fact, target_handle, _track_id, source_handle, binding_id = (
                    build_scalar_binding_slot(task, section_context)
                )
                operation_facts = list(_scalar_binding_facts(task))
            requested_channel = str(fact.value)
            channel_fields = [item for item in operation.field_values if item.field == "channel"]
            if channel_fields and (
                len(channel_fields) != 1 or channel_fields[0].value != fact.value
            ):
                raise SectionWorkContractError(
                    "section_operation_field_coverage_incomplete",
                    "Binding operation must carry the exact request channel term.",
                )
        elif operation_type == "UPDATE_CURVE_SCALE":
            if not scale_owners:
                raise SectionWorkContractError(
                    "section_operation_unsupported",
                    "Binding updates are supported only for request-authorized scale changes.",
                )
            target_identity = _scale_target_identity(obligations, scale_owners)
            operation_target = (
                " ".join(operation.target_clue.casefold().split())
                if operation.target_clue is not None
                else None
            )
            if operation_target != " ".join(target_identity.casefold().split()):
                raise SectionWorkContractError(
                    "section_operation_target_unresolved",
                    "Scale operation target differs from request-bound target evidence.",
                )
            owner = scale_owners[0]
            if owner in assigned_scale_owners or target_identity in assigned_scale_targets:
                raise SectionWorkContractError(
                    "section_operation_duplicate_target",
                    "Multiple operations target the same request-authorized binding.",
                )
            assigned_scale_owners.add(owner)
            assigned_scale_targets.add(target_identity)
            facts = [item for item in scale_facts if item.owner_ref == owner]
            proposal_fields = [item.field for item in operation.field_values]
            expected_fields = {item.field for item in facts}
            if (
                not proposal_fields
                or len(proposal_fields) != len(set(proposal_fields))
                or not set(proposal_fields).issubset(expected_fields)
            ):
                raise SectionWorkContractError(
                    "section_operation_field_coverage_incomplete",
                    "Scale operation fields do not exactly cover request-authorized scale facts.",
                )
            requested_scale = _scale_from_items(facts)
            if (
                requested_scale is None
                or requested_scale.minimum is None
                or requested_scale.maximum is None
            ):
                raise SectionWorkContractError(
                    "section_operation_scale_invalid",
                    "Scale operation lacks explicit numeric bounds.",
                )
            try:
                SemanticScale.model_validate(requested_scale.model_dump(exclude_none=True))
            except ValueError:
                raise SectionWorkContractError(
                    "section_operation_scale_invalid",
                    "Scale operation contains invalid presentation scale values.",
                ) from None
            target_handle = _exact_existing_curve_handle(target_identity, section_context)
        elif operation.object_kind == "track":
            owner = track_owner(operation)
            if owner is None:
                raise SectionWorkContractError(
                    "section_operation_target_unresolved",
                    "Track operation does not resolve to one request-owned track.",
                )
            if owner in assigned_track_owners:
                raise SectionWorkContractError(
                    "section_operation_duplicate_target",
                    "Multiple operations target the same request-owned track.",
                )
            assigned_track_owners.add(owner)
            target_handle = _work_handle(owner)

        facts = [
            item
            for item in obligations
            if owner is not None
            and item.owner_ref == owner
            and item.owner_kind in {OwnerKind.TRACK, OwnerKind.ARRAY_TRACK, OwnerKind.BINDING}
        ]
        if operation_type in {"ADD_BINDING", "ADD_FILL"} or scalar_track_creation:
            facts = operation_facts
        for proposal in operation.field_values:
            matching_facts = [item for item in facts if item.field == proposal.field]
            if (
                not matching_facts
                or proposal.state != "SET"
                or not any(field_matches(item.value, proposal.value) for item in matching_facts)
            ):
                raise SectionWorkContractError(
                    "section_operation_field_mismatch",
                    "Planner operation fields conflict with request-authoritative facts.",
                )

        if operation.condition is not None:
            raise SectionWorkContractError(
                "section_operation_condition_unauthorized",
                "The request contract does not authorize conditional operation omission.",
            )
        requirement_ids = [item.requirement_id for item in facts if item.requirement_id]
        if operation_type == "UPDATE_CURVE_SCALE":
            requirement_ids.extend(
                item.requirement_id
                for item in obligations
                if item.owner_kind is OwnerKind.BINDING
                and item.field == "target"
                and item.value == target_identity
                and item.requirement_id
            )
        entry = WorkerOperationContractEntry(
            operation_id=operation_ids[operation.local_ref],
            operation_ref=operation.local_ref,
            operation_type=operation_type,
            scope_ref=task.scope_ref,
            target_handle=target_handle,
            requested_scale=requested_scale,
            binding_id=binding_id,
            requested_channel=requested_channel,
            source_handle=source_handle,
            parent_operation_id=(
                semantic_operation_ids.get(operation.parent_ref)
                if operation.parent_ref is not None
                else None
            ),
            condition_predicate=(
                operation.condition.predicate if operation.condition is not None else None
            ),
            condition_result="UNCONDITIONAL",
            requirement_ids=tuple(dict.fromkeys(requirement_ids)),
        )
        entries.append(entry)

    required_track_owners = set(track_owners)
    if assigned_track_owners != required_track_owners:
        raise SectionWorkContractError(
            "section_operation_coverage_incomplete",
            "Operation inventory does not cover every request-owned track exactly once.",
        )
    if assigned_scale_owners != set(scale_owners):
        raise SectionWorkContractError(
            "section_operation_coverage_incomplete",
            "Operation inventory does not cover every request-owned scale update exactly once.",
        )
    if any(item.field == "baseline" for item in fill_facts) and not any(
        item.operation_type == "ADD_FILL" for item in entries
    ):
        raise SectionWorkContractError(
            "section_operation_coverage_incomplete", "Operation inventory omits the requested fill."
        )
    ordering: list[tuple[str, str, str]] = []
    for item in task.operations:
        if item.anchor_ref is None:
            continue
        anchor_operation_id = semantic_operation_ids.get(item.anchor_ref)
        if anchor_operation_id is None:
            raise SectionWorkContractError(
                "section_operation_order_unresolved",
                "Ordering constraint references an unknown operation.",
            )
        ordering.append((operation_ids[item.local_ref], item.relation or "", anchor_operation_id))
    schema_bytes = json.dumps(
        WorkerOperationContractEntry.model_json_schema(),
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return SectionOperationContract(
        request_sha256=request_sha256,
        scope_ref=task.scope_ref,
        snapshot_id=section_context.snapshot_id,
        operations=tuple(entries),
        operation_schema_sha256=hashlib.sha256(schema_bytes).hexdigest(),
        ordering_constraints=tuple(ordering),
    )


def _report_field_key(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value).casefold())


_REPORT_FIELD_ALIASES = {
    "drillingandlogdatum": "measuredfrom",
    "logmeasuredfrom": "measuredfrom",
    "kb": "elevationkb",
    "gl": "elevationgl",
    "df": "elevationdf",
    "density": "fluiddensity",
    "topinterval": "toploginterval",
    "bottominterval": "bottomloginterval",
    "fluid": "fluidtype",
    "run": "runnumber",
}
_REPORT_FIELD_KEYS = {
    *(_report_field_key(label) for label in _REPORT_METADATA_LABELS),
    *_REPORT_FIELD_ALIASES.values(),
}


def resolve_report_metadata(
    obligations: tuple[RequestObligation, ...],
    context: ReportContext,
    *,
    stale: bool = False,
) -> tuple[ReportMetadataBinding, ...]:
    """Resolve facts independently, then reject incompatible claims on one slot."""
    results: list[ReportMetadataBinding] = []
    for fact in obligations:
        if fact.owner_kind is not OwnerKind.REPORT or fact.field != "metadata":
            continue
        key = _report_field_key(fact.owner_ref)
        field = _REPORT_FIELD_ALIASES.get(key, key)
        result = ReportMetadataBinding(
            fact=fact,
            semantic_field=field,
            snapshot_id=context.snapshot_id,
            status="unsupported",
            diagnostic="Report metadata field or state is unsupported.",
        )
        if stale:
            result = result.model_copy(
                update={"status": "stale", "diagnostic": "Report slot inspection is stale."}
            )
        elif fact.state is ObligationState.CONFLICTING:
            result = result.model_copy(
                update={
                    "status": "conflict",
                    "diagnostic": "Request contains conflicting report facts.",
                }
            )
        elif field not in _REPORT_FIELD_KEYS or fact.state is not ObligationState.SET:
            pass
        elif not context.snapshot_id or not context.header_slots:
            result = result.model_copy(
                update={
                    "status": "uninspected",
                    "diagnostic": "Report metadata lacks sufficient bound header inspection.",
                }
            )
        else:
            matches = []
            for slot in context.header_slots:
                slot_key = _report_field_key(slot.key)
                # A known canonical key takes precedence over its display label.
                identity = (
                    slot_key if slot_key in _REPORT_FIELD_KEYS else _report_field_key(slot.label)
                )
                if _REPORT_FIELD_ALIASES.get(identity, identity) == field:
                    matches.append(slot)
            if not matches:
                result = result.model_copy(
                    update={
                        "status": "absent",
                        "diagnostic": "Inspected header lacks the requested metadata destination.",
                    }
                )
            elif len(matches) != 1:
                result = result.model_copy(
                    update={
                        "status": "ambiguous",
                        "diagnostic": "Multiple inspected slots match the report metadata field.",
                    }
                )
            else:
                slot_id = matches[0].slot_id
                general = slot_id in context.general_slot_ids
                detail = slot_id in context.detail_slot_ids
                if general != detail:
                    result = result.model_copy(
                        update={
                            "status": "resolved",
                            "slot_id": slot_id,
                            "group": "general" if general else "detail",
                            "diagnostic": "Report metadata is bound to one inspected slot.",
                        }
                    )
                else:
                    result = result.model_copy(
                        update={
                            "slot_id": slot_id,
                            "diagnostic": "Inspected slot has no unique authorized metadata group.",
                        }
                    )
        results.append(result)

    claims: dict[str, set[tuple[str, str]]] = {}
    for result in results:
        if result.status == "resolved" and result.slot_id is not None:
            claims.setdefault(result.slot_id, set()).add(
                (result.semantic_field, str(result.fact.value))
            )
    resolved = tuple(
        result.model_copy(
            update={
                "status": "conflict",
                "diagnostic": "Conflicting report facts claim the same inspected slot.",
            }
        )
        if result.slot_id is not None and len(claims.get(result.slot_id, ())) > 1
        else result
        for result in results
    )
    if context.metadata_bindings is None or stale:
        return resolved
    if context.metadata_bindings != resolved:
        return resolve_report_metadata(obligations, context, stale=True)
    return context.metadata_bindings


def build_report_operation_contract(
    task: ReportTask,
    report_context: ReportContext,
) -> ReportOperationContract:
    """Bind report operation refs to obligation-backed report slots or fields."""
    if not report_context.snapshot_id:
        raise SectionWorkContractError(
            "report_operation_snapshot_missing", "Report contract requires a bound snapshot."
        )
    if not task.operations:
        raise SectionWorkContractError(
            "report_operation_inventory_missing", "Report task has no semantic operations."
        )

    obligations = tuple(
        item
        for item in task.obligations
        if item.owner_kind is OwnerKind.REPORT and item.state is ObligationState.SET
    )
    metadata_bindings = resolve_report_metadata(task.obligations, report_context)
    for binding in metadata_bindings:
        if binding.status != "resolved":
            raise SectionWorkContractError(f"report_metadata_{binding.status}", binding.diagnostic)
    request_hashes = {item.request_sha256 for item in obligations}
    if len(request_hashes) != 1:
        raise SectionWorkContractError(
            "report_operation_request_identity_invalid",
            "Report obligations do not share one authoritative request identity.",
        )
    request_sha256 = next(iter(request_hashes))

    normalized = _report_field_key

    def target_for(item: RequestObligation) -> str:
        if item.field == "metadata":
            binding = next(binding for binding in metadata_bindings if binding.fact == item)
            return f"{binding.group}.{binding.slot_id}"
        if item.field == "service_title":
            if not item.slot_key or item.slot_key not in {
                f"service_title.{index}"
                for index in range(1, len(report_context.service_title_slot_ids) + 1)
            }:
                raise SectionWorkContractError(
                    "report_operation_slot_missing",
                    "Service-title requirement lacks an inspected output slot.",
                )
            index = int(item.slot_key.rsplit(".", maxsplit=1)[-1]) - 1
            return f"service_title.{report_context.service_title_slot_ids[index]}"
        if item.field == "remark":
            if not item.slot_key or not item.slot_key.startswith("remark."):
                raise SectionWorkContractError(
                    "report_operation_slot_missing",
                    "Remark requirement lacks a request-local ordered slot.",
                )
            return item.slot_key
        return f"report.{item.field}"

    entries: list[ReportOperationContractEntry] = []
    used_requirements: set[str] = set()
    seen_refs: set[str] = set()
    for operation in task.operations:
        if operation.local_ref in seen_refs:
            raise SectionWorkContractError(
                "report_operation_duplicate_ref", "Report operation refs must be unique."
            )
        seen_refs.add(operation.local_ref)
        if operation.object_kind not in {"report_field", "service_title", "remark"}:
            raise SectionWorkContractError(
                "report_operation_unsupported",
                "Report task contains an operation outside report-owned object kinds.",
            )
        if not operation.field_values:
            raise SectionWorkContractError(
                "report_operation_fields_missing",
                "Report operation has no inspected postcondition to verify.",
            )
        for proposed in operation.field_values:
            candidates = [
                item
                for item in obligations
                if item.requirement_id not in used_requirements
                and item.field == proposed.field
                and item.value == proposed.value
            ]
            clues = {
                normalized(value)
                for value in (operation.semantic_ref, operation.target_clue)
                if value
            }
            if len(candidates) > 1 and clues:
                candidates = [
                    item
                    for item in candidates
                    if normalized(item.owner_ref) in clues or normalized(item.slot_key) in clues
                ]
            if len(candidates) != 1:
                raise SectionWorkContractError(
                    "report_operation_fact_unresolved",
                    "Report operation does not resolve to exactly one request obligation.",
                )
            fact = candidates[0]
            allowed_fields = {
                "report_field": {
                    "title",
                    "subtitle",
                    "metadata",
                    "tail_enabled",
                    "depth_presentation_allowed",
                    "page_presentation_allowed",
                    "remark",
                    "service_title",
                },
                "service_title": {"service_title"},
                "remark": {"remark"},
            }[operation.object_kind]
            if fact.field not in allowed_fields:
                raise SectionWorkContractError(
                    "report_operation_field_kind_mismatch",
                    "Report operation kind does not own the requested field.",
                )
            used_requirements.add(fact.requirement_id)
            entries.append(
                ReportOperationContractEntry(
                    operation_ref=operation.local_ref,
                    field=fact.field,
                    target=target_for(fact),
                    value=fact.value,
                    requirement_id=fact.requirement_id,
                    order_index=(
                        int(fact.slot_key.rsplit(".", maxsplit=1)[-1])
                        if fact.field in {"service_title", "remark"} and fact.slot_key
                        else None
                    ),
                )
            )

    expected_requirements = {item.requirement_id for item in obligations}
    if used_requirements != expected_requirements:
        raise SectionWorkContractError(
            "report_operation_coverage_incomplete",
            "Report operations do not cover every request-owned report obligation exactly.",
        )

    known_refs = {item.local_ref for item in task.operations}
    ordering: list[tuple[str, str, str]] = []
    for constraint in task.presentation_constraints:
        if (
            constraint.scope_ref != "report"
            or constraint.item_ref not in known_refs
            or constraint.anchor_ref not in known_refs
        ):
            raise SectionWorkContractError(
                "report_operation_order_unresolved",
                "Report presentation order references an unknown operation or scope.",
            )
        ordering.append((constraint.item_ref, constraint.relation, constraint.anchor_ref))
    return ReportOperationContract(
        request_sha256=request_sha256,
        snapshot_id=report_context.snapshot_id,
        entries=tuple(entries),
        ordering_constraints=tuple(ordering),
        metadata_bindings=metadata_bindings,
    )


def _section_operation_type(
    operation: SemanticOperation,
) -> Literal["ADD_TRACK", "ADD_BINDING", "UPDATE_CURVE_SCALE", "ADD_FILL"]:
    """Recognize operation families before binding them to request authority."""
    if operation.verb == "CREATE" and operation.object_kind == "track":
        return "ADD_TRACK"
    if operation.verb == "CREATE" and operation.object_kind == "binding":
        if operation.parent_ref is not None:
            raise SectionWorkContractError(
                "section_operation_parent_unsupported",
                "Sparse binding creation cannot use a parent operation.",
            )
        return "ADD_BINDING"
    if operation.verb == "SET" and operation.object_kind == "binding":
        return "UPDATE_CURVE_SCALE"
    if operation.verb == "CREATE" and operation.object_kind == "fill":
        return "ADD_FILL"
    raise SectionWorkContractError(
        "section_operation_unsupported",
        "The section operation contract does not support this operation kind.",
    )


def validate_section_action_contract(
    action: object,
    contract: SectionWorkContract,
    operation_contract: SectionOperationContract | None = None,
    *,
    allow_omitted_binding_color: bool = False,
    task_obligations: tuple[RequestObligation, ...] = (),
    current_snapshot_id: str | None = None,
) -> None:
    """Reject provider output that violates the deterministic work contract."""
    if getattr(action, "action", None) != contract.required_action:
        raise SectionWorkContractError(
            "worker_contract_action_mismatch", "Section response used an unauthorized action."
        )
    if contract.required_action == "reconstruct":
        section = action.section
        if contract.target.title is not None and section.title != contract.target.title:
            raise SectionWorkContractError(
                "worker_contract_target_mismatch", "Section response changed the required target."
            )
        allowed_sources = {source.handle for source in contract.source_facts}
        if section.source_candidate not in allowed_sources or (
            contract.source_handle is not None
            and section.source_candidate != contract.source_handle
        ):
            raise SectionWorkContractError(
                "worker_contract_source_mismatch",
                "Section response selected an unknown source handle.",
            )
        tracks = tuple(section.tracks)
    elif contract.required_action == "add_track":
        tracks = (action.track,)
        if contract.target_handle is not None:
            if (
                operation_contract is None
                or operation_contract.snapshot_id != contract.snapshot_id
                or operation_contract.omitted_operations
                or len(operation_contract.operations) != 1
            ):
                raise SectionWorkContractError(
                    "worker_operation_contract_identity_mismatch",
                    "The state-dependent track prerequisite lacks one current operation.",
                )
            operation = operation_contract.operations[0]
            expected_binding = contract.required_bindings[0]
            if (
                operation.operation_type != "ADD_TRACK"
                or operation.target_handle != contract.target_handle
                or operation.requested_channel != expected_binding.channel
                or operation.source_handle != contract.source_handle
                or not operation.requirement_ids
                or operation.requirement_ids[0] != expected_binding.requirement_id
                or len(operation.requirement_ids)
                != (2 if expected_binding.color is not None else 1)
            ):
                raise SectionWorkContractError(
                    "worker_operation_contract_target_mismatch",
                    "The track prerequisite differs from the authorized scalar objective.",
                )
    elif contract.required_action == "add_tracks":
        patches = tuple(action.operations)
        tracks = tuple(item.track for item in patches)
        if operation_contract is None:
            raise SectionWorkContractError(
                "worker_operation_contract_missing",
                "Sparse track batches require an authoritative operation contract.",
            )
        if (
            not operation_contract.operations
            or operation_contract.snapshot_id != contract.snapshot_id
            or any(
                item.scope_ref != operation_contract.scope_ref
                for item in operation_contract.operations
            )
        ):
            raise SectionWorkContractError(
                "worker_operation_contract_identity_mismatch",
                "Operation contract is empty or not bound to the work snapshot.",
            )
        if any(
            item.operation_type != "ADD_TRACK"
            for item in (*operation_contract.operations, *operation_contract.omitted_operations)
        ):
            raise SectionWorkContractError(
                "worker_operation_combination_unsupported",
                "The response shape cannot cover every operation in this section task.",
            )
        if {item.operation_ref for item in operation_contract.operations}.intersection(
            item.operation_ref for item in operation_contract.omitted_operations
        ):
            raise SectionWorkContractError(
                "worker_operation_set_mismatch",
                "An operation cannot be both admitted and conditionally omitted.",
            )
        expected_by_ref = {item.operation_ref: item for item in operation_contract.operations}
        actual_refs = tuple(item.operation_ref for item in patches)
        expected_refs = tuple(item.operation_ref for item in operation_contract.operations)
        if len(actual_refs) != len(set(actual_refs)) or set(actual_refs) != set(expected_refs):
            raise SectionWorkContractError(
                "worker_operation_set_mismatch",
                "Track patch operation refs differ from the authorized operation set.",
            )
        if any(
            patch.track.semantic_id != expected_by_ref[patch.operation_ref].target_handle
            for patch in patches
        ):
            raise SectionWorkContractError(
                "worker_operation_target_mismatch",
                "A track patch is assigned to the wrong authorized operation.",
            )
        if actual_refs != expected_refs:
            raise SectionWorkContractError(
                "worker_operation_order_mismatch",
                "Track patches do not preserve the authorized operation order.",
            )
    elif contract.required_action == "add_binding":
        if operation_contract is None or len(operation_contract.operations) != 1:
            raise SectionWorkContractError(
                "worker_operation_contract_missing",
                "Sparse binding creation requires one authoritative operation.",
            )
        if len(contract.required_bindings) != 1:
            raise SectionWorkContractError(
                "binding_cardinality_unsupported",
                "HOST-02 requires one expected scalar binding slot.",
            )
        expected = contract.required_bindings[0]
        operation = operation_contract.operations[0]
        if (
            operation.operation_type != "ADD_BINDING"
            or operation.target_handle != contract.target_handle
            or operation.binding_id != expected.host_binding_id
            or not operation.requirement_ids
            or operation.requirement_ids[0] != expected.requirement_id
            or len(operation.requirement_ids) != (2 if expected.color is not None else 1)
            or operation.source_handle != contract.source_handle
            or operation.requested_channel != expected.channel
            or operation_contract.snapshot_id != contract.snapshot_id
        ):
            raise SectionWorkContractError(
                "worker_operation_contract_target_mismatch",
                "Binding operation contract differs from the host slot.",
            )
        if (
            action.target.handle != contract.target_handle
            or action.binding.semantic_id != expected.handle
            or action.binding.kind != "curve"
            or action.binding.channel != expected.channel
            or action.binding.label is not None
            or action.binding.scale is not None
            or (
                action.binding.style is not None
                and (
                    expected.color is None
                    or (
                        action.binding.style.color != expected.color
                        and not (
                            allow_omitted_binding_color
                            and "color" not in action.binding.style.model_fields_set
                        )
                    )
                    or any(
                        getattr(action.binding.style, field) is not None
                        for field in (
                            "line_style",
                            "line_width",
                            "alpha",
                            "fill_color",
                            "fill_alpha",
                            "colormap",
                        )
                    )
                )
            )
        ):
            raise SectionWorkContractError(
                "worker_contract_binding_mismatch",
                "Sparse binding response changed the host-authorized scalar slot.",
            )
        return
    elif contract.required_action == "update_curve_scale":
        if operation_contract is None:
            raise SectionWorkContractError(
                "worker_operation_contract_missing",
                "Scale updates require a host-compiled operation contract.",
            )
        if (
            operation_contract.snapshot_id != contract.snapshot_id
            or len(operation_contract.operations) != 1
            or operation_contract.omitted_operations
        ):
            raise SectionWorkContractError(
                "worker_operation_contract_identity_mismatch",
                "Scale operation contract is empty, multiple, omitted, or stale.",
            )
        operation = operation_contract.operations[0]
        if (
            operation.operation_type != "UPDATE_CURVE_SCALE"
            or operation.target_handle != contract.target_handle
            or operation.requested_scale != contract.required_scale
        ):
            raise SectionWorkContractError(
                "worker_operation_contract_target_mismatch",
                "Scale operation contract differs from the required binding or scale.",
            )
        if action.target.handle != contract.target_handle or not _scale_matches(
            action.scale, contract.required_scale
        ):
            raise SectionWorkContractError(
                "worker_contract_incomplete",
                "Scale update does not match its required target and scale.",
            )
        return
    else:
        if "baseline" in (contract.required_fill or {}) and (
            operation_contract is None
            or operation_contract.snapshot_id != contract.snapshot_id
            or operation_contract.omitted_operations
            or len(operation_contract.operations) != 1
            or operation_contract.operations[0].operation_type != "ADD_FILL"
            or operation_contract.operations[0].target_handle != contract.target_handle
        ):
            raise SectionWorkContractError(
                "worker_operation_contract_identity_mismatch",
                "Split fill requires one grounded, current fill operation.",
            )
        if action.target.handle != contract.target_handle:
            raise SectionWorkContractError(
                "worker_contract_target_mismatch", "Fill response changed the required target."
            )
        if action.fill.target_binding != contract.target_handle:
            raise SectionWorkContractError(
                "worker_contract_target_mismatch", "Fill binding target differs from the contract."
            )
        if "baseline" in (contract.required_fill or {}) and (
            action.fill.color is not None or action.fill.alpha is not None
        ):
            raise SectionWorkContractError(
                "worker_contract_fill_mismatch", "Split fill adds unrequested styling."
            )
        for field, expected_value in (contract.required_fill or {}).items():
            actual_value = getattr(action.fill, field, None)
            if actual_value != expected_value:
                raise SectionWorkContractError(
                    "worker_contract_fill_mismatch", "Fill semantics differ from the work contract."
                )
        return

    expected_tracks = {track.handle: track for track in contract.required_tracks}
    actual_handles = [track.semantic_id for track in tracks]
    if len(actual_handles) != len(expected_tracks) or set(actual_handles) != set(expected_tracks):
        raise SectionWorkContractError(
            "worker_contract_incomplete",
            "Section response omitted or added required tracks.",
            details=_handle_mismatch_details(
                "TRACK_HANDLE_SET_MISMATCH", list(expected_tracks), actual_handles
            ),
        )
    expected_bindings = {binding.handle: binding for binding in contract.required_bindings}
    actual_bindings: dict[str, tuple[str, object]] = {}
    for track in tracks:
        expected_track = expected_tracks.get(track.semantic_id)
        if expected_track is None:
            continue
        if (
            track.kind != expected_track.kind
            or (expected_track.title is not None and track.title != expected_track.title)
            or (expected_track.width_mm is not None and track.width_mm != expected_track.width_mm)
        ):
            raise SectionWorkContractError(
                "worker_contract_track_mismatch", "Track identity or required fields differ."
            )
        if expected_track.scale is not None and not _scale_matches(
            track.x_scale, expected_track.scale
        ):
            raise SectionWorkContractError(
                "worker_contract_track_mismatch", "Track scale differs from the work contract."
            )
        if (
            expected_track.vertical_main_visible is not None
            and getattr(getattr(track, "grid", None), "vertical_main_visible", None)
            != expected_track.vertical_main_visible
        ):
            raise SectionWorkContractError(
                "worker_contract_track_mismatch", "Track grid differs from the work contract."
            )
        if (
            expected_track.vertical_secondary_visible is not None
            and getattr(getattr(track, "grid", None), "vertical_secondary_visible", None)
            != expected_track.vertical_secondary_visible
        ):
            raise SectionWorkContractError(
                "worker_contract_track_mismatch", "Track grid differs from the work contract."
            )
        for binding in track.bindings:
            if binding.semantic_id in actual_bindings:
                raise SectionWorkContractError(
                    "worker_contract_duplicate_handle",
                    "Section response duplicated a binding handle.",
                )
            actual_bindings[binding.semantic_id] = (track.semantic_id, binding)
    if set(actual_bindings) != set(expected_bindings):
        raise SectionWorkContractError(
            "worker_contract_incomplete",
            "Section response omitted or added required bindings.",
            details=_handle_mismatch_details(
                "BINDING_HANDLE_SET_MISMATCH",
                list(expected_bindings),
                list(actual_bindings),
                owners={
                    handle: binding.track_handle for handle, binding in expected_bindings.items()
                },
            ),
        )
    for handle, expected in expected_bindings.items():
        track_handle, actual = actual_bindings[handle]
        if track_handle != expected.track_handle:
            raise SectionWorkContractError(
                "worker_contract_binding_owner_mismatch",
                "Binding handle was attached to another track.",
            )
        if actual.kind != expected.kind:
            raise SectionWorkContractError(
                "worker_contract_binding_mismatch", "Binding kind differs from the work contract."
            )
        for field in _BINDING_FIELDS:
            expected_value = _expected_binding_value(expected, field)
            if expected_value is None:
                continue
            actual_value = _actual_binding_value(actual, field)
            if (
                allow_omitted_binding_color
                and contract.required_action == "add_track"
                and field == "color"
                and actual_value is None
                and "color" not in getattr(getattr(actual, "style", None), "model_fields_set", ())
            ):
                continue
            if (
                contract.required_action == "reconstruct"
                and field == "line_style"
                and _authorized_omitted_host_default_line_style(
                    action,
                    expected,
                    actual,
                    contract,
                    task_obligations,
                    current_snapshot_id,
                )
            ):
                continue
            if actual_value != expected_value:
                raise SectionWorkContractError(
                    "worker_contract_binding_mismatch",
                    "Binding semantics differ from the work contract.",
                )


def _expected_binding_value(binding: SectionWorkBinding, field: str) -> object | None:
    """Read a flat contract field from its normalized binding representation."""
    if field == "scale_kind":
        return binding.scale.kind if binding.scale is not None else None
    if field in {"scale_minimum", "scale_maximum", "scale_reverse"}:
        scale_field = {
            "scale_minimum": "minimum",
            "scale_maximum": "maximum",
            "scale_reverse": "reverse",
        }[field]
        return getattr(binding.scale, scale_field) if binding.scale is not None else None
    return getattr(binding, field, None)


def _actual_binding_value(binding: object, field: str) -> object | None:
    """Read canonical curve/raster semantics without fuzzy field substitution."""
    if field == "scale_kind":
        return getattr(getattr(binding, "scale", None), "kind", None)
    if field in {"scale_minimum", "scale_maximum", "scale_reverse"}:
        scale_field = {
            "scale_minimum": "minimum",
            "scale_maximum": "maximum",
            "scale_reverse": "reverse",
        }[field]
        return getattr(getattr(binding, "scale", None), scale_field, None)
    if field in {"color", "line_width", "line_style"}:
        return getattr(getattr(binding, "style", None), field, None)
    if field == "raster_profile":
        return getattr(binding, "profile", None)
    if field == "raster_colormap":
        return getattr(binding, "colormap", None)
    if field == "sample_axis_enabled":
        return getattr(binding, "sample_axis", None) is not None
    if field.startswith("sample_axis_"):
        axis_field = field.removeprefix("sample_axis_")
        return getattr(getattr(binding, "sample_axis", None), axis_field, None)
    return getattr(binding, field, None)


def _authorized_omitted_host_default_line_style(
    action: object,
    expected: SectionWorkBinding,
    actual: object,
    contract: SectionWorkContract,
    task_obligations: tuple[RequestObligation, ...],
    current_snapshot_id: str | None,
) -> bool:
    """Authorize only a truly omitted, uniquely grounded reconstruct default."""
    obligation = expected._host_default_line_style_obligation
    if (
        getattr(action, "action", None) != "reconstruct"
        or expected.kind != "curve"
        or expected.line_style != "solid"
        or obligation is None
        or not _is_host_default_solid_line_style(obligation)
        or contract.snapshot_id is None
        or current_snapshot_id != contract.snapshot_id
        or expected.track_handle
        != _track_handle_from_slot(obligation.slot_key, obligation.owner_ref)
        or getattr(actual, "kind", None) != "curve"
        or getattr(actual, "channel", None) != expected.channel
    ):
        return False

    matching_ids = [
        item for item in task_obligations if item.requirement_id == obligation.requirement_id
    ]
    if len(matching_ids) != 1 or matching_ids[0] != obligation:
        return False
    if any(item.request_sha256 != obligation.request_sha256 for item in task_obligations):
        return False

    same_slot_styles = [
        item
        for item in task_obligations
        if item.owner_kind is OwnerKind.BINDING
        and item.owner_ref == obligation.owner_ref
        and item.field == "line_style"
        and item.slot_key == obligation.slot_key
    ]
    same_slot_channels = [
        item
        for item in task_obligations
        if item.owner_kind is OwnerKind.BINDING
        and item.owner_ref == obligation.owner_ref
        and item.field == "channel"
        and item.slot_key == obligation.slot_key
        and item.scope_key == obligation.scope_key
        and item.state is ObligationState.SET
    ]
    shared_channel_facts = [
        item
        for item in task_obligations
        if item.owner_kind is OwnerKind.BINDING
        and item.owner_ref == obligation.owner_ref
        and item.field == "channel"
        and item.slot_key is None
        and item.scope_key == obligation.scope_key
        and item.state is ObligationState.SET
    ]
    channel_facts = same_slot_channels or shared_channel_facts
    if (
        len(same_slot_styles) != 1
        or same_slot_styles[0] != obligation
        or len(channel_facts) != 1
        or bool(same_slot_channels and shared_channel_facts)
        or channel_facts[0].value != expected.channel
    ):
        return False

    fields_set = getattr(actual, "model_fields_set", set())
    style = getattr(actual, "style", None)
    if style is None:
        return "style" not in fields_set
    return "line_style" not in getattr(style, "model_fields_set", set())


def _scale_matches(actual: object | None, expected: SectionWorkScale | None) -> bool:
    """Compare only fields fixed by request obligations."""
    if actual is None or expected is None:
        return False
    for field in ("kind", "minimum", "maximum", "reverse", "unit"):
        expected_value = getattr(expected, field)
        if expected_value is not None and getattr(actual, field, None) != expected_value:
            return False
    return True


@dataclass(frozen=True, slots=True)
class CanonicalWorkerResult:
    """Stable worker result consumed by the shared Code Mode graph."""

    success: bool
    intent_fragment: AuthoringDocumentIntent | None
    diagnostics: tuple[SemanticDiagnostic, ...]
    metrics: SemanticMetrics
    stage_evidence: SemanticStageEvidence = SemanticStageEvidence()


__all__ = [
    "CanonicalWorkerResult",
    "MAX_SECTION_SEMANTIC_OPERATIONS",
    "ReportOperationContract",
    "ReportOperationContractEntry",
    "SectionOperationContract",
    "SectionWorkBinding",
    "SectionWorkChannel",
    "SectionWorkContract",
    "SectionWorkContractError",
    "SectionWorkScale",
    "SectionWorkSource",
    "SectionWorkTarget",
    "SectionWorkTrack",
    "WorkerOperationContractEntry",
    "build_section_operation_contract",
    "build_report_operation_contract",
    "build_section_work_contract",
    "validate_section_action_contract",
]
