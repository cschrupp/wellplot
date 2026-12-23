"""Typed, source-independent section-template fragments for canonical authoring."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from importlib.resources import files
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ...authoring_defaults import (
    default_track_width_mm,
    track_archetype_catalog,
)
from ...model.intent import AuthoringSectionIntent
from .section_semantics import (
    ArrayTrackSemanticDraft,
    CurveBindingSemanticDraft,
    NormalTrackSemanticDraft,
    RasterBindingSemanticDraft,
    ReferenceTrackSemanticDraft,
    SectionSemanticDraft,
    TrackSemanticDraft,
)

_RESOURCE_PATHS = {"wellplot.cbl.section.v1": "section_templates/cbl_section.yaml"}


class _TemplateModel(BaseModel):
    """Strict immutable metadata models for packaged section fragments."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class TemplateSectionSlot(_TemplateModel):
    """One independently source-bound use of the section fragment."""

    slot_id: Literal["main", "repeat"]
    label: str = Field(min_length=1)
    required: bool


class TemplateSectionRelationship(_TemplateModel):
    """A transient relationship between section slots."""

    source_slot: Literal["repeat"]
    relation: Literal["repeat_of"]
    target_slot: Literal["main"]
    persistence: Literal["transient"]


class TemplateMeasurementRole(_TemplateModel):
    """One physical measurement slot mapped to a template-local track."""

    role_id: str = Field(min_length=1)
    track_local_id: str = Field(min_length=1)
    binding_local_id: str = Field(min_length=1)
    kind: Literal["scalar", "array"]
    required: bool
    minimum: int = Field(ge=0, le=1)
    maximum: Literal[1] = 1

    @model_validator(mode="after")
    def validate_cardinality(self) -> TemplateMeasurementRole:
        """Keep this bounded fragment to zero-or-one or exactly-one roles."""
        if self.minimum != int(self.required):
            raise ValueError("Required roles need cardinality 1..1; optional roles need 0..1.")
        return self


class TemplatePolicyReference(_TemplateModel):
    """Reference a supported canonical track archetype for one array role."""

    role_id: str = Field(min_length=1)
    policy_id: str = Field(min_length=1)


class SectionTemplateEnvelope(_TemplateModel):
    """Metadata and canonical-shaped, source-independent section fragment."""

    schema_version: Literal["wellplot.section-template-fragment.v1"]
    template_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    purpose: str = Field(min_length=1)
    source_formats: tuple[Literal["las", "dlis"], ...] = Field(min_length=1)
    measurement_families: tuple[str, ...] = Field(min_length=1)
    source_slot_policy: Literal["independent_per_section_slot"]
    section_slots: tuple[TemplateSectionSlot, ...] = Field(min_length=1)
    relationships: tuple[TemplateSectionRelationship, ...] = ()
    fragment: AuthoringSectionIntent
    roles: tuple[TemplateMeasurementRole, ...] = Field(min_length=1)
    policy_references: tuple[TemplatePolicyReference, ...] = ()
    parameterized_properties: tuple[Literal["section.title"], ...] = ()

    @model_validator(mode="after")
    def validate_fragment_contract(self) -> SectionTemplateEnvelope:
        """Reject source-bound, populated, or inconsistent packaged fragments."""
        if len({slot.slot_id for slot in self.section_slots}) != len(self.section_slots):
            raise ValueError("Section template slot ids must be unique.")
        main_slots = [slot for slot in self.section_slots if slot.slot_id == "main"]
        if len(main_slots) != 1 or not main_slots[0].required:
            raise ValueError("A section template needs exactly one required Main slot.")
        slot_ids = {slot.slot_id for slot in self.section_slots}
        relationship_keys = {
            (item.source_slot, item.relation, item.target_slot) for item in self.relationships
        }
        if len(relationship_keys) != len(self.relationships):
            raise ValueError("Section template relationships must be unique.")
        if any(
            item.source_slot not in slot_ids or item.target_slot not in slot_ids
            for item in self.relationships
        ):
            raise ValueError("Section template relationships must name declared slots.")

        role_ids = [role.role_id for role in self.roles]
        if len(set(role_ids)) != len(role_ids):
            raise ValueError("Section template role ids must be unique.")
        roles = {role.role_id: role for role in self.roles}
        if (
            self.fragment.section_id is None
            or not self.fragment.section_id.startswith("template-local-")
            or self.fragment.data_source is not None
        ):
            raise ValueError("Section template fragments need a local id and no data source.")
        if self.fragment.model_fields_set - {"section_id", "tracks"}:
            raise ValueError("Section template fragments cannot contain document-specific data.")
        if not self.fragment.tracks:
            raise ValueError("Section template fragment needs at least one track.")

        tracks = {track.track_id: track for track in self.fragment.tracks}
        if len(tracks) != len(self.fragment.tracks):
            raise ValueError("Section template track-local ids must be unique.")
        if any(not track_id.startswith("template-local-") for track_id in tracks):
            raise ValueError("Section template tracks need non-executable local ids.")
        binding_entries = [
            (binding.binding_id, track, binding)
            for track in self.fragment.tracks
            for binding in track.bindings or ()
        ]
        binding_ids = [binding_id for binding_id, _track, _binding in binding_entries]
        if len(binding_ids) != len(set(binding_ids)):
            raise ValueError("Section template binding-local ids must be unique.")
        bindings = {
            binding.binding_id: (track, binding)
            for track in self.fragment.tracks
            for binding in track.bindings or ()
        }
        if any(not binding_id.startswith("template-local-") for binding_id in bindings):
            raise ValueError("Section template bindings need non-executable local ids.")
        role_binding_ids = [role.binding_local_id for role in self.roles]
        if len(set(role_binding_ids)) != len(role_binding_ids):
            raise ValueError("Section template role binding ids must be unique.")
        if set(role_binding_ids) != set(bindings):
            raise ValueError("Every template-local binding must map to one declared role.")
        mapped_tracks: set[str] = set()
        unbound_reference_tracks: set[str] = set()
        for track in self.fragment.tracks:
            if track.section_id is not None:
                raise ValueError("Section template tracks cannot contain canonical section ids.")
            if track.model_fields_set - {"track_id", "title", "kind", "bindings"}:
                raise ValueError(
                    "Section template tracks cannot contain materialized presentation state."
                )
            if track.width_mm is not None or track.x_scale is not None or track.grid is not None:
                raise ValueError("Section template tracks cannot contain presentation values.")
            if track.fills not in (None, []):
                raise ValueError("Section template tracks cannot contain materialized fills.")
            if track.annotations not in (None, []):
                raise ValueError("Section template tracks cannot contain materialized annotations.")
            if track.kind == "reference" and not (track.bindings or ()):
                unbound_reference_tracks.add(track.track_id)
        for role in self.roles:
            track = tracks.get(role.track_local_id)
            if track is None:
                raise ValueError("Section template role targets an unknown track-local id.")
            binding_track, binding = bindings.get(role.binding_local_id, (None, None))
            if binding_track is not track or binding is None:
                raise ValueError("Section template role targets an unknown binding-local id.")
            expected_kinds = {"normal", "reference"} if role.kind == "scalar" else {"array"}
            expected_binding_kind = "curve" if role.kind == "scalar" else "raster"
            if track.kind not in expected_kinds or binding.kind != expected_binding_kind:
                raise ValueError("Section template role kind does not match its target track.")
            if binding.section_id is not None or binding.track_id is not None:
                raise ValueError("Section template bindings cannot contain canonical object ids.")
            if binding.channel is not None or binding.physical_ref is not None:
                raise ValueError(
                    "Section template bindings cannot contain physical channel identity."
                )
            if binding.model_fields_set - {"kind", "binding_id"}:
                raise ValueError("Section template bindings cannot contain presentation values.")
            mapped_tracks.add(role.track_local_id)
        if mapped_tracks | unbound_reference_tracks != set(tracks):
            raise ValueError(
                "Every section template track must be role-bound or an empty reference track."
            )

        policy_role_ids = [reference.role_id for reference in self.policy_references]
        if len(policy_role_ids) != len(set(policy_role_ids)):
            raise ValueError("Section template policy references must not duplicate roles.")
        for reference in self.policy_references:
            role = roles.get(reference.role_id)
            if role is None:
                raise ValueError("Section template policy reference names an unknown role.")
            policy = _policy_entry(reference.policy_id)
            target_track = tracks[role.track_local_id]
            if policy.get("kind") != target_track.kind or role.kind != "array":
                raise ValueError(
                    "Section template policy is incompatible with its measurement role."
                )
            recommended_binding = policy.get("recommended_binding")
            if not isinstance(recommended_binding, Mapping) or set(recommended_binding) != {
                "profile",
                "style",
            }:
                raise ValueError("Section template array policy has unsupported binding defaults.")
            style = recommended_binding.get("style")
            if (
                not isinstance(recommended_binding.get("profile"), str)
                or not isinstance(style, Mapping)
                or set(style) != {"colormap"}
                or not isinstance(style.get("colormap"), str)
            ):
                raise ValueError("Section template array policy has invalid binding defaults.")
        return self


class SectionTemplateSelection(_TemplateModel):
    """Sparse worker selection of a template, section slot, and physical mnemonics."""

    template_id: str = Field(
        min_length=1,
        description="Stable id from the host-issued section_templates descriptor.",
    )
    section_slot: str = Field(
        min_length=1,
        description="A section slot declared by the selected template resource.",
    )
    role_channels: dict[str, str] = Field(
        min_length=1,
        description=(
            "Map declared measurement role ids to exact channel mnemonics from the inspected "
            "source. Include every required role and only request-authorized optional roles."
        ),
    )
    title: str | None = Field(
        default=None,
        min_length=1,
        description="Optional section title; the only parameterized template property.",
    )


class SectionTemplateError(ValueError):
    """Safe bounded failure at the packaged template loading or expansion boundary."""

    def __init__(self, code: str, message: str) -> None:
        """Retain a stable code and safe message for canonical worker diagnostics."""
        self.code = code
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class LoadedSectionTemplate:
    """Validated template envelope and exact packaged-resource digest."""

    envelope: SectionTemplateEnvelope
    content_sha256: str

    def worker_descriptor(self) -> dict[str, object]:
        """Project safe role and composition metadata for a scoped worker."""
        tracks = {track.track_id: track for track in self.envelope.fragment.tracks or ()}
        return {
            "template_id": self.envelope.template_id,
            "version": self.envelope.version,
            "content_sha256": self.content_sha256,
            "purpose": self.envelope.purpose,
            "source_formats": list(self.envelope.source_formats),
            "measurement_families": list(self.envelope.measurement_families),
            "source_slot_policy": self.envelope.source_slot_policy,
            "section_slots": [slot.model_dump(mode="json") for slot in self.envelope.section_slots],
            "relationships": [item.model_dump(mode="json") for item in self.envelope.relationships],
            "roles": [
                {
                    "role_id": role.role_id,
                    "kind": role.kind,
                    "required": role.required,
                    "cardinality": {"minimum": role.minimum, "maximum": role.maximum},
                    "track_title": tracks[role.track_local_id].title,
                    "policy_id": next(
                        (
                            reference.policy_id
                            for reference in self.envelope.policy_references
                            if reference.role_id == role.role_id
                        ),
                        None,
                    ),
                }
                for role in self.envelope.roles
            ],
            "composition": [
                {"kind": track.kind, "title": track.title}
                for track in self.envelope.fragment.tracks or ()
            ],
            "parameterized_properties": list(self.envelope.parameterized_properties),
        }


def load_section_template(template_id: str) -> LoadedSectionTemplate:
    """Load one installed resource by stable id, never by a model-provided path."""
    resource_path = _RESOURCE_PATHS.get(template_id)
    if resource_path is None:
        raise SectionTemplateError("template_unknown", "The selected section template is unknown.")
    try:
        resource = files("wellplot.agent.code_mode").joinpath(resource_path)
        raw_bytes = resource.read_bytes()
        payload = yaml.safe_load(raw_bytes)
        envelope = SectionTemplateEnvelope.model_validate(payload)
    except (OSError, yaml.YAMLError, ValidationError, TypeError, ValueError):
        raise SectionTemplateError(
            "template_resource_invalid", "The packaged section template failed validation."
        ) from None
    if envelope.template_id != template_id:
        raise SectionTemplateError(
            "template_resource_identity_mismatch", "The packaged template identity is invalid."
        )
    return LoadedSectionTemplate(envelope, sha256(raw_bytes).hexdigest())


def _policy_entry(policy_id: str) -> dict[str, object]:
    """Resolve one template policy from canonical track archetypes."""
    entries = track_archetype_catalog()
    matches = [entry for entry in entries if str(entry.get("id")) == policy_id]
    if len(matches) != 1:
        raise SectionTemplateError(
            "template_policy_unavailable", "A referenced canonical template policy is unavailable."
        )
    return matches[0]


def available_section_template_descriptors() -> tuple[dict[str, object], ...]:
    """Return descriptors for the bounded installed template resources."""
    return tuple(
        load_section_template(template_id).worker_descriptor()
        for template_id in sorted(_RESOURCE_PATHS)
    )


def instantiate_section_template(
    selection: SectionTemplateSelection,
    *,
    source_handle: str,
    source_format: str | None,
    authorized_title: str | None = None,
    authorized_optional_channels: frozenset[str] = frozenset(),
) -> SectionSemanticDraft:
    """Expand one validated role selection into the existing semantic section draft."""
    template = load_section_template(selection.template_id)
    envelope = template.envelope
    normalized_format = None if source_format is None else source_format.casefold()
    if normalized_format not in envelope.source_formats:
        raise SectionTemplateError(
            "template_source_format_unsupported",
            "The selected template does not support the inspected source format.",
        )
    slot = next(
        (
            candidate
            for candidate in envelope.section_slots
            if candidate.slot_id == selection.section_slot
        ),
        None,
    )
    if slot is None:
        raise SectionTemplateError(
            "template_section_slot_unsupported", "The selected template has no such section slot."
        )
    roles = {role.role_id: role for role in envelope.roles}
    if set(selection.role_channels) - set(roles):
        raise SectionTemplateError(
            "template_role_unsupported", "The selection contains an unsupported measurement role."
        )
    missing_roles = {role.role_id for role in envelope.roles if role.required} - set(
        selection.role_channels
    )
    if missing_roles:
        raise SectionTemplateError(
            "template_required_role_missing", "A required template measurement role is missing."
        )
    for role_id, channel in selection.role_channels.items():
        role = roles[role_id]
        if not channel.strip() or channel != channel.strip():
            raise SectionTemplateError(
                "template_role_channel_invalid",
                "A role channel must be an exact non-empty mnemonic.",
            )
        if not role.required and channel not in authorized_optional_channels:
            raise SectionTemplateError(
                "template_optional_role_not_requested",
                "An optional template role was not established by the request.",
            )
    if selection.title is not None and (
        "section.title" not in envelope.parameterized_properties
        or selection.title != authorized_title
    ):
        raise SectionTemplateError(
            "template_override_unsupported",
            "The section title override is not authorized by the compiled request.",
        )
    role_channel_values = list(selection.role_channels.values())
    if len(role_channel_values) != len(set(role_channel_values)):
        raise SectionTemplateError(
            "template_duplicate_role_channel",
            "The template does not authorize one channel for multiple measurement roles.",
        )

    tracks: list[TrackSemanticDraft] = []
    for local_track in envelope.fragment.tracks or ():
        track_width = default_track_width_mm(local_track.kind)
        track_roles = [
            role
            for role in envelope.roles
            if role.track_local_id == local_track.track_id
            and role.role_id in selection.role_channels
        ]
        if not track_roles:
            if local_track.kind == "reference" and not (local_track.bindings or ()):
                semantic_id = (
                    f"template_{envelope.template_id.rsplit('.', maxsplit=1)[-1]}_"
                    f"{local_track.track_id}"
                )
                tracks.append(
                    ReferenceTrackSemanticDraft(
                        semantic_id=semantic_id,
                        kind="reference",
                        title=local_track.title or "",
                        width_mm=track_width,
                        bindings=(),
                    )
                )
            continue
        bindings = tuple(
            _binding_draft(
                role,
                selection.role_channels[role.role_id],
                policy_id=next(
                    (
                        reference.policy_id
                        for reference in envelope.policy_references
                        if reference.role_id == role.role_id
                    ),
                    None,
                ),
            )
            for role in track_roles
        )
        semantic_id = (
            f"template_{envelope.template_id.rsplit('.', maxsplit=1)[-1]}_{local_track.track_id}"
        )
        if local_track.kind == "reference":
            track = ReferenceTrackSemanticDraft(
                semantic_id=semantic_id,
                kind="reference",
                title=local_track.title or "",
                width_mm=track_width,
                bindings=bindings,  # type: ignore[arg-type]
            )
        elif local_track.kind == "normal":
            track = NormalTrackSemanticDraft(
                semantic_id=semantic_id,
                kind="normal",
                title=local_track.title or "",
                width_mm=track_width,
                bindings=bindings,  # type: ignore[arg-type]
            )
        elif local_track.kind == "array":
            track = ArrayTrackSemanticDraft(
                semantic_id=semantic_id,
                kind="array",
                title=local_track.title or "",
                width_mm=track_width,
                x_scale=None,
                bindings=bindings,  # type: ignore[arg-type]
            )
        else:
            raise SectionTemplateError(
                "template_track_kind_unsupported",
                "The template contains an unsupported track kind.",
            )
        tracks.append(track)
    return SectionSemanticDraft(
        title=selection.title or slot.label,
        source_candidate=source_handle,
        tracks=tuple(tracks),
    )


def _binding_draft(
    role: TemplateMeasurementRole, channel: str, *, policy_id: str | None
) -> CurveBindingSemanticDraft | RasterBindingSemanticDraft:
    """Create a minimal typed binding draft without presentation or physical identity."""
    semantic_id = f"template_role_{role.role_id}"
    if role.kind == "scalar":
        if policy_id is not None:
            raise SectionTemplateError(
                "template_policy_role_incompatible",
                "The selected policy is not supported for scalar measurement roles.",
            )
        return CurveBindingSemanticDraft(semantic_id=semantic_id, channel=channel)
    policy = {} if policy_id is None else _policy_entry(policy_id)
    recommended_binding = policy.get("recommended_binding")
    recommended_binding = recommended_binding if isinstance(recommended_binding, dict) else {}
    recommended_style = recommended_binding.get("style")
    recommended_style = recommended_style if isinstance(recommended_style, dict) else {}
    colormap = recommended_style.get("colormap")
    return RasterBindingSemanticDraft(
        semantic_id=semantic_id,
        channel=channel,
        profile=recommended_binding.get("profile"),
        colormap=colormap if isinstance(colormap, str) else None,
    )


__all__ = [
    "LoadedSectionTemplate",
    "SectionTemplateEnvelope",
    "SectionTemplateError",
    "SectionTemplateSelection",
    "TemplateMeasurementRole",
    "TemplatePolicyReference",
    "TemplateSectionRelationship",
    "TemplateSectionSlot",
    "available_section_template_descriptors",
    "instantiate_section_template",
    "load_section_template",
]
