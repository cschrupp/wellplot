###############################################################################
#
# Copyright (C) 2026 Carlos Schrupp
# SPDX-License-Identifier: Apache-2.0
#
###############################################################################

"""Generic asset-backed defaults for typed authoring intents."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from re import sub
from typing import Any

from .authoring_context import (
    AuthoringChannelCandidate,
    AuthoringChannelInventory,
    AuthoringChannelInventoryInput,
)
from .mcp.authoring_defaults import (
    form_default_catalog,
    style_preset_catalog,
    track_archetype_catalog,
)
from .model.intent import (
    AuthoringClearIntent,
    AuthoringCurveBindingIntent,
    AuthoringDocumentIntent,
    AuthoringRasterBindingIntent,
    AuthoringTrackIntent,
)


@dataclass(frozen=True)
class AuthoringDefaultsResolution:
    """Selected defaults and diagnostics for one typed desired state."""

    defaults: dict[str, Any]
    matched_families: dict[str, str]
    provenance: dict[str, str] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()


def _normalize(value: object) -> str:
    """Normalize one catalog or intent token for family matching."""
    return sub(r"[^a-z0-9]+", "", str(value).strip().lower())


def _normalized_values(values: object) -> set[str]:
    """Return normalized non-empty values from one optional catalog list."""
    if not isinstance(values, list):
        return set()
    return {_normalize(value) for value in values if _normalize(value)}


def _canonical_scale(value: object) -> dict[str, Any] | None:
    """Convert legacy or canonical scale keys into intent keys."""
    if not isinstance(value, Mapping):
        return None
    minimum = value.get("minimum", value.get("min"))
    maximum = value.get("maximum", value.get("max"))
    kind = str(value.get("kind", "linear")).strip().lower()
    if minimum is None or maximum is None or kind not in {"linear", "log", "tangential"}:
        return None
    return {
        "kind": kind,
        "minimum": minimum,
        "maximum": maximum,
        **({"reverse": bool(value["reverse"])} if "reverse" in value else {}),
        **({"unit": value["unit"]} if value.get("unit") else {}),
    }


def _canonical_style(value: object) -> dict[str, Any] | None:
    """Keep only style fields owned by the canonical intent contract."""
    if not isinstance(value, Mapping):
        return None
    allowed = {
        "color",
        "line_style",
        "line_width",
        "alpha",
        "fill_color",
        "fill_alpha",
        "colormap",
    }
    return {key: deepcopy(item) for key, item in value.items() if key in allowed}


def _grid_display(value: object) -> str | None:
    """Convert the boolean display shorthand used by the YAML catalog."""
    if isinstance(value, bool):
        return "below" if value else "none"
    if isinstance(value, str) and value in {"below", "above", "none"}:
        return value
    return None


def _canonical_grid(value: object) -> dict[str, Any] | None:
    """Flatten nested catalog grid settings into canonical intent fields."""
    if not isinstance(value, Mapping):
        return None
    result: dict[str, Any] = {}
    direct_fields = {
        "display",
        "major",
        "minor",
        "major_alpha",
        "minor_alpha",
        "horizontal_display",
        "horizontal_major_visible",
        "horizontal_minor_visible",
        "horizontal_major_color",
        "horizontal_minor_color",
        "horizontal_major_thickness",
        "horizontal_minor_thickness",
        "horizontal_major_alpha",
        "horizontal_minor_alpha",
        "vertical_display",
        "vertical_main_visible",
        "vertical_main_line_count",
        "vertical_main_thickness",
        "vertical_main_color",
        "vertical_main_alpha",
        "vertical_main_scale",
        "vertical_main_spacing_mode",
        "vertical_secondary_visible",
        "vertical_secondary_line_count",
        "vertical_secondary_thickness",
        "vertical_secondary_color",
        "vertical_secondary_alpha",
        "vertical_secondary_scale",
        "vertical_secondary_spacing_mode",
    }
    for field_name in direct_fields:
        if field_name not in value:
            continue
        field_value = value[field_name]
        if field_name in {"display", "horizontal_display", "vertical_display"}:
            field_value = _grid_display(field_value)
        if field_value is not None:
            result[field_name] = field_value

    nested_axes = {
        "horizontal": "horizontal",
        "vertical": "vertical",
    }
    nested_layers = {
        "main": "main",
        "secondary": "secondary",
    }
    nested_fields = {
        "visible": "visible",
        "line_count": "line_count",
        "thickness": "thickness",
        "color": "color",
        "alpha": "alpha",
        "scale": "scale",
        "spacing_mode": "spacing_mode",
    }
    for axis, axis_prefix in nested_axes.items():
        axis_value = value.get(axis)
        if not isinstance(axis_value, Mapping):
            continue
        for layer, layer_prefix in nested_layers.items():
            layer_value = axis_value.get(layer)
            if not isinstance(layer_value, Mapping):
                continue
            for field_name, field_value in layer_value.items():
                canonical_suffix = nested_fields.get(field_name)
                if canonical_suffix is None:
                    continue
                result[f"{axis_prefix}_{layer_prefix}_{canonical_suffix}"] = field_value
    return result or None


def _canonical_patch(value: object) -> dict[str, Any]:
    """Normalize one catalog patch while preserving supported canonical fields."""
    if not isinstance(value, Mapping):
        return {}
    patch: dict[str, Any] = {}
    for field_name, field_value in value.items():
        if field_name in {"scale", "x_scale"}:
            normalized = _canonical_scale(field_value)
            if normalized is not None:
                patch[field_name] = normalized
        elif field_name == "grid":
            normalized = _canonical_grid(field_value)
            if normalized is not None:
                patch[field_name] = normalized
        elif field_name == "style":
            normalized = _canonical_style(field_value)
            if normalized:
                patch[field_name] = normalized
        elif field_name == "header_display":
            if isinstance(field_value, Mapping):
                allowed = {
                    "show_name",
                    "show_unit",
                    "show_limits",
                    "show_color",
                    "wrap_name",
                }
                normalized = {
                    key: deepcopy(item) for key, item in field_value.items() if key in allowed
                }
                if normalized:
                    patch[field_name] = normalized
        elif field_name in {
            "kind",
            "title",
            "label",
            "width_mm",
            "profile",
            "normalization",
            "waveform_normalization",
            "interpolation",
            "show_raster",
            "alpha",
            "color_limits",
            "colorbar",
            "sample_axis",
            "waveform",
        }:
            patch[field_name] = deepcopy(field_value)
    return patch


def _flatten_defaults(
    defaults: dict[str, Any],
    path: str,
    value: object,
    provenance: dict[str, str] | None = None,
    source: str | None = None,
) -> None:
    """Store a default at its object path and at nested field paths."""
    if isinstance(value, Mapping):
        normalized = deepcopy(dict(value))
        existing = defaults.get(path)
        if isinstance(existing, Mapping):
            normalized = {**deepcopy(dict(existing)), **normalized}
        defaults[path] = normalized
        if provenance is not None and source is not None:
            provenance[path] = source
        for field_name, field_value in normalized.items():
            _flatten_defaults(
                defaults,
                f"{path}.{field_name}",
                field_value,
                provenance,
                source,
            )
        return
    defaults[path] = deepcopy(value)
    if provenance is not None and source is not None:
        provenance[path] = source


def _catalog_source(kind: str, entry: Mapping[str, Any]) -> str:
    """Return stable provenance text for one catalog entry."""
    return f"{kind}:{entry.get('id', '')}"


def _binding_channels(
    track: AuthoringTrackIntent,
    additional_bindings: Sequence[object] = (),
) -> list[str]:
    """Return explicit source mnemonics present on one intent track."""
    bindings: Sequence[object] = additional_bindings
    if isinstance(track.bindings, list):
        bindings = [*track.bindings, *additional_bindings]
    channels: list[str] = []
    for binding in bindings:
        if not isinstance(binding, (AuthoringCurveBindingIntent, AuthoringRasterBindingIntent)):
            continue
        if isinstance(binding.channel, str) and binding.channel.strip():
            channels.append(binding.channel.strip())
    return channels


def _recommended_channels(entry: Mapping[str, Any]) -> set[str]:
    """Return normalized channel-family members from one catalog entry."""
    return _normalized_values(entry.get("recommended_channels"))


def _binding_template_channels(
    template: Mapping[str, Any],
    preset: Mapping[str, Any] | None = None,
) -> set[str]:
    """Return normalized channel members from catalog-only family metadata."""
    alias_id = template.get("alias_id")
    if not isinstance(alias_id, str) or not isinstance(preset, Mapping):
        return set()
    families = preset.get("channel_families")
    if not isinstance(families, Mapping):
        return set()
    return _normalized_values(families.get(alias_id))


def _track_name_matches(track: AuthoringTrackIntent, entry: Mapping[str, Any]) -> bool:
    """Return whether a track identity names one catalog family."""
    title = track.title if isinstance(track.title, str) else ""
    identity = f"{_normalize(track.track_id)} {_normalize(title)}"
    family_tokens = (
        _normalize(entry.get("id", "")),
        _normalize(entry.get("label", "")),
    )
    return any(token and (token in identity or identity in token) for token in family_tokens)


def _entry_channels(entry: Mapping[str, Any]) -> set[str]:
    """Return all channels advertised by a track or style family."""
    channels = _recommended_channels(entry)
    for template in entry.get("binding_templates", []):
        if isinstance(template, Mapping):
            channels.update(_binding_template_channels(template, entry))
    return channels


def _track_match_score(
    track: AuthoringTrackIntent,
    entry: Mapping[str, Any],
    entries: Sequence[Mapping[str, Any]],
    additional_bindings: Sequence[object] = (),
) -> int:
    """Score one family using known evidence without rejecting unknowns."""
    entry_kind = str(entry.get("kind", "")).strip()
    if isinstance(track.kind, str) and entry_kind and track.kind != entry_kind:
        return 0
    requested_channels = _binding_channels(track, additional_bindings)
    channels = {_normalize(channel) for channel in requested_channels}
    family_channels = _entry_channels(entry)
    known_owners: dict[str, set[str]] = {}
    for candidate in entries:
        candidate_id = _normalize(candidate.get("id", ""))
        for channel in _entry_channels(candidate):
            known_owners.setdefault(channel, set()).add(candidate_id)
    entry_id = _normalize(entry.get("id", ""))
    contradictory_channels = {
        channel
        for channel in channels - family_channels
        if channel in known_owners and any(owner != entry_id for owner in known_owners[channel])
    }
    if contradictory_channels:
        return 0
    overlapping_channels = channels & family_channels
    name_match = _track_name_matches(track, entry)
    if channels and not overlapping_channels and not name_match:
        return 0
    score = 0
    if isinstance(track.kind, str) and track.kind == entry_kind:
        score += 20
    if name_match:
        score += 30
    if overlapping_channels:
        score += 25 + len(overlapping_channels)
    if not channels and not name_match:
        return 0
    return score


def _select_family(
    track: AuthoringTrackIntent,
    entries: list[dict[str, object]],
    additional_bindings: Sequence[object] = (),
) -> tuple[dict[str, object] | None, str | None, str | None]:
    """Select one unique family or return an ambiguity warning."""
    scored = [
        (score, entry)
        for entry in entries
        if (
            score := _track_match_score(
                track,
                entry,
                entries,
                additional_bindings,
            )
        )
        > 0
    ]
    if not scored:
        return None, None, None
    highest = max(score for score, _entry in scored)
    winners = [entry for score, entry in scored if score == highest]
    if len(winners) != 1:
        ids = ", ".join(str(entry.get("id", "")) for entry in winners)
        return None, None, f"Ambiguous defaults for track {track.track_id!r}: {ids}."
    selected = winners[0]
    return selected, str(selected.get("id", "")).strip() or None, None


def _unmatched_channels(
    track: AuthoringTrackIntent,
    entries: Sequence[Mapping[str, Any]],
    additional_bindings: Sequence[object] = (),
) -> tuple[str, ...]:
    """Return requested mnemonics absent from one catalog collection."""
    known_channels = set().union(*(_entry_channels(entry) for entry in entries))
    unmatched: dict[str, str] = {}
    for channel in _binding_channels(track, additional_bindings):
        normalized = _normalize(channel)
        if normalized and normalized not in known_channels:
            unmatched.setdefault(normalized, channel)
    return tuple(sorted(unmatched.values(), key=str.lower))


def _humanize_track_id(track_id: str) -> str:
    """Derive a readable title without requiring a scientific family match."""
    value = sub(r"([a-z0-9])([A-Z])", r"\1 \2", track_id)
    value = sub(r"[_\-.]+", " ", value).strip()
    return value.title()


def _infer_track_form(
    track: AuthoringTrackIntent,
    *,
    additional_bindings: Sequence[object] = (),
    additional_annotations: Sequence[object] = (),
) -> str | None:
    """Infer a track form from explicit wording and compatible child objects."""
    if isinstance(track.kind, str):
        return track.kind
    if isinstance(track.kind, AuthoringClearIntent):
        return None

    bindings: list[object] = []
    if isinstance(track.bindings, list):
        bindings.extend(track.bindings)
    bindings.extend(additional_bindings)
    if any(isinstance(binding, AuthoringRasterBindingIntent) for binding in bindings):
        return "array"
    if isinstance(track.annotations, list) or additional_annotations:
        return "annotation"

    identity = {
        _normalize(track.track_id),
        _normalize(track.title) if isinstance(track.title, str) else "",
    }
    if any(marker in token for token in identity for marker in ("depth", "reference") if token):
        return "reference"
    if any(isinstance(binding, AuthoringCurveBindingIntent) for binding in bindings):
        return "normal"
    return "normal"


def _scoped_direct_children(
    intent: AuthoringDocumentIntent,
) -> tuple[dict[tuple[str, str], list[object]], dict[tuple[str, str], list[object]]]:
    """Index root-level child declarations for track-form inference."""
    bindings_by_track: dict[tuple[str, str], list[object]] = {}
    for collection_name in ("curve_bindings", "raster_bindings"):
        children = getattr(intent, collection_name)
        if not isinstance(children, list):
            continue
        for child in children:
            section_id = getattr(child, "section_id", None)
            track_id = getattr(child, "track_id", None)
            if isinstance(section_id, str) and isinstance(track_id, str):
                bindings_by_track.setdefault((section_id, track_id), []).append(child)

    annotations_by_track: dict[tuple[str, str], list[object]] = {}
    if isinstance(intent.annotations, list):
        for annotation in intent.annotations:
            section_id = getattr(annotation, "section_id", None)
            track_id = getattr(annotation, "track_id", None)
            if isinstance(section_id, str) and isinstance(track_id, str):
                annotations_by_track.setdefault((section_id, track_id), []).append(annotation)
    return bindings_by_track, annotations_by_track


def _form_default(kind: str, catalog: list[dict[str, object]]) -> dict[str, object]:
    return next(
        (entry for entry in catalog if str(entry.get("id", "")).strip().lower() == kind),
        {},
    )


def default_track_width_mm(kind: str) -> float | None:
    """Return only the generic width for a track form, never a family preset."""
    width = _form_default(kind, form_default_catalog()).get("default_width_mm")
    return float(width) if isinstance(width, (int, float)) and width > 0 else None


def _add_generic_form_defaults(
    defaults: dict[str, Any],
    matched_families: dict[str, str],
    provenance: dict[str, str],
    *,
    track_path: str,
    track: AuthoringTrackIntent,
    form_defaults: list[dict[str, object]],
    additional_bindings: Sequence[object] = (),
    additional_annotations: Sequence[object] = (),
) -> None:
    """Complete required track-form fields without selecting a family."""
    form_kind = _infer_track_form(
        track,
        additional_bindings=additional_bindings,
        additional_annotations=additional_annotations,
    )
    if form_kind is None:
        return
    entry = _form_default(form_kind, form_defaults)
    if not entry:
        return
    patch = {
        "kind": entry.get("kind", form_kind),
        "width_mm": entry.get("default_width_mm"),
    }
    if track.title is None:
        patch["title"] = _humanize_track_id(track.track_id)
    source = _catalog_source("generic_form", entry)
    for field_name, field_value in _canonical_patch(patch).items():
        _flatten_defaults(
            defaults,
            f"{track_path}.{field_name}",
            field_value,
            provenance,
            source,
        )
    matched_families[f"{track_path}.form"] = str(entry.get("id", form_kind))


def _template_for_binding(
    binding: AuthoringCurveBindingIntent | AuthoringRasterBindingIntent,
    preset: Mapping[str, Any] | None,
) -> Mapping[str, Any] | None:
    """Select one style template by explicit channel-family metadata."""
    if preset is None or not isinstance(binding.channel, str):
        return None
    channel = _normalize(binding.channel)
    matches = [
        template
        for template in preset.get("binding_templates", [])
        if isinstance(template, Mapping) and channel in _binding_template_channels(template, preset)
    ]
    return matches[0] if len(matches) == 1 else None


def _add_binding_defaults(
    defaults: dict[str, Any],
    provenance: dict[str, str],
    *,
    binding_path: str,
    template: Mapping[str, Any] | None,
    fallback: Mapping[str, Any] | None,
    template_source: str | None,
    fallback_source: str | None,
) -> None:
    """Add non-conflicting template values, then authoritative family values."""
    for candidate, source in (
        (template, template_source),
        (fallback, fallback_source),
    ):
        if not isinstance(candidate, Mapping):
            continue
        patch = _canonical_patch(candidate)
        for field_name, field_value in patch.items():
            _flatten_defaults(
                defaults,
                f"{binding_path}.{field_name}",
                field_value,
                provenance,
                source,
            )


def _add_track_curve_defaults(
    defaults: dict[str, Any],
    matched_families: dict[str, str],
    provenance: dict[str, str],
    warnings: list[str],
    *,
    track_path: str,
    track: AuthoringTrackIntent,
    preset: Mapping[str, Any] | None,
    archetypes: list[dict[str, object]],
    presets: list[dict[str, object]],
    available_channels: Mapping[str, AuthoringChannelInventoryInput] | None,
) -> None:
    """Add family presentation defaults to new curve objects only."""
    if not isinstance(track.bindings, list):
        return
    for binding in track.bindings:
        if not isinstance(binding, (AuthoringCurveBindingIntent, AuthoringRasterBindingIntent)):
            continue
        binding_path = f"{track_path}.bindings[{binding.binding_id}]"
        scoped_binding = binding.model_copy(
            update={"section_id": binding.section_id or track.section_id},
        )
        _add_curve_binding_defaults(
            defaults,
            matched_families,
            provenance,
            warnings,
            binding=scoped_binding,
            binding_path=binding_path,
            archetypes=archetypes,
            presets=presets,
            preset=preset,
            available_channels=available_channels,
        )


def _channel_inventory(
    section_id: str | None,
    available_channels: Mapping[str, AuthoringChannelInventoryInput] | None,
) -> tuple[list[AuthoringChannelCandidate], bool]:
    """Return inspected candidates and whether the inventory is complete."""
    if not section_id or available_channels is None:
        return [], False
    raw_inventory = available_channels.get(section_id)
    if isinstance(raw_inventory, AuthoringChannelInventory):
        return list(raw_inventory.channels), raw_inventory.complete
    candidates: list[AuthoringChannelCandidate] = []
    for value in raw_inventory or ():
        if isinstance(value, AuthoringChannelCandidate):
            candidates.append(value)
        elif isinstance(value, str):
            candidates.append(AuthoringChannelCandidate(mnemonic=value))
        elif isinstance(value, Mapping):
            candidates.append(AuthoringChannelCandidate.model_validate(value))
    return candidates, True


def _binding_scale_is_compatible(
    binding: AuthoringCurveBindingIntent | AuthoringRasterBindingIntent,
    archetype: Mapping[str, Any] | None,
    available_channels: Mapping[str, AuthoringChannelInventoryInput] | None,
) -> bool:
    """Require one complete inspected native-unit match for family scales."""
    if not isinstance(archetype, Mapping) or not isinstance(binding.channel, str):
        return False
    expected_unit = archetype.get("native_unit")
    if not isinstance(expected_unit, str) or not expected_unit.strip():
        # Existing families without unit metadata retain their legacy scale
        # defaults; the GR convention is unit-gated by its packaged metadata.
        return True
    candidates, complete = _channel_inventory(binding.section_id, available_channels)
    if not complete:
        return False
    matches = [
        candidate
        for candidate in candidates
        if _normalize(candidate.mnemonic) == _normalize(binding.channel)
    ]
    return (
        len(matches) == 1
        and isinstance(matches[0].unit, str)
        and _normalize(matches[0].unit) == _normalize(expected_unit)
    )


def _binding_family(
    binding: AuthoringCurveBindingIntent | AuthoringRasterBindingIntent,
    archetypes: list[dict[str, object]],
) -> tuple[dict[str, object] | None, str | None, str | None]:
    """Resolve one binding's family using the existing channel matcher."""
    scoped_track = AuthoringTrackIntent(
        track_id=binding.track_id or binding.binding_id,
        section_id=binding.section_id,
        bindings=[binding],
    )
    return _select_family(scoped_track, archetypes)


def _add_curve_binding_defaults(
    defaults: dict[str, Any],
    matched_families: dict[str, str],
    provenance: dict[str, str],
    warnings: list[str],
    *,
    binding: AuthoringCurveBindingIntent | AuthoringRasterBindingIntent,
    binding_path: str,
    archetypes: list[dict[str, object]],
    presets: list[dict[str, object]],
    preset: Mapping[str, Any] | None,
    available_channels: Mapping[str, AuthoringChannelInventoryInput] | None,
) -> None:
    """Resolve omitted curve properties without assigning track composition."""
    archetype, archetype_id, warning = _binding_family(binding, archetypes)
    if archetype_id:
        matched_families[f"{binding_path}.archetype"] = archetype_id
    if warning:
        warnings.append(warning)

    effective_preset = preset
    if effective_preset is None:
        scoped_track = AuthoringTrackIntent(
            track_id=binding.track_id or binding.binding_id,
            section_id=binding.section_id,
            bindings=[binding],
        )
        effective_preset, preset_id, preset_warning = _select_family(scoped_track, presets)
        if preset_id:
            matched_families[f"{binding_path}.preset"] = preset_id
        if preset_warning:
            warnings.append(preset_warning)

    template = _template_for_binding(binding, effective_preset)
    fallback = archetype.get("recommended_binding") if isinstance(archetype, Mapping) else None
    if (
        isinstance(fallback, Mapping)
        and "scale" in fallback
        and not _binding_scale_is_compatible(binding, archetype, available_channels)
    ):
        fallback = {key: value for key, value in fallback.items() if key != "scale"}
        warnings.append(
            f"Scale default withheld for {binding.channel!r}: inspected native unit "
            "does not uniquely match the family catalog."
        )
    if (
        isinstance(template, Mapping)
        and "scale" in template
        and not _binding_scale_is_compatible(binding, archetype, available_channels)
    ):
        template = {key: value for key, value in template.items() if key != "scale"}
        warnings.append(
            f"Scale default withheld for {binding.channel!r}: inspected native unit "
            "does not uniquely match the family catalog."
        )
    _add_binding_defaults(
        defaults,
        provenance,
        binding_path=binding_path,
        template=template,
        fallback=fallback,
        template_source=(
            _catalog_source("style_preset", effective_preset)
            if isinstance(effective_preset, Mapping)
            else None
        ),
        fallback_source=(
            _catalog_source("family_archetype", archetype)
            if isinstance(archetype, Mapping)
            else None
        ),
    )


def generic_authoring_defaults(
    intent: AuthoringDocumentIntent,
    *,
    available_channels: Mapping[str, AuthoringChannelInventoryInput] | None = None,
) -> AuthoringDefaultsResolution:
    """Return generic defaults for omitted fields in one typed desired state."""
    defaults: dict[str, Any] = {}
    matched_families: dict[str, str] = {}
    provenance: dict[str, str] = {}
    warnings: list[str] = []
    archetypes = track_archetype_catalog()
    presets = [preset for preset in style_preset_catalog() if not preset.get("agent_recovery_only")]
    form_defaults = form_default_catalog()
    direct_bindings, direct_annotations = _scoped_direct_children(intent)
    for section in intent.sections if isinstance(intent.sections, list) else ():
        if not hasattr(section, "tracks") or not isinstance(section.tracks, list):
            continue
        for track in section.tracks:
            if not isinstance(track, AuthoringTrackIntent):
                continue
            track_path = f"sections[{section.section_id}].tracks[{track.track_id}]"
            scoped_bindings = direct_bindings.get((section.section_id, track.track_id), [])
            archetype, archetype_id, archetype_warning = _select_family(
                track,
                archetypes,
                scoped_bindings,
            )
            preset, preset_id, preset_warning = _select_family(
                track,
                presets,
                scoped_bindings,
            )
            if archetype_id:
                matched_families[f"{track_path}.archetype"] = archetype_id
            if preset_id:
                matched_families[f"{track_path}.preset"] = preset_id
            unmatched = _unmatched_channels(
                track,
                [*archetypes, *presets],
                scoped_bindings,
            )
            if unmatched:
                matched_families[f"{track_path}.unmatched_channels"] = ", ".join(unmatched)
                warnings.append(
                    f"Unmatched source channel(s) for track {track.track_id!r}: "
                    f"{', '.join(unmatched)}. Generic construction continues, but "
                    "family-specific presentation may be incomplete."
                )
            for warning in (archetype_warning, preset_warning):
                if warning:
                    warnings.append(warning)
            if archetype is None and preset is None and (archetype_warning or preset_warning):
                continue
            _add_generic_form_defaults(
                defaults,
                matched_families,
                provenance,
                track_path=track_path,
                track=track,
                form_defaults=form_defaults,
                additional_bindings=scoped_bindings,
                additional_annotations=direct_annotations.get(
                    (section.section_id, track.track_id), []
                ),
            )
            _add_track_curve_defaults(
                defaults,
                matched_families,
                provenance,
                warnings,
                track_path=track_path,
                track=track.model_copy(update={"section_id": section.section_id}),
                preset=preset,
                archetypes=archetypes,
                presets=presets,
                available_channels=available_channels,
            )

    # Sparse root-level bindings use their own canonical paths and can target
    # an existing track that is intentionally absent from the desired state.
    if isinstance(intent.curve_bindings, list):
        for binding in intent.curve_bindings:
            if not isinstance(binding, AuthoringCurveBindingIntent):
                continue
            binding_path = f"curve_bindings[{binding.binding_id}]"
            _add_curve_binding_defaults(
                defaults,
                matched_families,
                provenance,
                warnings,
                binding=binding,
                binding_path=binding_path,
                archetypes=archetypes,
                presets=presets,
                preset=None,
                available_channels=available_channels,
            )

    return AuthoringDefaultsResolution(
        defaults=defaults,
        matched_families=matched_families,
        provenance=provenance,
        warnings=tuple(dict.fromkeys(warnings)),
    )


def inspect_curve_family_defaults(
    *,
    mnemonic: str | None = None,
    unit: str | None = None,
    family_name: str | None = None,
) -> dict[str, Any]:
    """Inspect normalized family defaults using the automatic defaults resolver."""
    if unit and not mnemonic:
        raise ValueError("A unit filter requires a mnemonic lookup.")
    if bool(mnemonic) == bool(family_name):
        raise ValueError("Provide exactly one of mnemonic or family_name.")

    archetypes = track_archetype_catalog()
    query_mnemonic = mnemonic
    query_unit = unit
    if family_name:
        family_probe = AuthoringTrackIntent(track_id=family_name, title=family_name)
        family, _family_id, warning = _select_family(family_probe, archetypes)
        if family is None:
            return {
                "status": "ambiguous" if warning else "unknown",
                "query": {"family_name": family_name},
                "warnings": [warning] if warning else [],
            }
        channels = family.get("recommended_channels", [])
        if not isinstance(channels, list) or not channels:
            return {
                "status": "unknown",
                "query": {"family_name": family_name},
                "warnings": [],
            }
        query_mnemonic = str(channels[0])
        native_unit = family.get("native_unit")
        query_unit = str(native_unit) if isinstance(native_unit, str) else None

    assert query_mnemonic is not None
    binding = {
        "kind": "curve",
        "binding_id": "family-inspection",
        "section_id": "family-inspection",
        "track_id": "family-inspection",
        "channel": query_mnemonic,
    }
    intent = AuthoringDocumentIntent(
        curve_bindings=[binding],
    )
    inventory: dict[str, list[AuthoringChannelCandidate]] = {
        "family-inspection": [AuthoringChannelCandidate(mnemonic=query_mnemonic, unit=query_unit)]
    }
    resolution = generic_authoring_defaults(
        intent,
        available_channels=inventory,
    )
    base_path = "curve_bindings[family-inspection]."
    defaults = {
        path.removeprefix(base_path): value
        for path, value in resolution.defaults.items()
        if path.startswith(base_path)
    }
    provenance = {
        path.removeprefix(base_path): value
        for path, value in resolution.provenance.items()
        if path.startswith(base_path)
    }
    family_id = resolution.matched_families.get("curve_bindings[family-inspection].archetype")
    matched_archetype = next(
        (entry for entry in archetypes if str(entry.get("id", "")).strip() == family_id),
        {},
    )
    return {
        "status": "matched" if family_id else "ambiguous" if resolution.warnings else "unknown",
        "query": {
            **({"mnemonic": mnemonic} if mnemonic else {}),
            **({"unit": unit} if unit else {}),
            **({"family_name": family_name} if family_name else {}),
        },
        "family_id": family_id,
        "native_unit": matched_archetype.get("native_unit"),
        "defaults": defaults,
        "provenance": provenance,
        "warnings": list(resolution.warnings),
    }


__all__ = [
    "AuthoringDefaultsResolution",
    "generic_authoring_defaults",
    "inspect_curve_family_defaults",
]
