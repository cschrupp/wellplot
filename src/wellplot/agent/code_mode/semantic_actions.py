"""Canonical provider-facing semantic actions and deterministic lowering."""

from __future__ import annotations

from typing import Annotated, Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field

from ...authoring_defaults import default_track_width_mm
from ...model.authoring import AuthoringScale
from ...model.intent import (
    AuthoringCurveBindingIntent,
    AuthoringDocumentIntent,
    AuthoringFillIntent,
    AuthoringSectionIntent,
    AuthoringTrackIntent,
)
from ..identity import IdAllocator
from .enrichment import ExistingCurveContext, ExistingTrackContext, ResolvedSectionContext
from .planner import MAX_SEMANTIC_OPERATIONS
from .section_semantics import (
    CurveBindingSemanticDraft,
    SectionSemanticDraft,
    SemanticScale,
    TrackSemanticDraft,
    physical_slot,
    physical_targets,
    selected_physical_ref,
)
from .section_templates import SectionTemplateSelection
from .semantic_section_compiler import compile_section_semantics


class _SemanticActionModel(BaseModel):
    """Strict immutable base for provider-facing semantic actions."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        str_strip_whitespace=True,
    )


class ExistingCurveSelector(_SemanticActionModel):
    """Request-local existing-curve identity; canonical IDs stay host-owned."""

    handle: str = Field(
        min_length=1,
        description="Opaque request-local handle for one inspected existing curve.",
    )


class ExistingTrackSelector(_SemanticActionModel):
    """Request-local selector for one host-bound existing track."""

    handle: str = Field(
        min_length=1,
        description="Opaque request-local handle for one inspected existing track.",
    )


class BetweenCurvesFill(_SemanticActionModel):
    """Fill between two request-local curve handles."""

    kind: Literal["between_curves"]
    semantic_id: str = Field(min_length=1)
    target_binding: str = Field(min_length=1)
    other_binding: str = Field(min_length=1)
    color: str | None = Field(default=None, min_length=1)
    alpha: float | None = Field(default=None, ge=0, le=1)


class BetweenInstancesFill(_SemanticActionModel):
    """Fill between two instances of a curve."""

    kind: Literal["between_instances"]
    semantic_id: str = Field(min_length=1)
    target_binding: str = Field(min_length=1)
    other_binding: str = Field(min_length=1)
    color: str | None = Field(default=None, min_length=1)
    alpha: float | None = Field(default=None, ge=0, le=1)


class LimitFill(_SemanticActionModel):
    """Fill one request-local curve to a lower or upper limit."""

    kind: Literal["to_lower_limit", "to_upper_limit"]
    semantic_id: str = Field(min_length=1)
    target_binding: str = Field(min_length=1)
    color: str | None = Field(default=None, min_length=1)
    alpha: float | None = Field(default=None, ge=0, le=1)


class BaselineSplitFill(_SemanticActionModel):
    """Fill one request-local curve around an explicit baseline."""

    kind: Literal["baseline_split"]
    semantic_id: str = Field(min_length=1)
    target_binding: str = Field(min_length=1)
    baseline: float
    color: str | None = Field(default=None, min_length=1)
    alpha: float | None = Field(default=None, ge=0, le=1)


FillSemanticDraft: TypeAlias = Annotated[
    BetweenCurvesFill | BetweenInstancesFill | LimitFill | BaselineSplitFill,
    Field(discriminator="kind"),
]


class ReconstructSectionAction(_SemanticActionModel):
    """Construct one section directly or select a reusable canonical fragment."""

    action: Literal["reconstruct"]
    section: SectionSemanticDraft | SectionTemplateSelection


class UpdateCurveScaleAction(_SemanticActionModel):
    """Update one grounded existing curve scale."""

    action: Literal["update_curve_scale"]
    target: ExistingCurveSelector
    scale: SemanticScale


class AddTrackAction(_SemanticActionModel):
    """Add one track and its grounded semantic bindings."""

    action: Literal["add_track"]
    track: TrackSemanticDraft


class AddTrackPatch(_SemanticActionModel):
    """One sparse track patch bound to a host-authorized planner operation."""

    operation_ref: str = Field(min_length=1)
    track: TrackSemanticDraft


class AddTracksAction(_SemanticActionModel):
    """Add a bounded batch of tracks to one grounded existing section."""

    action: Literal["add_tracks"]
    operations: tuple[AddTrackPatch, ...] = Field(min_length=2, max_length=MAX_SEMANTIC_OPERATIONS)


class AddFillAction(_SemanticActionModel):
    """Add one bounded fill relation to a grounded existing track."""

    action: Literal["add_fill"]
    target: ExistingCurveSelector
    fill: FillSemanticDraft


class AddBindingAction(_SemanticActionModel):
    """Add exactly one scalar curve binding to an existing track."""

    action: Literal["add_binding"]
    target: ExistingTrackSelector
    binding: CurveBindingSemanticDraft


class SparseOperationArguments(_SemanticActionModel):
    """Finite optional argument superset; each operation descriptor narrows it."""

    minimum: float | None = Field(
        default=None,
        allow_inf_nan=False,
        description="Finite lower scale endpoint in the target curve's native display coordinates.",
    )
    maximum: float | None = Field(
        default=None,
        allow_inf_nan=False,
        description="Finite upper scale endpoint in the target curve's native display coordinates.",
    )


class SparseOperationInvocation(_SemanticActionModel):
    """One host-issued operation handle with only its declared scientific arguments."""

    operation_handle: str = Field(
        min_length=1,
        max_length=128,
        description="Opaque host-issued handle for one authorized request-local operation.",
    )
    arguments: SparseOperationArguments = Field(default_factory=SparseOperationArguments)


class SparseOperationBatchResponse(_SemanticActionModel):
    """One bounded invocation batch for host-projected operation descriptors."""

    outcome: Literal["invoke"]
    invocations: tuple[SparseOperationInvocation, ...] = Field(
        default=(), max_length=MAX_SEMANTIC_OPERATIONS
    )


def sparse_invocation_wire_schema(
    descriptors: list[dict[str, object]] | tuple[dict[str, object], ...],
) -> dict[str, object]:
    """Advertise issued argument restrictions without moving local admission."""
    alternatives = []
    for descriptor in descriptors:
        arguments = descriptor["arguments_schema"]
        required = ["operation_handle"]
        if isinstance(arguments, dict) and arguments.get("required"):
            required.append("arguments")
        alternatives.append(
            {
                "type": "object",
                "properties": {
                    "operation_handle": {"type": "string", "const": descriptor["operation_handle"]},
                    "arguments": arguments,
                },
                "required": required,
                "additionalProperties": False,
            }
        )
    if not 1 <= len(alternatives) <= MAX_SEMANTIC_OPERATIONS:
        raise ValueError("Sparse wire schema requires a bounded nonempty descriptor set.")
    schema = SparseOperationBatchResponse.model_json_schema()
    schema.pop("$defs", None)
    schema["required"] = ["outcome", "invocations"]
    schema["properties"]["invocations"] = {
        "type": "array",
        "minItems": len(alternatives),
        "maxItems": len(alternatives),
        "items": alternatives[0] if len(alternatives) == 1 else {"anyOf": alternatives},
    }
    return schema


SectionSemanticAction: TypeAlias = Annotated[
    ReconstructSectionAction
    | UpdateCurveScaleAction
    | AddTrackAction
    | AddTracksAction
    | AddFillAction
    | AddBindingAction,
    Field(discriminator="action"),
]


class SemanticActionError(ValueError):
    """Safe deterministic failure while lowering one semantic action."""

    def __init__(self, code: str, message: str) -> None:
        """Store a stable code without provider payloads or host paths."""
        self.code = code
        super().__init__(message)


def lower_section_action(
    action: SectionSemanticAction,
    *,
    context: ResolvedSectionContext,
    document: object,
    host_binding_id: str | None = None,
    source_handle: str | None = None,
    expected_snapshot_id: str | None = None,
) -> AuthoringDocumentIntent:
    """Lower one validated action into a provider-neutral authoring intent."""
    if action.action == "reconstruct":
        return compile_section_semantics(
            action.section,
            section_context=context,
            document=document,
            section_id_hint=context.section_id or "section",
            allow_existing_section=True,
        )

    section_id = context.section_id
    if section_id is None:
        raise SemanticActionError(
            "section_missing",
            "Existing-section actions require a grounded section.",
        )

    if action.action == "update_curve_scale":
        target = resolve_existing_curve(action.target, context)
        return AuthoringDocumentIntent(
            curve_bindings=[
                AuthoringCurveBindingIntent(
                    kind="curve",
                    binding_id=target.binding_id,
                    section_id=section_id,
                    track_id=target.track_id,
                    scale=_scale(action.scale),
                )
            ]
        )

    if action.action == "add_binding":
        if expected_snapshot_id is not None and context.snapshot_id != expected_snapshot_id:
            raise SemanticActionError("snapshot_stale", "The binding target snapshot is stale.")
        if host_binding_id is None:
            raise SemanticActionError(
                "binding_identity_missing", "The host did not allocate a binding identity."
            )
        target = resolve_existing_track(action.target, context)
        if action.binding.kind != "curve":
            raise SemanticActionError(
                "binding_kind_unsupported", "Sparse HOST-02 bindings must be scalar curves."
            )
        source = next(
            (item for item in context.sources if item.handle == source_handle),
            None,
        )
        source_path = None if source is None else source.canonical_path
        physical_ref = selected_physical_ref(
            context,
            action.target.handle,
            action.binding.semantic_id,
            action.binding.channel,
            source_path,
        )
        if physical_ref is not None and source is None:
            raise SemanticActionError(
                "physical_source_missing",
                "The selected physical channel lost its inspected source binding.",
            )
        binding_values: dict[str, object] = {
            "kind": "curve",
            "binding_id": host_binding_id,
            "section_id": section_id,
            "track_id": target.track_id,
            "channel": action.binding.channel,
        }
        if physical_ref is not None:
            binding_values["physical_ref"] = physical_ref
            targets = physical_targets.get()
            if targets is not None:
                slot = physical_slot(
                    context,
                    action.target.handle,
                    action.binding.semantic_id,
                    action.binding.channel,
                    source_path,
                )
                target_identity = (section_id, target.track_id, host_binding_id)
                if targets.setdefault(slot, target_identity) != target_identity:
                    raise SemanticActionError(
                        "physical_binding_target_conflict",
                        "The selected physical representation maps to conflicting bindings.",
                    )
        if action.binding.style is not None:
            binding_values["style"] = action.binding.style
        return AuthoringDocumentIntent(
            curve_bindings=[AuthoringCurveBindingIntent(**binding_values)]
        )

    if action.action == "add_track":
        return _lower_added_track(action.track, context=context, document=document)

    if action.action == "add_tracks":
        allocator = _allocator(document)
        lowered = [
            _lower_added_track(
                item.track,
                context=context,
                document=document,
                allocator=allocator,
            )
            for item in action.operations
        ]
        sections = [section for intent in lowered for section in intent.sections]
        if len(sections) != len(lowered) or not sections:
            raise SemanticActionError(
                "track_batch_lowering_invalid", "Track batch did not lower one-to-one."
            )
        combined_section = sections[0].model_copy(
            update={"tracks": [track for section in sections for track in section.tracks]}
        )
        return lowered[0].model_copy(update={"sections": [combined_section]})

    target = resolve_existing_curve(action.target, context)
    fill = action.fill
    other_binding_id = None
    if hasattr(fill, "other_binding"):
        other_binding_id = resolve_existing_curve(
            ExistingCurveSelector(handle=fill.other_binding), context
        ).binding_id
    values: dict[str, object] = {
        "fill_id": _allocator(document).allocate_leaf(
            section_id,
            target.track_id,
            leaf_kind="fill",
            id_hint=fill.semantic_id,
        ),
        "section_id": section_id,
        "track_id": target.track_id,
        "kind": fill.kind,
        "binding_id": target.binding_id,
    }
    if other_binding_id is not None:
        values["other_binding_id"] = other_binding_id
    if getattr(fill, "baseline", None) is not None:
        values["baseline"] = {"value": fill.baseline}
    if fill.color is not None:
        values["color"] = fill.color
    if fill.alpha is not None:
        values["alpha"] = fill.alpha
    return AuthoringDocumentIntent(fills=[AuthoringFillIntent(**values)])


def resolve_existing_curve(
    selector: ExistingCurveSelector,
    context: ResolvedSectionContext,
) -> ExistingCurveContext:
    """Resolve one request-local handle without fuzzy substitution."""
    if not selector.handle.startswith("curve-"):
        raise SemanticActionError("target_invalid", "The existing-curve handle is invalid.")
    try:
        index = int(selector.handle.removeprefix("curve-")) - 1
    except ValueError as error:
        raise SemanticActionError(
            "target_invalid", "The existing-curve handle is invalid."
        ) from error
    if index < 0 or index >= len(context.existing_curves):
        raise SemanticActionError(
            "target_missing", "No grounded existing curve matches the handle."
        )
    return context.existing_curves[index]


def resolve_existing_track(
    selector: ExistingTrackSelector,
    context: ResolvedSectionContext,
) -> ExistingTrackContext:
    """Resolve one opaque track handle from the captured section snapshot."""
    if not selector.handle.startswith("track-"):
        raise SemanticActionError("target_invalid", "The existing-track handle is invalid.")
    matches = [item for item in context.existing_tracks if item.handle == selector.handle]
    if len(matches) != 1:
        raise SemanticActionError(
            "target_missing", "No grounded existing track matches the handle."
        )
    return matches[0]


def _lower_added_track(
    track: TrackSemanticDraft,
    *,
    context: ResolvedSectionContext,
    document: object,
    allocator: IdAllocator | None = None,
) -> AuthoringDocumentIntent:
    """Lower one new track while retaining host-owned identities."""
    section_id = context.section_id
    if section_id is None:
        raise SemanticActionError("section_missing", "Adding a track requires a grounded section.")
    allocator = allocator if allocator is not None else _allocator(document)
    track_id = allocator.allocate_track(section_id, f"track-{track.semantic_id}")
    width_mm = track.width_mm if track.width_mm is not None else default_track_width_mm(track.kind)
    bindings: list[object] = []
    for binding in track.bindings:
        expected_kind = "array" if binding.kind == "raster" else "scalar"
        _require_channel(binding.channel, context, expected_kind=expected_kind)
        binding_id = allocator.allocate_binding(
            section_id,
            track_id,
            channel=binding.channel,
            id_hint=f"binding-{binding.semantic_id}",
        )
        if binding.kind == "curve":
            binding_values: dict[str, object] = {
                "kind": "curve",
                "binding_id": binding_id,
                "section_id": section_id,
                "track_id": track_id,
                "channel": binding.channel,
            }
            if binding.label is not None:
                binding_values["label"] = binding.label
            if binding.scale is not None:
                binding_values["scale"] = _scale(binding.scale)
            if binding.style is not None:
                binding_values["style"] = binding.style
            bindings.append(AuthoringCurveBindingIntent(**binding_values))
        else:
            raise SemanticActionError(
                "raster_add_unsupported",
                "The canonical add-track action currently supports scalar bindings only.",
            )
    if not bindings:
        raise SemanticActionError("track_empty", "A new track requires at least one binding.")
    return AuthoringDocumentIntent(
        sections=[
            AuthoringSectionIntent(
                section_id=section_id,
                tracks=[
                    AuthoringTrackIntent(
                        **{
                            **{
                                "track_id": track_id,
                                "section_id": section_id,
                                "title": track.title,
                                "kind": track.kind,
                                "bindings": bindings,
                            },
                            **({"width_mm": width_mm} if width_mm is not None else {}),
                            **(
                                {"x_scale": _scale(track.x_scale)}
                                if track.x_scale is not None
                                else {}
                            ),
                        }
                    )
                ],
            )
        ]
    )


def _require_channel(
    channel: str,
    context: ResolvedSectionContext,
    *,
    expected_kind: str,
) -> None:
    """Require an exact inspected channel kind with no substitution."""
    available = [
        item for source in context.sources for item in source.channels if item.mnemonic == channel
    ]
    if not available:
        raise SemanticActionError("channel_missing", f"No source channel matches '{channel}'.")
    if not any(item.kind == expected_kind for item in available):
        raise SemanticActionError(
            "channel_kind_mismatch",
            f"Source channel '{channel}' is not {expected_kind}.",
        )


def _allocator(document: object) -> IdAllocator:
    """Seed identity allocation from the existing canonical document."""
    return IdAllocator(
        section_ids=[section.id for section in document.sections],
        track_ids_by_section={
            section.id: [track.id for track in section.tracks] for section in document.sections
        },
        binding_ids=[
            binding.binding_id
            for section in document.sections
            for track in section.tracks
            for binding in getattr(track, "bindings", ())
        ],
        leaf_ids=[
            leaf_id
            for section in document.sections
            for track in section.tracks
            for leaf_id in (
                [fill.fill_id for fill in getattr(track, "fills", ()) if fill.fill_id]
                + [
                    annotation.annotation_id
                    for annotation in getattr(track, "annotations", ())
                    if annotation.annotation_id
                ]
            )
        ],
    )


def _scale(value: SemanticScale) -> AuthoringScale:
    """Translate the canonical semantic scale to the lower authoring model."""
    return AuthoringScale(
        kind=value.kind,
        minimum=value.minimum,
        maximum=value.maximum,
        reverse=value.reverse,
        unit=value.unit,
    )


__all__ = [
    "AddBindingAction",
    "AddFillAction",
    "AddTrackAction",
    "BaselineSplitFill",
    "BetweenCurvesFill",
    "BetweenInstancesFill",
    "ExistingCurveSelector",
    "ExistingTrackSelector",
    "FillSemanticDraft",
    "LimitFill",
    "ReconstructSectionAction",
    "SectionSemanticAction",
    "SemanticActionError",
    "UpdateCurveScaleAction",
    "lower_section_action",
    "resolve_existing_curve",
    "resolve_existing_track",
]
