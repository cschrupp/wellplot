"""Tests for the asset-backed authoring defaults catalog."""

from __future__ import annotations

from wellplot.authoring_context import (
    AuthoringChannelCandidate,
    AuthoringChannelInventory,
    AuthoringResolutionSource,
    resolve_authoring_context,
)
from wellplot.authoring_defaults import (
    generic_authoring_defaults,
    inspect_curve_family_defaults,
)
from wellplot.authoring_reconciler import reconcile_authoring
from wellplot.mcp.authoring_defaults import (
    form_default_catalog,
    style_preset_catalog,
    track_archetype_catalog,
)
from wellplot.model.authoring import AuthoringDocumentSpec
from wellplot.model.intent import AuthoringDocumentIntent


def test_defaults_catalog_loads_generic_track_and_style_entries() -> None:
    """Expose track families and style families from packaged YAML assets."""
    tracks = track_archetype_catalog()
    presets = style_preset_catalog()

    assert {entry["id"] for entry in tracks} == {
        "reference_depth",
        "gamma_ray",
        "porosity_overlay",
        "resistivity_log",
        "vdl_array",
    }
    assert {entry["id"] for entry in presets} == {
        "density_neutron_overlay",
        "gr_sp_overview",
        "gamma_ray_clean_print",
        "triple_combo_resistivity",
        "cbl_vdl_high_contrast",
        "cbl_vdl_print_safe",
        "report_header_clean",
    }
    assert [entry["id"] for entry in tracks if entry.get("automatic_binding_defaults") is True] == [
        "gamma_ray"
    ]
    assert {entry["id"] for entry in form_default_catalog()} == {
        "normal",
        "reference",
        "array",
        "annotation",
    }


def test_defaults_catalog_returns_defensive_copies() -> None:
    """Mutating a catalog response must not change the packaged defaults."""
    tracks = track_archetype_catalog()
    tracks[0]["label"] = "Changed locally"

    assert track_archetype_catalog()[0]["label"] == "Reference Depth"


def test_unreviewed_resistivity_family_is_classified_but_not_auto_applied() -> None:
    """Keep catalog identification without activating unreviewed curve defaults."""
    intent = AuthoringDocumentIntent(
        sections=[
            {
                "section_id": "main",
                "tracks": [
                    {
                        "track_id": "resistivity",
                        "kind": "normal",
                        "bindings": [{"kind": "curve", "binding_id": "deep", "channel": "RT"}],
                    }
                ],
            }
        ]
    )

    result = generic_authoring_defaults(intent)

    track_path = "sections[main].tracks[resistivity]"
    binding_path = f"{track_path}.bindings[deep]"
    assert result.matched_families[f"{track_path}.archetype"] == "resistivity_log"
    assert result.matched_families[f"{track_path}.preset"] == "triple_combo_resistivity"
    assert result.defaults[f"{track_path}.width_mm"] == 28.0
    assert result.provenance[f"{track_path}.width_mm"] == "generic_form:normal"
    assert f"{track_path}.x_scale" not in result.defaults
    assert f"{track_path}.grid.vertical_main_scale" not in result.defaults
    assert not any(path.startswith(f"{binding_path}.") for path in result.defaults)


def test_explicit_preset_defaults_remain_available_for_unreviewed_family() -> None:
    """Keep configured preset values usable without automatic family activation."""
    intent = AuthoringDocumentIntent(
        sections=[
            {
                "section_id": "main",
                "tracks": [
                    {
                        "track_id": "resistivity",
                        "bindings": [{"kind": "curve", "binding_id": "deep", "channel": "RT"}],
                    }
                ],
            }
        ]
    )
    explicit_defaults = {
        "sections[main].tracks[resistivity].bindings[deep].scale": {
            "kind": "log",
            "minimum": 0.2,
            "maximum": 2000.0,
        },
        "sections[main].tracks[resistivity].bindings[deep].style": {"color": "#111827"},
    }

    plan = reconcile_authoring(
        intent,
        defaults=explicit_defaults,
        available_channels={"main": [AuthoringChannelCandidate(mnemonic="RT", unit="ohm.m")]},
    )

    binding = next(item for item in plan.operations if item.object_kind.value == "curve_binding")
    assert binding.payload["object"]["scale"]["kind"] == "log"
    assert binding.payload["object"]["style"]["color"] == "#111827"


def test_generic_defaults_do_not_override_explicit_values() -> None:
    """Keep explicit typed values ahead of catalog defaults."""
    intent = AuthoringDocumentIntent(
        sections=[
            {
                "section_id": "main",
                "tracks": [
                    {
                        "track_id": "resistivity",
                        "kind": "normal",
                        "title": "Explicit Resistivity",
                        "width_mm": 11.0,
                        "x_scale": {"kind": "linear", "minimum": 2, "maximum": 200},
                        "bindings": [{"kind": "curve", "binding_id": "deep", "channel": "RT"}],
                    }
                ],
            }
        ]
    )
    defaults = generic_authoring_defaults(intent)

    result = resolve_authoring_context(intent, defaults=defaults.defaults)

    assert result.resolved_values["sections[main].tracks[resistivity].x_scale.kind"] == "linear"
    assert result.resolved_values["sections[main].tracks[resistivity].x_scale.minimum"] == 2.0
    assert result.resolved_values["sections[main].tracks[resistivity].x_scale.maximum"] == 200.0
    assert result.resolved_values["sections[main].tracks[resistivity].title"] == (
        "Explicit Resistivity"
    )
    assert result.resolved_values["sections[main].tracks[resistivity].width_mm"] == 11.0
    assert any(
        decision.path == "sections[main].tracks[resistivity].x_scale.kind"
        and decision.source == AuthoringResolutionSource.EXPLICIT
        for decision in result.decisions
    )


def test_generic_defaults_refuse_ambiguous_style_family() -> None:
    """Do not guess between multiple catalog presets for one channel family."""
    intent = AuthoringDocumentIntent(
        sections=[
            {
                "section_id": "main",
                "tracks": [
                    {
                        "track_id": "cbl",
                        "kind": "normal",
                        "bindings": [
                            {"kind": "curve", "binding_id": "amplitude", "channel": "CBL"}
                        ],
                    }
                ],
            }
        ]
    )

    result = generic_authoring_defaults(intent)

    assert not any("bindings[amplitude]" in path for path in result.defaults)
    assert result.warnings == (
        "Ambiguous defaults for track 'cbl': cbl_vdl_high_contrast, cbl_vdl_print_safe.",
    )


def test_generic_defaults_complete_uncatalogued_scalar_track() -> None:
    """Construct an arbitrary scalar track without a scientific family match."""
    intent = AuthoringDocumentIntent(
        sections=[
            {
                "section_id": "main",
                "title": "Main",
                "tracks": [
                    {
                        "track_id": "custom_sensor",
                        "bindings": [
                            {"kind": "curve", "binding_id": "sensor", "channel": "SENSOR_X"}
                        ],
                    }
                ],
            }
        ]
    )

    result = generic_authoring_defaults(intent)
    track_path = "sections[main].tracks[custom_sensor]"

    assert result.defaults[f"{track_path}.title"] == "Custom Sensor"
    assert result.defaults[f"{track_path}.kind"] == "normal"
    assert result.defaults[f"{track_path}.width_mm"] == 28.0
    assert result.matched_families[f"{track_path}.form"] == "normal"
    assert result.matched_families[f"{track_path}.unmatched_channels"] == "SENSOR_X"
    assert result.provenance[f"{track_path}.title"] == "generic_form:normal"
    assert result.provenance[f"{track_path}.kind"] == "generic_form:normal"

    plan = reconcile_authoring(
        intent,
        defaults=result.defaults,
        available_channels={"main": ["SENSOR_X"]},
    )

    assert plan.ready
    section_operation = next(
        operation for operation in plan.operations if operation.object_kind.value == "section"
    )
    assert section_operation.payload["object"]["tracks"][0]["kind"] == "normal"


def test_generic_defaults_infer_reference_and_array_forms() -> None:
    """Infer compatible generic forms from track names and raster children."""
    intent = AuthoringDocumentIntent(
        sections=[
            {
                "section_id": "main",
                "tracks": [
                    {"track_id": "depth_axis"},
                    {
                        "track_id": "custom_waveform",
                        "bindings": [
                            {
                                "kind": "raster",
                                "binding_id": "waveform",
                                "channel": "WAVE_X",
                            }
                        ],
                    },
                ],
            }
        ]
    )

    result = generic_authoring_defaults(intent)

    reference_path = "sections[main].tracks[depth_axis]"
    array_path = "sections[main].tracks[custom_waveform]"
    assert result.defaults[f"{reference_path}.kind"] == "reference"
    assert result.defaults[f"{reference_path}.width_mm"] == 16.0
    assert result.defaults[f"{array_path}.kind"] == "array"
    assert result.defaults[f"{array_path}.width_mm"] == 28.0


def test_generic_defaults_infer_array_form_from_root_binding() -> None:
    """Use scoped root bindings when nested track content is omitted."""
    intent = AuthoringDocumentIntent(
        sections=[
            {
                "section_id": "main",
                "tracks": [{"track_id": "custom_waveform"}],
            }
        ],
        raster_bindings=[
            {
                "kind": "raster",
                "binding_id": "waveform",
                "section_id": "main",
                "track_id": "custom_waveform",
                "channel": "WAVE_X",
            }
        ],
    )

    result = generic_authoring_defaults(intent)
    track_path = "sections[main].tracks[custom_waveform]"

    assert result.defaults[f"{track_path}.kind"] == "array"


def test_generic_defaults_infer_annotation_form_from_root_annotation() -> None:
    """Use scoped root annotations when the track owns no nested children."""
    intent = AuthoringDocumentIntent(
        sections=[
            {
                "section_id": "main",
                "tracks": [{"track_id": "markers"}],
            }
        ],
        annotations=[
            {
                "annotation_id": "marker",
                "section_id": "main",
                "track_id": "markers",
            }
        ],
    )

    result = generic_authoring_defaults(intent)
    track_path = "sections[main].tracks[markers]"

    assert result.defaults[f"{track_path}.kind"] == "annotation"


def test_resistivity_family_accepts_known_msfl_channel() -> None:
    """Classify resistivity channels without activating unreviewed presentation."""
    intent = AuthoringDocumentIntent(
        sections=[
            {
                "section_id": "main",
                "tracks": [
                    {
                        "track_id": "resistivity",
                        "bindings": [
                            {"kind": "curve", "binding_id": "ild", "channel": "ILD"},
                            {"kind": "curve", "binding_id": "ilm", "channel": "ILM"},
                            {"kind": "curve", "binding_id": "msfl", "channel": "MSFL"},
                        ],
                    }
                ],
            }
        ]
    )

    result = generic_authoring_defaults(intent)
    track_path = "sections[main].tracks[resistivity]"

    assert result.matched_families[f"{track_path}.archetype"] == "resistivity_log"
    assert result.matched_families[f"{track_path}.preset"] == "triple_combo_resistivity"
    assert f"{track_path}.unmatched_channels" not in result.matched_families
    assert f"{track_path}.x_scale" not in result.defaults
    assert not any(".bindings[" in path for path in result.defaults)


def test_family_match_keeps_unknown_channel_as_provenance() -> None:
    """Do not discard family defaults because of one vendor mnemonic."""
    intent = AuthoringDocumentIntent(
        sections=[
            {
                "section_id": "main",
                "tracks": [
                    {
                        "track_id": "resistivity",
                        "bindings": [
                            {"kind": "curve", "binding_id": "ild", "channel": "ILD"},
                            {
                                "kind": "curve",
                                "binding_id": "vendor",
                                "channel": "VENDOR_RES",
                            },
                        ],
                    }
                ],
            }
        ]
    )

    result = generic_authoring_defaults(intent)
    track_path = "sections[main].tracks[resistivity]"

    assert result.matched_families[f"{track_path}.preset"] == "triple_combo_resistivity"
    assert result.matched_families[f"{track_path}.unmatched_channels"] == "VENDOR_RES"


def test_known_contradictory_channel_does_not_select_resistivity_family() -> None:
    """Reject resistivity conventions when the evidence is a known GR channel."""
    intent = AuthoringDocumentIntent(
        sections=[
            {
                "section_id": "main",
                "tracks": [
                    {
                        "track_id": "resistivity",
                        "bindings": [{"kind": "curve", "binding_id": "gr", "channel": "GR"}],
                    }
                ],
            }
        ]
    )

    result = generic_authoring_defaults(intent)
    track_path = "sections[main].tracks[resistivity]"

    assert result.matched_families[f"{track_path}.archetype"] == "gamma_ray"
    assert result.matched_families[f"{track_path}.preset"] == "gamma_ray_clean_print"
    assert f"{track_path}.x_scale" not in result.defaults


def test_family_match_uses_scoped_root_bindings() -> None:
    """Use root-level scoped channels when selecting optional family defaults."""
    intent = AuthoringDocumentIntent(
        sections=[
            {
                "section_id": "main",
                "tracks": [{"track_id": "resistivity"}],
            }
        ],
        curve_bindings=[
            {
                "kind": "curve",
                "binding_id": "ild",
                "section_id": "main",
                "track_id": "resistivity",
                "channel": "ILD",
            },
            {
                "kind": "curve",
                "binding_id": "msfl",
                "section_id": "main",
                "track_id": "resistivity",
                "channel": "MSFL",
            },
        ],
    )

    result = generic_authoring_defaults(intent)
    track_path = "sections[main].tracks[resistivity]"

    assert result.matched_families[f"{track_path}.archetype"] == "resistivity_log"


def test_generic_defaults_are_serialized_for_new_bindings() -> None:
    """Carry resolved family defaults into deterministic create operations."""
    intent = AuthoringDocumentIntent(
        title="Gamma report",
        sections=[
            {
                "section_id": "main",
                "title": "Main",
                "tracks": [
                    {
                        "track_id": "gamma",
                        "bindings": [{"kind": "curve", "binding_id": "gr", "channel": "GR"}],
                    }
                ],
            }
        ],
    )
    resolution = generic_authoring_defaults(
        intent,
        available_channels={"main": [AuthoringChannelCandidate(mnemonic="GR", unit="gAPI")]},
    )
    plan = reconcile_authoring(
        intent,
        available_channels={"main": [AuthoringChannelCandidate(mnemonic="GR", unit="gAPI")]},
    )

    binding_path = "sections[main].tracks[gamma].bindings[gr]"
    assert resolution.provenance[f"{binding_path}.style.color"] == ("family_archetype:gamma_ray")
    assert resolution.provenance[f"{binding_path}.style.line_width"] == (
        "style_preset:gamma_ray_clean_print"
    )
    binding_operation = next(
        operation for operation in plan.operations if operation.object_kind.value == "curve_binding"
    )
    assert binding_operation.payload["object"]["scale"] == {
        "kind": "linear",
        "minimum": 0.0,
        "maximum": 150.0,
    }
    assert binding_operation.payload["object"]["style"] == {
        "color": "#008000",
        "line_width": 1.2,
    }


def test_reconciler_applies_gr_defaults_to_sparse_root_binding() -> None:
    """Resolve GR curve presentation on a root binding without track inference."""
    intent = AuthoringDocumentIntent(
        curve_bindings=[
            {
                "kind": "curve",
                "binding_id": "gr-new",
                "section_id": "main",
                "track_id": "curves",
                "channel": "GR",
            }
        ]
    )
    candidate = AuthoringChannelCandidate(mnemonic="GR", unit="gAPI")
    resolution = generic_authoring_defaults(
        intent,
        available_channels={"main": [candidate]},
    )

    plan = reconcile_authoring(
        intent,
        existing=_document_for_root_binding(),
        available_channels={"main": [candidate]},
    )

    operation = next(item for item in plan.operations if item.object_id == "gr-new")
    binding_path = "curve_bindings[gr-new]"
    assert resolution.provenance[f"{binding_path}.style.color"] == ("family_archetype:gamma_ray")
    assert resolution.provenance[f"{binding_path}.style.line_width"] == (
        "style_preset:gamma_ray_clean_print"
    )
    assert operation.payload["object"]["scale"] == {
        "kind": "linear",
        "minimum": 0.0,
        "maximum": 150.0,
    }
    assert operation.payload["object"]["style"] == {
        "color": "#008000",
        "line_width": 1.2,
    }


def test_gr_defaults_preserve_existing_binding_and_track_presentation() -> None:
    """Apply defaults to the new binding without changing saved presentation."""
    intent = AuthoringDocumentIntent(
        curve_bindings=[
            {
                "kind": "curve",
                "binding_id": "gr-new",
                "section_id": "main",
                "track_id": "curves",
                "channel": "GR",
            }
        ]
    )
    candidate = AuthoringChannelCandidate(mnemonic="GR", unit="gAPI")

    plan = reconcile_authoring(
        intent,
        existing=_document_for_root_binding(),
        available_channels={"main": [candidate]},
    )

    assert [item.object_kind.value for item in plan.operations] == ["curve_binding"]
    assert plan.operations[0].object_id == "gr-new"
    assert plan.operations[0].payload["object"]["style"]["color"] == "#008000"


def test_gr_defaults_do_not_change_existing_binding_presentation() -> None:
    """Retain the saved label, scale, and style for an existing GR binding."""
    existing_payload = _document_for_root_binding().model_dump(mode="json")
    existing_payload["sections"][0]["tracks"][0]["bindings"].append(
        {
            "binding_id": "gr-existing",
            "channel": "GR",
            "label": "Existing interpretation",
            "scale": {"kind": "linear", "minimum": 5, "maximum": 95},
            "style": {"color": "purple", "line_width": 2.0},
        }
    )
    existing = AuthoringDocumentSpec.model_validate(existing_payload)
    intent = AuthoringDocumentIntent(
        curve_bindings=[
            {
                "kind": "curve",
                "binding_id": "gr-existing",
                "section_id": "main",
                "track_id": "curves",
                "channel": "GR",
            }
        ]
    )

    plan = reconcile_authoring(
        intent,
        existing=existing,
        available_channels={"main": [AuthoringChannelCandidate(mnemonic="GR", unit="gAPI")]},
    )

    assert plan.ready is True
    assert plan.operations == []


def test_unknown_physical_channel_remains_authorable_without_family_defaults() -> None:
    """Unknown family classification does not block exact-channel authoring."""
    intent = AuthoringDocumentIntent(
        curve_bindings=[
            {
                "kind": "curve",
                "binding_id": "vendor",
                "section_id": "main",
                "track_id": "curves",
                "channel": "VENDOR_X",
            }
        ]
    )
    candidate = AuthoringChannelCandidate(mnemonic="VENDOR_X", unit="unit-x")

    plan = reconcile_authoring(
        intent,
        existing=_document_for_root_binding(),
        available_channels={"main": [candidate]},
    )

    binding = next(item for item in plan.operations if item.object_kind.value == "curve_binding")
    assert binding.payload["object"]["channel"] == "VENDOR_X"
    assert "scale" not in binding.payload["object"]
    assert "style" not in binding.payload["object"]


def test_unknown_channel_does_not_inherit_family_from_object_names() -> None:
    """Do not classify an unknown curve from track or binding identities."""
    for track_id, binding_id in (
        ("resistivity", "vendor-resistivity"),
        ("gamma_ray", "vendor-gamma"),
        ("plain-track", "resistivity-vendor"),
    ):
        intent = AuthoringDocumentIntent(
            sections=[
                {
                    "section_id": "main",
                    "tracks": [
                        {
                            "track_id": track_id,
                            "bindings": [
                                {
                                    "kind": "curve",
                                    "binding_id": binding_id,
                                    "channel": "VENDOR_PRIVATE",
                                }
                            ],
                        }
                    ],
                }
            ]
        )

        result = generic_authoring_defaults(intent)

        binding_path = f"sections[main].tracks[{track_id}].bindings[{binding_id}]"
        assert not any(path.startswith(f"{binding_path}.") for path in result.defaults)


def test_unreviewed_neutron_family_does_not_activate_scale_conventions() -> None:
    """Keep exact NPHI authoring while deferring its unit-sensitive defaults."""
    intent = AuthoringDocumentIntent(
        curve_bindings=[
            {
                "kind": "curve",
                "binding_id": "nphi-new",
                "section_id": "main",
                "track_id": "neutron-porosity",
                "channel": "NPHI",
            }
        ]
    )

    for unit in ("v/v", "gAPI"):
        plan = reconcile_authoring(
            intent,
            available_channels={"main": [AuthoringChannelCandidate(mnemonic="NPHI", unit=unit)]},
        )

        binding = next(
            item for item in plan.operations if item.object_kind.value == "curve_binding"
        )
        assert binding.payload["object"]["channel"] == "NPHI"
        assert "scale" not in binding.payload["object"]
        assert "style" not in binding.payload["object"]


def test_gr_scale_requires_unique_compatible_inspected_unit() -> None:
    """Withhold only the scale when the inspected native unit is not verified."""
    intent = AuthoringDocumentIntent(
        sections=[
            {
                "section_id": "main",
                "tracks": [
                    {
                        "track_id": "curves",
                        "bindings": [{"kind": "curve", "binding_id": "gr", "channel": "GR"}],
                    }
                ],
            }
        ]
    )

    for inventory in (
        {},
        {"main": [AuthoringChannelCandidate(mnemonic="GR", unit="API")]},
        {
            "main": [
                AuthoringChannelCandidate(mnemonic="GR", unit="gAPI"),
                AuthoringChannelCandidate(mnemonic="GR", unit="API"),
            ]
        },
        {
            "main": AuthoringChannelInventory(
                channels=(AuthoringChannelCandidate(mnemonic="GR", unit="gAPI"),),
                complete=False,
                source_revision="incomplete-snapshot",
            )
        },
    ):
        result = generic_authoring_defaults(intent, available_channels=inventory)
        binding_path = "sections[main].tracks[curves].bindings[gr]"
        assert f"{binding_path}.scale" not in result.defaults
        assert result.defaults[f"{binding_path}.style.color"] == "#008000"


def test_explicit_gr_presentation_overrides_family_defaults() -> None:
    """Keep explicit new-binding scale and color ahead of resolved defaults."""
    intent = AuthoringDocumentIntent(
        sections=[
            {
                "section_id": "main",
                "tracks": [
                    {
                        "track_id": "gamma",
                        "bindings": [
                            {
                                "kind": "curve",
                                "binding_id": "gr",
                                "channel": "GR",
                                "scale": {"kind": "linear", "minimum": 10, "maximum": 90},
                                "style": {"color": "purple"},
                            }
                        ],
                    }
                ],
            }
        ]
    )
    candidate = AuthoringChannelCandidate(mnemonic="GR", unit="gAPI")

    plan = reconcile_authoring(
        intent,
        existing=_document_for_root_binding(),
        available_channels={"main": [candidate]},
    )
    binding = next(item for item in plan.operations if item.object_kind.value == "curve_binding")

    assert binding.payload["object"]["scale"] == {
        "kind": "linear",
        "minimum": 10.0,
        "maximum": 90.0,
        "reverse": False,
        "unit": None,
    }
    assert binding.payload["object"]["style"] == {
        "color": "purple",
        "line_width": 1.2,
    }


def test_explicit_gr_presentation_clears_override_family_defaults() -> None:
    """Preserve explicit clears instead of filling the cleared properties."""
    intent = AuthoringDocumentIntent(
        curve_bindings=[
            {
                "kind": "curve",
                "binding_id": "gr-new",
                "section_id": "main",
                "track_id": "curves",
                "channel": "GR",
                "scale": {"operation": "clear"},
                "style": {"operation": "clear"},
            }
        ]
    )
    candidate = AuthoringChannelCandidate(mnemonic="GR", unit="gAPI")

    plan = reconcile_authoring(intent, available_channels={"main": [candidate]})

    binding = next(item for item in plan.operations if item.object_kind.value == "curve_binding")
    assert binding.payload["object"]["scale"] == {"operation": "clear"}
    assert binding.payload["object"]["style"] == {"operation": "clear"}


def test_family_inspection_uses_automatic_resolution_provenance() -> None:
    """Expose the same normalized GR defaults selected for new bindings."""
    by_mnemonic = inspect_curve_family_defaults(mnemonic="GR", unit="gAPI")
    by_name = inspect_curve_family_defaults(family_name="Gamma Ray")

    assert by_mnemonic["family_id"] == "gamma_ray"
    assert by_mnemonic["defaults"]["scale"] == {
        "kind": "linear",
        "minimum": 0.0,
        "maximum": 150.0,
    }
    assert by_mnemonic["defaults"]["style"] == {
        "color": "#008000",
        "line_width": 1.2,
    }
    assert by_mnemonic["provenance"]["style.color"] == "family_archetype:gamma_ray"
    assert by_mnemonic["provenance"]["style.line_width"] == ("style_preset:gamma_ray_clean_print")
    assert by_mnemonic["native_unit"] == "gAPI"
    assert by_name["defaults"] == by_mnemonic["defaults"]

    without_unit = inspect_curve_family_defaults(mnemonic="GR")
    assert without_unit["family_id"] == "gamma_ray"
    assert "scale" not in without_unit["defaults"]

    ambiguous = inspect_curve_family_defaults(mnemonic="CBL", unit="mV")
    assert ambiguous["status"] == "ambiguous"
    assert ambiguous.get("defaults", {}) == {}


def _document_for_root_binding() -> AuthoringDocumentSpec:
    """Build an existing track used by the sparse-binding reconciliation test."""
    return AuthoringDocumentSpec(
        name="root-binding-test",
        sections=[
            {
                "id": "main",
                "title": "Main",
                "tracks": [
                    {
                        "id": "curves",
                        "title": "Existing Curves",
                        "kind": "normal",
                        "width_mm": 25,
                        "bindings": [
                            {
                                "binding_id": "cali-existing",
                                "channel": "CALI",
                                "style": {"color": "black"},
                            }
                        ],
                    }
                ],
            }
        ],
    )
