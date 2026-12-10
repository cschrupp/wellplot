"""Deterministic acceptance checks for the supported CBL/VDL packet."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

from wellplot.authoring import load_authoring_document

_EXPECTED_SECTIONS = ("main_pass", "repeat_pass")
_EXPECTED_SOURCE_DIGESTS = {
    "main_pass": "3ceb9100fd654d710155672a50a9e0f24ce9705db6ef8e424140f29bd02131f7",
    "repeat_pass": "a4a2e91b495172079fc47bc2e9c936f0ab60c9845bbed8e65bf56555a5e82640",
}
_EXPECTED_TRACKS = (
    ("combo", "normal", 50.0),
    ("depth", "reference", 10.0),
    ("cbl", "normal", 44.0),
    ("vdl", "array", 48.0),
)
_EXPECTED_CURVES = {
    "combo": (
        ("ECGR_STGC", "Gamma Ray (ECGR_STGC) QTGC-B", 0.0, 150.0, False, "#16a34a", "-", 0.8),
        ("TT", "Transit Time for CBL (TT) QSLT-B", 200.0, 400.0, True, "#2142ff", "-", 0.75),
        ("TENS", "Cable Tension (TENS)", 5000.0, 0.0, False, "#111111", "--", 0.65),
        ("MTEM", "Mud Temperature (MTEM) LEH-MT", 100.0, 500.0, False, "#111111", "-", 0.9),
    ),
    "depth": (
        ("STIT", "Stuck Tool Indicator, Total (STIT)", 0.0, 50.0, False, "#111111", "-", 0.65),
        ("TDSP", "Cable Drag", 0.0, 50.0, False, "#92400e", ":", 0.65),
        ("VSEC", "Tool_Tot. Drag", 0.0, 50.0, False, "#1d4ed8", "--", 0.65),
    ),
    "cbl": (
        ("CBL", "CBL Amplitude (CBL) QSLT-B", 0.0, 100.0, False, "#111111", "-", 0.75),
        ("CBL", "CBL Amplitude (CBL) QSLT-B", 0.0, 10.0, False, "#2563eb", "--", 0.65),
    ),
}
_EXPECTED_HEADER_VALUES = {
    "company": "University of Utah",
    "well": "FORGE 16B (78)-32",
    "field": "Utah Forge",
    "county": "Beaver",
    "state": "Utah",
    "section": "NWSW 32",
    "township": "26",
    "range": "9",
    "footage": "972' FSL & 523' FWL",
    "latitude": "38.501242",
    "longitude": "-112.882661",
    "logging_date": "08-May-2023",
    "measured_from": "Kelly Bushing",
    "elevation_kb": "5445.50 ft",
    "elevation_gl": "5415.00 ft",
    "elevation_df": "5445.00 ft",
    "top_log_interval": "25.00 ft",
    "bottom_log_interval": "4845.00 ft",
    "fluid_type": "Fresh Water",
    "run_number": "ONE",
    "driller_depth": "4980.00 ft",
    "logged_depth": "TD Not Tag",
    "fluid_density": "8.4 lbm/gal",
    "maximum_temperature": "177.2 degF",
    "logged_by": "D. May / D. Jones",
    "witnessed_by": "Leroy Swearingen",
}
_DETAIL_HEADER_KEYS = {
    "run_number",
    "driller_depth",
    "logged_depth",
    "fluid_density",
    "maximum_temperature",
    "logged_by",
    "witnessed_by",
}
_EXPECTED_SERVICE_TITLES = (
    "Cement Bond Log",
    "Variable Density Log",
    "Gamma Ray - CCL",
)
_LINE_STYLE_ALIASES = {
    "-": "-",
    "solid": "-",
    "--": "--",
    "dashed": "--",
    ":": ":",
    "dotted": ":",
}

_PASS = "PASS"
_FAIL = "FAIL"
_NOT_CHECKABLE = "NOT_CHECKABLE"
_HARNESS_ERROR = "HARNESS_ERROR"


def _close(left: object, right: float) -> bool:
    try:
        return abs(float(left) - right) < 1e-9
    except (TypeError, ValueError):
        return False


def _line_style_matches(actual: object, expected: object) -> bool:
    """Treat Matplotlib shorthand and equivalent descriptive styles equally."""
    actual_style = str(actual)
    expected_style = str(expected)
    return _LINE_STYLE_ALIASES.get(actual_style, actual_style) == _LINE_STYLE_ALIASES.get(
        expected_style, expected_style
    )


def _values_for_header_key(header: Mapping[str, Any], key: str) -> list[str]:
    values: list[str] = []
    if key not in _DETAIL_HEADER_KEYS:
        return [
            str((field.get("value") or {}).get("value"))
            for field in header.get("general_fields", [])
            if isinstance(field, Mapping) and field.get("key") == key
        ]

    for row in header.get("detail", {}).get("rows", []):
        if not isinstance(row, Mapping):
            continue
        if row.get("key") == key and row.get("values"):
            values.extend(_nested_slot_values(row["values"][:1]) or [""])
        for index, column in enumerate(row.get("columns", [])):
            keys = row.get("keys", [])
            owner = keys[index] if index < len(keys) else row.get("key") if index == 0 else None
            if owner == key:
                values.extend(_nested_slot_values(column.get("cells", [])[:1]) or [""])
    return values


def _nested_slot_values(value: object) -> list[str]:
    if isinstance(value, Mapping):
        if "slot_id" in value and isinstance(value.get("value"), Mapping):
            slot_value = value["value"].get("value")
            return [] if slot_value is None else [str(slot_value)]
        result: list[str] = []
        for child in value.values():
            result.extend(_nested_slot_values(child))
        return result
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        result = []
        for child in value:
            result.extend(_nested_slot_values(child))
        return result
    return []


def _check_header(payload: Mapping[str, Any], errors: list[str]) -> None:
    header = payload.get("header")
    if not isinstance(header, Mapping):
        errors.append("header is missing")
        return
    service_titles = [
        item.get("value", {}).get("value")
        for item in header.get("service_titles", [])
        if isinstance(item, Mapping) and isinstance(item.get("value"), Mapping)
    ]
    if tuple(service_titles) != _EXPECTED_SERVICE_TITLES:
        errors.append(f"service titles mismatch: {service_titles!r}")
    for key, expected in _EXPECTED_HEADER_VALUES.items():
        if _values_for_header_key(header, key) != [expected]:
            errors.append(f"header value {key!r} is not {expected!r}")


def _remark_texts(payload: Mapping[str, Any]) -> list[str]:
    """Return normalized remark text without assigning benchmark-specific titles."""
    texts: list[str] = []
    for item in payload.get("remarks", []):
        if not isinstance(item, Mapping):
            continue
        texts.append(
            " ".join(
                [
                    str(item.get("title") or ""),
                    str(item.get("text") or ""),
                    *[str(line) for line in item.get("lines", [])],
                ]
            ).casefold()
        )
    return texts


def _has_remark_semantics(
    texts: Sequence[str],
    *,
    required: tuple[str, ...],
    one_of: tuple[str, ...] = (),
) -> bool:
    """Match a bounded semantic requirement independent of wording or title."""
    for text in texts:
        if all(token in text for token in required) and (
            not one_of or any(token in text for token in one_of)
        ):
            return True
    return False


def _check_remarks(payload: Mapping[str, Any], errors: list[str]) -> None:
    """Check the CBL remark contract by meaning rather than exact prose."""
    texts = _remark_texts(payload)
    requirements = (
        (
            "reconstruction scope",
            ("reconstruct", "supported"),
            ("heading", "remark", "pass", "tail"),
        ),
        (
            "source provenance",
            ("source", "dlis"),
            ("stage", "file", "data"),
        ),
        (
            "reproduction boundary",
            ("wellplot",),
            ("boundary", "vendor", "disclaimer", "ip", "public"),
        ),
    )
    owners: set[int] = set()
    for name, required, one_of in requirements:
        matches = [
            index
            for index, text in enumerate(texts)
            if _has_remark_semantics([text], required=required, one_of=one_of)
        ]
        if len(matches) != 1 or matches[0] in owners:
            errors.append(f"remarks do not establish semantic requirement {name!r} exactly once")
        else:
            owners.add(matches[0])
    if len(owners) == len(requirements) and len(texts) != len(requirements):
        errors.append("remarks must contain exactly three owned entries")


def _check_scale(
    binding: Mapping[str, Any],
    *,
    minimum: float,
    maximum: float,
    reverse: bool,
    requirement: str,
    errors: list[str],
) -> None:
    scale = binding.get("scale")
    if not isinstance(scale, Mapping):
        errors.append(f"{requirement}: scale is missing")
        return
    if scale.get("kind") != "linear":
        errors.append(f"{requirement}: scale kind is not linear")
    actual_minimum = scale.get("minimum")
    actual_maximum = scale.get("maximum")
    actual_reverse = bool(scale.get("reverse"))
    expected_left = maximum if reverse else minimum
    expected_right = minimum if reverse else maximum
    actual_left = actual_maximum if actual_reverse else actual_minimum
    actual_right = actual_minimum if actual_reverse else actual_maximum
    if not _close(actual_left, expected_left) or not _close(actual_right, expected_right):
        errors.append(
            f"{requirement}: scale endpoints are "
            f"{actual_left!r} to {actual_right!r}, expected {expected_left!r} to {expected_right!r}"
        )


def _check_curve(
    binding: Mapping[str, Any],
    expected: tuple[object, ...],
    *,
    section_id: str,
    track_id: str,
    index: int,
    errors: list[str],
) -> None:
    channel, label, minimum, maximum, reverse, color, line_style, line_width = expected
    requirement = f"{section_id}/{track_id}[{index}]"
    if binding.get("kind") != "curve" or binding.get("channel") != channel:
        errors.append(f"{requirement}: expected curve channel {channel!r}")
    if binding.get("label") != label:
        errors.append(f"{requirement}: label mismatch")
    _check_scale(
        binding,
        minimum=minimum,
        maximum=maximum,
        reverse=reverse,
        requirement=requirement,
        errors=errors,
    )
    style = binding.get("style")
    if not isinstance(style, Mapping):
        errors.append(f"{requirement}: style is missing")
        return
    if style.get("color") != color:
        errors.append(f"{requirement}: color is {style.get('color')!r}")
    if not _line_style_matches(style.get("line_style"), line_style):
        errors.append(f"{requirement}: line style is {style.get('line_style')!r}")
    if not _close(style.get("line_width"), float(line_width)):
        errors.append(f"{requirement}: line width is {style.get('line_width')!r}")


def _check_raster(track: Mapping[str, Any], *, section_id: str, errors: list[str]) -> None:
    requirement = f"{section_id}/vdl/VDL"
    x_scale = track.get("x_scale")
    if not isinstance(x_scale, Mapping) or x_scale.get("kind") != "linear":
        errors.append(f"{requirement}: track x-scale is not linear")
    elif not _close(x_scale.get("minimum"), 200.0) or not _close(x_scale.get("maximum"), 1200.0):
        errors.append(f"{requirement}: track x-scale bounds are {x_scale!r}")
    grid = track.get("grid")
    if not isinstance(grid, Mapping) or grid.get("vertical_main_visible") is not False:
        errors.append(f"{requirement}: main vertical grid must be hidden")
    if not isinstance(grid, Mapping) or grid.get("vertical_secondary_visible") is not False:
        errors.append(f"{requirement}: secondary vertical grid must be hidden")

    bindings = [item for item in track.get("bindings", []) if isinstance(item, Mapping)]
    if len(bindings) != 1:
        errors.append(f"{requirement}: expected one raster binding")
        return
    binding = bindings[0]
    if binding.get("kind") != "raster" or binding.get("channel") != "VDL":
        errors.append(f"{requirement}: raster channel is not VDL")
    if binding.get("label") != "VDL VariableDensity (VDL) QSLT-B":
        errors.append(f"{requirement}: raster label mismatch")
    if binding.get("profile") != "vdl":
        errors.append(f"{requirement}: raster profile is not vdl")
    style = binding.get("style")
    if not isinstance(style, Mapping) or style.get("colormap") != "gray_r":
        errors.append(f"{requirement}: raster colormap is not gray_r")
    colorbar = binding.get("colorbar")
    if colorbar != {"enabled": True, "label": "Amplitude", "position": "header"}:
        errors.append(f"{requirement}: colorbar settings are {colorbar!r}")
    sample_axis = binding.get("sample_axis")
    expected_sample_axis = {
        "enabled": True,
        "unit": "us",
        "minimum": 200.0,
        "maximum": 1200.0,
        "tick_count": 7,
        "source_origin": 40.0,
        "source_step": 10.0,
    }
    if not isinstance(sample_axis, Mapping):
        errors.append(f"{requirement}: sample axis is missing")
    else:
        for key, expected in expected_sample_axis.items():
            actual = sample_axis.get(key)
            matches = (
                _close(actual, expected) if isinstance(expected, float) else actual == expected
            )
            if not matches:
                errors.append(f"{requirement}: sample axis {key} is {actual!r}")


def _check_sections(payload: Mapping[str, Any], errors: list[str]) -> None:
    sections = payload.get("sections")
    if not isinstance(sections, list) or [item.get("id") for item in sections] != list(
        _EXPECTED_SECTIONS
    ):
        errors.append("sections must be ordered as main_pass, repeat_pass")
        return
    for section_id, section in zip(_EXPECTED_SECTIONS, sections, strict=True):
        if not isinstance(section, Mapping):
            errors.append(f"section {section_id!r} is not an object")
            continue
        source = section.get("data_source")
        if not isinstance(source, Mapping) or source.get("source_format") != "dlis":
            errors.append(f"section {section_id}: DLIS data source is missing")
        else:
            expected_source = "CBL_Main.dlis" if section_id == "main_pass" else "CBL_Repeat.dlis"
            if Path(str(source.get("source_path", ""))).name != expected_source:
                errors.append(f"section {section_id}: source is not {expected_source}")
        depth_range = section.get("depth_range")
        if depth_range is not None:
            try:
                invalid_depth_range = (
                    not isinstance(depth_range, Sequence)
                    or len(depth_range) != 2
                    or float(depth_range[0]) >= float(depth_range[1])
                )
            except (TypeError, ValueError):
                invalid_depth_range = True
            if invalid_depth_range:
                errors.append(f"section {section_id}: depth range is invalid")
        tracks = section.get("tracks")
        if not isinstance(tracks, list) or [item.get("id") for item in tracks] != [
            item[0] for item in _EXPECTED_TRACKS
        ]:
            errors.append(f"section {section_id}: track order is invalid")
            continue
        for track, expected_track in zip(tracks, _EXPECTED_TRACKS, strict=True):
            track_id, kind, width = expected_track
            if not isinstance(track, Mapping):
                errors.append(f"section {section_id}: track {track_id} is not an object")
                continue
            if track.get("kind") != kind or not _close(track.get("width_mm"), width):
                errors.append(f"{section_id}/{track_id}: kind or width mismatch")
            if track_id == "vdl":
                _check_raster(track, section_id=section_id, errors=errors)
                continue
            bindings = [item for item in track.get("bindings", []) if isinstance(item, Mapping)]
            expected_curves = _EXPECTED_CURVES[track_id]
            if len(bindings) != len(expected_curves):
                errors.append(
                    f"{section_id}/{track_id}: expected {len(expected_curves)} "
                    f"bindings, got {len(bindings)}"
                )
                continue
            for index, expected_curve in enumerate(expected_curves):
                _check_curve(
                    bindings[index],
                    expected_curve,
                    section_id=section_id,
                    track_id=track_id,
                    index=index,
                    errors=errors,
                )
            if track_id == "cbl" and len({item.get("binding_id") for item in bindings}) != 2:
                errors.append(f"{section_id}/cbl: duplicate CBL bindings need distinct ids")


def _check_section_order(payload: Mapping[str, Any], errors: list[str]) -> None:
    """Check section order and the section-level depth range."""
    sections = payload.get("sections")
    actual = [item.get("id") for item in sections] if isinstance(sections, list) else None
    if actual != list(_EXPECTED_SECTIONS):
        errors.append(f"section order is {actual!r}, expected {list(_EXPECTED_SECTIONS)!r}")
    if not isinstance(sections, list):
        return
    for section in sections:
        if not isinstance(section, Mapping):
            errors.append("section is not an object")
            continue
        depth_range = section.get("depth_range")
        if depth_range is None:
            continue
        try:
            invalid_depth_range = (
                not isinstance(depth_range, Sequence)
                or isinstance(depth_range, (str, bytes, bytearray))
                or len(depth_range) != 2
                or float(depth_range[0]) >= float(depth_range[1])
            )
        except (TypeError, ValueError):
            invalid_depth_range = True
        if invalid_depth_range:
            errors.append(f"{section.get('id')}: depth range is invalid")


def _check_track_structure(payload: Mapping[str, Any], errors: list[str]) -> None:
    """Check ordered track identity, type, and width for both sections."""
    sections = payload.get("sections")
    if not isinstance(sections, list):
        errors.append("sections are missing")
        return
    expected_ids = [item[0] for item in _EXPECTED_TRACKS]
    for section in sections:
        if not isinstance(section, Mapping):
            errors.append("section is not an object")
            continue
        tracks = section.get("tracks")
        if not isinstance(tracks, list):
            errors.append(f"{section.get('id')}: tracks are missing")
            continue
        actual_ids = [item.get("id") for item in tracks if isinstance(item, Mapping)]
        if actual_ids != expected_ids:
            errors.append(f"{section.get('id')}: track order is {actual_ids!r}")
            continue
        for track, (track_id, kind, width) in zip(tracks, _EXPECTED_TRACKS, strict=True):
            if not isinstance(track, Mapping):
                errors.append(f"{section.get('id')}/{track_id}: track is not an object")
                continue
            if track.get("kind") != kind:
                errors.append(f"{section.get('id')}/{track_id}: kind is {track.get('kind')!r}")
            if not _close(track.get("width_mm"), width):
                errors.append(f"{section.get('id')}/{track_id}: width is {track.get('width_mm')!r}")


def _check_binding_structure(payload: Mapping[str, Any], errors: list[str]) -> None:
    """Check channel identity and multiplicity without checking presentation."""
    sections = payload.get("sections")
    if not isinstance(sections, list):
        errors.append("sections are missing")
        return
    expected_by_track = {
        track_id: [item[0] for item in expected] for track_id, expected in _EXPECTED_CURVES.items()
    }
    for section in sections:
        if not isinstance(section, Mapping):
            continue
        section_id = str(section.get("id"))
        source = section.get("data_source")
        expected_source = "CBL_Main.dlis" if section_id == "main_pass" else "CBL_Repeat.dlis"
        if (
            not isinstance(source, Mapping)
            or source.get("source_format") != "dlis"
            or Path(str(source.get("source_path", ""))).name != expected_source
        ):
            errors.append(f"{section_id}: source is not {expected_source}")
        for track_id, expected_channels in expected_by_track.items():
            track = next(
                (item for item in section.get("tracks", []) if item.get("id") == track_id),
                None,
            )
            if not isinstance(track, Mapping):
                errors.append(f"{section.get('id')}/{track_id}: track is missing")
                continue
            bindings = [item for item in track.get("bindings", []) if isinstance(item, Mapping)]
            actual_channels = [item.get("channel") for item in bindings]
            if actual_channels != expected_channels:
                errors.append(
                    f"{section.get('id')}/{track_id}: channels are {actual_channels!r}, "
                    f"expected {expected_channels!r}"
                )
            if track_id == "cbl" and len({item.get("binding_id") for item in bindings}) != 2:
                errors.append(f"{section.get('id')}/cbl: repeated CBL bindings need distinct ids")


def _check_reference_semantics(payload: Mapping[str, Any], errors: list[str]) -> None:
    """Check the explicit depth/reference track used by the CBL contract."""
    sections = payload.get("sections")
    if not isinstance(sections, list):
        errors.append("sections are missing")
        return
    for section in sections:
        if not isinstance(section, Mapping):
            continue
        depth = next(
            (item for item in section.get("tracks", []) if item.get("id") == "depth"),
            None,
        )
        if not isinstance(depth, Mapping) or depth.get("kind") != "reference":
            errors.append(f"{section.get('id')}/depth: reference track is missing")
            continue
        if depth.get("axis") != "depth" or depth.get("define_layout") is not True:
            errors.append(f"{section.get('id')}/depth: track does not own the depth layout")
        expected = [item[0] for item in _EXPECTED_CURVES["depth"]]
        actual = [item.get("channel") for item in depth.get("bindings", [])]
        if actual != expected:
            errors.append(f"{section.get('id')}/depth: reference overlay ownership mismatch")


def _inspect_physical_bindings(
    payload: Mapping[str, Any], path: Path, runtime_root: Path
) -> tuple[dict[str, Any], list[str]]:
    """Re-resolve saved physical bindings against the exact qualified DLIS bytes."""
    from pydantic import TypeAdapter

    from wellplot.agent.code_mode.enrichment import SourceContext, _channel_candidate
    from wellplot.agent.code_mode.source_loader import LogfileSourceLoader
    from wellplot.authoring_context import resolve_physical_channel
    from wellplot.model.channels import DLISChannelAddress, PhysicalChannelRef

    evidence: dict[str, Any] = {}
    errors: list[str] = []
    loader = LogfileSourceLoader(runtime_root=runtime_root)
    for section in payload.get("sections", []):
        section_id = section["id"]
        source = section.get("data_source") or {}
        location = path.parent / source.get("source_path", "")
        try:
            with location.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if source.get("source_format") != "dlis" or digest != _EXPECTED_SOURCE_DIGESTS.get(
                section_id
            ):
                errors.append(f"{section_id}: qualified DLIS source digest or format mismatch")
                continue
            inventory = loader.load(location, "dlis")
            with location.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                    errors.append(f"{section_id}: DLIS bytes changed during verification")
                    continue
        except (OSError, RuntimeError) as exc:
            errors.append(f"{section_id}: DLIS verification failed ({type(exc).__name__})")
            continue
        bindings: dict[str, Any] = {}
        evidence[section_id] = {"source_sha256": digest, "bindings": bindings}
        context = SourceContext(
            candidate_id=section_id,
            canonical_path=str(location.resolve()),
            source_format="dlis",
            source_content_sha256=digest,
            dlis_frames=inventory.dlis_frames,
        )
        candidates = tuple(
            _channel_candidate(item, source=context, inspection_snapshot_id=digest)
            for item in inventory.channels
        )
        for track in section.get("tracks", []):
            for binding in track.get("bindings", []):
                matches = [
                    item for item in inventory.channels if item.mnemonic == binding["channel"]
                ]
                binding_id = binding["binding_id"]
                kind = "array" if binding["kind"] == "raster" else "scalar"
                if binding.get("physical_ref") is not None:
                    ref = TypeAdapter(PhysicalChannelRef).validate_python(binding["physical_ref"])
                    resolution = resolve_physical_channel(
                        binding["channel"], candidates, inventory_complete=True, exact_ref=ref
                    )
                    if (
                        resolution.resolved_ref != ref
                        or resolution.candidates[0].kind != kind
                        or binding_id in bindings
                        or (
                            binding["channel"] == "TENS"
                            and (
                                not isinstance(ref.address, DLISChannelAddress)
                                or not ref.address.frame_fingerprint.startswith("T.FRAME-I.60B-")
                            )
                        )
                    ):
                        errors.append(
                            f"{section_id}/{binding_id}: incorrect exact physical binding"
                        )
                        continue
                    bindings[binding_id] = {
                        "track_id": track["id"],
                        "channel": binding["channel"],
                        "identity": resolution.candidates[0].physical_identity,
                        "physical_ref": binding["physical_ref"],
                    }
                    continue
                if (
                    len(matches) != 1
                    or matches[0].addressability != "ADDRESSABLE"
                    or matches[0].kind != kind
                    or not matches[0].physical_identity
                    or binding_id in bindings
                ):
                    errors.append(f"{section_id}/{binding_id}: no unique physical binding")
                    continue
                bindings[binding_id] = {
                    "track_id": track["id"],
                    "channel": binding["channel"],
                    "identity": matches[0].physical_identity,
                }
    return evidence, errors


def _check_presentation(payload: Mapping[str, Any], errors: list[str]) -> None:
    """Check labels, scales, styles, widths, and other explicit presentation."""
    sections = payload.get("sections")
    if not isinstance(sections, list):
        errors.append("sections are missing")
        return
    for section_id, section in ((item.get("id"), item) for item in sections):
        if not isinstance(section, Mapping):
            continue
        for track_id, expected_curves in _EXPECTED_CURVES.items():
            track = next(
                (item for item in section.get("tracks", []) if item.get("id") == track_id),
                None,
            )
            if not isinstance(track, Mapping):
                errors.append(f"{section_id}/{track_id}: track is missing")
                continue
            bindings = [item for item in track.get("bindings", []) if isinstance(item, Mapping)]
            if len(bindings) != len(expected_curves):
                errors.append(f"{section_id}/{track_id}: presentation bindings are incomplete")
            cursor = 0
            for index, binding in enumerate(bindings):
                while cursor < len(expected_curves) and expected_curves[cursor][0] != binding.get(
                    "channel"
                ):
                    cursor += 1
                if cursor == len(expected_curves):
                    errors.append(f"{section_id}/{track_id}[{index}]: unexpected binding order")
                    break
                _check_curve(
                    binding,
                    expected_curves[cursor],
                    section_id=str(section_id),
                    track_id=track_id,
                    index=index,
                    errors=errors,
                )
                cursor += 1
        raster = next(
            (item for item in section.get("tracks", []) if item.get("id") == "vdl"),
            None,
        )
        if isinstance(raster, Mapping):
            _check_raster(raster, section_id=str(section_id), errors=errors)


def _check_report_presentation(payload: Mapping[str, Any], errors: list[str]) -> None:
    """Attribute report header and page/output presentation to CBL-01."""
    _check_header(payload, errors)
    _check_report_settings(payload, errors)


def _check_raster_requirement(payload: Mapping[str, Any], errors: list[str]) -> None:
    """Check raster settings for every expected VDL track."""
    sections = payload.get("sections")
    if not isinstance(sections, list):
        errors.append("sections are missing")
        return
    for section in sections:
        if not isinstance(section, Mapping):
            continue
        for track in section.get("tracks", []):
            if isinstance(track, Mapping) and track.get("id") == "vdl":
                _check_raster(track, section_id=str(section.get("id")), errors=errors)


def _requirement_result(
    requirement_id: str,
    checker: object,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Run one deterministic checker and preserve its requirement identity."""
    errors: list[str] = []
    try:
        checker(payload, errors)  # type: ignore[operator]
    except Exception as exc:  # pragma: no cover - defensive harness boundary
        return {
            "id": requirement_id,
            "status": _HARNESS_ERROR,
            "errors": [f"checker raised {type(exc).__name__}: {exc}"],
        }
    return {"id": requirement_id, "status": _PASS if not errors else _FAIL, "errors": errors}


def _cbl_requirements(
    payload: Mapping[str, Any],
    *,
    canonical_valid: bool,
    execution_evidence: Mapping[str, Any] | None,
) -> list[dict[str, Any]]:
    """Return the requirement-level CBL acceptance result."""
    requirements = [
        _requirement_result("CBL-01", _check_report_presentation, payload),
        _requirement_result("CBL-02", _check_remarks, payload),
        _requirement_result("CBL-03", _check_section_order, payload),
        _requirement_result("CBL-04", _check_track_structure, payload),
        _requirement_result("CBL-05", _check_binding_structure, payload),
        _requirement_result("CBL-06", _check_reference_semantics, payload),
        _requirement_result("CBL-07", _check_raster_requirement, payload),
        _requirement_result("CBL-08", _check_presentation, payload),
    ]
    if not canonical_valid:
        requirements.append(
            {
                "id": "CBL-09",
                "status": _FAIL,
                "errors": ["canonical document validation failed"],
            }
        )
    elif execution_evidence is None:
        requirements.append(
            {
                "id": "CBL-09",
                "status": _NOT_CHECKABLE,
                "errors": [],
                "reason": "persistence/render evidence was not supplied",
            }
        )
    else:
        evidence_errors = [
            key for key in ("persisted", "rendered") if execution_evidence.get(key) is not True
        ]
        requirements.append(
            {
                "id": "CBL-09",
                "status": _PASS if not evidence_errors else _FAIL,
                "errors": [
                    f"missing successful execution evidence: {key}" for key in evidence_errors
                ],
            }
        )
    return requirements


def _check_report_settings(payload: Mapping[str, Any], errors: list[str]) -> None:
    page = payload.get("page")
    if not isinstance(page, Mapping):
        errors.append("page settings are missing")
    else:
        for key, expected in {"size": "A4", "orientation": "portrait", "continuous": False}.items():
            if page.get(key) != expected:
                errors.append(f"page {key} is {page.get(key)!r}, expected {expected!r}")
        for key, expected in {"width_mm": 210.0, "height_mm": 297.0}.items():
            if page.get(key) is not None and not _close(page[key], expected):
                errors.append(f"page {key} overrides the requested A4 geometry: {page[key]!r}")
    # This packet requests readable typography. This is an evaluation criterion,
    # not a new minimum imposed on the general authoring API; None keeps auto sizing.
    header = payload.get("header") or {}
    for title in header.get("service_titles", []):
        _check_readable_font(title, "font_size", title.get("slot_id"), errors)
    for remark in payload.get("remarks", []):
        for key in ("font_size", "title_font_size"):
            _check_readable_font(remark, key, remark.get("title"), errors)
    output = payload.get("output")
    if not isinstance(output, Mapping) or output.get("backend") != "matplotlib":
        errors.append("output backend must be matplotlib")
    if not isinstance(payload.get("tail"), Mapping) or payload["tail"].get("enabled") is not True:
        errors.append("tail must be enabled")


def _check_readable_font(
    item: Mapping[str, Any], key: str, target: object, errors: list[str]
) -> None:
    """Reject unreadable explicit sizes in the CBL acceptance packet."""
    value = item.get(key)
    if value is not None and float(value) < 6.0:
        errors.append(f"{target}: {key} must be automatic or at least 6 pt, got {value!r}")


def verify_cbl_packet(
    logfile_path: str | Path,
    *,
    execution_evidence: Mapping[str, Any] | None = None,
    inspection_root: Path | None = None,
) -> dict[str, Any]:
    """Verify the final supported CBL packet without consulting the agent.

    ``ok`` and ``errors`` remain compatible with the original notebook helper.
    D0 consumers should use ``acceptance_status`` and ``requirements`` because
    those fields distinguish unsupported execution evidence from workflow
    failures and verifier failures.
    """
    path = Path(logfile_path)
    result: dict[str, Any] = {
        "ok": False,
        "document_path": str(path),
        "document_sha256": hashlib.sha256(path.read_bytes()).hexdigest()
        if path.is_file()
        else None,
        "errors": [],
        "requirements": [],
        "acceptance_status": _HARNESS_ERROR,
        "harness_error": False,
    }
    errors: list[str] = result["errors"]
    try:
        document = load_authoring_document(path)
    except Exception as exc:  # pragma: no cover - exact Pydantic errors vary by version
        errors.append(f"document validation failed: {exc}")
        result["harness_error"] = False
        try:
            raw_payload = yaml.safe_load(path.read_text(encoding="utf-8"))
        except Exception:
            raw_payload = None
        if isinstance(raw_payload, Mapping):
            result["requirements"] = _cbl_requirements(
                raw_payload,
                canonical_valid=False,
                execution_evidence=execution_evidence,
            )
            result["requirements"][0]["errors"].append(str(exc))
        else:
            result["requirements"] = [{"id": "CBL-09", "status": _FAIL, "errors": list(errors)}]
        result["acceptance_status"] = _FAIL
        return result
    payload = document.model_dump(mode="json")
    _check_header(payload, errors)
    _check_remarks(payload, errors)
    _check_sections(payload, errors)
    _check_report_settings(payload, errors)
    result["ok"] = not errors
    result["requirements"] = _cbl_requirements(
        payload,
        canonical_valid=True,
        execution_evidence=execution_evidence,
    )
    binding_check = next(row for row in result["requirements"] if row["id"] == "CBL-05")
    if inspection_root is not None:
        physical, physical_errors = _inspect_physical_bindings(payload, path, inspection_root)
        result["physical_bindings"] = physical
        if set(physical) != set(_EXPECTED_SECTIONS):
            section_check = next(row for row in result["requirements"] if row["id"] == "CBL-03")
            section_check["errors"].append("Main/Repeat source identities were not both verified")
            section_check["status"] = _FAIL
            result["ok"] = False
        if physical_errors:
            errors.extend(physical_errors)
            binding_check["errors"].extend(physical_errors)
            binding_check["status"] = _FAIL
            result["ok"] = False
    elif binding_check["status"] == _PASS:
        binding_check["status"] = _NOT_CHECKABLE
        binding_check["reason"] = "qualified physical DLIS inspection was not supplied"
    if errors and not any(item["status"] == _FAIL for item in result["requirements"]):
        # Keep the legacy compatibility surface and the D0 surface fail-closed
        # if a future legacy check is added without a requirement mapping.
        cbl09 = next(item for item in result["requirements"] if item["id"] == "CBL-09")
        cbl09["status"] = _FAIL
        cbl09["errors"].append("legacy verifier errors were not attributed to a requirement")
    requirement_statuses = {item["status"] for item in result["requirements"]}
    if _HARNESS_ERROR in requirement_statuses:
        result["acceptance_status"] = _HARNESS_ERROR
        result["harness_error"] = True
    elif _FAIL in requirement_statuses:
        result["acceptance_status"] = _FAIL
    elif _NOT_CHECKABLE in requirement_statuses:
        result["acceptance_status"] = _NOT_CHECKABLE
    else:
        result["acceptance_status"] = _PASS
    return result


def main() -> int:
    """Run the verifier as a JSON-producing command-line check."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logfile_path", type=Path)
    args = parser.parse_args()
    result = verify_cbl_packet(args.logfile_path)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
