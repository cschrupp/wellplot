"""Static semantic models for the typed Code Mode section worker."""

from __future__ import annotations

from collections.abc import Mapping
from contextvars import ContextVar
from enum import StrEnum
from hashlib import sha256
from pathlib import Path
from secrets import token_hex
from typing import Annotated, Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ...authoring_context import (
    PhysicalChannelResolutionState,
    resolve_physical_channel,
)
from ...model.channels import DLISChannelAddress, PhysicalChannelRef
from ...model.intent import AuthoringStyleIntent
from .enrichment import ResolvedSectionContext, _channel_candidate


class _SemanticModel(BaseModel):
    """Strict immutable base for transient worker semantic models."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        str_strip_whitespace=True,
    )


class SemanticScaleKind(StrEnum):
    """Scale transforms exposed by the typed section contract."""

    LINEAR = "linear"
    LOG = "log"
    TANGENTIAL = "tangential"


class SemanticRasterProfile(StrEnum):
    """Raster profiles exposed by the typed section contract."""

    GENERIC = "generic"
    VDL = "vdl"
    WAVEFORM = "waveform"


class SemanticScale(_SemanticModel):
    """One explicit worker-owned numeric scale."""

    kind: SemanticScaleKind = Field(
        default=SemanticScaleKind.LINEAR,
        description="Scale transform applied to the curve display axis.",
    )
    minimum: float = Field(
        allow_inf_nan=False, description="Lower endpoint in the curve's native display coordinates."
    )
    maximum: float = Field(
        allow_inf_nan=False, description="Upper endpoint in the curve's native display coordinates."
    )
    reverse: bool = Field(
        default=False,
        description="Reverse the display axis when explicitly requested.",
    )
    unit: str | None = Field(
        default=None,
        min_length=1,
        description="Display unit when authorized by the request and source metadata.",
    )

    @model_validator(mode="after")
    def validate_bounds(self) -> SemanticScale:
        """Reuse canonical scale bounds without adding presentation defaults."""
        if self.minimum == self.maximum:
            raise ValueError("Scale minimum and maximum must differ.")
        if self.kind is SemanticScaleKind.LOG and (self.minimum <= 0 or self.maximum <= 0):
            raise ValueError("Logarithmic scales require positive bounds.")
        return self


class SemanticSampleAxis(_SemanticModel):
    """Explicit raster sample-axis semantics."""

    unit: str | None = Field(default=None, min_length=1)
    source_origin: float | None = None
    source_step: float | None = None
    minimum: float | None = None
    maximum: float | None = None
    tick_count: int | None = Field(default=None, ge=2)

    @model_validator(mode="after")
    def validate_pairs(self) -> SemanticSampleAxis:
        """Require complete source and display bound pairs."""
        if all(
            value is None
            for value in (
                self.unit,
                self.source_origin,
                self.source_step,
                self.minimum,
                self.maximum,
                self.tick_count,
            )
        ):
            raise ValueError("Sample-axis semantics must contain at least one value.")
        if (self.source_origin is None) != (self.source_step is None):
            raise ValueError("Sample-axis source_origin and source_step must be paired.")
        if self.source_step == 0:
            raise ValueError("Sample-axis source_step must be non-zero.")
        if (self.minimum is None) != (self.maximum is None):
            raise ValueError("Sample-axis minimum and maximum must be paired.")
        if self.minimum is not None and self.minimum == self.maximum:
            raise ValueError("Sample-axis minimum and maximum must differ.")
        return self


class SemanticGrid(_SemanticModel):
    """Explicit vertical grid visibility requested for one track."""

    vertical_main_visible: bool | None = None
    vertical_secondary_visible: bool | None = None

    @model_validator(mode="after")
    def validate_nonempty(self) -> SemanticGrid:
        """Reject an empty grid projection."""
        if self.vertical_main_visible is None and self.vertical_secondary_visible is None:
            raise ValueError("Grid semantics must contain at least one visibility value.")
        return self


class CurveBindingSemanticDraft(_SemanticModel):
    """One ordered scalar binding; kind is optional because no union selects it."""

    kind: Literal["curve"] = "curve"
    semantic_id: str = Field(
        min_length=1,
        description="Request-local presentation binding identity assigned by the host.",
    )
    channel: str = Field(
        min_length=1,
        description="Physical scalar channel mnemonic resolved against the inspected source.",
    )
    label: str | None = Field(
        default=None,
        min_length=1,
        description="Optional presentation label; omission preserves or delegates to policy.",
    )
    scale: SemanticScale | None = Field(
        default=None,
        description="Optional explicit display scale when authorized by the request.",
    )
    style: AuthoringStyleIntent | None = Field(
        default=None,
        description="Optional presentation styling when authorized by the request.",
    )


class RasterBindingSemanticDraft(_SemanticModel):
    """One ordered array binding; kind is optional because no union selects it."""

    kind: Literal["raster"] = "raster"
    semantic_id: str = Field(min_length=1)
    channel: str = Field(min_length=1)
    label: str | None = Field(default=None, min_length=1)
    profile: SemanticRasterProfile | None = None
    colormap: str | None = Field(default=None, min_length=1)
    alpha: float | None = Field(default=None, ge=0, le=1)
    colorbar_enabled: bool | None = None
    colorbar_label: str | None = Field(default=None, min_length=1)
    colorbar_position: Literal["right", "header"] | None = None
    sample_axis: SemanticSampleAxis | None = None


class NormalTrackSemanticDraft(_SemanticModel):
    """Normal track with scalar curve bindings only."""

    semantic_id: str = Field(min_length=1)
    kind: Literal["normal"]
    title: str = Field(min_length=1)
    width_mm: float | None = Field(default=None, gt=0)
    x_scale: SemanticScale | None = None
    grid: SemanticGrid | None = None
    bindings: tuple[CurveBindingSemanticDraft, ...] = Field(min_length=1)


class ReferenceTrackSemanticDraft(_SemanticModel):
    """Reference track with optional scalar curve bindings."""

    semantic_id: str = Field(min_length=1)
    kind: Literal["reference"]
    title: str = Field(min_length=1)
    width_mm: float | None = Field(default=None, gt=0)
    x_scale: SemanticScale | None = None
    grid: SemanticGrid | None = None
    bindings: tuple[CurveBindingSemanticDraft, ...] = ()


class ArrayTrackSemanticDraft(_SemanticModel):
    """Array track with raster bindings and an optional explicit x-scale."""

    semantic_id: str = Field(min_length=1)
    kind: Literal["array"]
    title: str = Field(min_length=1)
    width_mm: float | None = Field(default=None, gt=0)
    x_scale: SemanticScale | None = None
    grid: SemanticGrid | None = None
    bindings: tuple[RasterBindingSemanticDraft, ...] = Field(min_length=1)


TrackSemanticDraft: TypeAlias = Annotated[
    NormalTrackSemanticDraft | ReferenceTrackSemanticDraft | ArrayTrackSemanticDraft,
    Field(discriminator="kind"),
]


class SectionSemanticDraft(_SemanticModel):
    """Transient semantic intent for one new section."""

    title: str = Field(min_length=1)
    source_candidate: str = Field(min_length=1)
    tracks: tuple[TrackSemanticDraft, ...] = Field(min_length=1)


class SectionSemanticErrorCode(StrEnum):
    """Stable context-validation failure categories."""

    REVISION_UNSUPPORTED = "revision_unsupported"
    SOURCE_CANDIDATE_MISSING = "source_candidate_missing"
    SOURCE_CANDIDATE_AMBIGUOUS = "source_candidate_ambiguous"
    CHANNEL_MISSING = "channel_missing"
    CHANNEL_AMBIGUOUS = "channel_ambiguous"
    CHANNEL_UNADDRESSABLE = "channel_unaddressable"
    CHANNEL_ADDRESSABILITY_UNKNOWN = "channel_addressability_unknown"
    CHANNEL_KIND_MISMATCH = "channel_kind_mismatch"
    DUPLICATE_TRACK_ID = "duplicate_track_semantic_id"
    DUPLICATE_BINDING_ID = "duplicate_binding_semantic_id"


PhysicalSlot = tuple[str | None, int, str | None, str | None, str, str, str]
physical_choices: ContextVar[dict[str, tuple[PhysicalSlot, PhysicalChannelRef]] | None] = (
    ContextVar("physical_choices", default=None)
)
physical_selections: ContextVar[dict[PhysicalSlot, PhysicalChannelRef] | None] = ContextVar(
    "physical_selections", default=None
)


physical_targets: ContextVar[dict[PhysicalSlot, tuple[str, str, str]] | None] = ContextVar(
    "physical_targets", default=None
)


def physical_slot(
    context: ResolvedSectionContext, track: str, binding: str, channel: str, source_path: str | None
) -> PhysicalSlot:
    """Identify one inspected worker binding slot."""
    return (
        context.snapshot_id,
        context.task_index,
        context.section_id,
        source_path,
        track,
        binding,
        channel.casefold(),
    )


def selected_physical_ref(
    context: ResolvedSectionContext, track: str, binding: str, channel: str, source_path: str | None
) -> PhysicalChannelRef | None:
    """Read the host-confirmed choice for this exact inspected binding slot."""
    return (physical_selections.get() or {}).get(
        physical_slot(context, track, binding, channel, source_path)
    )


class PhysicalClarification(ValueError):
    """An inspected selection is required before lowering can proceed."""

    def __init__(self, slots: list[dict[str, object]]) -> None:
        """Retain safe choice metadata for the host projection."""
        self.slots = slots
        super().__init__("Select the physical channel representations.")


class SectionSemanticValidationError(ValueError):
    """Deterministic failure while validating a draft against host context."""

    def __init__(self, code: SectionSemanticErrorCode, message: str) -> None:
        """Store a stable code without retaining host paths or raw exceptions."""
        self.code = code
        super().__init__(message)


def validate_section_semantics(
    draft: SectionSemanticDraft | Mapping[str, object],
    *,
    section_context: ResolvedSectionContext,
    allow_existing_section: bool = False,
) -> SectionSemanticDraft:
    """Validate one structurally valid draft against its selected source context."""
    validated = _revalidate(draft)
    if section_context.section_id is not None and not allow_existing_section:
        raise SectionSemanticValidationError(
            SectionSemanticErrorCode.REVISION_UNSUPPORTED,
            "Typed section compilation does not yet support existing-section revision.",
        )

    track_ids = [track.semantic_id for track in validated.tracks]
    if len(track_ids) != len(set(track_ids)):
        raise SectionSemanticValidationError(
            SectionSemanticErrorCode.DUPLICATE_TRACK_ID,
            "Track semantic IDs must be unique within one section.",
        )

    source_ids = [source.candidate_id for source in section_context.sources]
    if len(source_ids) != len(set(source_ids)):
        raise SectionSemanticValidationError(
            SectionSemanticErrorCode.SOURCE_CANDIDATE_AMBIGUOUS,
            "Section context contains duplicate source candidate IDs.",
        )

    matching_sources = [
        source
        for source in section_context.sources
        if source.candidate_id == validated.source_candidate
    ]
    if not matching_sources:
        raise SectionSemanticValidationError(
            SectionSemanticErrorCode.SOURCE_CANDIDATE_MISSING,
            "The selected source candidate is not available in section context.",
        )
    source = matching_sources[0]

    normalized_tracks = []
    slots = []
    candidates = tuple(
        _channel_candidate(
            channel, source=source, inspection_snapshot_id=section_context.snapshot_id
        )
        for channel in source.channels
    )
    for track in validated.tracks:
        binding_ids = [binding.semantic_id for binding in track.bindings]
        if len(binding_ids) != len(set(binding_ids)):
            raise SectionSemanticValidationError(
                SectionSemanticErrorCode.DUPLICATE_BINDING_ID,
                f"Binding semantic IDs must be unique within track '{track.semantic_id}'.",
            )
        normalized_bindings = []
        for binding in track.bindings:
            expected_kind = "scalar" if binding.kind == "curve" else "array"
            selected = selected_physical_ref(
                section_context,
                track.semantic_id,
                binding.semantic_id,
                binding.channel,
                source.canonical_path,
            )
            physical = resolve_physical_channel(
                binding.channel,
                tuple(c for c in candidates if c.kind == expected_kind),
                inventory_complete=True,
                require_representation=True,
                exact_ref=selected,
            )
            if selected is not None:
                if physical.resolved_ref != selected:
                    raise SectionSemanticValidationError(
                        SectionSemanticErrorCode.CHANNEL_MISSING,
                        "The confirmed physical representation is no longer available.",
                    )
                normalized_bindings.append(binding)
                continue
            if physical.state is PhysicalChannelResolutionState.AMBIGUOUS:
                choices = []
                for ref in physical.candidate_refs:
                    candidate = next(c for c in candidates if ref.address in c.sample_addresses)
                    address = ref.address
                    handle = sha256(
                        repr(
                            (
                                section_context.snapshot_id,
                                section_context.task_index,
                                track.semantic_id,
                                binding.semantic_id,
                                ref,
                            )
                        ).encode()
                    ).hexdigest()
                    custody = physical_choices.get()
                    if custody is not None:
                        handle = token_hex(32)
                        slot = physical_slot(
                            section_context,
                            track.semantic_id,
                            binding.semantic_id,
                            binding.channel,
                            source.canonical_path,
                        )
                        custody[handle] = (slot, ref)
                    choice = {"handle": handle, "unit": candidate.unit}
                    if isinstance(address, DLISChannelAddress):
                        frame = next(
                            frame
                            for frame in source.dlis_frames
                            if frame.logical_file_index == address.logical_file_index
                            and frame.fingerprint == address.frame_fingerprint
                        )
                        choice.update(
                            logical_file=address.logical_file_index,
                            frame=address.frame_fingerprint.removeprefix("T.FRAME-I.").rsplit(
                                "-O.", 1
                            )[0],
                            index_type=frame.index_type,
                            direction=frame.direction,
                        )
                    else:
                        choice["curve_index"] = address.curve_index
                    choices.append(choice)
                slots.append(
                    {
                        "section": section_context.section_id
                        or f"section-{section_context.task_index + 1}",
                        "source": Path(source.canonical_path or source.handle).name,
                        "track": track.semantic_id,
                        "binding": binding.semantic_id,
                        "channel": binding.channel,
                        "candidates": choices,
                    }
                )
                continue
            matching_channels = resolve_physical_channel(
                binding.channel, candidates, inventory_complete=True
            ).candidates
            if not matching_channels:
                raise SectionSemanticValidationError(
                    SectionSemanticErrorCode.CHANNEL_MISSING,
                    f"Channel '{binding.channel}' is not available from the selected source.",
                )
            if len(matching_channels) > 1:
                raise SectionSemanticValidationError(
                    SectionSemanticErrorCode.CHANNEL_AMBIGUOUS,
                    f"Channel '{binding.channel}' is duplicated in the selected source.",
                )
            channel = matching_channels[0]
            if channel.addressability == "UNADDRESSABLE":
                raise SectionSemanticValidationError(
                    SectionSemanticErrorCode.CHANNEL_UNADDRESSABLE,
                    f"Channel '{binding.channel}' is not addressable by the current renderer.",
                )
            if channel.addressability == "UNKNOWN":
                raise SectionSemanticValidationError(
                    SectionSemanticErrorCode.CHANNEL_ADDRESSABILITY_UNKNOWN,
                    f"Addressability for channel '{binding.channel}' is not established.",
                )
            expected_kind = "scalar" if binding.kind == "curve" else "array"
            if channel.kind != expected_kind:
                raise SectionSemanticValidationError(
                    SectionSemanticErrorCode.CHANNEL_KIND_MISMATCH,
                    f"Channel '{binding.channel}' must be {expected_kind} for a "
                    f"{binding.kind} binding.",
                )
            normalized_bindings.append(
                binding.model_copy(update={"channel": channel.mnemonic})
                if binding.channel != channel.mnemonic
                else binding
            )
        normalized_tracks.append(track.model_copy(update={"bindings": tuple(normalized_bindings)}))
    if slots:
        raise PhysicalClarification(slots)
    return validated.model_copy(update={"tracks": tuple(normalized_tracks)})


def _revalidate(
    draft: SectionSemanticDraft | Mapping[str, object],
) -> SectionSemanticDraft:
    """Revalidate mappings and model instances through the static response model."""
    raw = (
        draft.model_dump(mode="json", exclude_unset=True)
        if isinstance(draft, SectionSemanticDraft)
        else draft
    )
    return SectionSemanticDraft.model_validate(raw)


__all__ = [
    "ArrayTrackSemanticDraft",
    "CurveBindingSemanticDraft",
    "NormalTrackSemanticDraft",
    "RasterBindingSemanticDraft",
    "ReferenceTrackSemanticDraft",
    "SectionSemanticDraft",
    "SectionSemanticErrorCode",
    "SectionSemanticValidationError",
    "SemanticRasterProfile",
    "SemanticSampleAxis",
    "SemanticGrid",
    "SemanticScale",
    "SemanticScaleKind",
    "TrackSemanticDraft",
    "validate_section_semantics",
]
