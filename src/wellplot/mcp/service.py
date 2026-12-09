###############################################################################
#
# Copyright (C) 2026 Carlos Schrupp
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
###############################################################################

"""Pure-Python service helpers backing the optional wellplot MCP server."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import stat
import tempfile
from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from difflib import SequenceMatcher
from importlib.resources import as_file, files
from pathlib import Path

import numpy as np
import yaml
from pydantic import BaseModel, TypeAdapter, ValidationError

from ..api.builder import ProgrammaticLogSpec
from ..api.render import (
    render_png_bytes,
    render_section_png,
    render_track_png,
    render_window_png,
)
from ..api.serialize import report_to_dict, report_to_yaml
from ..authoring import (
    authoring_curve_callouts_to_mapping,
    authoring_curve_header_display_to_mapping,
    authoring_curve_value_labels_to_mapping,
    authoring_document_to_logfile_mapping,
    authoring_grid_to_mapping,
    authoring_raster_colorbar_to_mapping,
    authoring_raster_sample_axis_to_mapping,
    authoring_raster_waveform_to_mapping,
    authoring_reference_overlay_to_mapping,
    authoring_reference_track_to_mapping,
    authoring_track_header_to_mapping,
)
from ..authoring_defaults import inspect_curve_family_defaults as _inspect_curve_family_defaults
from ..authoring_service import (
    AuthoringService,
    AuthoringTarget,
    CreateAnnotationRequest,
    CreateFillRequest,
    CreateRasterBindingRequest,
    CreateRemarkRequest,
    CurveBindingPatch,
    DepthPatch,
    HeaderValuePatch,
    PagePatch,
    RasterBindingPatch,
    RemarkPatch,
    RemoveRequest,
    SectionPatch,
    ServiceTitlePatch,
    TrackPatch,
    UpdateAnnotationRequest,
    UpdateCurveBindingRequest,
    UpdateDepthRequest,
    UpdateHeaderSlotRequest,
    UpdatePageRequest,
    UpdateRasterBindingRequest,
    UpdateSectionRequest,
    UpdateServiceTitleRequest,
    UpdateTrackRequest,
    authoring_hierarchy_catalog,
    authoring_operation_json_schema,
)
from ..errors import (
    AuthoringPublicationRecoveryError,
    AuthoringSnapshotConflictError,
    DependencyUnavailableError,
    PathAccessError,
    TemplateValidationError,
    UnitConversionError,
)
from ..file_revision import file_revision_token
from ..io import load_dlis, load_las
from ..logfile import (
    LogFileSpec,
    admit_physical_channel,
    build_documents_for_logfile,
    load_datasets_for_logfile,
    load_logfile,
    load_logfile_text,
    logfile_from_mapping,
    resolve_exact_logfile_binding,
    resolve_section_data_sources_for_logfile,
)
from ..logfile import PhysicalChannelSelectionError as PhysicalChannelSelectionError
from ..logfile_schema import get_logfile_json_schema
from ..model import ArrayChannel, RasterChannel, ScalarChannel, WellDataset
from ..model.authoring import (
    AnnotationArrowSpec,
    AnnotationGlyphSpec,
    AnnotationIntervalSpec,
    AnnotationMarkerSpec,
    AnnotationSpec,
    AnnotationTextSpec,
    AuthoringCurveFillBaselineSpec,
    AuthoringCurveFillCrossoverSpec,
    AuthoringCurveFillKind,
    AuthoringDocumentSpec,
    AuthoringRasterSampleAxisSpec,
    AuthoringRemarkSpec,
    AuthoringStyle,
    CurveFillSpec,
    RasterBindingSpec,
    authoring_json_schema,
)
from ..model.document import (
    CurveFillKind,
    ReportDetailKind,
    ScaleKind,
    TrackHeaderObjectKind,
    TrackKind,
)
from ..pipeline import prepare_logfile_render, render_prepared_logfile
from ..units import DEFAULT_UNITS
from .authoring_defaults import (
    style_preset_by_id,
    style_preset_catalog,
    track_archetype_catalog,
)
from .header_archetypes import (
    header_archetype_catalog,
    header_archetype_heading,
)
from .packet_blueprints import packet_blueprint_catalog, packet_blueprint_spec

ASSET_PACKAGE = "wellplot.mcp.assets"
PRODUCTION_EXAMPLE_IDS = ("cbl_log_example", "forge16b_porosity_example")
PRODUCTION_EXAMPLE_FILES = (
    "README.md",
    "base.template.yaml",
    "full_reconstruction.log.yaml",
    "data-notes.md",
)
RESOURCE_MIME_TYPES = {
    "README.md": "text/markdown",
    "base.template.yaml": "text/yaml",
    "full_reconstruction.log.yaml": "text/yaml",
    "data-notes.md": "text/markdown",
}
AUTHORING_HEADING_PATCH_KEYS = (
    "enabled",
    "provider_name",
    "general_fields",
    "service_titles",
    "detail",
    "tail_enabled",
)
AUTHORING_SECTION_PATCH_KEYS = (
    "title",
    "subtitle",
    "depth_range",
    "depth_range_unit",
)
AUTHORING_PAGE_PATCH_KEYS = (
    "size",
    "width_mm",
    "height_mm",
    "orientation",
    "continuous",
    "bottom_track_header_enabled",
    "margin_left_mm",
    "margin_right_mm",
    "margin_top_mm",
    "margin_bottom_mm",
    "header_height_mm",
    "track_header_height_mm",
    "footer_height_mm",
    "track_gap_mm",
)
AUTHORING_RENDER_PATCH_KEYS = (
    "output_path",
    "dpi",
    "continuous_strip_page_height_mm",
)
AUTHORING_TRACK_PATCH_KEYS = (
    "title",
    "kind",
    "width_mm",
    "x_scale",
    "grid",
    "track_header",
    "reference",
    "annotations",
)
AUTHORING_DEPTH_AXIS_PATCH_KEYS = (
    "unit",
    "scale",
    "major_step",
    "minor_step",
)
AUTHORING_CURVE_BINDING_PATCH_KEYS = (
    "label",
    "style",
    "scale",
    "header_display",
    "fill",
    "reference_overlay",
    "value_labels",
    "wrap",
    "render_mode",
    "callouts",
)
AUTHORING_RASTER_BINDING_PATCH_KEYS = (
    "label",
    "style",
    "profile",
    "normalization",
    "waveform_normalization",
    "clip_percentiles",
    "interpolation",
    "show_raster",
    "alpha",
    "color_limits",
    "colorbar",
    "sample_axis",
    "waveform",
)
AUTHORING_ANNOTATION_OBJECT_KINDS = (
    "interval",
    "text",
    "marker",
    "arrow",
    "glyph",
)
AUTHORING_ANNOTATION_PATCH_KEYS = (
    "kind",
    "top",
    "base",
    "text",
    "lane_start",
    "lane_end",
    "fill_color",
    "fill_alpha",
    "border_color",
    "border_linewidth",
    "border_style",
    "text_color",
    "text_orientation",
    "text_wrap",
    "horizontal_alignment",
    "vertical_alignment",
    "font_size",
    "font_weight",
    "font_style",
    "padding",
    "depth",
    "color",
    "background_color",
    "wrap",
    "x",
    "shape",
    "size",
    "line_width",
    "label",
    "text_side",
    "text_x",
    "depth_offset",
    "arrow",
    "arrow_style",
    "arrow_linewidth",
    "priority",
    "label_mode",
    "label_lane_start",
    "label_lane_end",
    "start_depth",
    "end_depth",
    "start_x",
    "end_x",
    "line_style",
    "label_x",
    "label_depth",
    "glyph",
    "edge_color",
    "rotation",
)
AUTHORING_MOVE_TRACK_SELECTORS = ("before_track_id", "after_track_id", "position")
AUTHORING_RESOURCE_URIS = (
    "wellplot://authoring/schema/patch.json",
    "wellplot://authoring/schema/canonical.json",
    "wellplot://authoring/schema/operations.json",
    "wellplot://authoring/catalog/hierarchy.json",
    "wellplot://authoring/catalog/track-kinds.json",
    "wellplot://authoring/catalog/fill-kinds.json",
    "wellplot://authoring/catalog/track-archetypes.json",
    "wellplot://authoring/catalog/header-archetypes.json",
    "wellplot://authoring/catalog/packet-blueprints.json",
    "wellplot://authoring/catalog/header-fields.json",
    "wellplot://authoring/catalog/header-key-aliases.json",
    "wellplot://authoring/catalog/channel-aliases.json",
    "wellplot://authoring/catalog/style-presets.json",
)
AUTHORING_HEADER_OVERWRITE_POLICIES = ("fill_empty", "replace", "merge_lists")
SUPPORTED_KEY_VALUE_FORMAT_HINTS = ("auto", "colon", "equals", "tsv", "csv")
AUTHORING_CHANNEL_ALIASES = (
    {
        "id": "gamma_ray",
        "label": "Gamma Ray",
        "aliases": ["gamma ray", "gamma"],
        "mnemonics": ["GR", "SGR", "CGR"],
    },
    {
        "id": "bulk_density",
        "label": "Bulk Density",
        "aliases": ["bulk density", "density"],
        "mnemonics": ["RHOB", "RHOZ", "ZDEN", "DEN"],
    },
    {
        "id": "neutron_porosity",
        "label": "Neutron Porosity",
        "aliases": ["neutron porosity", "porosity neutron"],
        "mnemonics": ["NPHI", "TNPH", "NPHI", "NPL"],
    },
    {
        "id": "deep_resistivity",
        "label": "Deep Resistivity",
        "aliases": ["deep resistivity", "true resistivity", "resistivity"],
        "mnemonics": ["RT", "RESD", "RDEP", "ILD", "AT90"],
    },
    {
        "id": "medium_resistivity",
        "label": "Medium Resistivity",
        "aliases": ["medium resistivity"],
        "mnemonics": ["RMED", "ILM", "AT60"],
    },
    {
        "id": "shallow_resistivity",
        "label": "Shallow Resistivity",
        "aliases": ["shallow resistivity"],
        "mnemonics": ["RS", "RSH", "RXO", "AT30"],
    },
    {
        "id": "caliper",
        "label": "Caliper",
        "aliases": ["caliper", "hole size"],
        "mnemonics": ["CALI", "CAL"],
    },
    {
        "id": "cement_bond",
        "label": "Cement Bond",
        "aliases": ["cement bond", "cbl"],
        "mnemonics": ["CBL", "CBLF"],
    },
    {
        "id": "variable_density_log",
        "label": "Variable Density Log",
        "aliases": ["variable density log", "vdl", "waveform"],
        "mnemonics": ["VDL"],
    },
)
SUPPORTED_SOURCE_FORMATS = ("auto", "las", "dlis")
VALIDATION_LEVELS = ("structural", "data", "render")


@dataclass(slots=True)
class LogfileValidationResult:
    """Structured logfile validation result for MCP clients."""

    valid: bool
    message: str
    name: str
    render_backend: str
    section_ids: list[str]
    validation_level: str


@dataclass(slots=True)
class LogfileSectionSummary:
    """Structured per-section report metadata for MCP inspection."""

    id: str
    title: str
    source_path: str
    source_format: str
    depth_range: list[float] | None
    track_ids: list[str]
    track_kinds: list[str]


@dataclass(slots=True)
class LogfileInspectionResult:
    """Structured logfile inspection payload for MCP clients."""

    name: str
    render_backend: str
    configured_output_path: str
    page_settings: dict[str, object]
    depth_settings: dict[str, object]
    has_heading: bool
    has_remarks: bool
    has_tail: bool
    section_ids: list[str]
    sections: list[LogfileSectionSummary]


@dataclass(slots=True)
class DataSourceIndexSummary:
    """Structured shared-index summary for one inspected raw data source."""

    depth_unit: str | None
    depth_min: float | None
    depth_max: float | None
    sample_count: int | None
    shared_axis: bool


@dataclass(slots=True)
class DataSourceChannelSummary:
    """Structured per-channel summary for one inspected raw data source."""

    mnemonic: str
    kind: str
    depth_unit: str
    depth_min: float
    depth_max: float
    sample_count: int
    value_unit: str | None
    description: str
    value_shape: list[int]
    value_min: float | None
    value_max: float | None
    sample_axis_count: int | None
    sample_unit: str | None
    sample_label: str | None
    metadata_keys: list[str]


@dataclass(slots=True)
class DataSourceInspectionResult:
    """Structured inspection payload for one raw LAS/DLIS source."""

    source_path: str
    source_format_detected: str
    dataset_name: str
    index: DataSourceIndexSummary
    channel_count: int
    channels: list[DataSourceChannelSummary]
    metadata_keys: list[str]
    well_metadata: dict[str, object]
    provenance: dict[str, object]
    warnings: list[str]


@dataclass(slots=True)
class RequestedChannelResolution:
    """Structured per-request channel-availability resolution."""

    requested_channel: str
    status: str
    matched_channels: list[str]
    canonical_alias_id: str | None
    matched_alias: str | None
    suggested_channels: list[str]


@dataclass(slots=True)
class ChannelAvailabilityResult:
    """Structured channel-availability result for one source or logfile target."""

    target_kind: str
    source_path: str
    source_format_detected: str
    logfile_path: str | None
    section_id: str | None
    requested_channels: list[str]
    available_channels: list[str]
    found_channels: list[str]
    missing_channels: list[str]
    alias_matches: list[dict[str, object]]
    ambiguous_matches: list[dict[str, object]]
    resolutions: list[RequestedChannelResolution]
    warnings: list[str]


@dataclass(slots=True)
class RenderToFileResult:
    """Structured file-render result for MCP clients."""

    backend: str
    page_count: int
    output_path: str


@dataclass(slots=True)
class ResourceContent:
    """Text resource payload with its declared MIME type."""

    text: str
    mime_type: str


@dataclass(slots=True)
class AuthoringObjectInspectionResult:
    """Structured canonical-object inspection payload for MCP clients."""

    logfile_path: str
    object_kind: str
    section_id: str | None
    track_id: str | None
    count: int
    objects: list[dict[str, object]]


@dataclass(slots=True)
class AuthoringHierarchyInspectionResult:
    """Structured generated hierarchy metadata for MCP discovery."""

    object_kind: str | None
    root_object_kind: str
    schema_version: int
    nodes: list[dict[str, object]]
    precedence: list[str]


@dataclass(slots=True)
class ExampleBundleExportResult:
    """Structured result for exporting one packaged example bundle."""

    example_id: str
    output_dir: str
    written_files: list[str]


@dataclass(slots=True)
class FormattedLogfileTextResult:
    """Structured result for normalized logfile YAML text output."""

    name: str
    render_backend: str
    section_ids: list[str]
    yaml_text: str


@dataclass(slots=True)
class SavedLogfileTextResult:
    """Structured result for saving normalized logfile YAML text."""

    name: str
    render_backend: str
    section_ids: list[str]
    output_path: str


@dataclass(slots=True)
class SavedAuthoringDocumentResult:
    """Structured result for saving a validated canonical authoring document."""

    name: str
    render_backend: str
    section_ids: list[str]
    output_path: str


@dataclass(slots=True)
class LogfileDraftCreateResult:
    """Structured result for creating one normalized logfile draft."""

    output_path: str
    name: str
    section_ids: list[str]
    seed_kind: str
    seed_value: str


@dataclass(slots=True)
class LogfileDraftSectionSummary:
    """Structured per-section authoring summary for one draft logfile."""

    id: str
    title: str
    source_path: str
    source_format: str
    depth_range: list[float] | None
    track_ids: list[str]
    track_kinds: list[str]
    curve_binding_count: int
    raster_binding_count: int
    bindings_by_track: dict[str, list[dict[str, object]]]
    available_channels: list[str]
    dataset_loaded: bool
    dataset_message: str


@dataclass(slots=True)
class LogfileDraftSummaryResult:
    """Structured authoring summary for one draft logfile."""

    name: str
    render_backend: str
    configured_output_path: str
    has_heading: bool
    has_remarks: bool
    has_tail: bool
    section_count: int
    section_ids: list[str]
    sections: list[LogfileDraftSectionSummary]


@dataclass(slots=True)
class SectionDataSourceResult:
    """Structured result for changing one section's source dataset."""

    logfile_path: str
    section_id: str
    source_path: str
    source_format: str
    title: str
    subtitle: str
    available_channels: list[str]
    metadata_keys: list[str]
    depth_unit: str | None
    depth_min: float | None
    depth_max: float | None
    sample_count: int | None


@dataclass(slots=True)
class UpdatedSectionResult:
    """Structured result for updating one draft section's metadata."""

    logfile_path: str
    section_id: str
    title: str
    subtitle: str
    depth_range: list[float] | None
    depth_range_unit: str | None
    track_ids: list[str]


@dataclass(slots=True)
class DepthAxisResult:
    """Structured result for updating document depth-axis settings."""

    logfile_path: str
    depth_axis: dict[str, object]


@dataclass(slots=True)
class PageLayoutResult:
    """Structured result for updating page and render layout settings."""

    logfile_path: str
    page: dict[str, object]
    render: dict[str, object]


@dataclass(slots=True)
class MatplotlibStyleResult:
    """Structured result for updating report-wide Matplotlib style overrides."""

    logfile_path: str
    style: dict[str, object]


@dataclass(slots=True)
class SectionViewResult:
    """Structured result for updating section, depth-axis, and page-view settings."""

    logfile_path: str
    section_id: str
    title: str
    subtitle: str
    depth_range: list[float] | None
    depth_range_unit: str | None
    depth_axis: dict[str, object]
    page: dict[str, object]
    render: dict[str, object]


@dataclass(slots=True)
class AddedTrackResult:
    """Structured result for appending one track to a draft logfile."""

    logfile_path: str
    section_id: str
    track_id: str
    track_ids: list[str]
    track_count: int
    changed: bool = True
    already_exists: bool = False


@dataclass(slots=True)
class UpdatedTrackResult:
    """Structured result for updating one track in a draft logfile."""

    logfile_path: str
    section_id: str
    track_id: str
    track: dict[str, object]


@dataclass(slots=True)
class TrackBindingsInspectionResult:
    """Structured binding inventory for one draft track."""

    logfile_path: str
    section_id: str
    track_id: str
    track: dict[str, object]
    curve_binding_count: int
    raster_binding_count: int
    bindings: list[dict[str, object]]
    available_channels: list[str]
    dataset_loaded: bool
    dataset_message: str


@dataclass(slots=True)
class TrackScaleResult:
    """Structured result for updating shared and per-curve scales on one track."""

    logfile_path: str
    section_id: str
    track_id: str
    track: dict[str, object]
    updated_channels: list[str]
    bindings: list[dict[str, object]]


@dataclass(slots=True)
class AddedAnnotationObjectResult:
    """Structured result for appending one annotation object to a draft track."""

    logfile_path: str
    section_id: str
    track_id: str
    annotation_index: int
    annotation_count: int
    annotation: dict[str, object]


@dataclass(slots=True)
class UpdatedAnnotationObjectResult:
    """Structured result for updating one annotation object in a draft track."""

    logfile_path: str
    section_id: str
    track_id: str
    annotation_index: int
    annotation_count: int
    annotation: dict[str, object]


@dataclass(slots=True)
class RemovedAnnotationObjectResult:
    """Structured result for removing one annotation object from a draft track."""

    logfile_path: str
    section_id: str
    track_id: str
    annotation_index: int
    annotation_count: int


@dataclass(slots=True)
class RemovedTrackResult:
    """Structured result for removing one track from a draft logfile."""

    logfile_path: str
    section_id: str
    track_id: str
    track_ids: list[str]
    track_count: int
    removed_binding_count: int


@dataclass(slots=True)
class BoundCurveResult:
    """Structured result for adding one curve binding to a draft logfile."""

    logfile_path: str
    section_id: str
    track_id: str
    channel: str
    binding_kind: str
    binding_count: int
    changed: bool = True
    already_exists: bool = False


@dataclass(slots=True)
class CurveFillResult:
    """Structured result for adding or replacing one curve fill specification."""

    logfile_path: str
    section_id: str
    track_id: str
    channel: str
    fill: dict[str, object]


@dataclass(slots=True)
class RemovedCurveFillResult:
    """Structured result for removing one curve fill specification."""

    logfile_path: str
    section_id: str
    track_id: str
    channel: str


@dataclass(slots=True)
class BoundRasterResult:
    """Structured result for adding one raster binding to a draft logfile."""

    logfile_path: str
    section_id: str
    track_id: str
    channel: str
    binding_kind: str
    binding_count: int


@dataclass(slots=True)
class UpdatedCurveBindingResult:
    """Structured result for updating one curve binding in a draft logfile."""

    logfile_path: str
    section_id: str
    track_id: str
    channel: str
    binding: dict[str, object]


@dataclass(slots=True)
class UpdatedRasterBindingResult:
    """Structured result for updating one raster binding in a draft logfile."""

    logfile_path: str
    section_id: str
    track_id: str
    channel: str
    binding: dict[str, object]


@dataclass(slots=True)
class RemovedCurveBindingResult:
    """Structured result for removing one curve binding from a draft logfile."""

    logfile_path: str
    section_id: str
    track_id: str
    channel: str
    binding_kind: str
    binding_count: int


@dataclass(slots=True)
class RemovedRasterBindingResult:
    """Structured result for removing one raster binding from a draft logfile."""

    logfile_path: str
    section_id: str
    track_id: str
    channel: str
    binding_kind: str
    binding_count: int


@dataclass(slots=True)
class ClearedTrackBindingsResult:
    """Structured result for clearing all bindings that target one track."""

    logfile_path: str
    section_id: str
    track_id: str
    removed_curve_binding_count: int
    removed_raster_binding_count: int
    remaining_curve_binding_count: int
    remaining_raster_binding_count: int


@dataclass(slots=True)
class MovedTrackResult:
    """Structured result for reordering one track inside a draft logfile."""

    logfile_path: str
    section_id: str
    track_id: str
    track_ids: list[str]
    track_count: int


@dataclass(slots=True)
class HeadingContentResult:
    """Structured result for updating heading content in a draft logfile."""

    logfile_path: str
    has_heading: bool
    has_tail: bool
    heading: dict[str, object]


@dataclass(slots=True)
class UpdatedHeaderObjectResult:
    """Structured result for one stable header-slot mutation."""

    logfile_path: str
    object_kind: str
    slot_id: str
    object: dict[str, object]


@dataclass(slots=True)
class RemarksContentResult:
    """Structured result for replacing first-page remark content."""

    logfile_path: str
    remarks_count: int
    remarks: list[dict[str, object]]


@dataclass(slots=True)
class HeaderArchetypesResult:
    """Structured catalog payload for deterministic header archetypes."""

    selected_archetype_id: str | None
    archetypes: list[dict[str, object]]
    resource_uris: list[str]


@dataclass(slots=True)
class PacketBlueprintsResult:
    """Structured catalog payload for deterministic packet blueprints."""

    selected_blueprint_id: str | None
    blueprints: list[dict[str, object]]
    resource_uris: list[str]


@dataclass(slots=True)
class AppliedHeaderArchetypeResult:
    """Structured result for applying one deterministic header archetype."""

    logfile_path: str
    archetype_id: str
    preserved_assignment_count: int
    heading_summary: dict[str, object]


@dataclass(slots=True)
class HeadingSlotsResult:
    """Structured heading/report slot inspection payload for MCP ingestion flows."""

    target_kind: str
    target_path: str | None
    has_heading: bool
    has_remarks: bool
    has_tail: bool
    provider_slots: list[dict[str, object]]
    general_field_slots: list[dict[str, object]]
    service_title_slots: list[dict[str, object]]
    detail_slots: dict[str, object]
    remarks_capabilities: dict[str, object]
    current_values: dict[str, object]
    resource_uris: list[str]


@dataclass(slots=True)
class HeaderMappingPreviewResult:
    """Structured dry-run result for deterministic heading-value assignment."""

    logfile_path: str
    overwrite_policy: str
    resolved_assignments: list[dict[str, object]]
    unmatched_values: list[dict[str, object]]
    conflicting_values: list[dict[str, object]]
    warnings: list[str]
    predicted_heading_patch: dict[str, object]


@dataclass(slots=True)
class AppliedHeaderValuesResult:
    """Structured result for persisted heading/report value assignment."""

    logfile_path: str
    overwrite_policy: str
    applied_assignments: list[dict[str, object]]
    skipped_assignments: list[dict[str, object]]
    warnings: list[str]
    heading_summary: dict[str, object]


@dataclass(slots=True)
class ParsedKeyValueTextResult:
    """Structured result for deterministic key-value text extraction."""

    pairs: list[dict[str, object]]
    unparsed_lines: list[dict[str, object]]
    format_detected: str
    warnings: list[str]


@dataclass(slots=True)
class StylePresetsResult:
    """Structured style-preset catalog surface for authoring workflows."""

    available_families: list[str]
    selected_family: str | None
    presets: list[dict[str, object]]
    resource_uris: list[str]


@dataclass(slots=True)
class AppliedStylePresetResult:
    """Structured result for applying one curated style preset."""

    logfile_path: str
    preset_id: str
    preset_family: str
    section_id: str | None
    track_id: str | None
    clear_existing_bindings: bool
    heading_applied: bool
    remarks_applied: bool
    track: dict[str, object] | None
    applied_bindings: list[dict[str, object]]
    skipped_templates: list[dict[str, object]]
    warnings: list[str]


@dataclass(slots=True)
class ReplicatedSectionStructureResult:
    """Structured result for replicating one section layout into a new section."""

    logfile_path: str
    source_section_id: str
    target_section_id: str
    include_bindings: bool
    copied_track_ids: list[str]
    curve_binding_count: int
    raster_binding_count: int
    id_map: dict[str, str]
    changed: bool
    already_exists: bool


@dataclass(slots=True)
class _HeaderAssignmentTarget:
    """Internal target descriptor for one previewable heading assignment slot."""

    target_kind: str
    target_key: str
    display_label: str
    slot_path: str
    lookup_keys: list[str]
    current_mode: str
    current_value: str | None
    aliases: tuple[str, ...] = ()
    general_field_index: int | None = None
    service_title_index: int | None = None
    detail_row_index: int | None = None
    detail_column_index: int | None = None
    detail_cell_index: int | None = None
    detail_uses_values: bool = False


@dataclass(slots=True)
class AuthoringVocabularyResult:
    """Structured authoring vocabulary surface for MCP-guided draft edits."""

    track_kinds: list[str]
    scale_kinds: list[str]
    curve_fill_kinds: list[str]
    report_detail_kinds: list[str]
    track_header_object_kinds: list[str]
    annotation_object_kinds: list[str]
    depth_axis_patch_keys: list[str]
    section_patch_keys: list[str]
    page_patch_keys: list[str]
    render_patch_keys: list[str]
    heading_patch_keys: list[str]
    track_patch_keys: list[str]
    annotation_patch_keys: list[str]
    curve_binding_patch_keys: list[str]
    raster_binding_patch_keys: list[str]
    canonical_patch_keys: dict[str, object]
    move_track_selectors: list[str]
    heading_field_catalog: dict[str, object]
    header_archetypes: list[dict[str, object]]
    track_archetypes: list[dict[str, object]]
    resource_uris: list[str]
    target_summary: dict[str, object] | None


@dataclass(slots=True)
class LogfileChangeSummaryResult:
    """Structured structural-diff summary for one mutable logfile draft."""

    logfile_path: str
    changed: bool
    message: str
    section_ids: list[str]
    added_tracks_by_section: dict[str, list[str]]
    removed_tracks_by_section: dict[str, list[str]]
    reordered_tracks_by_section: dict[str, list[str]]
    added_curve_bindings: list[dict[str, str]]
    removed_curve_bindings: list[dict[str, str]]
    updated_curve_bindings: list[dict[str, str]]
    heading_changed: bool
    remarks_changed: bool
    render_output_changed: bool
    summary_lines: list[str]


def resolve_server_root(root: str | Path | None = None) -> Path:
    """Resolve the effective MCP server root."""
    return Path.cwd().resolve() if root is None else Path(root).expanduser().resolve()


def _resolve_user_path(path_value: str | Path, *, root: Path, context: str) -> Path:
    path = Path(path_value).expanduser()
    path = (root / path).resolve() if not path.is_absolute() else path.resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise PathAccessError(f"{context} must resolve inside the server root {root}.") from exc
    return path


def _resolve_logfile_relative_user_path(
    path_value: str | Path,
    *,
    logfile_path: Path,
    root: Path,
    context: str,
) -> Path:
    path = Path(path_value).expanduser()
    path = (logfile_path.parent / path).resolve() if not path.is_absolute() else path.resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise PathAccessError(f"{context} must resolve inside the server root {root}.") from exc
    return path


def _normalize_source_format(source_format: str) -> str:
    normalized = str(source_format).strip().lower()
    if normalized not in SUPPORTED_SOURCE_FORMATS:
        raise ValueError(
            f"source_format must be one of {list(SUPPORTED_SOURCE_FORMATS)}, got {source_format!r}."
        )
    return normalized


def _detect_source_format(source_path: Path, source_format: str) -> str:
    normalized = _normalize_source_format(source_format)
    if normalized != "auto":
        return normalized
    suffix = source_path.suffix.strip().lower()
    if suffix == ".las":
        return "las"
    if suffix == ".dlis":
        return "dlis"
    raise TemplateValidationError(
        "Could not detect source_format from "
        f"{source_path.name!r}. Set source_format to 'las' or 'dlis' explicitly."
    )


def _load_dataset_from_source_path(
    source_path: str | Path,
    *,
    source_format: str = "auto",
    root: Path,
) -> tuple[WellDataset, Path, str]:
    resolved_source = _resolve_user_path(source_path, root=root, context="source_path")
    detected_format = _detect_source_format(resolved_source, source_format)
    if detected_format == "las":
        return load_las(resolved_source), resolved_source, detected_format
    if detected_format == "dlis":
        return load_dlis(resolved_source), resolved_source, detected_format
    raise RuntimeError(f"Unsupported source_format {detected_format!r}.")


def _section_ids_from_spec(spec: LogFileSpec) -> list[str]:
    layout = dict(spec.document.get("layout", {}))
    sections = list(layout.get("log_sections", []))
    return [str(section.get("id", "")) for section in sections]


def _section_map_from_spec(spec: LogFileSpec) -> dict[str, dict[str, object]]:
    layout = dict(spec.document.get("layout", {}))
    sections = list(layout.get("log_sections", []))
    return {str(section.get("id", "")): dict(section) for section in sections}


def _track_to_sections(spec: LogFileSpec) -> dict[str, list[str]]:
    track_sections: dict[str, list[str]] = {}
    for section_id, section in _section_map_from_spec(spec).items():
        for track in list(section.get("tracks", [])):
            if isinstance(track, dict):
                track_id = str(track.get("id", ""))
                track_sections.setdefault(track_id, []).append(section_id)
    return track_sections


def _resolve_base_dir(
    base_dir: str | Path | None,
    *,
    root: Path,
    fallback: Path | None = None,
) -> Path:
    if base_dir is None:
        return root if fallback is None else fallback.resolve()
    return _resolve_user_path(base_dir, root=root, context="base_dir")


def _document_default_depth_range(spec: LogFileSpec) -> list[float] | None:
    depth_range = spec.document.get("depth_range")
    if not isinstance(depth_range, list) or len(depth_range) != 2:
        return None
    return [float(depth_range[0]), float(depth_range[1])]


def _document_depth_unit(mapping: dict[str, object]) -> str | None:
    document = _logfile_mapping_document(mapping)
    depth = document.get("depth")
    if not isinstance(depth, dict):
        return None
    unit = str(depth.get("unit", "")).strip()
    return unit or None


def _section_depth_range(
    section: dict[str, object],
    *,
    default_depth_range: list[float] | None,
) -> list[float] | None:
    depth_range = section.get("depth_range")
    if isinstance(depth_range, list) and len(depth_range) == 2:
        return [float(depth_range[0]), float(depth_range[1])]
    return deepcopy(default_depth_range)


def _report_mapping_from_spec(
    spec: LogFileSpec,
    *,
    backend_override: str | None = None,
) -> dict[str, object]:
    render_mapping: dict[str, object] = {
        "backend": backend_override or spec.render_backend,
        "output_path": spec.render_output_path,
        "dpi": spec.render_dpi,
    }
    if spec.render_continuous_strip_page_height_mm is not None:
        render_mapping["continuous_strip_page_height_mm"] = (
            spec.render_continuous_strip_page_height_mm
        )
    if spec.render_matplotlib:
        render_mapping["matplotlib"] = deepcopy(spec.render_matplotlib)

    mapping: dict[str, object] = {
        "version": spec.version,
        "name": spec.name,
        "render": render_mapping,
        "document": deepcopy(spec.document),
    }
    if spec.data_source_path is not None:
        mapping["data"] = {
            "source_path": spec.data_source_path,
            "source_format": spec.data_source_format,
        }
    return mapping


def _preview_report(prepared: object) -> ProgrammaticLogSpec:
    mapping = _report_mapping_from_spec(prepared.spec, backend_override="matplotlib")
    preview_spec = logfile_from_mapping(mapping)
    return ProgrammaticLogSpec(
        spec=preview_spec,
        mapping=mapping,
        datasets_by_section=prepared.datasets_by_section,
        source_paths_by_section=prepared.source_paths_by_section,
    )


def _binding_target_section_id(
    spec: LogFileSpec,
    binding: dict[str, object],
) -> str | None:
    section_value = binding.get("section")
    if isinstance(section_value, str) and section_value.strip():
        return section_value

    candidates = _track_to_sections(spec).get(str(binding.get("track_id", "")), [])
    if len(candidates) == 1:
        return candidates[0]

    section_ids = _section_ids_from_spec(spec)
    if len(section_ids) == 1:
        return section_ids[0]
    return None


def _binding_counts_by_section(spec: LogFileSpec) -> dict[str, dict[str, int]]:
    counts = {section_id: {"curve": 0, "raster": 0} for section_id in _section_ids_from_spec(spec)}
    bindings = dict(spec.document.get("bindings", {}))
    for binding in list(bindings.get("channels", [])):
        if not isinstance(binding, dict):
            continue
        section_id = _binding_target_section_id(spec, binding)
        if section_id is None:
            continue
        kind = str(binding.get("kind", "curve")).strip().lower()
        if kind == "curve":
            counts[section_id]["curve"] += 1
        elif kind == "raster":
            counts[section_id]["raster"] += 1
    return counts


def _normalize_logfile_mapping_from_path(
    logfile_path: Path,
    *,
    allowed_root: Path | None = None,
) -> tuple[LogFileSpec, dict[str, object]]:
    spec = load_logfile(logfile_path, allowed_root=allowed_root)
    return spec, report_to_dict(spec)


def _persist_rebased_logfile_mapping(
    mapping: dict[str, object],
    *,
    from_base_dir: Path,
    output_path: Path,
    root: Path,
    trusted_clone: bool = False,
) -> LogFileSpec:
    rebased_mapping = _rebase_report_paths(
        deepcopy(mapping),
        from_base_dir=from_base_dir,
        to_base_dir=output_path.parent,
    )
    return _persist_validated_logfile_mapping(
        rebased_mapping,
        logfile_path=output_path,
        root=root,
        _trusted_clone=trusted_clone,
    )


def _logfile_mapping_sections(mapping: dict[str, object]) -> list[dict[str, object]]:
    layout = _logfile_mapping_layout(mapping)
    sections = layout.get("log_sections")
    if not isinstance(sections, list):
        raise TemplateValidationError(
            "Logfile mapping is missing document.layout.log_sections configuration."
        )
    return sections


def _logfile_mapping_document(mapping: dict[str, object]) -> dict[str, object]:
    document = mapping.get("document")
    if not isinstance(document, dict):
        raise TemplateValidationError("Logfile mapping is missing document configuration.")
    return document


def _logfile_mapping_render(mapping: dict[str, object]) -> dict[str, object]:
    render = mapping.get("render")
    if not isinstance(render, dict):
        raise TemplateValidationError("Logfile mapping is missing render configuration.")
    return render


def _logfile_mapping_layout(mapping: dict[str, object]) -> dict[str, object]:
    document = _logfile_mapping_document(mapping)
    layout = document.get("layout")
    if not isinstance(layout, dict):
        raise TemplateValidationError("Logfile mapping is missing document.layout configuration.")
    return layout


def _logfile_mapping_bindings(mapping: dict[str, object]) -> list[dict[str, object]]:
    document = _logfile_mapping_document(mapping)
    bindings = document.get("bindings")
    if not isinstance(bindings, dict):
        raise TemplateValidationError("Logfile mapping is missing document.bindings configuration.")
    channels = bindings.get("channels")
    if not isinstance(channels, list):
        raise TemplateValidationError(
            "Logfile mapping is missing document.bindings.channels configuration."
        )
    return channels


def _binding_summary_entry(binding: dict[str, object]) -> dict[str, object]:
    summary = {
        "kind": str(binding.get("kind", "curve")).strip().lower(),
        "channel": str(binding.get("channel", "")),
    }
    for key in (
        "id",
        "label",
        "scale",
        "style",
        "fill",
        "header_display",
        "reference_overlay",
        "value_labels",
        "wrap",
        "render_mode",
        "callouts",
        "profile",
        "normalization",
        "waveform_normalization",
        "clip_percentiles",
        "interpolation",
        "show_raster",
        "raster_alpha",
        "color_limits",
        "colorbar",
        "sample_axis",
        "waveform",
    ):
        if key in binding:
            summary[key] = deepcopy(binding[key])
    return summary


def _binding_summaries_by_track(
    spec: LogFileSpec,
    bindings: list[dict[str, object]],
) -> dict[str, dict[str, list[dict[str, object]]]]:
    summaries: dict[str, dict[str, list[dict[str, object]]]] = {}
    for section_id in _section_ids_from_spec(spec):
        section = _section_map_from_spec(spec)[section_id]
        tracks = list(section.get("tracks", []))
        summaries[section_id] = {
            str(track.get("id", "")): []
            for track in tracks
            if isinstance(track, dict) and str(track.get("id", "")).strip()
        }

    for binding in bindings:
        if not isinstance(binding, dict):
            continue
        section_id = _binding_target_section_id(spec, binding)
        if section_id is None:
            continue
        track_id = str(binding.get("track_id", "")).strip()
        if not track_id:
            continue
        summaries.setdefault(section_id, {}).setdefault(track_id, []).append(
            _binding_summary_entry(binding)
        )

    for track_map in summaries.values():
        for entries in track_map.values():
            entries.sort(
                key=lambda entry: (
                    str(entry.get("kind", "")),
                    str(entry.get("channel", "")),
                )
            )
    return summaries


def _logfile_mapping_section(
    mapping: dict[str, object],
    section_id: str,
) -> dict[str, object]:
    sections = _logfile_mapping_sections(mapping)
    available: list[str] = []
    for section in sections:
        if not isinstance(section, dict):
            continue
        current_id = str(section.get("id", ""))
        available.append(current_id)
        if current_id == section_id:
            return section
    raise TemplateValidationError(
        f"Unknown section_id {section_id!r}. Available sections: {available}."
    )


def _logfile_mapping_section_tracks(
    section: dict[str, object],
    *,
    section_id: str,
) -> list[dict[str, object]]:
    tracks = section.get("tracks")
    if not isinstance(tracks, list):
        raise TemplateValidationError(f"Section {section_id!r} is missing a tracks list.")
    return tracks


def _persist_validated_logfile_mapping(
    mapping: dict[str, object],
    *,
    logfile_path: Path,
    root: Path,
    validation_level: str = "structural",
    expected_file_sha256: str | None = None,
    expected_dependency_revisions: tuple[tuple[str, str], ...] = (),
    staged_observer: Callable[[LogFileSpec, str], None] | None = None,
    _trusted_clone: bool = False,
) -> LogFileSpec:
    """Persist one logfile through the canonical authoring projection."""
    initial_bytes = logfile_path.read_bytes() if logfile_path.exists() else None
    initial_digest = (
        hashlib.sha256(initial_bytes).hexdigest() if initial_bytes is not None else None
    )
    canonical_mapping = deepcopy(mapping)
    _normalize_between_instance_fill_references(canonical_mapping)
    canonical = AuthoringService.from_mapping(canonical_mapping)
    canonical_validation = canonical.validate()
    if not canonical_validation.valid:
        raise TemplateValidationError(
            "Logfile mapping failed canonical authoring validation: "
            + "; ".join(canonical_validation.errors)
        )

    canonical_mapping = authoring_document_to_logfile_mapping(canonical.document)
    _normalize_between_instance_fill_references(canonical_mapping)
    spec = logfile_from_mapping(canonical_mapping)
    previous = load_logfile(logfile_path, allowed_root=root) if logfile_path.exists() else None
    if _trusted_clone and previous is None:
        previous = spec
    if initial_digest is not None:
        _require_expected_file_revision(logfile_path, initial_digest)
    elif previous is not None and not _trusted_clone:
        raise AuthoringSnapshotConflictError("The logfile appeared during admission.")
    previous_document = (
        AuthoringService.from_mapping(report_to_dict(previous)).document if previous else None
    )
    candidate_document = canonical.document
    old_bindings = {}
    if previous_document is not None:
        for old_section in previous_document.sections:
            for old_track in old_section.tracks:
                for old_binding in getattr(old_track, "bindings", ()):
                    old_bindings[(old_section.id, old_track.id, old_binding.binding_id)] = (
                        old_section.data_source,
                        old_binding,
                    )
    source_sections = _section_map_from_spec(spec)
    previous_routes = (
        resolve_section_data_sources_for_logfile(
            previous, base_dir=logfile_path.parent, allowed_root=root
        )
        if previous is not None
        and (
            previous.data_source_path
            or any(section.get("data") for section in _section_map_from_spec(previous).values())
        )
        else {}
    )
    candidate_routes = None
    source_revisions = {}
    for section in candidate_document.sections:
        section_data = source_sections.get(section.id, {}).get("data")
        has_source = bool(section_data or spec.data_source_path or section.data_source)
        for track in section.tracks:
            for binding in getattr(track, "bindings", ()):
                if not has_source:
                    continue
                if candidate_routes is None:
                    candidate_routes = resolve_section_data_sources_for_logfile(
                        spec, base_dir=logfile_path.parent, allowed_root=root
                    )
                old = old_bindings.get((section.id, track.id, binding.binding_id))
                preserved = (
                    old is not None
                    and old[0] == section.data_source
                    and previous_routes.get(section.id) == candidate_routes.get(section.id)
                    and old[1].channel == binding.channel
                    and old[1].physical_ref == binding.physical_ref
                )
                if binding.physical_ref is None and not preserved:
                    raise TemplateValidationError(
                        "New or replaced source-backed bindings require a physical reference."
                    )
                if binding.physical_ref is not None:
                    path = Path(binding.physical_ref.source_id).resolve(strict=True)
                    if not path.is_relative_to(root.resolve()):
                        raise TemplateValidationError(
                            "Physical binding source is outside the allowed root."
                        )
                    source_revisions[str(path)] = file_revision_token(path)
    _validate_logfile_spec(
        spec,
        validation_level=validation_level,
        base_dir=logfile_path.parent,
        allowed_root=root,
    )
    normalized_yaml = report_to_yaml(spec)
    if not isinstance(normalized_yaml, str):
        raise RuntimeError("Expected canonical YAML text from report_to_yaml().")
    logfile_path.parent.mkdir(parents=True, exist_ok=True)
    original_bytes = logfile_path.read_bytes() if logfile_path.exists() else None
    original_mode = stat.S_IMODE(logfile_path.stat().st_mode) if logfile_path.exists() else None
    if expected_file_sha256 is not None:
        _require_expected_file_revision(logfile_path, expected_file_sha256)

    staged_path: Path | None = None
    published = False
    try:
        descriptor, staged_name = tempfile.mkstemp(
            prefix=f".{logfile_path.name}.",
            suffix=".tmp",
            dir=logfile_path.parent,
        )
        staged_path = Path(staged_name)
        with os.fdopen(descriptor, "w", encoding="utf-8") as staged_file:
            staged_file.write(normalized_yaml)
            staged_file.flush()
            os.fsync(staged_file.fileno())
        if original_mode is not None:
            staged_path.chmod(original_mode)

        staged_spec = load_logfile(staged_path, allowed_root=root)
        _validate_persisted_logfile(
            staged_spec,
            validation_level=validation_level,
            logfile_path=logfile_path,
            root=root,
            message_prefix="Staged logfile",
        )
        if staged_observer is not None:
            staged_observer(staged_spec, normalized_yaml)

        if expected_file_sha256 is not None:
            _require_expected_file_revision(logfile_path, expected_file_sha256)
        if initial_digest is not None:
            _require_expected_file_revision(logfile_path, initial_digest)
        elif logfile_path.exists():
            raise AuthoringSnapshotConflictError("The logfile appeared during admission.")
        _require_expected_dependency_revisions(expected_dependency_revisions)
        _require_expected_dependency_revisions(tuple(source_revisions.items()))
        os.replace(staged_path, logfile_path)
        staged_path = None
        published = True

        persisted_spec = load_logfile(logfile_path, allowed_root=root)
        _validate_persisted_logfile(
            persisted_spec,
            validation_level=validation_level,
            logfile_path=logfile_path,
            root=root,
            message_prefix="Persisted logfile",
        )
        return persisted_spec
    except Exception as publication_error:
        if published:
            try:
                _restore_logfile_bytes(
                    logfile_path,
                    original_bytes=original_bytes,
                    original_mode=original_mode,
                )
            except Exception as recovery_error:
                raise AuthoringPublicationRecoveryError(
                    type(publication_error).__name__,
                    type(recovery_error).__name__,
                ) from recovery_error
        raise
    finally:
        if staged_path is not None:
            staged_path.unlink(missing_ok=True)


def _require_expected_file_revision(logfile_path: Path, expected_sha256: str) -> None:
    """Reject publication when the source YAML no longer matches its snapshot."""
    try:
        current_digest = hashlib.sha256(logfile_path.read_bytes()).hexdigest()
    except OSError as error:
        raise AuthoringSnapshotConflictError(
            "The source logfile is unavailable at publication time."
        ) from error
    if current_digest != expected_sha256:
        raise AuthoringSnapshotConflictError(
            "The source logfile changed after the authoring snapshot was created."
        )


def _validate_persisted_logfile(
    spec: LogFileSpec,
    *,
    validation_level: str,
    logfile_path: Path,
    root: Path,
    message_prefix: str,
) -> None:
    """Validate one staged or reloaded logfile through canonical validators."""
    canonical = AuthoringService.from_mapping(report_to_dict(spec))
    validation = canonical.validate()
    if not validation.valid:
        raise TemplateValidationError(
            f"{message_prefix} failed canonical authoring validation: "
            + "; ".join(validation.errors)
        )
    _validate_logfile_spec(
        spec,
        validation_level=validation_level,
        base_dir=logfile_path.parent,
        allowed_root=root,
    )


def _require_expected_dependency_revisions(
    expected_revisions: tuple[tuple[str, str], ...],
) -> None:
    """Reject publication if an inspected source changed after snapshot creation."""
    for source_path, expected_revision in expected_revisions:
        try:
            current_revision = file_revision_token(Path(source_path))
        except OSError as error:
            raise AuthoringSnapshotConflictError(
                "An inspected document dependency is unavailable at publication time."
            ) from error
        if current_revision != expected_revision:
            raise AuthoringSnapshotConflictError(
                "An inspected document dependency changed after the authoring snapshot was created."
            )


def _restore_logfile_bytes(
    logfile_path: Path,
    *,
    original_bytes: bytes | None,
    original_mode: int | None,
) -> None:
    """Restore the previously published bytes after a failed reload check."""
    if original_bytes is None:
        logfile_path.unlink(missing_ok=True)
        return
    descriptor, restore_name = tempfile.mkstemp(
        prefix=f".{logfile_path.name}.restore.",
        suffix=".tmp",
        dir=logfile_path.parent,
    )
    restore_path = Path(restore_name)
    try:
        with os.fdopen(descriptor, "wb") as restore_file:
            restore_file.write(original_bytes)
            restore_file.flush()
            os.fsync(restore_file.fileno())
        if original_mode is not None:
            restore_path.chmod(original_mode)
        os.replace(restore_path, logfile_path)
    finally:
        restore_path.unlink(missing_ok=True)


def persist_authoring_document(
    document: AuthoringDocumentSpec,
    *,
    logfile_path: str | Path,
    root: str | Path | None = None,
    validation_level: str = "structural",
    expected_file_sha256: str | None = None,
    expected_dependency_revisions: tuple[tuple[str, str], ...] = (),
    staged_observer: Callable[[LogFileSpec, str], None] | None = None,
) -> LogFileSpec:
    """Persist one canonical authoring document through the logfile projection."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(
        logfile_path,
        root=server_root,
        context="logfile_path",
    )
    return _persist_validated_logfile_mapping(
        authoring_document_to_logfile_mapping(document),
        logfile_path=resolved_logfile,
        root=server_root,
        validation_level=validation_level,
        expected_file_sha256=expected_file_sha256,
        expected_dependency_revisions=expected_dependency_revisions,
        staged_observer=staged_observer,
    )


def _renumber_section_track_positions(tracks: list[dict[str, object]]) -> None:
    for index, track in enumerate(tracks, start=1):
        if isinstance(track, dict):
            track["position"] = index


def _resolve_section_channel_name(
    spec: LogFileSpec,
    *,
    logfile_path: Path,
    root: Path,
    section_id: str,
    channel: str,
) -> str:
    datasets_by_section, _ = load_datasets_for_logfile(
        spec,
        base_dir=logfile_path.parent,
        allowed_root=root,
    )
    dataset = datasets_by_section.get(section_id)
    if dataset is None:
        raise TemplateValidationError(f"Missing dataset for section {section_id!r}.")
    for mnemonic in dataset.channels:
        if mnemonic.upper() == channel.upper():
            return mnemonic
    raise TemplateValidationError(
        f"Channel {channel!r} was not found in section {section_id!r}. "
        f"Available channels: {sorted(dataset.channels)}."
    )


def _admit_new_physical_binding(
    spec: LogFileSpec,
    mapping: dict[str, object],
    *,
    logfile_path: Path,
    root: Path,
    section_id: str,
    channel: str,
    physical_ref: dict[str, object] | None,
) -> tuple[str, dict[str, object]]:
    sources = resolve_section_data_sources_for_logfile(
        spec, base_dir=logfile_path.parent, allowed_root=root
    )
    path, source_format = sources[section_id]
    result = admit_physical_channel(path, source_format, channel, physical_ref, runtime_root=root)
    if mapping.get("version") != 2:
        mapping["version"] = 2
        for binding in _logfile_mapping_bindings(mapping):
            if isinstance(binding, dict) and "physical_ref" not in binding:
                binding["legacy_mnemonic"] = True
    return result


def _find_curve_binding_index(
    bindings: list[dict[str, object]],
    *,
    spec: LogFileSpec,
    section_id: str,
    track_id: str,
    channel: str,
    binding_id: str | None = None,
) -> int:
    matches: list[tuple[int, dict[str, object]]] = []
    for index, binding in enumerate(bindings):
        if not isinstance(binding, dict):
            continue
        if str(binding.get("kind", "curve")).strip().lower() != "curve":
            continue
        if _binding_target_section_id(spec, binding) != section_id:
            continue
        if str(binding.get("track_id", "")) != track_id:
            continue
        if str(binding.get("channel", "")).upper() == channel.upper():
            matches.append((index, binding))
    if binding_id is not None:
        normalized_binding_id = str(binding_id).strip()
        for ordinal, (index, binding) in enumerate(matches, start=1):
            if str(binding.get("id", "")).strip() == normalized_binding_id:
                return index
            canonical_id = f"{section_id}.{track_id}.{binding.get('channel', channel)}.{ordinal}"
            if canonical_id == normalized_binding_id:
                return index
        raise TemplateValidationError(
            f"Curve binding id {binding_id!r} for channel {channel!r} was not found on "
            f"track {track_id!r} in section {section_id!r}."
        )
    if len(matches) == 1:
        return matches[0][0]
    if len(matches) > 1:
        raise TemplateValidationError(
            f"Multiple curve bindings for channel {channel!r} exist on track {track_id!r} "
            f"in section {section_id!r}. Provide binding_id explicitly."
        )
    raise TemplateValidationError(
        f"Curve binding for channel {channel!r} was not found on track {track_id!r} "
        f"in section {section_id!r}."
    )


def _find_raster_binding_index(
    bindings: list[dict[str, object]],
    *,
    spec: LogFileSpec,
    section_id: str,
    track_id: str,
    channel: str,
    binding_id: str | None = None,
) -> int:
    matches: list[int] = []
    for index, binding in enumerate(bindings):
        if not isinstance(binding, dict):
            continue
        if str(binding.get("kind", "")).strip().lower() != "raster":
            continue
        if _binding_target_section_id(spec, binding) != section_id:
            continue
        if str(binding.get("track_id", "")) != track_id:
            continue
        if str(binding.get("channel", "")).upper() == channel.upper() and (
            binding_id is None or str(binding.get("id", "")) == binding_id
        ):
            matches.append(index)
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise TemplateValidationError(
            f"Multiple raster bindings for channel {channel!r}; provide binding_id."
        )
    raise TemplateValidationError(
        f"Raster binding for channel {channel!r} was not found on track {track_id!r} "
        f"in section {section_id!r}."
    )


def _curve_binding_indexes_for_track(
    bindings: list[dict[str, object]],
    *,
    spec: LogFileSpec,
    section_id: str,
    track_id: str,
) -> dict[str, int]:
    indexes: dict[str, int] = {}
    for index, binding in enumerate(bindings):
        if not isinstance(binding, dict):
            continue
        if str(binding.get("kind", "curve")).strip().lower() != "curve":
            continue
        if _binding_target_section_id(spec, binding) != section_id:
            continue
        if str(binding.get("track_id", "")).strip() != track_id:
            continue
        channel = str(binding.get("channel", "")).strip()
        if channel:
            indexes[channel.upper()] = index
    return indexes


def _binding_element_id_seed(track_id: str, channel: str) -> str:
    seed = f"{track_id}_{channel}_overlay".lower()
    normalized = "".join(character if character.isalnum() else "_" for character in seed)
    collapsed = "_".join(part for part in normalized.split("_") if part)
    return collapsed or "curve_overlay"


def _ensure_curve_binding_element_id(
    bindings: list[dict[str, object]],
    *,
    binding_index: int,
    track_id: str,
    channel: str,
) -> str:
    binding = bindings[binding_index]
    if not isinstance(binding, dict):
        raise RuntimeError("Expected a mapping curve binding entry.")
    existing_id = str(binding.get("id", "")).strip()
    if existing_id:
        return existing_id

    taken_ids = {
        str(candidate.get("id", "")).strip()
        for index, candidate in enumerate(bindings)
        if index != binding_index
        and isinstance(candidate, dict)
        and str(candidate.get("id", "")).strip()
    }
    base_id = _binding_element_id_seed(track_id, channel)
    candidate_id = base_id
    suffix = 2
    while candidate_id in taken_ids:
        candidate_id = f"{base_id}_{suffix}"
        suffix += 1
    binding["id"] = candidate_id
    return candidate_id


def _binding_reference_stem(element_id: str) -> str:
    """Return a local binding id before the serializer's numeric deduplication suffix."""
    prefix, separator, suffix = element_id.rpartition(".")
    if separator and prefix and suffix.isdigit():
        return prefix
    return element_id


def _normalize_between_instance_fill_references(mapping: dict[str, object]) -> None:
    """Rewrite shorthand between_instances references to real sibling curve ids."""
    spec = logfile_from_mapping(mapping)
    bindings = _logfile_mapping_bindings(mapping)

    binding_indexes_by_id: dict[tuple[str, str, str], int] = {}
    binding_indexes_by_channel: dict[tuple[str, str, str], list[int]] = {}
    for index, binding in enumerate(bindings):
        if not isinstance(binding, dict):
            continue
        if str(binding.get("kind", "curve")).strip().lower() != "curve":
            continue
        section_id = _binding_target_section_id(spec, binding)
        if section_id is None:
            continue
        track_id = str(binding.get("track_id", "")).strip()
        channel = str(binding.get("channel", "")).strip()
        if not track_id or not channel:
            continue
        binding_indexes_by_channel.setdefault((section_id, track_id, channel.upper()), []).append(
            index
        )
        existing_id = str(binding.get("id", "")).strip()
        if existing_id:
            binding_indexes_by_id[(section_id, track_id, existing_id)] = index

    for index, binding in enumerate(bindings):
        if not isinstance(binding, dict):
            continue
        if str(binding.get("kind", "curve")).strip().lower() != "curve":
            continue
        fill = binding.get("fill")
        if not isinstance(fill, dict):
            continue
        if str(fill.get("kind", "")).strip().lower() != "between_instances":
            continue
        section_id = _binding_target_section_id(spec, binding)
        if section_id is None:
            continue
        track_id = str(binding.get("track_id", "")).strip()
        if not track_id:
            continue
        other_element_id = str(fill.get("other_element_id", "")).strip()
        if not other_element_id:
            continue
        if (section_id, track_id, other_element_id) in binding_indexes_by_id:
            continue

        matching_indexes = binding_indexes_by_channel.get(
            (section_id, track_id, other_element_id.upper()),
            [],
        )
        if not matching_indexes:
            matching_indexes = [
                candidate_index
                for (candidate_section_id, candidate_track_id, candidate_id), candidate_index in (
                    binding_indexes_by_id.items()
                )
                if candidate_section_id == section_id
                and candidate_track_id == track_id
                and _binding_reference_stem(candidate_id) == other_element_id
            ]
        if len(matching_indexes) != 1:
            continue

        _ = _ensure_curve_binding_element_id(
            bindings,
            binding_index=index,
            track_id=track_id,
            channel=str(binding.get("channel", "")),
        )
        other_binding_index = matching_indexes[0]
        resolved_other_id = _ensure_curve_binding_element_id(
            bindings,
            binding_index=other_binding_index,
            track_id=track_id,
            channel=str(bindings[other_binding_index].get("channel", "")),
        )
        fill["other_element_id"] = resolved_other_id
        binding_indexes_by_id[(section_id, track_id, resolved_other_id)] = other_binding_index


def _find_track_index(
    tracks: list[dict[str, object]],
    *,
    section_id: str,
    track_id: str,
) -> int:
    for index, track in enumerate(tracks):
        if not isinstance(track, dict):
            continue
        if str(track.get("id", "")) == track_id:
            return index
    raise TemplateValidationError(f"Track {track_id!r} was not found in section {section_id!r}.")


def _annotation_track_entry(
    mapping: dict[str, object],
    *,
    section_id: str,
    track_id: str,
) -> tuple[dict[str, object], list[dict[str, object]]]:
    section = _logfile_mapping_section(mapping, section_id)
    tracks = _logfile_mapping_section_tracks(section, section_id=section_id)
    track_index = _find_track_index(tracks, section_id=section_id, track_id=track_id)
    track = tracks[track_index]
    if not isinstance(track, dict):
        raise RuntimeError("Expected a mapping track entry.")
    if str(track.get("kind", "normal")).strip().lower() != "annotation":
        raise TemplateValidationError(
            f"Track {track_id!r} in section {section_id!r} is not an annotation track."
        )
    annotations = track.get("annotations")
    if annotations is None:
        annotations = []
        track["annotations"] = annotations
    if not isinstance(annotations, list):
        raise RuntimeError("Expected track annotations to be a list.")
    return track, annotations


def _annotation_at_index(
    annotations: list[dict[str, object]],
    *,
    section_id: str,
    track_id: str,
    annotation_index: int,
) -> dict[str, object]:
    if annotation_index < 0 or annotation_index >= len(annotations):
        raise TemplateValidationError(
            f"annotation_index {annotation_index} is out of range for track "
            f"{track_id!r} in section {section_id!r}. Available indexes: "
            f"0..{max(len(annotations) - 1, 0)}."
        )
    annotation = annotations[annotation_index]
    if not isinstance(annotation, dict):
        raise RuntimeError("Expected a mapping annotation entry.")
    return annotation


def _binding_targets_track(
    spec: LogFileSpec,
    binding: dict[str, object],
    *,
    section_id: str,
    track_id: str,
) -> bool:
    return (
        _binding_target_section_id(spec, binding) == section_id
        and str(binding.get("track_id", "")) == track_id
    )


def _merge_optional_patch(
    target: dict[str, object],
    patch: dict[str, object],
) -> dict[str, object]:
    merged = deepcopy(target)
    for key, value in patch.items():
        if value is None:
            merged.pop(key, None)
            continue
        existing = merged.get(key)
        if isinstance(existing, dict) and isinstance(value, dict):
            merged[key] = _merge_optional_patch(existing, value)
            continue
        merged[key] = deepcopy(value)
    return merged


def _sync_track_grid_to_x_scale(track: dict[str, object], x_scale: dict[str, object]) -> None:
    kind = str(x_scale.get("kind", "")).strip().lower()
    if not kind:
        return

    if kind == "log":
        grid_scale = "logarithmic"
        spacing_mode = "scale"
    elif kind == "tangential":
        grid_scale = "tangential"
        spacing_mode = "scale"
    else:
        grid_scale = "linear"
        spacing_mode = "count"

    grid = track.get("grid")
    if not isinstance(grid, dict):
        grid = {}
        track["grid"] = grid
    vertical = grid.get("vertical")
    if not isinstance(vertical, dict):
        vertical = {}
        grid["vertical"] = vertical
    main = vertical.get("main")
    if not isinstance(main, dict):
        main = {}
        vertical["main"] = main
    secondary = vertical.get("secondary")
    if not isinstance(secondary, dict):
        secondary = {}
        vertical["secondary"] = secondary

    main["scale"] = grid_scale
    main["spacing_mode"] = spacing_mode
    secondary["scale"] = grid_scale
    secondary["spacing_mode"] = spacing_mode


def _layout_has_tail(layout: dict[str, object]) -> bool:
    heading = layout.get("heading")
    if isinstance(heading, dict) and bool(heading.get("tail_enabled")):
        return True
    return bool(layout.get("tail"))


def _validate_preview_parameters(
    *,
    page_index: int,
    dpi: int,
    section_id: str | None,
    track_ids: list[str] | None,
    depth_range: tuple[float, float] | None,
) -> None:
    if page_index < 0:
        raise ValueError("page_index must be zero or greater.")
    if dpi <= 0:
        raise ValueError("dpi must be positive.")
    if track_ids is not None and not track_ids:
        raise ValueError("track_ids must contain at least one track identifier.")
    if track_ids is not None and section_id is None:
        raise ValueError("track_ids filtering requires a section_id.")
    if depth_range is not None and float(depth_range[0]) == float(depth_range[1]):
        raise ValueError("depth_range values must differ.")


def _normalized_section_depth_range(
    depth_range: tuple[float, float],
    *,
    depth_range_unit: str | None,
    target_unit: str | None,
) -> tuple[list[float], str | None]:
    _validate_preview_parameters(
        page_index=0,
        dpi=1,
        section_id=None,
        track_ids=None,
        depth_range=depth_range,
    )
    top, base = float(depth_range[0]), float(depth_range[1])
    normalized_target_unit = DEFAULT_UNITS.normalize(target_unit)
    normalized_source_unit = (
        normalized_target_unit
        if depth_range_unit is None
        else DEFAULT_UNITS.normalize(depth_range_unit)
    )
    if normalized_target_unit and normalized_source_unit:
        try:
            converted_top = DEFAULT_UNITS.convert(
                top,
                normalized_source_unit,
                normalized_target_unit,
            )
            converted_base = DEFAULT_UNITS.convert(
                base,
                normalized_source_unit,
                normalized_target_unit,
            )
        except UnitConversionError as exc:
            raise TemplateValidationError(str(exc)) from exc
        return [converted_top, converted_base], normalized_target_unit
    return [top, base], normalized_source_unit or normalized_target_unit or None


def _normalize_validation_level(validation_level: str) -> str:
    """Return one supported validation tier or raise a concise configuration error."""
    normalized = str(validation_level).strip().lower()
    if normalized not in VALIDATION_LEVELS:
        raise TemplateValidationError(
            "validation_level must be one of "
            f"{list(VALIDATION_LEVELS)!r}, got {validation_level!r}."
        )
    return normalized


def _validate_logfile_spec_structural(spec: LogFileSpec) -> None:
    """Validate canonical object identities and references without loading source data."""
    try:
        canonical = AuthoringService.from_mapping(report_to_dict(spec))
    except (TypeError, ValueError, ValidationError) as exc:
        raise TemplateValidationError(
            "Logfile mapping failed canonical authoring validation."
        ) from exc
    validation = canonical.validate()
    if not validation.valid:
        raise TemplateValidationError(
            "Logfile mapping failed canonical authoring validation: " + "; ".join(validation.errors)
        )


def _validate_logfile_spec_data(
    spec: LogFileSpec,
    *,
    base_dir: Path,
    allowed_root: Path,
    exact_only: bool = False,
) -> tuple[dict[str, WellDataset], dict[str, Path]]:
    """Validate all configured sources and bindings without constructing render documents."""
    datasets_by_section, source_paths_by_section = load_datasets_for_logfile(
        spec,
        base_dir=base_dir,
        allowed_root=allowed_root,
    )
    if not datasets_by_section:
        raise TemplateValidationError("No datasets were resolved for the configured log sections.")

    sections_by_id = _section_map_from_spec(spec)
    for binding in _logfile_mapping_bindings(report_to_dict(spec)):
        if not isinstance(binding, dict):
            continue
        if exact_only and "physical_ref" not in binding:
            continue
        section_id = _binding_target_section_id(spec, binding)
        if section_id is None:
            raise TemplateValidationError(
                "Binding must identify one section when data validation is requested."
            )
        dataset = datasets_by_section.get(section_id)
        if dataset is None:
            raise TemplateValidationError(f"Missing dataset for section {section_id!r}.")
        channel_name = str(binding.get("channel", "")).strip()
        if "physical_ref" in binding:
            channel = resolve_exact_logfile_binding(dataset, binding)
        else:
            channel = next(
                (
                    candidate
                    for mnemonic, candidate in dataset.channels.items()
                    if mnemonic.upper() == channel_name.upper()
                ),
                None,
            )
        if channel is None:
            raise TemplateValidationError(
                f"Configured channel {channel_name!r} was not found in section {section_id!r}."
            )

        track_id = str(binding.get("track_id", "")).strip()
        track = next(
            (
                candidate
                for candidate in sections_by_id[section_id].get("tracks", [])
                if isinstance(candidate, dict) and str(candidate.get("id", "")) == track_id
            ),
            None,
        )
        if track is None:
            raise TemplateValidationError(
                f"Binding track {track_id!r} was not found in section {section_id!r}."
            )
        binding_kind = str(binding.get("kind", "curve")).strip().lower()
        if binding_kind == "curve" and not isinstance(channel, ScalarChannel):
            raise TemplateValidationError(
                f"Binding channel {channel_name!r} is not scalar and cannot be used as a curve."
            )
        if binding_kind == "raster":
            if str(track.get("kind", "normal")).strip().lower() != "array":
                raise TemplateValidationError(
                    f"Track {track_id!r} must be array kind to accept raster bindings."
                )
            if not isinstance(channel, RasterChannel):
                raise TemplateValidationError(
                    f"Binding channel {channel_name!r} is not raster-compatible."
                )

    return datasets_by_section, source_paths_by_section


def _validate_logfile_spec(
    spec: LogFileSpec,
    *,
    validation_level: str,
    base_dir: Path,
    allowed_root: Path,
) -> None:
    """Validate a logfile at the requested structural, data, or render tier."""
    normalized_level = _normalize_validation_level(validation_level)
    _validate_logfile_spec_structural(spec)
    if normalized_level == "structural" and spec.version < 2:
        return

    datasets_by_section, source_paths_by_section = _validate_logfile_spec_data(
        spec,
        base_dir=base_dir,
        allowed_root=allowed_root,
        exact_only=normalized_level == "structural",
    )
    if normalized_level != "render":
        return

    _ = build_documents_for_logfile(
        spec,
        datasets_by_section,
        source_path=source_paths_by_section,
    )


def _validate_logfile_spec_renderable(
    spec: LogFileSpec,
    *,
    base_dir: Path,
    allowed_root: Path,
) -> None:
    """Compatibility helper for callers that explicitly require render validation."""
    _validate_logfile_spec(
        spec,
        validation_level="render",
        base_dir=base_dir,
        allowed_root=allowed_root,
    )


def _load_validated_logfile_text_spec(
    yaml_text: str,
    *,
    base_dir: Path,
    root: Path,
    validation_level: str = "structural",
) -> LogFileSpec:
    spec = load_logfile_text(
        yaml_text,
        base_dir=base_dir,
        allowed_root=root,
    )
    _validate_logfile_spec(
        spec,
        validation_level=validation_level,
        base_dir=base_dir,
        allowed_root=root,
    )
    return spec


def _normalized_logfile_mapping_from_text(
    yaml_text: str,
    *,
    base_dir: Path,
    root: Path,
) -> tuple[LogFileSpec, dict[str, object]]:
    spec = _load_validated_logfile_text_spec(yaml_text, base_dir=base_dir, root=root)
    return spec, report_to_dict(spec)


def _ensure_known_section(spec: LogFileSpec, section_id: str) -> None:
    available = _section_ids_from_spec(spec)
    if section_id not in available:
        raise TemplateValidationError(
            f"Unknown section_id {section_id!r}. Available sections: {available}."
        )


def _ensure_known_section_ids(spec: LogFileSpec, section_ids: list[str]) -> None:
    if not section_ids:
        raise ValueError("section_ids must contain at least one section identifier.")
    available = set(_section_ids_from_spec(spec))
    missing = [section_id for section_id in section_ids if section_id not in available]
    if missing:
        raise TemplateValidationError(
            f"Unknown section_ids {missing}. Available sections: {sorted(available)}."
        )


def _ensure_known_track_ids(spec: LogFileSpec, section_id: str, track_ids: list[str]) -> None:
    _ensure_known_section(spec, section_id)
    section = _section_map_from_spec(spec)[section_id]
    tracks = list(section.get("tracks", []))
    available = {str(track.get("id", "")) for track in tracks if isinstance(track, dict)}
    missing = [track_id for track_id in track_ids if track_id not in available]
    if missing:
        raise TemplateValidationError(
            f"Unknown track_ids {missing} for section {section_id!r}. "
            f"Available tracks: {sorted(available)}."
        )


def _force_agg_preview_backend() -> None:
    """Force a non-GUI matplotlib backend for MCP PNG previews."""
    os.environ.setdefault("MPLBACKEND", "Agg")
    try:
        import matplotlib

        matplotlib.use("Agg", force=True)
    except ImportError:
        return


def _production_asset_path(example_id: str, filename: str) -> object:
    if example_id not in PRODUCTION_EXAMPLE_IDS:
        raise TemplateValidationError(f"Unknown production example {example_id!r}.")
    if filename not in RESOURCE_MIME_TYPES:
        raise TemplateValidationError(f"Unsupported production example resource {filename!r}.")
    return files(ASSET_PACKAGE).joinpath("production", example_id, filename)


def _production_readme_title(example_id: str) -> str:
    readme = read_production_example_text(example_id, "README.md")
    for line in readme.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip()
    return example_id


def read_production_example_text(example_id: str, filename: str) -> str:
    """Return one packaged production example resource as UTF-8 text."""
    asset_path = _production_asset_path(example_id, filename)
    return asset_path.read_text(encoding="utf-8")


def _enum_values(enum_type: type[object]) -> list[str]:
    values: list[str] = []
    seen: set[str] = set()
    for member in enum_type:  # type: ignore[operator]
        value = str(member.value)  # type: ignore[attr-defined]
        if value not in seen:
            seen.add(value)
            values.append(value)
    return values


def _normalize_channel_token(value: str) -> str:
    return "".join(character for character in str(value).upper() if character.isalnum())


def _safe_numeric_range(values: np.ndarray) -> tuple[float | None, float | None]:
    finite = np.asarray(values, dtype=float)[np.isfinite(values)]
    if finite.size == 0:
        return None, None
    return float(np.nanmin(finite)), float(np.nanmax(finite))


def _normalized_depth_unit_text(value: str | None) -> str | None:
    text = str(value or "").strip()
    return text.lower() or None


def _masked_channel_values(channel: ScalarChannel | ArrayChannel | RasterChannel) -> np.ndarray:
    if isinstance(channel, ScalarChannel):
        return channel.masked_values()
    masked = np.asarray(channel.values, dtype=float).copy()
    if channel.null_value is not None:
        masked[np.isclose(masked, channel.null_value, equal_nan=False)] = np.nan
    return masked


def _channel_kind(channel: ScalarChannel | ArrayChannel | RasterChannel) -> str:
    if isinstance(channel, RasterChannel):
        return "raster"
    if isinstance(channel, ArrayChannel):
        return "array"
    return "scalar"


def _same_depth_axis(
    left: ScalarChannel | ArrayChannel | RasterChannel,
    right: ScalarChannel | ArrayChannel | RasterChannel,
) -> bool:
    if left.depth_unit != right.depth_unit:
        return False
    if left.depth.shape != right.depth.shape:
        return False
    return bool(np.allclose(left.depth, right.depth, equal_nan=True))


def _dataset_index_summary(dataset: WellDataset) -> DataSourceIndexSummary:
    channels = list(dataset.channels.values())
    if not channels:
        return DataSourceIndexSummary(
            depth_unit=None,
            depth_min=None,
            depth_max=None,
            sample_count=None,
            shared_axis=False,
        )

    first = channels[0]
    shared_axis = all(_same_depth_axis(first, channel) for channel in channels[1:])
    common_unit = (
        _normalized_depth_unit_text(first.depth_unit)
        if all(channel.depth_unit == first.depth_unit for channel in channels)
        else None
    )
    depth_min = min(channel.depth_min for channel in channels)
    depth_max = max(channel.depth_max for channel in channels)
    sample_count = int(first.depth.shape[0]) if shared_axis else None
    return DataSourceIndexSummary(
        depth_unit=common_unit,
        depth_min=float(depth_min),
        depth_max=float(depth_max),
        sample_count=sample_count,
        shared_axis=shared_axis,
    )


def _channel_summary(
    channel: ScalarChannel | ArrayChannel | RasterChannel,
) -> DataSourceChannelSummary:
    masked_values = _masked_channel_values(channel)
    value_min, value_max = _safe_numeric_range(masked_values)
    sample_axis_count: int | None = None
    sample_unit: str | None = None
    sample_label: str | None = None
    if isinstance(channel, ArrayChannel):
        sample_axis_count = int(channel.sample_axis.shape[0])
        sample_unit = channel.sample_unit
        sample_label = channel.sample_label
    return DataSourceChannelSummary(
        mnemonic=channel.mnemonic,
        kind=_channel_kind(channel),
        depth_unit=_normalized_depth_unit_text(channel.depth_unit) or channel.depth_unit,
        depth_min=channel.depth_min,
        depth_max=channel.depth_max,
        sample_count=int(channel.depth.shape[0]),
        value_unit=channel.value_unit,
        description=channel.description,
        value_shape=list(np.asarray(channel.values).shape),
        value_min=value_min,
        value_max=value_max,
        sample_axis_count=sample_axis_count,
        sample_unit=_normalized_depth_unit_text(sample_unit),
        sample_label=sample_label,
        metadata_keys=sorted(str(key) for key in channel.metadata),
    )


def _channel_alias_catalog() -> list[dict[str, object]]:
    return deepcopy(list(AUTHORING_CHANNEL_ALIASES))


def _matching_channel_alias_entry(requested_channel: str) -> dict[str, object] | None:
    normalized_request = _normalize_channel_token(requested_channel)
    for entry in AUTHORING_CHANNEL_ALIASES:
        lookup_terms = [
            entry["id"],
            entry["label"],
            *list(entry["aliases"]),
            *list(entry["mnemonics"]),
        ]
        if normalized_request in {_normalize_channel_token(str(term)) for term in lookup_terms}:
            return deepcopy(dict(entry))
    return None


def _channel_suggestions(
    requested_channel: str,
    available_channels: list[str],
    *,
    limit: int = 3,
) -> list[str]:
    normalized_request = _normalize_channel_token(requested_channel)
    scored: list[tuple[float, str]] = []
    for channel in available_channels:
        score = SequenceMatcher(
            a=normalized_request,
            b=_normalize_channel_token(channel),
            autojunk=False,
        ).ratio()
        if score >= 0.45:
            scored.append((score, channel))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [channel for _score, channel in scored[:limit]]


def _logfile_channel_target(
    logfile_path: str | Path,
    *,
    section_id: str | None,
    root: Path,
) -> tuple[WellDataset, Path, str, Path, str, list[str]]:
    resolved_logfile = _resolve_user_path(logfile_path, root=root, context="logfile_path")
    spec = load_logfile(resolved_logfile, allowed_root=root)
    section_ids = _section_ids_from_spec(spec)
    if not section_ids:
        raise TemplateValidationError("Logfile does not define any log sections.")

    resolved_section_id = section_id
    warnings: list[str] = []
    if resolved_section_id is None:
        if len(section_ids) == 1:
            resolved_section_id = section_ids[0]
        else:
            resolved_sources = resolve_section_data_sources_for_logfile(
                spec,
                base_dir=resolved_logfile.parent,
                allowed_root=root,
            )
            unique_sources = {
                (str(path), source_format) for path, source_format in resolved_sources.values()
            }
            if len(unique_sources) != 1:
                raise ValueError(
                    "section_id is required when logfile_path resolves multiple section "
                    "data sources."
                )
            resolved_section_id = section_ids[0]
            warnings.append(
                "No section_id was provided. The logfile has multiple sections, but they "
                "share the same source, so the first section was used for availability checks."
            )
    assert resolved_section_id is not None
    _ensure_known_section(spec, resolved_section_id)

    datasets_by_section, _ = load_datasets_for_logfile(
        spec,
        base_dir=resolved_logfile.parent,
        allowed_root=root,
    )
    dataset = datasets_by_section.get(resolved_section_id)
    if dataset is None:
        raise TemplateValidationError(f"Missing dataset for section {resolved_section_id!r}.")
    resolved_sources = resolve_section_data_sources_for_logfile(
        spec,
        base_dir=resolved_logfile.parent,
        allowed_root=root,
    )
    source_path, source_format_detected = resolved_sources[resolved_section_id]
    return (
        dataset,
        source_path,
        source_format_detected,
        resolved_logfile,
        resolved_section_id,
        warnings,
    )


def _heading_general_field_keys_from_layout(layout: dict[str, object]) -> list[str]:
    heading = layout.get("heading")
    if not isinstance(heading, dict):
        return []
    general_fields = heading.get("general_fields")
    if not isinstance(general_fields, list):
        return []
    keys: list[str] = []
    for entry in general_fields:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("key", "")).strip()
        if key and key not in keys:
            keys.append(key)
    return keys


def _raw_yaml_mapping_from_path(path: Path) -> dict[str, object]:
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TemplateValidationError(f"Expected a mapping at {path}.")
    return payload


def _section_track_ids_from_mapping(mapping: dict[str, object]) -> dict[str, list[str]]:
    track_ids_by_section: dict[str, list[str]] = {}
    for section in _logfile_mapping_sections(mapping):
        if not isinstance(section, dict):
            continue
        section_id = str(section.get("id", "")).strip()
        if not section_id:
            continue
        tracks = _logfile_mapping_section_tracks(section, section_id=section_id)
        track_ids_by_section[section_id] = [
            str(track.get("id", ""))
            for track in tracks
            if isinstance(track, dict) and str(track.get("id", "")).strip()
        ]
    return track_ids_by_section


def _binding_summaries_from_mapping(
    mapping: dict[str, object],
) -> dict[str, dict[str, list[dict[str, object]]]]:
    try:
        track_ids_by_section = _section_track_ids_from_mapping(mapping)
        bindings = _logfile_mapping_bindings(mapping)
    except TemplateValidationError:
        return {}

    track_to_sections: dict[str, list[str]] = {}
    summaries = {
        section_id: {track_id: [] for track_id in track_ids}
        for section_id, track_ids in track_ids_by_section.items()
    }
    for section_id, track_ids in track_ids_by_section.items():
        for track_id in track_ids:
            track_to_sections.setdefault(track_id, []).append(section_id)

    only_section_id = (
        next(iter(track_ids_by_section), None) if len(track_ids_by_section) == 1 else None
    )
    for binding in bindings:
        if not isinstance(binding, dict):
            continue
        section_id = str(binding.get("section", "")).strip() or None
        track_id = str(binding.get("track_id", "")).strip()
        if not track_id:
            continue
        if section_id is None:
            candidates = track_to_sections.get(track_id, [])
            if len(candidates) == 1:
                section_id = candidates[0]
            elif only_section_id is not None:
                section_id = only_section_id
        if section_id is None:
            continue
        summaries.setdefault(section_id, {}).setdefault(track_id, []).append(
            _binding_summary_entry(binding)
        )

    for track_map in summaries.values():
        for entries in track_map.values():
            entries.sort(
                key=lambda entry: (
                    str(entry.get("kind", "")),
                    str(entry.get("channel", "")),
                )
            )
    return summaries


def _annotation_track_summaries_from_mapping(
    mapping: dict[str, object],
) -> dict[str, dict[str, list[dict[str, object]]]]:
    summaries: dict[str, dict[str, list[dict[str, object]]]] = {}
    for section in _logfile_mapping_sections(mapping):
        if not isinstance(section, dict):
            continue
        section_id = str(section.get("id", "")).strip()
        if not section_id:
            continue
        section_summary: dict[str, list[dict[str, object]]] = {}
        tracks = _logfile_mapping_section_tracks(section, section_id=section_id)
        for track in tracks:
            if not isinstance(track, dict):
                continue
            if str(track.get("kind", "normal")).strip().lower() != "annotation":
                continue
            track_id = str(track.get("id", "")).strip()
            if not track_id:
                continue
            annotations = track.get("annotations", [])
            if not isinstance(annotations, list):
                continue
            section_summary[track_id] = [
                _annotation_summary(annotation, annotation_index=index)
                for index, annotation in enumerate(annotations)
                if isinstance(annotation, dict)
            ]
        if section_summary:
            summaries[section_id] = section_summary
    return summaries


def _annotation_summary(
    annotation: dict[str, object],
    *,
    annotation_index: int,
) -> dict[str, object]:
    summary: dict[str, object] = {
        "annotation_index": annotation_index,
        "kind": str(annotation.get("kind", "text")).strip().lower() or "text",
    }
    for key in (
        "text",
        "label",
        "glyph",
        "depth",
        "top",
        "base",
        "start_depth",
        "end_depth",
    ):
        value = annotation.get(key)
        if value is not None and value != "":
            summary[key] = deepcopy(value)
    return summary


def _reordered_track_ids(previous_ids: list[str], current_ids: list[str]) -> list[str]:
    reordered: list[str] = []
    matcher = SequenceMatcher(a=previous_ids, b=current_ids, autojunk=False)
    for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        for track_id in current_ids[j1:j2]:
            if track_id in previous_ids and track_id not in reordered:
                reordered.append(track_id)
    return reordered


def _curve_bindings_by_key(spec: LogFileSpec) -> dict[tuple[str, str, str], dict[str, object]]:
    bindings = dict(spec.document.get("bindings", {})).get("channels", [])
    if not isinstance(bindings, list):
        return {}
    mapping: dict[tuple[str, str, str], dict[str, object]] = {}
    for binding in bindings:
        if not isinstance(binding, dict):
            continue
        if str(binding.get("kind", "curve")).strip().lower() != "curve":
            continue
        section_id = _binding_target_section_id(spec, binding)
        if section_id is None:
            continue
        track_id = str(binding.get("track_id", "")).strip()
        channel = str(binding.get("channel", "")).strip()
        if not track_id or not channel:
            continue
        mapping[(section_id, track_id, channel.upper())] = deepcopy(binding)
    return mapping


def _binding_ref(section_id: str, track_id: str, channel: str) -> dict[str, str]:
    return {
        "section_id": section_id,
        "track_id": track_id,
        "channel": channel,
    }


def _canonical_patch_keys() -> dict[str, object]:
    """Return patch fields generated from the typed authoring contract."""
    annotation_models = {
        "interval": AnnotationIntervalSpec,
        "text": AnnotationTextSpec,
        "marker": AnnotationMarkerSpec,
        "arrow": AnnotationArrowSpec,
        "glyph": AnnotationGlyphSpec,
    }

    def fields(model: type[BaseModel], *, exclude: set[str] | None = None) -> list[str]:
        excluded = set() if exclude is None else exclude
        return sorted(key for key in model.model_fields if key not in excluded)

    return {
        "page": fields(PagePatch),
        "depth": fields(DepthPatch),
        "section": fields(SectionPatch),
        "track": fields(TrackPatch),
        "curve_binding": fields(CurveBindingPatch),
        "raster_binding": fields(RasterBindingPatch),
        "annotation": {
            kind: fields(model, exclude={"annotation_id"})
            for kind, model in annotation_models.items()
        },
        "fill": fields(CurveFillSpec, exclude={"fill_id"}),
        "remark": fields(RemarkPatch),
        "style": fields(AuthoringStyle),
    }


def _authoring_patch_schema() -> dict[str, object]:
    return {
        "annotation_object_kinds": list(AUTHORING_ANNOTATION_OBJECT_KINDS),
        "depth_axis_patch_keys": list(AUTHORING_DEPTH_AXIS_PATCH_KEYS),
        "section_patch_keys": list(AUTHORING_SECTION_PATCH_KEYS),
        "page_patch_keys": list(AUTHORING_PAGE_PATCH_KEYS),
        "render_patch_keys": list(AUTHORING_RENDER_PATCH_KEYS),
        "heading_patch_keys": list(AUTHORING_HEADING_PATCH_KEYS),
        "track_patch_keys": list(AUTHORING_TRACK_PATCH_KEYS),
        "annotation_patch_keys": list(AUTHORING_ANNOTATION_PATCH_KEYS),
        "curve_binding_patch_keys": list(AUTHORING_CURVE_BINDING_PATCH_KEYS),
        "raster_binding_patch_keys": list(AUTHORING_RASTER_BINDING_PATCH_KEYS),
        "canonical_patch_keys": _canonical_patch_keys(),
        "move_track_target_selectors": list(AUTHORING_MOVE_TRACK_SELECTORS),
        "remarks_entry_fields": ["title", "lines", "alignment"],
    }


def _heading_field_catalog() -> dict[str, object]:
    general_field_keys: list[str] = []
    for example_id in PRODUCTION_EXAMPLE_IDS:
        template_mapping = yaml.safe_load(
            read_production_example_text(example_id, "base.template.yaml")
        )
        if not isinstance(template_mapping, dict):
            continue
        try:
            layout = _logfile_mapping_layout(template_mapping)
        except TemplateValidationError:
            continue
        for key in _heading_general_field_keys_from_layout(layout):
            if key not in general_field_keys:
                general_field_keys.append(key)
    return {
        "provider_fields": ["provider_name"],
        "general_field_keys": general_field_keys,
        "service_title_fields": [
            "value",
            "font_size",
            "auto_adjust",
            "bold",
            "italic",
            "alignment",
        ],
        "detail_kinds": _enum_values(ReportDetailKind),
        "detail_row_shapes": [
            "label + values",
            "label_cells + columns.cells",
        ],
        "remarks_fields": ["title", "lines", "alignment"],
    }


def _header_key_alias_catalog() -> dict[str, object]:
    return {
        "provider_aliases": ["provider_name", "provider"],
        "general_field_prefixes": ["general_field.<key>", "field.<key>"],
        "service_title_patterns": ["service_title_<1-based-index>", "title_<1-based-index>"],
        "detail_prefixes": [
            "detail.<row key>",
            "detail.<row label>",
            "detail.row_<row-index>.col_<column-index>",
        ],
        "detail_short_alias_rules": [
            (
                "Uppercase abbreviations at the start of one detail label also match "
                "the first value cell."
            ),
            "Examples: `RMF` and `RMF value` both resolve to `RMF @ Measured Temp`.",
        ],
        "overwrite_policies": list(AUTHORING_HEADER_OVERWRITE_POLICIES),
        "notes": [
            "General fields match by canonical key and visible label text.",
            "Detail rows match by canonical key when present, with label text as a fallback.",
            (
                "When a label matches multiple slots, the result includes visible candidates "
                "and a clarification question."
            ),
        ],
    }


GENERAL_FIELD_LOOKUP_ALIASES: dict[str, tuple[str, ...]] = {
    "archive_no": ("archive no", "archive number"),
    "api_no": ("api no", "api number"),
    "version": ("version",),
    "county": ("county",),
    "country": ("country", "state"),
    "location": ("location",),
    "section": ("section",),
    "township": ("township", "twp"),
    "range": ("range",),
    "footage": ("footage",),
    "latitude": ("latitude", "lat"),
    "longitude": ("longitude", "long", "lon"),
    "logging_date": ("logging date", "date"),
    "run_number": ("run number",),
    "scale": ("scale",),
    "measured_from": ("measured from", "drilling measured from"),
    "log_measured_from": ("log measured from", "logging measured from"),
    "perforation_measured_from": ("perforation measured from",),
    "elevation_kb": ("kb", "k.b.", "elev kb", "elev. kelly bushing"),
    "elevation_gl": ("gl", "g.l.", "ground level", "ground level elevation", "elev. ground level"),
    "elevation_df": ("df", "d.f.", "drill floor", "drill floor elevation", "elev. drill floor"),
    "top_log_interval": ("top log interval",),
    "bottom_log_interval": ("bottom log interval",),
    "fluid_type": ("fluid type", "casing fluid type"),
    "service_company": ("service company",),
}

DETAIL_FIELD_LOOKUP_ALIASES: dict[str, tuple[str, ...]] = {
    _normalize_channel_token("Run"): ("run number",),
    _normalize_channel_token("Driller Depth"): ("depth driller",),
    _normalize_channel_token("Logged Depth"): ("schlumberger depth", "logger depth"),
    _normalize_channel_token("Logging Measured From"): (
        "log measured from",
        "logging measured from",
    ),
    _normalize_channel_token("Elev. Kelly Bushing"): ("k.b.", "kb", "elevation kb"),
    _normalize_channel_token("Elev. Drill Floor"): ("d.f.", "df", "elevation df"),
    _normalize_channel_token("Elev. Ground Level"): ("g.l.", "gl", "ground level elevation"),
    _normalize_channel_token("Above Perm Datum"): ("above permanent datum", "kelly bushing"),
    _normalize_channel_token("Hole Diameter"): ("bit size",),
    _normalize_channel_token("Fluid Density"): ("density", "fluid density"),
    _normalize_channel_token("Equipment No."): ("unit number", "equipment number"),
    _normalize_channel_token("Base"): ("unit location",),
    _normalize_channel_token("Logged By"): ("recorded by",),
    _normalize_channel_token("Maximum Temperature"): ("max recorded temperature",),
    _normalize_channel_token("Bottom Temperature"): (
        "max recorded temperature",
        "maximum temperature",
    ),
}

MIRRORED_HEADER_LOOKUP_KEYS: set[str] = {
    _normalize_channel_token("date"),
    _normalize_channel_token("logging date"),
    _normalize_channel_token("latitude"),
    _normalize_channel_token("longitude"),
    _normalize_channel_token("k.b."),
    _normalize_channel_token("g.l."),
    _normalize_channel_token("d.f."),
    _normalize_channel_token("ground level elevation"),
    _normalize_channel_token("log measured from"),
    _normalize_channel_token("logging measured from"),
}


def _normalize_header_lookup(value: object) -> str:
    return _normalize_channel_token(str(value))


def _coerce_header_assignment_value(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, (str, int, float, bool)):
        text = str(value).strip()
        return text or None
    return None


def _header_value_text(value: object) -> str | None:
    if isinstance(value, dict):
        for key in ("value", "default", "source_key"):
            text = _coerce_header_assignment_value(value.get(key))
            if text is not None:
                return text
        return None
    return _coerce_header_assignment_value(value)


def _heading_value_slot_mode(value: object) -> str:
    return str(_report_value_slot(value, slot_path=None)["mode"])


def _header_slot_is_filled(mode: str, current_value: str | None) -> bool:
    return mode in {"literal", "mixed"} and current_value not in (None, "")


def _normalize_key_value_format_hint(format_hint: str | None) -> str:
    normalized = str(format_hint or "auto").strip().lower().replace("-", "_")
    aliases = {
        "auto": "auto",
        "colon": "colon",
        "equals": "equals",
        "equal": "equals",
        "tsv": "tsv",
        "tab": "tsv",
        "tab_separated": "tsv",
        "csv": "csv",
        "comma": "csv",
        "comma_separated": "csv",
    }
    try:
        return aliases[normalized]
    except KeyError as exc:
        raise ValueError(
            f"format_hint must be one of {list(SUPPORTED_KEY_VALUE_FORMAT_HINTS)}."
        ) from exc


def _header_slot_lookup_keys(*values: object) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = _coerce_header_assignment_value(value)
        if text is None:
            continue
        lookup = _normalize_header_lookup(text)
        if not lookup or lookup in seen:
            continue
        seen.add(lookup)
        normalized.append(lookup)
    return normalized


def _general_field_lookup_keys(key: str, label: str) -> list[str]:
    """Return lookup aliases for one general-field slot."""
    alias_values = GENERAL_FIELD_LOOKUP_ALIASES.get(str(key).strip().lower(), ())
    return _header_slot_lookup_keys(
        key,
        label,
        f"general_field.{key}",
        f"field.{key}",
        *alias_values,
    )


def _detail_label_lookup_keys(
    label_text: str,
    *,
    row_index: int,
    key_text: str | None = None,
    aliases: list[str] | None = None,
) -> list[str]:
    """Return lookup aliases for one detail-row label."""
    lookup_values: list[object] = []
    if key_text:
        lookup_values.extend([key_text, f"detail.{key_text}"])
    lookup_values.extend(aliases or [])
    lookup_values.extend(
        [
            label_text,
            f"detail.{label_text}",
            f"detail.row_{row_index + 1}.col_1",
        ]
    )
    lookup_values.extend(DETAIL_FIELD_LOOKUP_ALIASES.get(_normalize_header_lookup(label_text), ()))
    shortened = label_text.split("@", 1)[0].split("(", 1)[0].strip()
    if shortened and shortened != label_text and shortened.upper() == shortened:
        lookup_values.extend(
            [
                shortened,
                f"{shortened} value",
                f"detail.{shortened}",
                f"detail.{shortened} value",
            ]
        )
    return _header_slot_lookup_keys(*lookup_values)


def _header_phrase_tokens(value: object) -> tuple[str, ...]:
    """Return meaningful words used for conservative header phrase matching."""
    text = str(value).casefold()
    for delimiter in "_-.@/():,":
        text = text.replace(delimiter, " ")
    ignored = {"at", "of", "the"}
    return tuple(token for token in text.split() if token and token not in ignored)


def _header_target_match_score(
    input_key: str,
    target: _HeaderAssignmentTarget,
) -> int | None:
    """Return a deterministic match score for one header target, if applicable."""
    normalized_input = _normalize_header_lookup(input_key)
    explicit_input = str(input_key).strip().casefold()
    canonical_keys = {
        str(target.target_key).strip().casefold(),
        f"detail.{str(target.target_key).strip()}".casefold(),
    }
    has_distinct_canonical_key = (
        str(target.target_key).strip().casefold() != str(target.display_label).strip().casefold()
    )
    if has_distinct_canonical_key and explicit_input in canonical_keys:
        return 400

    normalized_aliases = {_normalize_header_lookup(alias) for alias in target.aliases}
    if normalized_input in normalized_aliases:
        return 300

    normalized_label = _normalize_header_lookup(target.display_label)
    if normalized_input == normalized_label:
        return 250

    if normalized_input in target.lookup_keys:
        return 200

    input_tokens = set(_header_phrase_tokens(input_key))
    if len(input_tokens) < 2:
        return None
    candidate_terms = (target.display_label, *target.aliases)
    for term in candidate_terms:
        candidate_tokens = set(_header_phrase_tokens(term))
        if input_tokens and input_tokens.issubset(candidate_tokens):
            return 100 + len(input_tokens)
    return None


def _resolve_header_targets(
    input_key: str,
    targets: list[_HeaderAssignmentTarget],
    targets_by_lookup: dict[str, list[_HeaderAssignmentTarget]],
) -> list[_HeaderAssignmentTarget]:
    """Resolve one input phrase to its highest-ranked deterministic targets."""
    normalized_input = _normalize_header_lookup(input_key)
    exact_matches = targets_by_lookup.get(normalized_input, [])
    scored: dict[int, tuple[_HeaderAssignmentTarget, int]] = {}
    candidates = exact_matches if exact_matches else targets
    for target in candidates:
        score = _header_target_match_score(input_key, target)
        if score is None:
            continue
        scored[id(target)] = (target, score)
    if not scored:
        return []
    highest_score = max(score for _target, score in scored.values())
    return [target for target, score in scored.values() if score == highest_score]


def _should_mirror_header_matches(
    lookup_key: str,
    matches: list[_HeaderAssignmentTarget],
) -> bool:
    """Return whether one multi-target header key should apply to all matched slots."""
    if lookup_key not in MIRRORED_HEADER_LOOKUP_KEYS:
        return False
    return {match.target_kind for match in matches}.issubset({"general_field", "detail_field"})


def _header_ambiguity_question(
    input_key: object,
    input_value: object,
    matches: list[_HeaderAssignmentTarget],
) -> tuple[str, list[str]]:
    """Build a user-facing question for one ambiguous header phrase."""
    raw_labels = [match.display_label.strip() for match in matches if match.display_label.strip()]
    label_counts: dict[str, int] = {}
    for label in raw_labels:
        label_counts[label] = label_counts.get(label, 0) + 1

    kind_counts: dict[tuple[str, str], int] = {}
    for match in matches:
        label = match.display_label.strip()
        kind = match.target_kind.replace("_", " ")
        key = (label, kind)
        kind_counts[key] = kind_counts.get(key, 0) + 1

    kind_seen: dict[tuple[str, str], int] = {}
    candidate_labels: list[str] = []
    for match in matches:
        label = match.display_label.strip()
        if not label:
            continue
        if label_counts[label] == 1:
            candidate_label = label
        else:
            kind = match.target_kind.replace("_", " ")
            key = (label, kind)
            kind_seen[key] = kind_seen.get(key, 0) + 1
            suffix = kind
            if kind_counts[key] > 1:
                suffix = f"{kind} {kind_seen[key]}"
            candidate_label = f"{label} ({suffix})"
        if candidate_label not in candidate_labels:
            candidate_labels.append(candidate_label)

    formatted_labels = " or ".join(f"`{label}`" for label in candidate_labels)
    question = (
        f"Which header field should receive value {input_value!r} for `{input_key}`? "
        f"Choose one: {formatted_labels}."
    )
    return question, candidate_labels


def _heading_target_descriptors(
    heading: dict[str, object],
    *,
    slot_prefix: str,
) -> list[_HeaderAssignmentTarget]:
    targets: list[_HeaderAssignmentTarget] = [
        _HeaderAssignmentTarget(
            target_kind="provider",
            target_key="provider_name",
            display_label="Provider Name",
            slot_path=f"{slot_prefix}.provider_name",
            lookup_keys=_header_slot_lookup_keys("provider_name", "provider"),
            current_mode="literal"
            if _coerce_header_assignment_value(heading.get("provider_name")) is not None
            else "empty",
            current_value=_coerce_header_assignment_value(heading.get("provider_name")),
        )
    ]

    general_fields = heading.get("general_fields")
    if isinstance(general_fields, list):
        for index, item in enumerate(general_fields):
            if not isinstance(item, dict):
                continue
            if "value" in item:
                slot_value: object = item.get("value")
            else:
                slot_value = {key: item[key] for key in ("source_key", "default") if key in item}
            key = str(item.get("key", "")).strip()
            label = str(item.get("label", key)).strip()
            targets.append(
                _HeaderAssignmentTarget(
                    target_kind="general_field",
                    target_key=key,
                    display_label=label or key,
                    slot_path=f"{slot_prefix}.general_fields[{index}].value",
                    lookup_keys=_general_field_lookup_keys(key, label),
                    current_mode=_heading_value_slot_mode(slot_value),
                    current_value=_header_value_text(slot_value),
                    general_field_index=index,
                )
            )

    service_titles = heading.get("service_titles")
    if isinstance(service_titles, list):
        for index, item in enumerate(service_titles):
            slot_value: object = item if isinstance(item, dict) else item
            targets.append(
                _HeaderAssignmentTarget(
                    target_kind="service_title",
                    target_key=f"service_title_{index + 1}",
                    display_label=f"Service Title {index + 1}",
                    slot_path=f"{slot_prefix}.service_titles[{index}].value",
                    lookup_keys=_header_slot_lookup_keys(
                        f"service_title_{index + 1}",
                        f"title_{index + 1}",
                    ),
                    current_mode=_heading_value_slot_mode(slot_value),
                    current_value=_header_value_text(slot_value),
                    service_title_index=index,
                )
            )

    detail = heading.get("detail")
    if not isinstance(detail, dict):
        return targets

    rows = detail.get("rows")
    if not isinstance(rows, list):
        return targets

    for row_index, row in enumerate(rows):
        if not isinstance(row, dict):
            continue

        label_cells = row.get("label_cells")
        columns = row.get("columns")
        if isinstance(label_cells, list) and isinstance(columns, list):
            for column_index, label_value in enumerate(label_cells):
                if column_index >= len(columns):
                    continue
                column = columns[column_index]
                if not isinstance(column, dict):
                    continue
                cells = column.get("cells")
                if not isinstance(cells, list) or not cells:
                    continue
                label_text = _header_value_text(label_value)
                if label_text is None:
                    continue
                field_keys = row.get("keys")
                key_text = (
                    str(field_keys[column_index]).strip()
                    if isinstance(field_keys, list)
                    and column_index < len(field_keys)
                    and str(field_keys[column_index]).strip()
                    else None
                )
                cell_value = cells[0]
                targets.append(
                    _HeaderAssignmentTarget(
                        target_kind="detail_field",
                        target_key=key_text or label_text,
                        display_label=label_text,
                        slot_path=(
                            f"{slot_prefix}.detail.rows[{row_index}].columns[{column_index}]"
                            ".cells[0]"
                        ),
                        lookup_keys=_header_slot_lookup_keys(
                            *_detail_label_lookup_keys(
                                label_text,
                                row_index=row_index,
                                key_text=key_text,
                            ),
                            f"detail.row_{row_index + 1}.col_{column_index + 1}",
                        ),
                        current_mode=_heading_value_slot_mode(cell_value),
                        current_value=_header_value_text(cell_value),
                        detail_row_index=row_index,
                        detail_column_index=column_index,
                        detail_cell_index=0,
                    )
                )
            continue

        label_text = _header_value_text(row.get("label"))
        if label_text is None:
            continue
        row_key = row.get("key")
        key_text = str(row_key).strip() if isinstance(row_key, str) and row_key.strip() else None
        row_aliases = row.get("aliases")
        aliases = row_aliases if isinstance(row_aliases, list) else None
        values = row.get("values")
        if isinstance(values, list) and values:
            cell_value = values[0]
            targets.append(
                _HeaderAssignmentTarget(
                    target_kind="detail_field",
                    target_key=key_text or label_text,
                    display_label=label_text,
                    aliases=tuple(aliases or ()),
                    slot_path=f"{slot_prefix}.detail.rows[{row_index}].values[0]",
                    lookup_keys=_detail_label_lookup_keys(
                        label_text,
                        row_index=row_index,
                        key_text=key_text,
                        aliases=aliases,
                    ),
                    current_mode=_heading_value_slot_mode(cell_value),
                    current_value=_header_value_text(cell_value),
                    detail_row_index=row_index,
                    detail_column_index=0,
                    detail_cell_index=0,
                    detail_uses_values=True,
                )
            )
            continue
        if isinstance(columns, list) and columns:
            column = columns[0]
            if not isinstance(column, dict):
                continue
            cells = column.get("cells")
            if not isinstance(cells, list) or not cells:
                continue
            cell_value = cells[0]
            targets.append(
                _HeaderAssignmentTarget(
                    target_kind="detail_field",
                    target_key=key_text or label_text,
                    display_label=label_text,
                    aliases=tuple(aliases or ()),
                    slot_path=f"{slot_prefix}.detail.rows[{row_index}].columns[0].cells[0]",
                    lookup_keys=_detail_label_lookup_keys(
                        label_text,
                        row_index=row_index,
                        key_text=key_text,
                        aliases=aliases,
                    ),
                    current_mode=_heading_value_slot_mode(cell_value),
                    current_value=_header_value_text(cell_value),
                    detail_row_index=row_index,
                    detail_column_index=0,
                    detail_cell_index=0,
                )
            )
    return targets


def _apply_header_target_value(
    heading: dict[str, object],
    target: _HeaderAssignmentTarget,
    value: str,
) -> None:
    if target.target_kind == "provider":
        heading["provider_name"] = value
        return

    if target.target_kind == "general_field":
        fields = heading.get("general_fields")
        assert isinstance(fields, list)
        assert target.general_field_index is not None
        item = fields[target.general_field_index]
        assert isinstance(item, dict)
        item["value"] = value
        item.pop("source_key", None)
        item.pop("default", None)
        return

    if target.target_kind == "service_title":
        titles = heading.get("service_titles")
        assert isinstance(titles, list)
        assert target.service_title_index is not None
        item = titles[target.service_title_index]
        if isinstance(item, dict):
            item["value"] = value
        else:
            titles[target.service_title_index] = {"value": value}
        return

    if target.target_kind != "detail_field":
        raise RuntimeError(f"Unsupported heading target kind {target.target_kind!r}.")

    detail = heading.get("detail")
    assert isinstance(detail, dict)
    rows = detail.get("rows")
    assert isinstance(rows, list)
    assert target.detail_row_index is not None
    row = rows[target.detail_row_index]
    assert isinstance(row, dict)
    assert target.detail_column_index is not None
    if target.detail_uses_values:
        values = row.get("values")
        assert isinstance(values, list)
        values[target.detail_column_index] = value
        return

    columns = row.get("columns")
    assert isinstance(columns, list)
    column = columns[target.detail_column_index]
    assert isinstance(column, dict)
    cells = column.get("cells")
    assert isinstance(cells, list)
    assert target.detail_cell_index is not None
    measured_value_parts = None
    if target.detail_cell_index == 0 and len(cells) >= 3:
        middle_cell = cells[1]
        middle_text = (
            _coerce_header_assignment_value(middle_cell.get("value"))
            if isinstance(middle_cell, dict)
            else _coerce_header_assignment_value(middle_cell)
        )
        if middle_text == "@":
            left_text, separator, right_text = value.partition("@")
            if separator and left_text.strip() and right_text.strip():
                measured_value_parts = (left_text.strip(), right_text.strip())
    if measured_value_parts is not None:
        cells[0] = measured_value_parts[0]
        cells[2] = measured_value_parts[1]
        return
    cells[target.detail_cell_index] = value


def _predicted_heading_patch(
    current_heading: dict[str, object],
    updated_heading: dict[str, object],
) -> dict[str, object]:
    patch: dict[str, object] = {}
    for key in (
        "enabled",
        "provider_name",
        "general_fields",
        "service_titles",
        "detail",
        "tail_enabled",
    ):
        if current_heading.get(key) != updated_heading.get(key):
            patch[key] = deepcopy(updated_heading.get(key))
    return patch


def _parseable_key_value_lines(
    source_text: str,
) -> list[tuple[int, str, str]]:
    lines: list[tuple[int, str, str]] = []
    for line_number, raw_line in enumerate(source_text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        lines.append((line_number, raw_line, stripped))
    return lines


def _parse_separator_key_value_lines(
    source_text: str,
    *,
    separator: str,
    format_name: str,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    pairs: list[dict[str, object]] = []
    unparsed_lines: list[dict[str, object]] = []
    for line_number, raw_line, _stripped in _parseable_key_value_lines(source_text):
        if separator not in raw_line:
            unparsed_lines.append(
                {
                    "line_number": line_number,
                    "text": raw_line,
                    "reason": f"Expected `{format_name}` key-value syntax.",
                }
            )
            continue
        key_text, value_text = raw_line.split(separator, 1)
        key = key_text.strip()
        if not key:
            unparsed_lines.append(
                {
                    "line_number": line_number,
                    "text": raw_line,
                    "reason": "Key text cannot be empty.",
                }
            )
            continue
        pairs.append(
            {
                "key": key,
                "value": value_text.strip(),
                "line_number": line_number,
            }
        )
    return pairs, unparsed_lines


def _parse_table_key_value_lines(
    source_text: str,
    *,
    delimiter: str,
    format_name: str,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    pairs: list[dict[str, object]] = []
    unparsed_lines: list[dict[str, object]] = []
    for line_number, raw_line, _stripped in _parseable_key_value_lines(source_text):
        try:
            row = next(csv.reader([raw_line], delimiter=delimiter))
        except csv.Error as exc:
            unparsed_lines.append(
                {
                    "line_number": line_number,
                    "text": raw_line,
                    "reason": f"{format_name.upper()} parse error: {exc}",
                }
            )
            continue
        if len(row) != 2:
            unparsed_lines.append(
                {
                    "line_number": line_number,
                    "text": raw_line,
                    "reason": f"Expected exactly two {format_name.upper()} columns.",
                }
            )
            continue
        key = row[0].strip()
        if not key:
            unparsed_lines.append(
                {
                    "line_number": line_number,
                    "text": raw_line,
                    "reason": "Key text cannot be empty.",
                }
            )
            continue
        pairs.append(
            {
                "key": key,
                "value": row[1].strip(),
                "line_number": line_number,
            }
        )
    return pairs, unparsed_lines


def _parse_key_value_text_with_format(
    source_text: str,
    *,
    format_name: str,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    if format_name == "colon":
        return _parse_separator_key_value_lines(
            source_text,
            separator=":",
            format_name=format_name,
        )
    if format_name == "equals":
        return _parse_separator_key_value_lines(
            source_text,
            separator="=",
            format_name=format_name,
        )
    if format_name == "tsv":
        return _parse_table_key_value_lines(
            source_text,
            delimiter="\t",
            format_name=format_name,
        )
    if format_name == "csv":
        return _parse_table_key_value_lines(
            source_text,
            delimiter=",",
            format_name=format_name,
        )
    raise ValueError(f"Unsupported key-value format {format_name!r}.")


def _report_value_slot(
    data: object,
    *,
    slot_path: str | None,
) -> dict[str, object]:
    value_mapping: dict[str, object] = {}
    if isinstance(data, dict):
        value = data.get("value")
        source_key = data.get("source_key")
        default = data.get("default")
        if value not in (None, ""):
            value_mapping["value"] = str(value)
        if source_key not in (None, ""):
            value_mapping["source_key"] = str(source_key)
        if default not in (None, ""):
            value_mapping["default"] = str(default)
    elif data not in (None, ""):
        value_mapping["value"] = str(data)

    has_value = "value" in value_mapping
    has_source_key = "source_key" in value_mapping
    if has_value and has_source_key:
        mode = "mixed"
    elif has_source_key:
        mode = "dataset"
    elif has_value:
        mode = "literal"
    elif "default" in value_mapping:
        mode = "default_only"
    else:
        mode = "empty"

    return {
        "slot_path": slot_path,
        "mode": mode,
        **value_mapping,
    }


def _heading_provider_slots(
    heading: dict[str, object],
    *,
    slot_prefix: str,
) -> list[dict[str, object]]:
    return [
        {
            "key": "provider_name",
            "slot_path": f"{slot_prefix}.provider_name",
            "current_value": heading.get("provider_name"),
        }
    ]


def _heading_general_field_slots(
    heading: dict[str, object],
    *,
    slot_prefix: str,
    target_kind: str,
) -> list[dict[str, object]]:
    fields = heading.get("general_fields")
    slots: list[dict[str, object]] = []
    if isinstance(fields, list):
        for index, item in enumerate(fields):
            if not isinstance(item, dict):
                continue
            value_data: object
            if "value" in item:
                value_data = item.get("value")
            else:
                value_data = {key: item[key] for key in ("source_key", "default") if key in item}
            slots.append(
                {
                    "index": index,
                    "key": str(item.get("key", "")),
                    "label": str(item.get("label", "")),
                    "value_slot": _report_value_slot(
                        value_data,
                        slot_path=f"{slot_prefix}.general_fields[{index}].value",
                    ),
                }
            )
        return slots

    if target_kind == "catalog":
        for index, key in enumerate(_heading_field_catalog()["general_field_keys"]):
            slots.append(
                {
                    "index": index,
                    "key": key,
                    "label": str(key).replace("_", " ").title(),
                    "value_slot": _report_value_slot(
                        None,
                        slot_path=None,
                    ),
                }
            )
    return slots


def _heading_service_title_slots(
    heading: dict[str, object],
    *,
    slot_prefix: str,
    target_kind: str,
) -> list[dict[str, object]]:
    titles = heading.get("service_titles")
    slots: list[dict[str, object]] = []
    if isinstance(titles, list):
        for index, item in enumerate(titles):
            metadata: dict[str, object] = {
                "index": index,
                "value_slot": _report_value_slot(
                    item,
                    slot_path=f"{slot_prefix}.service_titles[{index}].value",
                ),
            }
            if isinstance(item, dict):
                for key in ("font_size", "auto_adjust", "bold", "italic", "alignment"):
                    if key in item:
                        metadata[key] = deepcopy(item[key])
            slots.append(metadata)
        return slots

    if target_kind == "catalog":
        slots.append(
            {
                "index": 0,
                "value_slot": _report_value_slot(None, slot_path=None),
                "auto_adjust": True,
                "bold": False,
                "italic": False,
                "alignment": "left",
            }
        )
    return slots


def _detail_row_slot(row: object, *, row_index: int, slot_prefix: str) -> dict[str, object]:
    if not isinstance(row, dict):
        return {
            "row_index": row_index,
            "label_slots": [],
            "column_slots": [],
        }

    label_slots: list[dict[str, object]] = []
    label_cells = row.get("label_cells")
    if isinstance(label_cells, list):
        for index, item in enumerate(label_cells):
            label_slots.append(
                _report_value_slot(
                    item,
                    slot_path=f"{slot_prefix}.rows[{row_index}].label_cells[{index}]",
                )
            )
    elif "label" in row:
        label_slots.append(
            _report_value_slot(
                row.get("label"),
                slot_path=f"{slot_prefix}.rows[{row_index}].label",
            )
        )

    column_slots: list[list[dict[str, object]]] = []
    columns = row.get("columns")
    if isinstance(columns, list):
        for column_index, column in enumerate(columns):
            if not isinstance(column, dict):
                continue
            cells = column.get("cells")
            if not isinstance(cells, list):
                continue
            column_slots.append(
                [
                    _report_value_slot(
                        cell,
                        slot_path=(
                            f"{slot_prefix}.rows[{row_index}].columns[{column_index}].cells"
                            f"[{cell_index}]"
                        ),
                    )
                    for cell_index, cell in enumerate(cells)
                ]
            )
    else:
        values = row.get("values")
        if isinstance(values, list):
            for column_index, value in enumerate(values):
                column_slots.append(
                    [
                        _report_value_slot(
                            value,
                            slot_path=f"{slot_prefix}.rows[{row_index}].values[{column_index}]",
                        )
                    ]
                )

    result = {
        "row_index": row_index,
        "label_slots": label_slots,
        "column_slots": column_slots,
    }
    if isinstance(row.get("key"), str) and row["key"].strip():
        result["key"] = row["key"].strip()
    if isinstance(row.get("aliases"), list):
        result["aliases"] = deepcopy(row["aliases"])
    if isinstance(row.get("keys"), list):
        result["keys"] = deepcopy(row["keys"])
    return result


def _heading_detail_slots(heading: dict[str, object], *, slot_prefix: str) -> dict[str, object]:
    detail = heading.get("detail")
    if not isinstance(detail, dict):
        return {
            "enabled": False,
            "detail_kinds": _enum_values(ReportDetailKind),
            "rows": [],
        }

    rows = detail.get("rows")
    row_slots = []
    if isinstance(rows, list):
        row_slots = [
            _detail_row_slot(item, row_index=index, slot_prefix=f"{slot_prefix}.detail")
            for index, item in enumerate(rows)
        ]
    return {
        "enabled": True,
        "kind": detail.get("kind"),
        "title": detail.get("title"),
        "column_titles": deepcopy(list(detail.get("column_titles", [])))
        if isinstance(detail.get("column_titles"), list)
        else [],
        "row_count": len(row_slots),
        "rows": row_slots,
        "detail_kinds": _enum_values(ReportDetailKind),
    }


def _remarks_capabilities(layout: dict[str, object]) -> dict[str, object]:
    remarks = layout.get("remarks")
    remark_blocks = remarks if isinstance(remarks, list) else []
    return {
        "supports_title": True,
        "supports_lines": True,
        "supports_alignment": True,
        "alignment_values": ["left", "center", "right"],
        "entry_fields": ["title", "lines", "alignment"],
        "existing_block_count": len(remark_blocks),
    }


def _heading_slot_resource_uris() -> list[str]:
    return [
        "wellplot://authoring/catalog/header-archetypes.json",
        "wellplot://authoring/catalog/header-fields.json",
        "wellplot://authoring/catalog/header-key-aliases.json",
        "wellplot://authoring/schema/patch.json",
    ]


def _header_archetypes_catalog() -> list[dict[str, object]]:
    return deepcopy(header_archetype_catalog())


def _track_archetypes_catalog() -> list[dict[str, object]]:
    return track_archetype_catalog()


def _style_presets_catalog() -> list[dict[str, object]]:
    return style_preset_catalog()


def _style_preset_families() -> list[str]:
    families: list[str] = []
    for preset in _style_presets_catalog():
        family = str(preset.get("family", "")).strip()
        if family and family not in families:
            families.append(family)
    return families


def schema_resource() -> ResourceContent:
    """Return the JSON schema resource payload."""
    payload = json.dumps(get_logfile_json_schema(), indent=2, sort_keys=True)
    return ResourceContent(text=payload, mime_type="application/json")


def production_example_manifest() -> dict[str, object]:
    """Return the curated production example manifest."""
    examples: list[dict[str, object]] = []
    for example_id in PRODUCTION_EXAMPLE_IDS:
        examples.append(
            {
                "id": example_id,
                "title": _production_readme_title(example_id),
                "files": list(PRODUCTION_EXAMPLE_FILES),
            }
        )
    return {"examples": examples}


def production_example_manifest_resource() -> ResourceContent:
    """Return the curated production example manifest as JSON text."""
    payload = json.dumps(production_example_manifest(), indent=2, sort_keys=True)
    return ResourceContent(text=payload, mime_type="application/json")


def production_example_resource(example_id: str, filename: str) -> ResourceContent:
    """Return one packaged production example resource and its MIME type."""
    return ResourceContent(
        text=read_production_example_text(example_id, filename),
        mime_type=RESOURCE_MIME_TYPES[filename],
    )


def authoring_patch_schema_resource() -> ResourceContent:
    """Return the draft-authoring patch contract as JSON text."""
    payload = json.dumps(_authoring_patch_schema(), indent=2, sort_keys=True)
    return ResourceContent(text=payload, mime_type="application/json")


def authoring_canonical_schema_resource() -> ResourceContent:
    """Return the generated canonical authoring object contract as JSON text."""
    payload = json.dumps(authoring_json_schema(), indent=2, sort_keys=True)
    return ResourceContent(text=payload, mime_type="application/json")


def authoring_operations_schema_resource() -> ResourceContent:
    """Return generated typed authoring-operation schemas as JSON text."""
    payload = json.dumps(authoring_operation_json_schema(), indent=2, sort_keys=True)
    return ResourceContent(text=payload, mime_type="application/json")


def authoring_hierarchy_resource() -> ResourceContent:
    """Return generated hierarchy and operation metadata as JSON text."""
    payload = json.dumps(authoring_hierarchy_catalog(), indent=2, sort_keys=True)
    return ResourceContent(text=payload, mime_type="application/json")


def inspect_authoring_hierarchy(
    object_kind: str | None = None,
) -> AuthoringHierarchyInspectionResult:
    """Inspect the generated hierarchy for all nodes or one object kind."""
    catalog = authoring_hierarchy_catalog(object_kind=object_kind)
    return AuthoringHierarchyInspectionResult(
        object_kind=catalog["object_kind"],
        root_object_kind=str(catalog["root_object_kind"]),
        schema_version=int(catalog["schema_version"]),
        nodes=list(catalog["nodes"]),
        precedence=list(catalog["precedence"]),
    )


def authoring_track_kinds_resource() -> ResourceContent:
    """Return supported draft-authoring track kinds as JSON text."""
    payload = json.dumps({"track_kinds": _enum_values(TrackKind)}, indent=2, sort_keys=True)
    return ResourceContent(text=payload, mime_type="application/json")


def authoring_fill_kinds_resource() -> ResourceContent:
    """Return supported curve-fill kinds as JSON text."""
    payload = json.dumps(
        {
            "curve_fill_kinds": _enum_values(CurveFillKind),
            "scale_kinds": _enum_values(ScaleKind),
        },
        indent=2,
        sort_keys=True,
    )
    return ResourceContent(text=payload, mime_type="application/json")


def authoring_track_archetypes_resource() -> ResourceContent:
    """Return curated draft-authoring track archetypes as JSON text."""
    payload = json.dumps(
        {"track_archetypes": _track_archetypes_catalog()},
        indent=2,
        sort_keys=True,
    )
    return ResourceContent(text=payload, mime_type="application/json")


def authoring_header_archetypes_resource() -> ResourceContent:
    """Return curated deterministic header archetypes as JSON text."""
    payload = json.dumps(
        {"header_archetypes": _header_archetypes_catalog()},
        indent=2,
        sort_keys=True,
    )
    return ResourceContent(text=payload, mime_type="application/json")


def authoring_packet_blueprints_resource() -> ResourceContent:
    """Return curated packet blueprints as JSON text."""
    payload = json.dumps(
        {"packet_blueprints": packet_blueprint_catalog()},
        indent=2,
        sort_keys=True,
    )
    return ResourceContent(text=payload, mime_type="application/json")


def authoring_header_fields_resource() -> ResourceContent:
    """Return heading and remarks field guidance as JSON text."""
    payload = json.dumps(_heading_field_catalog(), indent=2, sort_keys=True)
    return ResourceContent(text=payload, mime_type="application/json")


def authoring_style_presets_resource() -> ResourceContent:
    """Return curated draft-authoring style presets as JSON text."""
    payload = json.dumps(
        {
            "available_families": _style_preset_families(),
            "style_presets": _style_presets_catalog(),
        },
        indent=2,
        sort_keys=True,
    )
    return ResourceContent(text=payload, mime_type="application/json")


def authoring_header_key_aliases_resource() -> ResourceContent:
    """Return deterministic header-slot lookup guidance as JSON text."""
    payload = json.dumps(_header_key_alias_catalog(), indent=2, sort_keys=True)
    return ResourceContent(text=payload, mime_type="application/json")


def authoring_channel_aliases_resource() -> ResourceContent:
    """Return curated channel-alias guidance as JSON text."""
    payload = json.dumps(
        {"channel_aliases": _channel_alias_catalog()},
        indent=2,
        sort_keys=True,
    )
    return ResourceContent(text=payload, mime_type="application/json")


def validate_logfile(
    logfile_path: str,
    *,
    level: str | None = "render",
    root: str | Path | None = None,
) -> LogfileValidationResult:
    """Validate one logfile path at the requested tier under the server root."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    validation_level = _normalize_validation_level("render" if level is None else level)
    try:
        spec = load_logfile(resolved_logfile, allowed_root=server_root)
    except (TemplateValidationError, yaml.YAMLError) as exc:
        return LogfileValidationResult(
            valid=False,
            message=str(exc),
            name="",
            render_backend="",
            section_ids=[],
            validation_level=validation_level,
        )
    section_ids = _section_ids_from_spec(spec)
    try:
        _validate_logfile_spec(
            spec,
            validation_level=validation_level,
            base_dir=resolved_logfile.parent,
            allowed_root=server_root,
        )
    except (
        DependencyUnavailableError,
        FileNotFoundError,
        OSError,
        TemplateValidationError,
        yaml.YAMLError,
    ) as exc:
        return LogfileValidationResult(
            valid=False,
            message=str(exc),
            name=spec.name,
            render_backend=spec.render_backend,
            section_ids=section_ids,
            validation_level=validation_level,
        )
    return LogfileValidationResult(
        valid=True,
        message=f"Valid logfile at {validation_level} validation level.",
        name=spec.name,
        render_backend=spec.render_backend,
        section_ids=section_ids,
        validation_level=validation_level,
    )


def validate_logfile_text(
    yaml_text: str,
    *,
    base_dir: str | Path | None = None,
    level: str | None = "render",
    root: str | Path | None = None,
) -> LogfileValidationResult:
    """Validate unsaved logfile YAML text at the requested tier under the server root."""
    server_root = resolve_server_root(root)
    resolved_base_dir = _resolve_base_dir(base_dir, root=server_root)
    validation_level = _normalize_validation_level("render" if level is None else level)
    try:
        spec = load_logfile_text(
            yaml_text,
            base_dir=resolved_base_dir,
            allowed_root=server_root,
        )
    except (TemplateValidationError, yaml.YAMLError) as exc:
        return LogfileValidationResult(
            valid=False,
            message=str(exc),
            name="",
            render_backend="",
            section_ids=[],
            validation_level=validation_level,
        )
    section_ids = _section_ids_from_spec(spec)
    try:
        _validate_logfile_spec(
            spec,
            validation_level=validation_level,
            base_dir=resolved_base_dir,
            allowed_root=server_root,
        )
    except (
        DependencyUnavailableError,
        FileNotFoundError,
        OSError,
        TemplateValidationError,
        yaml.YAMLError,
    ) as exc:
        return LogfileValidationResult(
            valid=False,
            message=str(exc),
            name=spec.name,
            render_backend=spec.render_backend,
            section_ids=section_ids,
            validation_level=validation_level,
        )
    return LogfileValidationResult(
        valid=True,
        message=f"Valid logfile at {validation_level} validation level.",
        name=spec.name,
        render_backend=spec.render_backend,
        section_ids=section_ids,
        validation_level=validation_level,
    )


def inspect_logfile(
    logfile_path: str,
    *,
    root: str | Path | None = None,
) -> LogfileInspectionResult:
    """Inspect one logfile path and return structured report metadata."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    prepared = prepare_logfile_render(resolved_logfile, allowed_root=server_root)
    spec = prepared.spec
    resolved_sources = resolve_section_data_sources_for_logfile(
        spec,
        base_dir=resolved_logfile.parent,
        allowed_root=server_root,
    )
    layout = dict(spec.document.get("layout", {}))
    sections = list(layout.get("log_sections", []))
    default_depth_range = _document_default_depth_range(spec)
    section_summaries: list[LogfileSectionSummary] = []
    for section in sections:
        section_id = str(section.get("id", ""))
        tracks = list(section.get("tracks", []))
        source_path, source_format = resolved_sources[section_id]
        section_summaries.append(
            LogfileSectionSummary(
                id=section_id,
                title=str(section.get("title", "")),
                source_path=str(source_path),
                source_format=source_format,
                depth_range=_section_depth_range(
                    section,
                    default_depth_range=default_depth_range,
                ),
                track_ids=[str(track.get("id", "")) for track in tracks],
                track_kinds=[str(track.get("kind", "")) for track in tracks],
            )
        )

    return LogfileInspectionResult(
        name=spec.name,
        render_backend=spec.render_backend,
        configured_output_path=spec.render_output_path,
        page_settings=deepcopy(dict(spec.document.get("page", {}))),
        depth_settings=deepcopy(dict(spec.document.get("depth", {}))),
        has_heading=bool(layout.get("heading")),
        has_remarks=bool(layout.get("remarks")),
        has_tail=_layout_has_tail(layout),
        section_ids=[summary.id for summary in section_summaries],
        sections=section_summaries,
    )


def inspect_authoring_objects(
    logfile_path: str,
    *,
    object_kind: str,
    section_id: str | None = None,
    track_id: str | None = None,
    root: str | Path | None = None,
) -> AuthoringObjectInspectionResult:
    """Inspect typed authoring objects without exposing legacy YAML internals."""
    allowed_kinds = {
        "page",
        "depth",
        "header_slot",
        "service_title",
        "section",
        "track",
        "curve_binding",
        "raster_binding",
        "annotation",
        "fill",
        "remark",
    }
    normalized_kind = str(object_kind).strip().lower()
    if normalized_kind not in allowed_kinds:
        raise TemplateValidationError(
            f"Unsupported authoring object kind {object_kind!r}. "
            f"Allowed kinds: {sorted(allowed_kinds)}."
        )

    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    _, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    authoring = AuthoringService.from_mapping(mapping)
    refs = authoring.list(
        normalized_kind,  # type: ignore[arg-type]
        section_id=section_id,
        track_id=track_id,
    )
    objects: list[dict[str, object]] = []
    for ref in refs:
        target = AuthoringTarget(
            object_kind=ref.object_kind,
            object_id=ref.object_id,
            section_id=ref.section_id,
            track_id=ref.track_id,
        )
        item = authoring.get(target)
        objects.append(
            {
                "ref": ref.model_dump(mode="json"),
                "object": item.model_dump(mode="json", exclude={"extensions"}),
            }
        )
    return AuthoringObjectInspectionResult(
        logfile_path=str(resolved_logfile),
        object_kind=normalized_kind,
        section_id=section_id,
        track_id=track_id,
        count=len(objects),
        objects=objects,
    )


def inspect_data_source(
    source_path: str,
    *,
    source_format: str = "auto",
    root: str | Path | None = None,
) -> DataSourceInspectionResult:
    """Inspect one raw LAS/DLIS source before draft authoring begins."""
    server_root = resolve_server_root(root)
    dataset, resolved_source, detected_format = _load_dataset_from_source_path(
        source_path,
        source_format=source_format,
        root=server_root,
    )
    channel_summaries = [_channel_summary(channel) for channel in dataset.channels.values()]
    return DataSourceInspectionResult(
        source_path=str(resolved_source),
        source_format_detected=detected_format,
        dataset_name=dataset.name,
        index=_dataset_index_summary(dataset),
        channel_count=len(channel_summaries),
        channels=channel_summaries,
        metadata_keys=sorted(str(key) for key in dataset.well_metadata),
        well_metadata=deepcopy(dataset.well_metadata),
        provenance=deepcopy(dataset.provenance),
        warnings=[],
    )


def check_channel_availability(
    requested_channels: list[str],
    *,
    source_path: str | None = None,
    logfile_path: str | None = None,
    section_id: str | None = None,
    source_format: str = "auto",
    root: str | Path | None = None,
) -> ChannelAvailabilityResult:
    """Resolve requested channel names or aliases against one source or logfile section."""
    if not requested_channels:
        raise ValueError("requested_channels must contain at least one channel name.")
    if (source_path is None) == (logfile_path is None):
        raise ValueError("Provide exactly one of source_path or logfile_path.")
    if source_path is not None and section_id is not None:
        raise ValueError("section_id is only supported when checking logfile_path targets.")

    server_root = resolve_server_root(root)
    warnings: list[str] = []
    if source_path is not None:
        dataset, resolved_source, detected_format = _load_dataset_from_source_path(
            source_path,
            source_format=source_format,
            root=server_root,
        )
        target_kind = "source"
        resolved_logfile_path: str | None = None
        resolved_section_id: str | None = None
    else:
        (
            dataset,
            resolved_source,
            detected_format,
            resolved_logfile,
            resolved_section_id,
            target_warnings,
        ) = _logfile_channel_target(
            logfile_path,
            section_id=section_id,
            root=server_root,
        )
        warnings.extend(target_warnings)
        target_kind = "logfile"
        resolved_logfile_path = str(resolved_logfile)

    available_channels = list(dataset.channels)
    available_by_token: dict[str, list[str]] = {}
    for channel in available_channels:
        available_by_token.setdefault(_normalize_channel_token(channel), []).append(channel)

    found_channels: list[str] = []
    missing_channels: list[str] = []
    alias_matches: list[dict[str, object]] = []
    ambiguous_matches: list[dict[str, object]] = []
    resolutions: list[RequestedChannelResolution] = []

    for requested_channel in requested_channels:
        exact_matches = list(
            available_by_token.get(_normalize_channel_token(requested_channel), [])
        )
        if len(exact_matches) == 1:
            matched_channel = exact_matches[0]
            if matched_channel not in found_channels:
                found_channels.append(matched_channel)
            resolutions.append(
                RequestedChannelResolution(
                    requested_channel=requested_channel,
                    status="exact",
                    matched_channels=exact_matches,
                    canonical_alias_id=None,
                    matched_alias=None,
                    suggested_channels=[],
                )
            )
            continue

        alias_entry = _matching_channel_alias_entry(requested_channel)
        if alias_entry is not None:
            alias_mnemonics = {
                _normalize_channel_token(str(value))
                for value in alias_entry.get("mnemonics", [])
                if str(value).strip()
            }
            alias_channel_matches = [
                channel
                for channel in available_channels
                if _normalize_channel_token(channel) in alias_mnemonics
            ]
            if len(alias_channel_matches) == 1:
                matched_channel = alias_channel_matches[0]
                if matched_channel not in found_channels:
                    found_channels.append(matched_channel)
                alias_matches.append(
                    {
                        "requested_channel": requested_channel,
                        "canonical_alias_id": alias_entry["id"],
                        "matched_channels": alias_channel_matches,
                    }
                )
                resolutions.append(
                    RequestedChannelResolution(
                        requested_channel=requested_channel,
                        status="alias",
                        matched_channels=alias_channel_matches,
                        canonical_alias_id=str(alias_entry["id"]),
                        matched_alias=str(alias_entry["label"]),
                        suggested_channels=[],
                    )
                )
                continue
            if len(alias_channel_matches) > 1:
                ambiguous_matches.append(
                    {
                        "requested_channel": requested_channel,
                        "canonical_alias_id": alias_entry["id"],
                        "matched_channels": alias_channel_matches,
                    }
                )
                warnings.append(
                    f"Requested channel {requested_channel!r} matched multiple available "
                    f"channels {alias_channel_matches}."
                )
                resolutions.append(
                    RequestedChannelResolution(
                        requested_channel=requested_channel,
                        status="ambiguous",
                        matched_channels=alias_channel_matches,
                        canonical_alias_id=str(alias_entry["id"]),
                        matched_alias=str(alias_entry["label"]),
                        suggested_channels=[],
                    )
                )
                continue

        suggestions = _channel_suggestions(requested_channel, available_channels)
        missing_channels.append(requested_channel)
        if suggestions:
            warnings.append(
                f"Requested channel {requested_channel!r} was not found. "
                f"Suggested channels: {suggestions}."
            )
        else:
            warnings.append(f"Requested channel {requested_channel!r} was not found.")
        resolutions.append(
            RequestedChannelResolution(
                requested_channel=requested_channel,
                status="missing",
                matched_channels=[],
                canonical_alias_id=None if alias_entry is None else str(alias_entry["id"]),
                matched_alias=None if alias_entry is None else str(alias_entry["label"]),
                suggested_channels=suggestions,
            )
        )

    return ChannelAvailabilityResult(
        target_kind=target_kind,
        source_path=str(resolved_source),
        source_format_detected=detected_format,
        logfile_path=resolved_logfile_path,
        section_id=resolved_section_id,
        requested_channels=list(requested_channels),
        available_channels=available_channels,
        found_channels=found_channels,
        missing_channels=missing_channels,
        alias_matches=alias_matches,
        ambiguous_matches=ambiguous_matches,
        resolutions=resolutions,
        warnings=warnings,
    )


def preview_logfile_png(
    logfile_path: str,
    *,
    page_index: int = 0,
    dpi: int = 144,
    section_id: str | None = None,
    track_ids: list[str] | None = None,
    depth_range: tuple[float, float] | None = None,
    depth_range_unit: str | None = None,
    include_report_pages: bool = True,
    root: str | Path | None = None,
) -> bytes:
    """Render one logfile preview as in-memory PNG bytes."""
    _validate_preview_parameters(
        page_index=page_index,
        dpi=dpi,
        section_id=section_id,
        track_ids=track_ids,
        depth_range=depth_range,
    )
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    prepared = prepare_logfile_render(resolved_logfile, allowed_root=server_root)
    if section_id is not None:
        _ensure_known_section(prepared.spec, section_id)
    if track_ids is not None:
        _ensure_known_track_ids(prepared.spec, section_id, track_ids)
    report = _preview_report(prepared)
    _force_agg_preview_backend()
    section_ids = None if section_id is None else [section_id]
    track_ids_by_section = None
    if track_ids is not None:
        track_ids_by_section = {section_id: track_ids}
    return render_png_bytes(
        report,
        page_index=page_index,
        dpi=dpi,
        section_ids=section_ids,
        track_ids_by_section=track_ids_by_section,
        depth_range=depth_range,
        depth_range_unit=depth_range_unit,
        include_report_pages=include_report_pages,
    )


def preview_section_png(
    logfile_path: str,
    *,
    section_id: str,
    page_index: int = 0,
    dpi: int = 144,
    root: str | Path | None = None,
) -> bytes:
    """Render one section preview as in-memory PNG bytes."""
    _validate_preview_parameters(
        page_index=page_index,
        dpi=dpi,
        section_id=section_id,
        track_ids=None,
        depth_range=None,
    )
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    prepared = prepare_logfile_render(resolved_logfile, allowed_root=server_root)
    _ensure_known_section(prepared.spec, section_id)
    report = _preview_report(prepared)
    _force_agg_preview_backend()
    return render_section_png(
        report,
        section_id=section_id,
        page_index=page_index,
        dpi=dpi,
    )


def preview_track_png(
    logfile_path: str,
    *,
    section_id: str,
    track_ids: list[str],
    page_index: int = 0,
    dpi: int = 144,
    depth_range: tuple[float, float] | None = None,
    depth_range_unit: str | None = None,
    root: str | Path | None = None,
) -> bytes:
    """Render selected tracks from one section as in-memory PNG bytes."""
    _validate_preview_parameters(
        page_index=page_index,
        dpi=dpi,
        section_id=section_id,
        track_ids=track_ids,
        depth_range=depth_range,
    )
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    prepared = prepare_logfile_render(resolved_logfile, allowed_root=server_root)
    _ensure_known_track_ids(prepared.spec, section_id, track_ids)
    report = _preview_report(prepared)
    _force_agg_preview_backend()
    return render_track_png(
        report,
        section_id=section_id,
        track_ids=track_ids,
        page_index=page_index,
        dpi=dpi,
        depth_range=depth_range,
        depth_range_unit=depth_range_unit,
    )


def preview_window_png(
    logfile_path: str,
    *,
    depth_range: tuple[float, float],
    depth_range_unit: str | None = None,
    page_index: int = 0,
    dpi: int = 144,
    section_ids: list[str] | None = None,
    root: str | Path | None = None,
) -> bytes:
    """Render a depth-windowed preview as in-memory PNG bytes."""
    _validate_preview_parameters(
        page_index=page_index,
        dpi=dpi,
        section_id=None,
        track_ids=None,
        depth_range=depth_range,
    )
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    prepared = prepare_logfile_render(resolved_logfile, allowed_root=server_root)
    if section_ids is not None:
        _ensure_known_section_ids(prepared.spec, section_ids)
    report = _preview_report(prepared)
    _force_agg_preview_backend()
    return render_window_png(
        report,
        depth_range=depth_range,
        depth_range_unit=depth_range_unit,
        page_index=page_index,
        dpi=dpi,
        section_ids=section_ids,
    )


def render_logfile_to_file(
    logfile_path: str,
    output_path: str,
    *,
    overwrite: bool = False,
    root: str | Path | None = None,
) -> RenderToFileResult:
    """Render one logfile to an explicit output path under the server root."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    resolved_output = _resolve_user_path(output_path, root=server_root, context="output_path")
    if resolved_output.exists() and not overwrite:
        raise FileExistsError(f"Output path already exists: {resolved_output}")
    prepared = prepare_logfile_render(resolved_logfile, allowed_root=server_root)
    result = render_prepared_logfile(prepared, output_path=resolved_output)
    output_text = "" if result.output_path is None else str(result.output_path)
    return RenderToFileResult(
        backend=result.backend,
        page_count=result.page_count,
        output_path=output_text,
    )


def _rebase_relative_path(
    path_value: str,
    *,
    from_base_dir: Path,
    to_base_dir: Path,
) -> str:
    original_path = Path(path_value).expanduser()
    if original_path.is_absolute():
        return str(original_path.resolve())
    resolved_path = (from_base_dir / original_path).resolve()
    return Path(os.path.relpath(resolved_path, start=to_base_dir)).as_posix()


def _rebase_report_paths(
    mapping: dict[str, object],
    *,
    from_base_dir: Path,
    to_base_dir: Path,
) -> dict[str, object]:
    render = mapping.get("render")
    if isinstance(render, dict):
        output_path = render.get("output_path")
        if isinstance(output_path, str) and output_path.strip():
            render["output_path"] = _rebase_relative_path(
                output_path,
                from_base_dir=from_base_dir,
                to_base_dir=to_base_dir,
            )

    data = mapping.get("data")
    if isinstance(data, dict):
        source_path = data.get("source_path")
        if isinstance(source_path, str) and source_path.strip():
            data["source_path"] = _rebase_relative_path(
                source_path,
                from_base_dir=from_base_dir,
                to_base_dir=to_base_dir,
            )

    document = mapping.get("document")
    if not isinstance(document, dict):
        return mapping
    layout = document.get("layout")
    if not isinstance(layout, dict):
        return mapping
    sections = layout.get("log_sections")
    if not isinstance(sections, list):
        return mapping
    for section in sections:
        if not isinstance(section, dict):
            continue
        section_data = section.get("data")
        if not isinstance(section_data, dict):
            continue
        source_path = section_data.get("source_path")
        if isinstance(source_path, str) and source_path.strip():
            section_data["source_path"] = _rebase_relative_path(
                source_path,
                from_base_dir=from_base_dir,
                to_base_dir=to_base_dir,
            )
    return mapping


def export_example_bundle(
    example_id: str,
    output_dir: str,
    *,
    overwrite: bool = False,
    root: str | Path | None = None,
) -> ExampleBundleExportResult:
    """Export one packaged example bundle into a writable server-root directory."""
    server_root = resolve_server_root(root)
    resolved_output_dir = _resolve_user_path(output_dir, root=server_root, context="output_dir")
    if resolved_output_dir.exists() and not resolved_output_dir.is_dir():
        raise NotADirectoryError(f"Output directory path is not a directory: {resolved_output_dir}")

    targets = [resolved_output_dir / filename for filename in PRODUCTION_EXAMPLE_FILES]
    if not overwrite:
        for target in targets:
            if target.exists():
                raise FileExistsError(f"Example bundle target already exists: {target}")

    resolved_output_dir.mkdir(parents=True, exist_ok=True)
    written_files: list[str] = []
    for filename in PRODUCTION_EXAMPLE_FILES:
        target = resolved_output_dir / filename
        target.write_text(
            read_production_example_text(example_id, filename),
            encoding="utf-8",
        )
        written_files.append(str(target))
    return ExampleBundleExportResult(
        example_id=example_id,
        output_dir=str(resolved_output_dir),
        written_files=written_files,
    )


def create_logfile_draft(
    output_path: str,
    *,
    example_id: str | None = None,
    source_logfile_path: str | None = None,
    overwrite: bool = False,
    root: str | Path | None = None,
) -> LogfileDraftCreateResult:
    """Create one normalized draft logfile from an example or existing logfile."""
    if (example_id is None) == (source_logfile_path is None):
        raise ValueError(
            "Provide exactly one of example_id or source_logfile_path when creating a draft."
        )

    server_root = resolve_server_root(root)
    resolved_output_path = _resolve_user_path(output_path, root=server_root, context="output_path")
    if resolved_output_path.exists() and not overwrite:
        raise FileExistsError(f"Output path already exists: {resolved_output_path}")

    if example_id is not None:
        asset = _production_asset_path(example_id, "full_reconstruction.log.yaml")
        with as_file(asset) as asset_path:
            spec = load_logfile_text(
                asset_path.read_text(encoding="utf-8"),
                base_dir=asset_path.parent,
            )
            example_base_dir = server_root / "examples" / "production" / example_id
            normalized_spec = _persist_rebased_logfile_mapping(
                report_to_dict(spec),
                from_base_dir=example_base_dir,
                output_path=resolved_output_path,
                root=server_root,
                trusted_clone=True,
            )
        return LogfileDraftCreateResult(
            output_path=str(resolved_output_path),
            name=normalized_spec.name,
            section_ids=_section_ids_from_spec(normalized_spec),
            seed_kind="example",
            seed_value=example_id,
        )

    resolved_source_logfile = _resolve_user_path(
        source_logfile_path,
        root=server_root,
        context="source_logfile_path",
    )
    _, mapping = _normalize_logfile_mapping_from_path(
        resolved_source_logfile,
        allowed_root=server_root,
    )
    normalized_spec = _persist_rebased_logfile_mapping(
        mapping,
        from_base_dir=resolved_source_logfile.parent,
        output_path=resolved_output_path,
        root=server_root,
        trusted_clone=True,
    )
    return LogfileDraftCreateResult(
        output_path=str(resolved_output_path),
        name=normalized_spec.name,
        section_ids=_section_ids_from_spec(normalized_spec),
        seed_kind="logfile",
        seed_value=str(resolved_source_logfile),
    )


def summarize_logfile_draft(
    logfile_path: str,
    *,
    root: str | Path | None = None,
) -> LogfileDraftSummaryResult:
    """Summarize one draft logfile for deterministic authoring workflows."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    spec = load_logfile(resolved_logfile, allowed_root=server_root)
    resolved_sources = resolve_section_data_sources_for_logfile(
        spec,
        base_dir=resolved_logfile.parent,
        allowed_root=server_root,
    )
    default_depth_range = _document_default_depth_range(spec)
    binding_counts = _binding_counts_by_section(spec)
    mapping = report_to_dict(spec)
    bindings_by_track = _binding_summaries_by_track(spec, _logfile_mapping_bindings(mapping))

    available_channels_by_section = {section_id: [] for section_id in _section_ids_from_spec(spec)}
    dataset_loaded = False
    dataset_message = ""
    try:
        datasets_by_section, _ = load_datasets_for_logfile(
            spec,
            base_dir=resolved_logfile.parent,
            allowed_root=server_root,
        )
    except (DependencyUnavailableError, FileNotFoundError, OSError, TemplateValidationError) as exc:
        dataset_message = str(exc)
    else:
        dataset_loaded = True
        for section_id, dataset in datasets_by_section.items():
            available_channels_by_section[section_id] = list(dataset.channels)

    layout = dict(spec.document.get("layout", {}))
    sections = list(layout.get("log_sections", []))
    section_summaries: list[LogfileDraftSectionSummary] = []
    for section in sections:
        section_id = str(section.get("id", ""))
        tracks = [track for track in list(section.get("tracks", [])) if isinstance(track, dict)]
        source_path, source_format = resolved_sources[section_id]
        counts = binding_counts.get(section_id, {"curve": 0, "raster": 0})
        section_summaries.append(
            LogfileDraftSectionSummary(
                id=section_id,
                title=str(section.get("title", "")),
                source_path=str(source_path),
                source_format=source_format,
                depth_range=_section_depth_range(
                    section,
                    default_depth_range=default_depth_range,
                ),
                track_ids=[str(track.get("id", "")) for track in tracks],
                track_kinds=[str(track.get("kind", "")) for track in tracks],
                curve_binding_count=counts["curve"],
                raster_binding_count=counts["raster"],
                bindings_by_track=deepcopy(bindings_by_track.get(section_id, {})),
                available_channels=available_channels_by_section[section_id],
                dataset_loaded=dataset_loaded,
                dataset_message=dataset_message,
            )
        )

    return LogfileDraftSummaryResult(
        name=spec.name,
        render_backend=spec.render_backend,
        configured_output_path=spec.render_output_path,
        has_heading=bool(layout.get("heading")),
        has_remarks=bool(layout.get("remarks")),
        has_tail=_layout_has_tail(layout),
        section_count=len(section_summaries),
        section_ids=[summary.id for summary in section_summaries],
        sections=section_summaries,
    )


def set_section_data_source(
    logfile_path: str,
    *,
    section_id: str,
    source_path: str,
    source_format: str = "auto",
    title: str | None = None,
    subtitle: str | None = None,
    root: str | Path | None = None,
) -> SectionDataSourceResult:
    """Replace one section data source and persist the validated draft."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_section(current_spec, section_id)
    dataset, resolved_source_path, detected_format = _load_dataset_from_source_path(
        source_path,
        source_format=source_format,
        root=server_root,
    )
    section = _logfile_mapping_section(mapping, section_id)
    section_data = section.get("data")
    if not isinstance(section_data, dict):
        section_data = {}
        section["data"] = section_data
    section_data["source_path"] = Path(
        os.path.relpath(resolved_source_path, start=resolved_logfile.parent)
    ).as_posix()
    section_data["source_format"] = detected_format
    if title is not None:
        section["title"] = str(title)
    if subtitle is not None:
        section["subtitle"] = str(subtitle)

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
        validation_level="data",
    )
    saved_section = _section_map_from_spec(saved_spec)[section_id]
    resolved_sources = resolve_section_data_sources_for_logfile(
        saved_spec,
        base_dir=resolved_logfile.parent,
        allowed_root=server_root,
    )
    saved_source_path, saved_source_format = resolved_sources[section_id]
    index = _dataset_index_summary(dataset)
    return SectionDataSourceResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        source_path=str(saved_source_path),
        source_format=saved_source_format,
        title=str(saved_section.get("title", "")),
        subtitle=str(saved_section.get("subtitle", "")),
        available_channels=list(dataset.channels),
        metadata_keys=sorted(str(key) for key in dataset.well_metadata),
        depth_unit=index.depth_unit,
        depth_min=index.depth_min,
        depth_max=index.depth_max,
        sample_count=index.sample_count,
    )


def _section_bindings(
    spec: LogFileSpec,
    bindings: list[dict[str, object]],
    section_id: str,
) -> list[dict[str, object]]:
    """Return bindings resolved to one section in their persisted order."""
    return [
        binding
        for binding in bindings
        if isinstance(binding, dict) and _binding_target_section_id(spec, binding) == section_id
    ]


def _binding_identity(
    binding: dict[str, object],
    *,
    section_id: str,
    sibling_bindings: list[dict[str, object]],
    index: int,
) -> str:
    """Return the persisted or canonical identity of one binding occurrence."""
    raw_id = str(binding.get("id", "")).strip()
    if raw_id:
        return raw_id

    kind = str(binding.get("kind", "curve")).strip().lower()
    track_id = str(binding.get("track_id", "")).strip()
    channel = str(binding.get("channel", "")).strip()
    occurrence = 1
    for previous in sibling_bindings[:index]:
        if (
            str(previous.get("kind", "curve")).strip().lower() == kind
            and str(previous.get("track_id", "")).strip() == track_id
            and str(previous.get("channel", "")).strip().upper() == channel.upper()
        ):
            occurrence += 1
    return f"{section_id}.{track_id}.{channel}.{occurrence}"


def _binding_content(binding: dict[str, object]) -> dict[str, object]:
    """Remove identities that must not affect replication equivalence."""
    content = deepcopy(binding)
    content.pop("id", None)
    content.pop("section", None)
    return content


def _canonical_curve_binding_content(
    mapping: dict[str, object],
    binding: dict[str, object],
) -> dict[str, object]:
    """Normalize one curve binding through the typed authoring model."""
    binding_id = str(binding.get("id", "")).strip()
    section_id = str(binding.get("section", "")).strip()
    track_id = str(binding.get("track_id", "")).strip()
    if not binding_id or not section_id or not track_id:
        return _binding_content(binding)

    projected_mapping = deepcopy(mapping)
    projected_bindings = _logfile_mapping_bindings(projected_mapping)
    replacement_index = next(
        (
            index
            for index, existing in enumerate(projected_bindings)
            if isinstance(existing, dict) and str(existing.get("id", "")).strip() == binding_id
        ),
        None,
    )
    if replacement_index is None:
        projected_bindings.append(deepcopy(binding))
    else:
        projected_bindings[replacement_index] = deepcopy(binding)

    authoring = AuthoringService.from_mapping(projected_mapping)
    canonical = authoring.get(
        AuthoringTarget(
            object_kind="curve_binding",
            object_id=binding_id,
            section_id=section_id,
            track_id=track_id,
        )
    )
    return canonical.model_dump(mode="json", exclude={"extensions"})


def _binding_lists_equivalent(
    source_bindings: list[dict[str, object]],
    target_bindings: list[dict[str, object]],
) -> bool:
    """Compare binding definitions while ignoring section and instance ids."""
    if len(source_bindings) != len(target_bindings):
        return False
    return all(
        _binding_content(source) == _binding_content(target)
        for source, target in zip(source_bindings, target_bindings, strict=True)
    )


def _unique_binding_id(base_id: str, taken_ids: set[str]) -> str:
    """Return a deterministic unused binding id."""
    candidate = base_id
    suffix = 2
    while candidate in taken_ids:
        candidate = f"{base_id}.{suffix}"
        suffix += 1
    taken_ids.add(candidate)
    return candidate


def _clone_section_bindings(
    source_bindings: list[dict[str, object]],
    *,
    source_section_id: str,
    target_section_id: str,
    taken_ids: set[str],
) -> tuple[list[dict[str, object]], dict[str, str]]:
    """Clone bindings with deterministic target identities and an id map."""
    copied_bindings: list[dict[str, object]] = []
    id_map: dict[str, str] = {}
    source_prefix = f"{source_section_id}."
    for index, binding in enumerate(source_bindings):
        cloned_binding = deepcopy(binding)
        source_id = _binding_identity(
            binding,
            section_id=source_section_id,
            sibling_bindings=source_bindings,
            index=index,
        )
        raw_id = str(binding.get("id", "")).strip()
        if raw_id.startswith(source_prefix):
            target_base_id = f"{target_section_id}.{raw_id[len(source_prefix) :]}"
        elif raw_id:
            target_base_id = f"{target_section_id}.{raw_id}"
        else:
            target_base_id = source_id.replace(
                source_prefix,
                f"{target_section_id}.",
                1,
            )
        target_id = _unique_binding_id(target_base_id, taken_ids)
        cloned_binding["id"] = target_id
        cloned_binding["section"] = target_section_id
        copied_bindings.append(cloned_binding)
        id_map[source_id] = target_id
    return copied_bindings, id_map


def _existing_binding_id_map(
    source_bindings: list[dict[str, object]],
    target_bindings: list[dict[str, object]],
    *,
    source_section_id: str,
    target_section_id: str,
) -> dict[str, str]:
    """Map source binding identities to equivalent persisted target identities."""
    id_map: dict[str, str] = {}
    for index, (source, target) in enumerate(zip(source_bindings, target_bindings, strict=True)):
        source_id = _binding_identity(
            source,
            section_id=source_section_id,
            sibling_bindings=source_bindings,
            index=index,
        )
        target_id = _binding_identity(
            target,
            section_id=target_section_id,
            sibling_bindings=target_bindings,
            index=index,
        )
        id_map[source_id] = target_id
    return id_map


def _replication_section_candidate(
    source_section: dict[str, object],
    *,
    target_section_id: str,
    title: str | None,
    subtitle: str | None,
    source_path: str | None,
    source_format: str,
    logfile_path: Path,
    root: Path,
) -> dict[str, object]:
    """Build the section definition used for replication comparison."""
    candidate = deepcopy(source_section)
    candidate["id"] = target_section_id
    if title is not None:
        candidate["title"] = str(title)
    if subtitle is not None:
        candidate["subtitle"] = str(subtitle)
    if source_path is not None:
        resolved_source = _resolve_user_path(source_path, root=root, context="source_path")
        detected_format = _detect_source_format(resolved_source, source_format)
        source_data = candidate.get("data")
        if not isinstance(source_data, dict):
            source_data = {}
            candidate["data"] = source_data
        source_data["source_path"] = Path(
            os.path.relpath(resolved_source, start=logfile_path.parent)
        ).as_posix()
        source_data["source_format"] = detected_format
    elif source_format != "auto":
        source_data = candidate.get("data")
        if not isinstance(source_data, dict):
            source_data = {}
            candidate["data"] = source_data
        source_data["source_format"] = _normalize_source_format(source_format)
    return candidate


def replicate_section_structure(
    logfile_path: str,
    *,
    source_section_id: str,
    target_section_id: str,
    source_path: str | None = None,
    source_format: str = "auto",
    title: str | None = None,
    subtitle: str | None = None,
    include_bindings: bool = True,
    overwrite: bool = False,
    root: str | Path | None = None,
) -> ReplicatedSectionStructureResult:
    """Copy one section scaffold, optional bindings, and optional new data source."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_section(current_spec, source_section_id)
    if source_section_id == target_section_id:
        raise TemplateValidationError("target_section_id must differ from source_section_id.")

    sections = _logfile_mapping_sections(mapping)
    source_section = deepcopy(_logfile_mapping_section(mapping, source_section_id))
    existing_target_index: int | None = None
    for index, section in enumerate(sections):
        if not isinstance(section, dict):
            continue
        if str(section.get("id", "")) == target_section_id:
            existing_target_index = index
            break
    working_mapping = deepcopy(mapping)
    working_sections = _logfile_mapping_sections(working_mapping)
    working_bindings = _logfile_mapping_bindings(working_mapping)

    # Once one section is replicated, track ids usually repeat across sections.
    # Materialize explicit section ids on existing bindings first so previously
    # valid single-section bindings remain unambiguous after replication.
    track_sections: dict[str, list[str]] = {}
    for section in sections:
        if not isinstance(section, dict):
            continue
        section_name = str(section.get("id", "")).strip()
        for track in list(section.get("tracks", [])):
            if not isinstance(track, dict):
                continue
            track_id = str(track.get("id", "")).strip()
            if not section_name or not track_id:
                continue
            track_sections.setdefault(track_id, []).append(section_name)
    for binding in working_bindings:
        if not isinstance(binding, dict):
            continue
        if str(binding.get("section", "")).strip():
            continue
        track_id = str(binding.get("track_id", "")).strip()
        candidate_sections = track_sections.get(track_id, [])
        if len(candidate_sections) == 1:
            binding["section"] = candidate_sections[0]
            continue
        if not candidate_sections:
            raise TemplateValidationError(
                f"Binding for track_id {track_id!r} does not match any section track."
            )
        sections_text = ", ".join(candidate_sections)
        raise TemplateValidationError(
            f"track_id {track_id!r} exists in multiple sections ({sections_text}). "
            "Set document.bindings.channels[].section explicitly."
        )

    source_bindings = _section_bindings(current_spec, working_bindings, source_section_id)
    target_bindings = (
        _section_bindings(current_spec, working_bindings, target_section_id)
        if existing_target_index is not None
        else []
    )
    candidate_section = _replication_section_candidate(
        source_section,
        target_section_id=target_section_id,
        title=title,
        subtitle=subtitle,
        source_path=source_path,
        source_format=source_format,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    candidate_bindings: list[dict[str, object]] = []
    id_map: dict[str, str] = {}
    if include_bindings:
        taken_ids = {
            str(binding.get("id", "")).strip()
            for binding in working_bindings
            if isinstance(binding, dict) and str(binding.get("id", "")).strip()
        }
        if existing_target_index is not None:
            for binding in target_bindings:
                taken_ids.discard(str(binding.get("id", "")).strip())
        candidate_bindings, id_map = _clone_section_bindings(
            source_bindings,
            source_section_id=source_section_id,
            target_section_id=target_section_id,
            taken_ids=taken_ids,
        )

    if existing_target_index is not None:
        existing_target = sections[existing_target_index]
        target_matches = (
            isinstance(existing_target, dict)
            and existing_target == candidate_section
            and (
                include_bindings
                and _binding_lists_equivalent(source_bindings, target_bindings)
                or not include_bindings
                and not target_bindings
            )
        )
        if target_matches and not overwrite:
            counts = {"curve": 0, "raster": 0}
            for binding in target_bindings:
                kind = str(binding.get("kind", "curve")).strip().lower()
                if kind in counts:
                    counts[kind] += 1
            return ReplicatedSectionStructureResult(
                logfile_path=str(resolved_logfile),
                source_section_id=source_section_id,
                target_section_id=target_section_id,
                include_bindings=include_bindings,
                copied_track_ids=[
                    str(track.get("id", ""))
                    for track in list(candidate_section.get("tracks", []))
                    if isinstance(track, dict)
                ],
                curve_binding_count=counts["curve"],
                raster_binding_count=counts["raster"],
                id_map=_existing_binding_id_map(
                    source_bindings,
                    target_bindings,
                    source_section_id=source_section_id,
                    target_section_id=target_section_id,
                )
                if include_bindings
                else {},
                changed=False,
                already_exists=True,
            )
        if not overwrite:
            raise TemplateValidationError(
                f"Section {target_section_id!r} already exists with different properties. "
                "Use overwrite=True to replace it."
            )

        working_sections.pop(existing_target_index)
        remaining_bindings: list[dict[str, object]] = []
        for binding in working_bindings:
            if not isinstance(binding, dict):
                continue
            if _binding_target_section_id(current_spec, binding) == target_section_id:
                continue
            remaining_bindings.append(binding)
        working_bindings[:] = remaining_bindings

    if source_path is not None:
        _load_dataset_from_source_path(
            source_path,
            source_format=source_format,
            root=server_root,
        )
    source_section = candidate_section
    source_track_ids = [
        str(track.get("id", ""))
        for track in list(source_section.get("tracks", []))
        if isinstance(track, dict)
    ]
    insert_index = next(
        (
            index + 1
            for index, section in enumerate(working_sections)
            if isinstance(section, dict) and str(section.get("id", "")) == source_section_id
        ),
        len(working_sections),
    )
    working_sections.insert(insert_index, source_section)

    if include_bindings:
        working_bindings.extend(candidate_bindings)

    saved_spec = _persist_validated_logfile_mapping(
        working_mapping,
        logfile_path=resolved_logfile,
        root=server_root,
        validation_level="data" if include_bindings or source_path is not None else "structural",
    )
    saved_summary = summarize_logfile_draft(str(resolved_logfile), root=server_root)
    saved_section = next(
        section for section in saved_summary.sections if section.id == target_section_id
    )
    saved_bindings = _logfile_mapping_bindings(report_to_dict(saved_spec))
    persisted_id_map = (
        _existing_binding_id_map(
            _section_bindings(saved_spec, saved_bindings, source_section_id),
            _section_bindings(saved_spec, saved_bindings, target_section_id),
            source_section_id=source_section_id,
            target_section_id=target_section_id,
        )
        if include_bindings
        else {}
    )
    return ReplicatedSectionStructureResult(
        logfile_path=str(resolved_logfile),
        source_section_id=source_section_id,
        target_section_id=target_section_id,
        include_bindings=include_bindings,
        copied_track_ids=source_track_ids,
        curve_binding_count=saved_section.curve_binding_count,
        raster_binding_count=saved_section.raster_binding_count,
        id_map=persisted_id_map,
        changed=True,
        already_exists=existing_target_index is not None,
    )


def _apply_canonical_section_update(
    mapping: dict[str, object],
    *,
    section_id: str,
    title: str | None,
    subtitle: str | None,
    depth_range: tuple[float, float] | None,
) -> None:
    """Apply typed section fields and project them into the legacy envelope."""
    patch_values: dict[str, object] = {}
    if title is not None:
        patch_values["title"] = str(title)
    if subtitle is not None:
        patch_values["subtitle"] = str(subtitle)
    if depth_range is not None:
        patch_values["depth_range"] = depth_range

    authoring = AuthoringService.from_mapping(mapping)
    authoring.update(
        UpdateSectionRequest(
            section_id=section_id,
            patch=SectionPatch.model_validate(patch_values),
        )
    )
    updated = authoring.get(AuthoringTarget(object_kind="section", object_id=section_id))
    section = _logfile_mapping_section(mapping, section_id)
    section["title"] = updated.title
    if updated.subtitle is None:
        section.pop("subtitle", None)
    else:
        section["subtitle"] = updated.subtitle
    if updated.depth_range is None:
        section.pop("depth_range", None)
    else:
        section["depth_range"] = list(updated.depth_range)


def _apply_canonical_page_update(
    mapping: dict[str, object],
    *,
    patch: dict[str, object],
) -> None:
    """Apply typed page settings and project them into the legacy envelope."""
    authoring = AuthoringService.from_mapping(mapping)
    authoring.update(UpdatePageRequest(patch=PagePatch.model_validate(patch)))
    updated = authoring.get(AuthoringTarget(object_kind="page", object_id="page"))
    document = _logfile_mapping_document(mapping)
    document["page"] = updated.model_dump(mode="json", exclude_none=True)


def _apply_canonical_depth_update(
    mapping: dict[str, object],
    *,
    patch: dict[str, object],
) -> None:
    """Apply typed depth settings and project them into the legacy envelope."""
    authoring = AuthoringService.from_mapping(mapping)
    authoring.update(UpdateDepthRequest(patch=DepthPatch.model_validate(patch)))
    updated = authoring.get(AuthoringTarget(object_kind="depth", object_id="depth"))
    document = _logfile_mapping_document(mapping)
    document["depth"] = updated.model_dump(mode="json", exclude_none=True)


def _legacy_scale_from_authoring(scale: object) -> dict[str, object]:
    """Convert a canonical scale to the legacy renderer's compact keys."""
    return {
        "kind": scale.kind.value,
        "min": scale.minimum,
        "max": scale.maximum,
        **({"reverse": True} if scale.reverse else {}),
    }


def _legacy_scale_payload(value: object) -> object:
    """Normalize canonical or provider scale keys for the legacy logfile schema."""
    if not isinstance(value, dict):
        return deepcopy(value)

    normalized = deepcopy(value)
    # Units are represented by source/channel metadata, not legacy scale specs.
    normalized.pop("unit", None)
    domain = normalized.pop("domain", None)
    if isinstance(domain, (list, tuple)) and len(domain) == 2:
        normalized.setdefault("min", domain[0])
        normalized.setdefault("max", domain[1])
    if "minimum" in normalized:
        normalized.setdefault("min", normalized["minimum"])
        normalized.pop("minimum", None)
    if "maximum" in normalized:
        normalized.setdefault("max", normalized["maximum"])
        normalized.pop("maximum", None)
    if "type" in normalized and "kind" not in normalized:
        normalized["kind"] = normalized.pop("type")
    if normalized.get("kind") == "logarithmic":
        normalized["kind"] = "log"
    if normalized.get("kind") == "tangent":
        normalized["kind"] = "tangential"
    return normalized


def _canonical_scale_patch(value: object) -> object:
    """Normalize legacy min/max scale keys before typed validation."""
    if not isinstance(value, dict):
        return value
    normalized = deepcopy(value)
    if "minimum" not in normalized and "min" in normalized:
        normalized["minimum"] = normalized.pop("min")
    if "maximum" not in normalized and "max" in normalized:
        normalized["maximum"] = normalized.pop("max")
    kind = str(normalized.get("kind", "linear")).strip().lower()
    normalized["kind"] = {
        "logarithmic": "log",
        "tangent": "tangential",
    }.get(kind, kind)
    return normalized


def _legacy_style_from_authoring(
    style: object,
    *,
    fallback_color: str | None = "black",
) -> dict[str, object]:
    """Convert a canonical style to the legacy renderer's style vocabulary."""
    normalized = style.model_dump(mode="json", exclude_none=True)
    if "alpha" in normalized:
        normalized["opacity"] = normalized.pop("alpha")
    if fallback_color is not None:
        normalized.setdefault("color", fallback_color)
    return normalized


def _legacy_style_payload(value: object) -> object:
    """Normalize canonical alpha to the legacy renderer's opacity key."""
    if not isinstance(value, dict):
        return deepcopy(value)

    normalized = deepcopy(value)
    if "alpha" in normalized:
        normalized.setdefault("opacity", normalized["alpha"])
        normalized.pop("alpha", None)
    return normalized


_ANNOTATION_CORE_KEYS = {
    "interval": {
        "kind",
        "top",
        "base",
        "text",
        "lane_start",
        "lane_end",
        "fill_color",
        "fill_alpha",
        "border_color",
        "border_linewidth",
        "border_style",
        "text_color",
        "text_orientation",
        "text_wrap",
        "horizontal_alignment",
        "vertical_alignment",
        "font_size",
        "font_weight",
        "font_style",
        "padding",
    },
    "text": {
        "kind",
        "depth",
        "top",
        "base",
        "text",
        "lane_start",
        "lane_end",
        "color",
        "background_color",
        "border_color",
        "border_linewidth",
        "text_orientation",
        "wrap",
        "horizontal_alignment",
        "vertical_alignment",
        "font_size",
        "font_weight",
        "font_style",
        "padding",
    },
    "marker": {
        "kind",
        "depth",
        "x",
        "shape",
        "size",
        "color",
        "fill_color",
        "edge_color",
        "line_width",
        "label",
        "text_side",
        "text_x",
        "depth_offset",
        "font_size",
        "font_weight",
        "font_style",
        "arrow",
        "arrow_style",
        "arrow_linewidth",
        "priority",
        "label_mode",
        "label_lane_start",
        "label_lane_end",
    },
    "arrow": {
        "kind",
        "start_depth",
        "end_depth",
        "start_x",
        "end_x",
        "top",
        "base",
        "color",
        "line_width",
        "line_style",
        "arrow_style",
        "label",
        "label_x",
        "label_depth",
        "font_size",
        "font_weight",
        "font_style",
        "text_rotation",
        "priority",
        "label_mode",
        "label_lane_start",
        "label_lane_end",
    },
    "glyph": {
        "kind",
        "depth",
        "top",
        "base",
        "glyph",
        "lane_start",
        "lane_end",
        "color",
        "background_color",
        "border_color",
        "border_linewidth",
        "font_size",
        "font_weight",
        "font_style",
        "rotation",
        "horizontal_alignment",
        "vertical_alignment",
        "padding",
    },
}


def _canonical_annotation_ref(
    authoring: AuthoringService,
    *,
    section_id: str,
    track_id: str,
    annotation_index: int,
) -> str:
    refs = authoring.list("annotation", section_id=section_id, track_id=track_id)
    if annotation_index < 0 or annotation_index >= len(refs):
        raise TemplateValidationError(
            f"annotation_index {annotation_index} is out of range for canonical track {track_id!r}."
        )
    return refs[annotation_index].object_id


def _typed_annotation(
    value: Mapping[str, object],
    *,
    annotation_id: str,
) -> object | None:
    data = deepcopy(dict(value))
    kind = str(data.get("kind", "text")).strip().lower()
    allowed = _ANNOTATION_CORE_KEYS.get(kind)
    if allowed is None or not set(data).issubset(allowed):
        return None
    data["kind"] = kind
    data["annotation_id"] = annotation_id
    if kind == "arrow":
        if "top" in data:
            data["start_depth"] = data.pop("top")
        if "base" in data:
            data["end_depth"] = data.pop("base")
        data.setdefault("start_x", 0.5)
        data.setdefault("end_x", 0.5)
    try:
        return TypeAdapter(AnnotationSpec).validate_python(data)
    except ValidationError as exc:
        raise TemplateValidationError("Invalid canonical annotation object.") from exc


def _apply_canonical_annotation_create(
    mapping: dict[str, object],
    *,
    section_id: str,
    track_id: str,
    annotation: dict[str, object],
) -> bool:
    """Validate a representable annotation through the canonical service."""
    typed = _typed_annotation(annotation, annotation_id="pending")
    if typed is None:
        return False
    authoring = AuthoringService.from_mapping(mapping)
    existing_ids = {
        ref.object_id
        for ref in authoring.list("annotation", section_id=section_id, track_id=track_id)
    }
    base_id = f"{section_id}.{track_id}.annotation.1"
    candidate = base_id
    suffix = 2
    while candidate in existing_ids:
        candidate = f"{section_id}.{track_id}.annotation.{suffix}"
        suffix += 1
    typed = typed.model_copy(update={"annotation_id": candidate})
    authoring.create(
        CreateAnnotationRequest(
            section_id=section_id,
            track_id=track_id,
            annotation=typed,
        )
    )
    return True


def _apply_canonical_annotation_update(
    mapping: dict[str, object],
    *,
    section_id: str,
    track_id: str,
    annotation_index: int,
    annotation: dict[str, object],
    patch: dict[str, object],
    annotations: list[dict[str, object]],
) -> bool:
    """Apply a representable annotation patch through the canonical service."""
    kind = str(annotation.get("kind", "text")).strip().lower()
    allowed = _ANNOTATION_CORE_KEYS.get(kind)
    if (
        allowed is None
        or not set(patch).issubset(allowed)
        or any(value is None for value in patch.values())
    ):
        return False
    authoring = AuthoringService.from_mapping(mapping)
    annotation_id = _canonical_annotation_ref(
        authoring,
        section_id=section_id,
        track_id=track_id,
        annotation_index=annotation_index,
    )
    current = authoring.get(
        AuthoringTarget(
            object_kind="annotation",
            object_id=annotation_id,
            section_id=section_id,
            track_id=track_id,
        )
    )
    candidate = current.model_dump(mode="python", exclude_none=True)
    candidate.update(deepcopy(patch))
    if kind in {"text", "glyph"}:
        if "depth" in patch:
            candidate.pop("top", None)
            candidate.pop("base", None)
        elif "top" in patch or "base" in patch:
            candidate.pop("depth", None)
    typed = _typed_annotation(candidate, annotation_id=annotation_id)
    if typed is None:
        return False
    authoring.update(
        UpdateAnnotationRequest(
            section_id=section_id,
            track_id=track_id,
            annotation_id=annotation_id,
            annotation=typed,
        )
    )
    updated_annotation = _merge_optional_patch(annotation, patch)
    if kind == "arrow":
        if "top" in patch:
            updated_annotation["start_depth"] = updated_annotation.pop("top")
        if "base" in patch:
            updated_annotation["end_depth"] = updated_annotation.pop("base")
    elif kind in {"text", "glyph"}:
        if "depth" in patch:
            updated_annotation.pop("top", None)
            updated_annotation.pop("base", None)
        elif "top" in patch or "base" in patch:
            updated_annotation.pop("depth", None)
    annotations[annotation_index] = updated_annotation
    return True


def _apply_canonical_annotation_remove(
    mapping: dict[str, object],
    *,
    section_id: str,
    track_id: str,
    annotation_index: int,
    annotations: list[dict[str, object]],
) -> None:
    """Remove one annotation through the canonical service."""
    authoring = AuthoringService.from_mapping(mapping)
    annotation_id = _canonical_annotation_ref(
        authoring,
        section_id=section_id,
        track_id=track_id,
        annotation_index=annotation_index,
    )
    authoring.remove(
        RemoveRequest(
            target=AuthoringTarget(
                object_kind="annotation",
                object_id=annotation_id,
                section_id=section_id,
                track_id=track_id,
            )
        )
    )
    annotations.pop(annotation_index)


def _canonical_raster_binding_ref(
    authoring: AuthoringService,
    *,
    section_id: str,
    track_id: str,
    channel: str,
    binding_id: str | None = None,
) -> str:
    """Resolve a raster binding to its canonical identity; an explicit id beats the mnemonic."""
    if binding_id:
        for ref in authoring.list("raster_binding", section_id=section_id, track_id=track_id):
            if ref.object_id == binding_id:
                return ref.object_id
    matches = []
    for ref in authoring.list("raster_binding", section_id=section_id, track_id=track_id):
        binding = authoring.get(
            AuthoringTarget(
                object_kind="raster_binding",
                object_id=ref.object_id,
                section_id=section_id,
                track_id=track_id,
            )
        )
        if binding.channel.upper() == channel.upper():
            matches.append(ref.object_id)
    if len(matches) != 1:
        raise TemplateValidationError(
            f"Expected one raster binding for channel {channel!r} on track {track_id!r}; "
            f"found {len(matches)}."
        )
    return matches[0]


def _canonical_curve_binding_ref(
    authoring: AuthoringService,
    *,
    spec: LogFileSpec,
    bindings: list[dict[str, object]],
    binding_index: int,
    section_id: str,
    track_id: str,
    channel: str,
    binding_id: str | None = None,
) -> str:
    """Resolve one legacy curve binding occurrence to its canonical identity."""
    raw_binding = bindings[binding_index]
    raw_id = str(raw_binding.get("id", "")).strip()
    if binding_id is not None:
        raw_id = str(binding_id).strip()
    if raw_id:
        for ref in authoring.list("curve_binding", section_id=section_id, track_id=track_id):
            if ref.object_id == raw_id:
                return ref.object_id

    candidates = [
        binding
        for binding in bindings
        if isinstance(binding, dict)
        and str(binding.get("kind", "curve")).strip().lower() == "curve"
        and _binding_target_section_id(spec, binding) == section_id
        and str(binding.get("track_id", "")) == track_id
        and str(binding.get("channel", "")).upper() == channel.upper()
    ]
    try:
        occurrence = candidates.index(raw_binding)
    except ValueError as exc:
        raise TemplateValidationError("Could not resolve the requested curve binding.") from exc
    refs = authoring.list("curve_binding", section_id=section_id, track_id=track_id)
    matching_refs = [
        ref
        for ref in refs
        if authoring.get(
            AuthoringTarget(
                object_kind="curve_binding",
                object_id=ref.object_id,
                section_id=section_id,
                track_id=track_id,
            )
        ).channel.upper()
        == channel.upper()
    ]
    if occurrence >= len(matching_refs):
        raise TemplateValidationError(
            f"Could not resolve canonical binding identity for {channel!r}."
        )
    return matching_refs[occurrence].object_id


_RASTER_CANONICAL_STYLE_KEYS = {
    "color",
    "line_style",
    "line_width",
    "alpha",
    "opacity",
    "fill_color",
    "fill_alpha",
    "colormap",
}


def _canonical_style_patch(value: object) -> dict[str, object] | None:
    if not isinstance(value, dict) or not set(value).issubset(_RASTER_CANONICAL_STYLE_KEYS):
        return None
    style = deepcopy(value)
    if "alpha" not in style and "opacity" in style:
        style["alpha"] = style.pop("opacity")
    else:
        style.pop("opacity", None)
    return style


def _apply_canonical_raster_binding_update(
    mapping: dict[str, object],
    *,
    section_id: str,
    track_id: str,
    channel: str,
    binding: dict[str, object],
    patch: dict[str, object],
) -> bool:
    """Apply typed raster-binding fields and project them into legacy YAML."""
    canonical_keys = {
        "label",
        "style",
        "profile",
        "normalization",
        "waveform_normalization",
        "clip_percentiles",
        "interpolation",
        "show_raster",
        "alpha",
        "color_limits",
        "colorbar",
        "sample_axis",
        "waveform",
    }
    if not set(patch).issubset(canonical_keys):
        return False
    canonical_patch = deepcopy(patch)
    if "style" in canonical_patch:
        style_patch = _canonical_style_patch(canonical_patch["style"])
        if style_patch is None:
            return False
        canonical_patch["style"] = style_patch
    for nested_key in ("colorbar", "sample_axis", "waveform"):
        if nested_key not in canonical_patch:
            continue
        nested_value = canonical_patch[nested_key]
        if isinstance(nested_value, bool):
            canonical_patch[nested_key] = {"enabled": nested_value}
        elif isinstance(nested_value, dict):
            nested_value = deepcopy(nested_value)
            if nested_key == "sample_axis":
                if "min" in nested_value:
                    nested_value["minimum"] = nested_value.pop("min")
                if "max" in nested_value:
                    nested_value["maximum"] = nested_value.pop("max")
                if "ticks" in nested_value:
                    nested_value["tick_count"] = nested_value.pop("ticks")
            canonical_patch[nested_key] = nested_value

    authoring = AuthoringService.from_mapping(mapping)
    binding_id = _canonical_raster_binding_ref(
        authoring,
        section_id=section_id,
        track_id=track_id,
        channel=channel,
        binding_id=str(binding.get("id", "")).strip() or None,
    )
    authoring.update(
        UpdateRasterBindingRequest(
            section_id=section_id,
            track_id=track_id,
            binding_id=binding_id,
            patch=RasterBindingPatch.model_validate(canonical_patch),
        )
    )
    updated = authoring.get(
        AuthoringTarget(
            object_kind="raster_binding",
            object_id=binding_id,
            section_id=section_id,
            track_id=track_id,
        )
    )
    if "label" in patch:
        if updated.label is None:
            binding.pop("label", None)
        else:
            binding["label"] = updated.label
    if "style" in patch:
        binding["style"] = _legacy_style_from_authoring(updated.style, fallback_color=None)
    if "profile" in patch:
        binding["profile"] = updated.profile.value
    if "normalization" in patch:
        binding["normalization"] = updated.normalization.value
    if "waveform_normalization" in patch:
        binding["waveform_normalization"] = updated.waveform_normalization.value
    if "clip_percentiles" in patch:
        if updated.clip_percentiles is None:
            binding.pop("clip_percentiles", None)
        else:
            binding["clip_percentiles"] = list(updated.clip_percentiles)
    if "interpolation" in patch:
        binding["interpolation"] = updated.interpolation
    if "show_raster" in patch:
        binding["show_raster"] = updated.show_raster
    if "alpha" in patch:
        binding["raster_alpha"] = updated.alpha
    if "color_limits" in patch:
        if updated.color_limits is None:
            binding.pop("color_limits", None)
        else:
            binding["color_limits"] = list(updated.color_limits)
    if "colorbar" in patch:
        binding["colorbar"] = authoring_raster_colorbar_to_mapping(updated.colorbar)
    if "sample_axis" in patch:
        binding["sample_axis"] = authoring_raster_sample_axis_to_mapping(updated.sample_axis)
    if "waveform" in patch:
        binding["waveform"] = authoring_raster_waveform_to_mapping(updated.waveform)
    return True


def _legacy_sample_axis_payload(value: object) -> object:
    """Project canonical or legacy sample-axis settings to the YAML shape."""
    if isinstance(value, bool):
        data: dict[str, object] = {"enabled": value}
    elif isinstance(value, Mapping):
        data = deepcopy(dict(value))
        if "min" in data:
            data["minimum"] = data.pop("min")
        if "max" in data:
            data["maximum"] = data.pop("max")
        if "ticks" in data:
            data["tick_count"] = data.pop("ticks")
    else:
        return value
    try:
        typed = AuthoringRasterSampleAxisSpec.model_validate(data)
    except (TypeError, ValueError, ValidationError) as exc:
        raise TemplateValidationError("Invalid sample_axis.") from exc
    return authoring_raster_sample_axis_to_mapping(typed)


_REMARK_CORE_KEYS = {
    "title",
    "text",
    "lines",
    "alignment",
    "font_size",
    "title_font_size",
    "border",
}


def _apply_canonical_remarks(
    mapping: dict[str, object],
    *,
    remarks: list[dict[str, object]],
) -> bool:
    """Replace representable remarks through the canonical service."""
    if any(not set(remark).issubset(_REMARK_CORE_KEYS) for remark in remarks):
        return False
    authoring = AuthoringService.from_mapping(mapping)
    for ref in reversed(authoring.list("remark")):
        authoring.remove(
            RemoveRequest(target=AuthoringTarget(object_kind="remark", object_id=ref.object_id))
        )
    try:
        for index, remark in enumerate(remarks):
            authoring.create(
                CreateRemarkRequest(
                    remark=AuthoringRemarkSpec.model_validate(remark),
                    index=index,
                )
            )
    except (TypeError, ValueError, ValidationError) as exc:
        raise TemplateValidationError("Invalid canonical remark content.") from exc

    layout = _logfile_mapping_layout(mapping)
    layout["remarks"] = [
        remark.model_dump(mode="json", exclude={"remark_id"}, exclude_none=True)
        for remark in authoring.document.remarks
    ]
    return True


def _apply_canonical_track_update(
    mapping: dict[str, object],
    *,
    section_id: str,
    track_id: str,
    patch: dict[str, object],
) -> bool:
    """Apply canonical track fields and project them into the legacy envelope."""
    canonical_keys = {"title", "width_mm", "x_scale", "reference", "grid", "track_header"}
    if not set(patch).issubset(canonical_keys):
        return False

    canonical_patch = deepcopy(patch)
    if "x_scale" in canonical_patch:
        canonical_patch["x_scale"] = _canonical_scale_patch(canonical_patch["x_scale"])

    authoring = AuthoringService.from_mapping(mapping)
    authoring.update(
        UpdateTrackRequest(
            section_id=section_id,
            track_id=track_id,
            patch=TrackPatch.model_validate(canonical_patch),
        )
    )
    updated = authoring.get(
        AuthoringTarget(
            object_kind="track",
            object_id=track_id,
            section_id=section_id,
        )
    )
    section = _logfile_mapping_section(mapping, section_id)
    tracks = _logfile_mapping_section_tracks(section, section_id=section_id)
    track = tracks[_find_track_index(tracks, section_id=section_id, track_id=track_id)]
    if not isinstance(track, dict):
        raise RuntimeError("Expected a mapping track entry.")
    if "title" in patch:
        track["title"] = updated.title
    if "width_mm" in patch:
        track["width_mm"] = updated.width_mm
    if "x_scale" in patch:
        updated_scale = getattr(updated, "x_scale", None)
        if updated_scale is None:
            track.pop("x_scale", None)
        else:
            track["x_scale"] = _legacy_scale_from_authoring(updated_scale)
    if "grid" in patch:
        track["grid"] = authoring_grid_to_mapping(updated.grid)
    if "track_header" in patch:
        track["track_header"] = authoring_track_header_to_mapping(updated.track_header)
    if "reference" in patch:
        if not hasattr(updated, "axis"):
            raise TemplateValidationError(
                f"Track {track_id!r} does not support reference-track settings."
            )
        track["reference"] = authoring_reference_track_to_mapping(updated)
    return True


def _apply_canonical_curve_binding_update(
    mapping: dict[str, object],
    *,
    spec: LogFileSpec,
    section_id: str,
    track_id: str,
    channel: str,
    binding_id: str | None,
    binding_index: int,
    bindings: list[dict[str, object]],
    patch: dict[str, object],
) -> bool:
    """Apply typed scalar-binding fields and project them into legacy YAML."""
    canonical_keys = {
        "label",
        "style",
        "scale",
        "reference_overlay",
        "wrap",
        "render_mode",
        "value_labels",
        "header_display",
        "callouts",
    }
    style_keys = {
        "color",
        "line_style",
        "line_width",
        "alpha",
        "opacity",
        "fill_color",
        "fill_alpha",
        "colormap",
    }
    if not set(patch).issubset(canonical_keys):
        return False
    style_patch = patch.get("style")
    if isinstance(style_patch, dict) and not set(style_patch).issubset(style_keys):
        return False

    authoring = AuthoringService.from_mapping(mapping)
    raw_binding = bindings[binding_index]
    raw_id = str(raw_binding.get("id", "")).strip()
    target_binding_id = raw_id or None
    if target_binding_id is None:
        curve_candidates = [
            binding
            for binding in bindings
            if isinstance(binding, dict)
            and str(binding.get("kind", "curve")).strip().lower() == "curve"
            and _binding_target_section_id(spec, binding) == section_id
            and str(binding.get("track_id", "")).strip() == track_id
            and str(binding.get("channel", "")).upper() == channel.upper()
        ]
        occurrence = curve_candidates.index(raw_binding)
        refs = authoring.list("curve_binding", section_id=section_id, track_id=track_id)
        matching_refs = [
            ref
            for ref in refs
            if str(
                authoring.get(
                    AuthoringTarget(
                        object_kind="curve_binding",
                        object_id=ref.object_id,
                        section_id=section_id,
                        track_id=track_id,
                    )
                ).channel
            ).upper()
            == channel.upper()
        ]
        if occurrence >= len(matching_refs):
            raise TemplateValidationError(
                f"Could not resolve canonical binding identity for {channel!r}."
            )
        target_binding_id = matching_refs[occurrence].object_id

    canonical_patch = deepcopy(patch)
    if "scale" in canonical_patch:
        canonical_patch["scale"] = _canonical_scale_patch(canonical_patch["scale"])
    if isinstance(canonical_patch.get("style"), dict):
        style_value = deepcopy(canonical_patch["style"])
        if "alpha" not in style_value and "opacity" in style_value:
            style_value["alpha"] = style_value.pop("opacity")
        else:
            style_value.pop("opacity", None)
        canonical_patch["style"] = style_value
    authoring.update(
        UpdateCurveBindingRequest(
            section_id=section_id,
            track_id=track_id,
            binding_id=target_binding_id,
            patch=CurveBindingPatch.model_validate(canonical_patch),
        )
    )
    updated = authoring.get(
        AuthoringTarget(
            object_kind="curve_binding",
            object_id=target_binding_id,
            section_id=section_id,
            track_id=track_id,
        )
    )
    if "label" in patch:
        if updated.label is None:
            raw_binding.pop("label", None)
        else:
            raw_binding["label"] = updated.label
    if "scale" in patch:
        if updated.scale is None:
            raw_binding.pop("scale", None)
        else:
            raw_binding["scale"] = _legacy_scale_from_authoring(updated.scale)
    if "style" in patch:
        raw_binding["style"] = _legacy_style_from_authoring(updated.style)
    if "reference_overlay" in patch:
        if updated.reference_overlay is None:
            raw_binding.pop("reference_overlay", None)
        else:
            raw_binding["reference_overlay"] = authoring_reference_overlay_to_mapping(
                updated.reference_overlay
            )
    if "wrap" in patch:
        raw_binding["wrap"] = updated.wrap
    if "render_mode" in patch:
        raw_binding["render_mode"] = updated.render_mode
    if "value_labels" in patch:
        raw_binding["value_labels"] = authoring_curve_value_labels_to_mapping(updated.value_labels)
    if "header_display" in patch:
        raw_binding["header_display"] = authoring_curve_header_display_to_mapping(
            updated.header_display
        )
    if "callouts" in patch:
        raw_binding["callouts"] = authoring_curve_callouts_to_mapping(updated.callouts)
    return True


def update_section(
    logfile_path: str,
    *,
    section_id: str,
    title: str | None = None,
    subtitle: str | None = None,
    depth_range: tuple[float, float] | None = None,
    depth_range_unit: str | None = None,
    root: str | Path | None = None,
) -> UpdatedSectionResult:
    """Update one draft section's title, subtitle, or depth range."""
    if title is None and subtitle is None and depth_range is None and depth_range_unit is None:
        raise TemplateValidationError("Provide at least one section setting to update.")
    if depth_range is None and depth_range_unit is not None:
        raise TemplateValidationError("depth_range_unit requires depth_range.")

    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_section(current_spec, section_id)
    normalized_range: tuple[float, float] | None = None
    if depth_range is not None:
        normalized_range, _ = _normalized_section_depth_range(
            depth_range,
            depth_range_unit=depth_range_unit,
            target_unit=_document_depth_unit(mapping),
        )

    _apply_canonical_section_update(
        mapping,
        section_id=section_id,
        title=title,
        subtitle=subtitle,
        depth_range=normalized_range,
    )

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    saved_section = _section_map_from_spec(saved_spec)[section_id]
    saved_track_ids = [
        str(track.get("id", ""))
        for track in list(saved_section.get("tracks", []))
        if isinstance(track, dict)
    ]
    return UpdatedSectionResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        title=str(saved_section.get("title", "")),
        subtitle=str(saved_section.get("subtitle", "")),
        depth_range=_section_depth_range(
            saved_section,
            default_depth_range=_document_default_depth_range(saved_spec),
        ),
        depth_range_unit=_normalized_depth_unit_text(
            dict(saved_spec.document.get("depth", {})).get("unit")
        ),
        track_ids=saved_track_ids,
    )


def set_page_layout(
    logfile_path: str,
    *,
    page_patch: dict[str, object] | None = None,
    render_patch: dict[str, object] | None = None,
    root: str | Path | None = None,
) -> PageLayoutResult:
    """Update one draft logfile's page and render layout settings."""
    if page_patch is None and render_patch is None:
        raise TemplateValidationError("Provide page_patch or render_patch.")
    page_patch = {} if page_patch is None else dict(page_patch)
    render_patch = {} if render_patch is None else dict(render_patch)
    if not page_patch and not render_patch:
        raise TemplateValidationError("Provide at least one page or render setting to update.")

    invalid_page = sorted(key for key in page_patch if key not in AUTHORING_PAGE_PATCH_KEYS)
    if invalid_page:
        raise TemplateValidationError(
            f"Unsupported page patch keys {invalid_page}. "
            f"Allowed keys: {sorted(AUTHORING_PAGE_PATCH_KEYS)}."
        )
    invalid_render = sorted(key for key in render_patch if key not in AUTHORING_RENDER_PATCH_KEYS)
    if invalid_render:
        raise TemplateValidationError(
            f"Unsupported render patch keys {invalid_render}. "
            f"Allowed keys: {sorted(AUTHORING_RENDER_PATCH_KEYS)}."
        )

    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    _, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    render_mapping = _logfile_mapping_render(mapping)

    if page_patch:
        _apply_canonical_page_update(mapping, patch=page_patch)

    for key, value in render_patch.items():
        if key == "output_path":
            resolved_output = _resolve_logfile_relative_user_path(
                str(value),
                logfile_path=resolved_logfile,
                root=server_root,
                context="render_patch.output_path",
            )
            render_mapping[key] = Path(
                os.path.relpath(resolved_output, start=resolved_logfile.parent)
            ).as_posix()
            continue
        if key == "dpi":
            render_mapping[key] = int(value)
            continue
        if key == "continuous_strip_page_height_mm":
            if value is None:
                render_mapping.pop(key, None)
            else:
                render_mapping[key] = float(value)

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    saved_mapping = report_to_dict(saved_spec)
    return PageLayoutResult(
        logfile_path=str(resolved_logfile),
        page=deepcopy(dict(saved_mapping.get("document", {}).get("page", {}))),
        render=deepcopy(dict(saved_mapping.get("render", {}))),
    )


def set_matplotlib_style(
    logfile_path: str,
    *,
    style_patch: dict[str, object],
    root: str | Path | None = None,
) -> MatplotlibStyleResult:
    """Deep-merge one report-wide Matplotlib style patch into a draft logfile."""
    if not style_patch:
        raise TemplateValidationError("Provide at least one Matplotlib style setting to update.")

    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    _, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    render_mapping = _logfile_mapping_render(mapping)
    matplotlib_mapping = render_mapping.get("matplotlib")
    if not isinstance(matplotlib_mapping, dict):
        matplotlib_mapping = {}
        render_mapping["matplotlib"] = matplotlib_mapping
    style_mapping = matplotlib_mapping.get("style")
    if not isinstance(style_mapping, dict):
        style_mapping = {}
    matplotlib_mapping["style"] = _merge_optional_patch(style_mapping, style_patch)

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    saved_render = _logfile_mapping_render(report_to_dict(saved_spec))
    saved_matplotlib = saved_render.get("matplotlib")
    if not isinstance(saved_matplotlib, dict):
        saved_matplotlib = {}
    saved_style = saved_matplotlib.get("style")
    if not isinstance(saved_style, dict):
        saved_style = {}
    return MatplotlibStyleResult(
        logfile_path=str(resolved_logfile),
        style=deepcopy(saved_style),
    )


def set_depth_axis(
    logfile_path: str,
    *,
    unit: str | None = None,
    scale: float | None = None,
    major_step: float | None = None,
    minor_step: float | None = None,
    root: str | Path | None = None,
) -> DepthAxisResult:
    """Update one draft logfile's document-level depth-axis settings."""
    if unit is None and scale is None and major_step is None and minor_step is None:
        raise TemplateValidationError("Provide at least one depth-axis setting to update.")

    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    _, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    depth_patch = {
        key: value
        for key, value in {
            "unit": unit,
            "scale": scale,
            "major_step": major_step,
            "minor_step": minor_step,
        }.items()
        if value is not None
    }
    _apply_canonical_depth_update(mapping, patch=depth_patch)

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    return DepthAxisResult(
        logfile_path=str(resolved_logfile),
        depth_axis=deepcopy(dict(saved_spec.document.get("depth", {}))),
    )


def set_section_view(
    logfile_path: str,
    *,
    section_id: str,
    title: str | None = None,
    subtitle: str | None = None,
    depth_range: tuple[float, float] | None = None,
    depth_range_unit: str | None = None,
    unit: str | None = None,
    scale: float | None = None,
    major_step: float | None = None,
    minor_step: float | None = None,
    page_patch: dict[str, object] | None = None,
    render_patch: dict[str, object] | None = None,
    root: str | Path | None = None,
) -> SectionViewResult:
    """Update one section window together with document view defaults in one save."""
    if (
        title is None
        and subtitle is None
        and depth_range is None
        and depth_range_unit is None
        and unit is None
        and scale is None
        and major_step is None
        and minor_step is None
        and page_patch is None
        and render_patch is None
    ):
        raise TemplateValidationError(
            "Provide at least one section, depth-axis, or page/render setting to update."
        )
    if depth_range is None and depth_range_unit is not None:
        raise TemplateValidationError("depth_range_unit requires depth_range.")

    page_patch = {} if page_patch is None else dict(page_patch)
    render_patch = {} if render_patch is None else dict(render_patch)
    invalid_page = sorted(key for key in page_patch if key not in AUTHORING_PAGE_PATCH_KEYS)
    if invalid_page:
        raise TemplateValidationError(
            f"Unsupported page patch keys {invalid_page}. "
            f"Allowed keys: {sorted(AUTHORING_PAGE_PATCH_KEYS)}."
        )
    invalid_render = sorted(key for key in render_patch if key not in AUTHORING_RENDER_PATCH_KEYS)
    if invalid_render:
        raise TemplateValidationError(
            f"Unsupported render patch keys {invalid_render}. "
            f"Allowed keys: {sorted(AUTHORING_RENDER_PATCH_KEYS)}."
        )

    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_section(current_spec, section_id)
    render_mapping = _logfile_mapping_render(mapping)

    target_depth_unit = str(unit) if unit is not None else _document_depth_unit(mapping)

    normalized_range: tuple[float, float] | None = None
    if depth_range is not None:
        normalized_range, _ = _normalized_section_depth_range(
            depth_range,
            depth_range_unit=depth_range_unit,
            target_unit=target_depth_unit,
        )
    if title is not None or subtitle is not None or normalized_range is not None:
        _apply_canonical_section_update(
            mapping,
            section_id=section_id,
            title=title,
            subtitle=subtitle,
            depth_range=normalized_range,
        )

    depth_patch = {
        key: value
        for key, value in {
            "unit": unit,
            "scale": scale,
            "major_step": major_step,
            "minor_step": minor_step,
        }.items()
        if value is not None
    }
    if depth_patch:
        _apply_canonical_depth_update(mapping, patch=depth_patch)
    if page_patch:
        _apply_canonical_page_update(mapping, patch=page_patch)

    for key, value in render_patch.items():
        if key == "output_path":
            resolved_output = _resolve_logfile_relative_user_path(
                str(value),
                logfile_path=resolved_logfile,
                root=server_root,
                context="render_patch.output_path",
            )
            render_mapping[key] = Path(
                os.path.relpath(resolved_output, start=resolved_logfile.parent)
            ).as_posix()
            continue
        if key == "dpi":
            render_mapping[key] = int(value)
            continue
        if key == "continuous_strip_page_height_mm":
            if value is None:
                render_mapping.pop(key, None)
            else:
                render_mapping[key] = float(value)

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    saved_mapping = report_to_dict(saved_spec)
    saved_section = _section_map_from_spec(saved_spec)[section_id]
    return SectionViewResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        title=str(saved_section.get("title", "")),
        subtitle=str(saved_section.get("subtitle", "")),
        depth_range=_section_depth_range(
            saved_section,
            default_depth_range=_document_default_depth_range(saved_spec),
        ),
        depth_range_unit=_normalized_depth_unit_text(
            dict(saved_spec.document.get("depth", {})).get("unit")
        ),
        depth_axis=deepcopy(dict(saved_spec.document.get("depth", {}))),
        page=deepcopy(dict(saved_mapping.get("document", {}).get("page", {}))),
        render=deepcopy(dict(saved_mapping.get("render", {}))),
    )


def add_track(
    logfile_path: str,
    *,
    section_id: str,
    id: str,
    title: str,
    kind: str,
    width_mm: float,
    x_scale: dict[str, object] | None = None,
    grid: dict[str, object] | None = None,
    track_header: dict[str, object] | None = None,
    reference: dict[str, object] | None = None,
    annotations: list[dict[str, object]] | None = None,
    root: str | Path | None = None,
) -> AddedTrackResult:
    """Append one track to a draft logfile and persist the validated result."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_section(current_spec, section_id)
    section = _logfile_mapping_section(mapping, section_id)
    tracks = _logfile_mapping_section_tracks(section, section_id=section_id)
    track_id = str(id).strip()
    if not track_id:
        raise TemplateValidationError("Track id must be non-empty.")
    existing_track_ids = [str(track.get("id", "")) for track in tracks if isinstance(track, dict)]
    if track_id in existing_track_ids:
        existing_track = next(
            track
            for track in tracks
            if isinstance(track, dict) and str(track.get("id", "")) == track_id
        )
        requested_track: dict[str, object] = {
            "id": track_id,
            "title": str(title),
            "kind": str(kind),
            "width_mm": float(width_mm),
        }
        optional_values = {
            "x_scale": x_scale,
            "grid": grid,
            "track_header": track_header,
            "reference": reference,
            "annotations": annotations,
        }
        for key, value in optional_values.items():
            if value is not None:
                requested_track[key] = (
                    _legacy_scale_payload(value) if key == "x_scale" else deepcopy(value)
                )

        conflicting_fields: list[str] = []
        for key, requested_value in requested_track.items():
            if key == "id":
                continue
            existing_value = existing_track.get(key)
            if key == "x_scale":
                existing_value = _legacy_scale_payload(existing_value)
            if existing_value != requested_value:
                conflicting_fields.append(key)
        if conflicting_fields:
            raise TemplateValidationError(
                f"Track {track_id!r} already exists in section {section_id!r} with "
                f"different properties ({', '.join(conflicting_fields)}). "
                "Use edit_track(operation='update') instead of add."
            )

        return AddedTrackResult(
            logfile_path=str(resolved_logfile),
            section_id=section_id,
            track_id=track_id,
            track_ids=existing_track_ids,
            track_count=len(existing_track_ids),
            changed=False,
            already_exists=True,
        )

    track_mapping: dict[str, object] = {
        "id": track_id,
        "title": str(title),
        "kind": str(kind),
        "width_mm": float(width_mm),
        "position": len(existing_track_ids) + 1,
    }
    if x_scale is not None:
        track_mapping["x_scale"] = _legacy_scale_payload(x_scale)
    if grid is not None:
        track_mapping["grid"] = deepcopy(grid)
    if track_header is not None:
        track_mapping["track_header"] = deepcopy(track_header)
    if reference is not None:
        track_mapping["reference"] = deepcopy(reference)
    if annotations is not None:
        track_mapping["annotations"] = deepcopy(annotations)
    tracks.append(track_mapping)

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    saved_section = _section_map_from_spec(saved_spec)[section_id]
    saved_track_ids = [
        str(track.get("id", ""))
        for track in list(saved_section.get("tracks", []))
        if isinstance(track, dict)
    ]
    return AddedTrackResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        track_id=track_id,
        track_ids=saved_track_ids,
        track_count=len(saved_track_ids),
        changed=True,
        already_exists=False,
    )


def update_track(
    logfile_path: str,
    *,
    section_id: str,
    track_id: str,
    patch: dict[str, object],
    root: str | Path | None = None,
) -> UpdatedTrackResult:
    """Patch one existing track in a draft logfile and persist the validated result."""
    invalid = sorted(key for key in patch if key not in AUTHORING_TRACK_PATCH_KEYS)
    if invalid:
        raise TemplateValidationError(
            f"Unsupported track patch keys {invalid}. "
            f"Allowed keys: {sorted(AUTHORING_TRACK_PATCH_KEYS)}."
        )

    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_track_ids(current_spec, section_id, [track_id])
    if not _apply_canonical_track_update(
        mapping,
        section_id=section_id,
        track_id=track_id,
        patch=patch,
    ):
        section = _logfile_mapping_section(mapping, section_id)
        tracks = _logfile_mapping_section_tracks(section, section_id=section_id)
        track_index = _find_track_index(tracks, section_id=section_id, track_id=track_id)
        track = tracks[track_index]
        if not isinstance(track, dict):
            raise RuntimeError("Expected a mapping track entry.")

        updated_track = deepcopy(track)
        for key, value in patch.items():
            if key in {"title", "kind"}:
                if value is None:
                    updated_track.pop(key, None)
                else:
                    updated_track[key] = str(value)
                continue
            if key == "width_mm":
                if value is None:
                    updated_track.pop(key, None)
                else:
                    updated_track[key] = float(value)
                continue
            if value is None:
                updated_track.pop(key, None)
                continue
            existing = updated_track.get(key)
            if isinstance(existing, dict) and isinstance(value, dict):
                updated_track[key] = _merge_optional_patch(existing, value)
                continue
            updated_track[key] = deepcopy(value)

        tracks[track_index] = updated_track

    # A track scale defines the shared grid coordinate system unless the
    # caller supplies an explicit grid patch. Keep the persisted grid mode in
    # sync for both canonical and legacy track updates.
    if "x_scale" in patch and "grid" not in patch:
        section = _logfile_mapping_section(mapping, section_id)
        tracks = _logfile_mapping_section_tracks(section, section_id=section_id)
        track_index = _find_track_index(tracks, section_id=section_id, track_id=track_id)
        track = tracks[track_index]
        if not isinstance(track, dict):
            raise RuntimeError("Expected a mapping track entry.")
        x_scale = track.get("x_scale")
        if isinstance(x_scale, dict):
            _sync_track_grid_to_x_scale(track, x_scale)

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    saved_section = _section_map_from_spec(saved_spec)[section_id]
    saved_tracks = list(saved_section.get("tracks", []))
    saved_track_index = _find_track_index(saved_tracks, section_id=section_id, track_id=track_id)
    saved_track = saved_tracks[saved_track_index]
    if not isinstance(saved_track, dict):
        raise RuntimeError("Expected a mapping track entry.")
    return UpdatedTrackResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        track_id=track_id,
        track=deepcopy(saved_track),
    )


def inspect_track_bindings(
    logfile_path: str,
    *,
    section_id: str,
    track_id: str,
    root: str | Path | None = None,
) -> TrackBindingsInspectionResult:
    """Return one track's current binding inventory and scale state."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    spec = load_logfile(resolved_logfile, allowed_root=server_root)
    _ensure_known_track_ids(spec, section_id, [track_id])
    mapping = report_to_dict(spec)
    section = _logfile_mapping_section(mapping, section_id)
    tracks = _logfile_mapping_section_tracks(section, section_id=section_id)
    track = tracks[_find_track_index(tracks, section_id=section_id, track_id=track_id)]
    if not isinstance(track, dict):
        raise RuntimeError("Expected a mapping track entry.")

    bindings_by_track = _binding_summaries_by_track(spec, _logfile_mapping_bindings(mapping))
    bindings = deepcopy(bindings_by_track.get(section_id, {}).get(track_id, []))
    curve_binding_count = sum(1 for binding in bindings if binding.get("kind") == "curve")
    raster_binding_count = sum(1 for binding in bindings if binding.get("kind") == "raster")

    available_channels: list[str] = []
    dataset_loaded = False
    dataset_message = ""
    try:
        datasets_by_section, _ = load_datasets_for_logfile(
            spec,
            base_dir=resolved_logfile.parent,
            allowed_root=server_root,
        )
    except (DependencyUnavailableError, FileNotFoundError, OSError, TemplateValidationError) as exc:
        dataset_message = str(exc)
    else:
        dataset_loaded = True
        dataset = datasets_by_section.get(section_id)
        if dataset is not None:
            available_channels = list(dataset.channels)

    return TrackBindingsInspectionResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        track_id=track_id,
        track=deepcopy(track),
        curve_binding_count=curve_binding_count,
        raster_binding_count=raster_binding_count,
        bindings=bindings,
        available_channels=available_channels,
        dataset_loaded=dataset_loaded,
        dataset_message=dataset_message,
    )


def set_track_scales(
    logfile_path: str,
    *,
    section_id: str,
    track_id: str,
    x_scale: dict[str, object] | None = None,
    curve_scale: dict[str, object] | None = None,
    channel_scales: dict[str, dict[str, object]] | None = None,
    sync_grid_to_scale: bool = True,
    root: str | Path | None = None,
) -> TrackScaleResult:
    """Update one track x_scale and one or more curve-binding scales in one save."""
    if x_scale is None and curve_scale is None and not channel_scales:
        raise ValueError("Provide at least one of x_scale, curve_scale, or channel_scales.")

    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_track_ids(current_spec, section_id, [track_id])
    section = _logfile_mapping_section(mapping, section_id)
    tracks = _logfile_mapping_section_tracks(section, section_id=section_id)
    track_index = _find_track_index(tracks, section_id=section_id, track_id=track_id)
    track = tracks[track_index]
    if not isinstance(track, dict):
        raise RuntimeError("Expected a mapping track entry.")

    if x_scale is not None:
        track["x_scale"] = _legacy_scale_payload(x_scale)
        if sync_grid_to_scale:
            _sync_track_grid_to_x_scale(track, track["x_scale"])

    bindings = _logfile_mapping_bindings(mapping)
    curve_indexes = _curve_binding_indexes_for_track(
        bindings,
        spec=current_spec,
        section_id=section_id,
        track_id=track_id,
    )
    if (curve_scale is not None or channel_scales) and not curve_indexes:
        raise TemplateValidationError(
            f"Track {track_id!r} in section {section_id!r} does not currently have curve bindings."
        )

    updated_channels: set[str] = set()
    if curve_scale is not None:
        for channel, binding_index in curve_indexes.items():
            bindings[binding_index]["scale"] = _legacy_scale_payload(curve_scale)
            updated_channels.add(channel)

    if channel_scales:
        missing = [
            channel
            for channel in channel_scales
            if str(channel).strip().upper() not in curve_indexes
        ]
        if missing:
            raise TemplateValidationError(
                f"Curve bindings {missing} were not found on track {track_id!r} in "
                f"section {section_id!r}. Available bound channels: {sorted(curve_indexes)}."
            )
        for channel, scale_patch in channel_scales.items():
            normalized_channel = str(channel).strip().upper()
            bindings[curve_indexes[normalized_channel]]["scale"] = _legacy_scale_payload(
                scale_patch
            )
            updated_channels.add(normalized_channel)

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    saved_mapping = report_to_dict(saved_spec)
    saved_section = _logfile_mapping_section(saved_mapping, section_id)
    saved_tracks = _logfile_mapping_section_tracks(saved_section, section_id=section_id)
    saved_track = saved_tracks[
        _find_track_index(saved_tracks, section_id=section_id, track_id=track_id)
    ]
    if not isinstance(saved_track, dict):
        raise RuntimeError("Expected a mapping track entry.")
    saved_bindings_by_track = _binding_summaries_by_track(
        saved_spec,
        _logfile_mapping_bindings(saved_mapping),
    )
    saved_bindings = [
        binding
        for binding in saved_bindings_by_track.get(section_id, {}).get(track_id, [])
        if str(binding.get("channel", "")).upper() in updated_channels
    ]
    saved_bindings.sort(key=lambda binding: str(binding.get("channel", "")))
    return TrackScaleResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        track_id=track_id,
        track=deepcopy(saved_track),
        updated_channels=sorted(updated_channels),
        bindings=deepcopy(saved_bindings),
    )


def add_annotation_object(
    logfile_path: str,
    *,
    section_id: str,
    track_id: str,
    annotation: dict[str, object],
    position: int | None = None,
    root: str | Path | None = None,
) -> AddedAnnotationObjectResult:
    """Append or insert one annotation object inside an annotation track."""
    if not annotation:
        raise TemplateValidationError("annotation must be a non-empty mapping.")

    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_track_ids(current_spec, section_id, [track_id])
    _, annotations = _annotation_track_entry(mapping, section_id=section_id, track_id=track_id)
    insert_index = len(annotations) if position is None else int(position)
    if insert_index < 0 or insert_index > len(annotations):
        raise TemplateValidationError(
            f"position {insert_index} is out of range for track {track_id!r} in "
            f"section {section_id!r}. Valid positions: 0..{len(annotations)}."
        )
    _apply_canonical_annotation_create(
        mapping,
        section_id=section_id,
        track_id=track_id,
        annotation=annotation,
    )
    annotations.insert(insert_index, deepcopy(annotation))

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    saved_mapping = report_to_dict(saved_spec)
    _, saved_annotations = _annotation_track_entry(
        saved_mapping,
        section_id=section_id,
        track_id=track_id,
    )
    saved_annotation = _annotation_at_index(
        saved_annotations,
        section_id=section_id,
        track_id=track_id,
        annotation_index=insert_index,
    )
    return AddedAnnotationObjectResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        track_id=track_id,
        annotation_index=insert_index,
        annotation_count=len(saved_annotations),
        annotation=deepcopy(saved_annotation),
    )


def update_annotation_object(
    logfile_path: str,
    *,
    section_id: str,
    track_id: str,
    annotation_index: int,
    patch: dict[str, object],
    root: str | Path | None = None,
) -> UpdatedAnnotationObjectResult:
    """Patch one annotation object inside an annotation track."""
    if not patch:
        raise TemplateValidationError("patch must contain at least one annotation field.")
    invalid = sorted(key for key in patch if key not in AUTHORING_ANNOTATION_PATCH_KEYS)
    if invalid:
        raise TemplateValidationError(
            f"Unsupported annotation patch keys {invalid}. "
            f"Allowed keys: {sorted(AUTHORING_ANNOTATION_PATCH_KEYS)}."
        )

    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_track_ids(current_spec, section_id, [track_id])
    _, annotations = _annotation_track_entry(mapping, section_id=section_id, track_id=track_id)
    annotation_mapping = _annotation_at_index(
        annotations,
        section_id=section_id,
        track_id=track_id,
        annotation_index=annotation_index,
    )
    if not _apply_canonical_annotation_update(
        mapping,
        section_id=section_id,
        track_id=track_id,
        annotation_index=annotation_index,
        annotation=annotation_mapping,
        patch=patch,
        annotations=annotations,
    ):
        annotations[annotation_index] = _merge_optional_patch(annotation_mapping, patch)

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    saved_mapping = report_to_dict(saved_spec)
    _, saved_annotations = _annotation_track_entry(
        saved_mapping,
        section_id=section_id,
        track_id=track_id,
    )
    saved_annotation = _annotation_at_index(
        saved_annotations,
        section_id=section_id,
        track_id=track_id,
        annotation_index=annotation_index,
    )
    return UpdatedAnnotationObjectResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        track_id=track_id,
        annotation_index=annotation_index,
        annotation_count=len(saved_annotations),
        annotation=deepcopy(saved_annotation),
    )


def remove_annotation_object(
    logfile_path: str,
    *,
    section_id: str,
    track_id: str,
    annotation_index: int,
    root: str | Path | None = None,
) -> RemovedAnnotationObjectResult:
    """Remove one annotation object from an annotation track."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_track_ids(current_spec, section_id, [track_id])
    _, annotations = _annotation_track_entry(mapping, section_id=section_id, track_id=track_id)
    _ = _annotation_at_index(
        annotations,
        section_id=section_id,
        track_id=track_id,
        annotation_index=annotation_index,
    )
    _apply_canonical_annotation_remove(
        mapping,
        section_id=section_id,
        track_id=track_id,
        annotation_index=annotation_index,
        annotations=annotations,
    )

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    saved_mapping = report_to_dict(saved_spec)
    _, saved_annotations = _annotation_track_entry(
        saved_mapping,
        section_id=section_id,
        track_id=track_id,
    )
    return RemovedAnnotationObjectResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        track_id=track_id,
        annotation_index=annotation_index,
        annotation_count=len(saved_annotations),
    )


def remove_track(
    logfile_path: str,
    *,
    section_id: str,
    track_id: str,
    remove_bindings: bool = True,
    root: str | Path | None = None,
) -> RemovedTrackResult:
    """Remove one track from a draft logfile and optionally remove its bindings."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_track_ids(current_spec, section_id, [track_id])
    section = _logfile_mapping_section(mapping, section_id)
    tracks = _logfile_mapping_section_tracks(section, section_id=section_id)
    track_index = _find_track_index(tracks, section_id=section_id, track_id=track_id)
    bindings = _logfile_mapping_bindings(mapping)
    matching_binding_indexes = [
        index
        for index, binding in enumerate(bindings)
        if isinstance(binding, dict)
        and _binding_targets_track(current_spec, binding, section_id=section_id, track_id=track_id)
    ]
    if matching_binding_indexes and not remove_bindings:
        raise TemplateValidationError(
            f"Track {track_id!r} in section {section_id!r} still has "
            f"{len(matching_binding_indexes)} bindings. Pass remove_bindings=True to remove them."
        )

    tracks.pop(track_index)
    _renumber_section_track_positions(tracks)
    removed_binding_count = 0
    if matching_binding_indexes:
        removed_binding_count = len(matching_binding_indexes)
        for binding_index in reversed(matching_binding_indexes):
            bindings.pop(binding_index)

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    saved_section = _section_map_from_spec(saved_spec)[section_id]
    saved_track_ids = [
        str(track.get("id", ""))
        for track in list(saved_section.get("tracks", []))
        if isinstance(track, dict)
    ]
    return RemovedTrackResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        track_id=track_id,
        track_ids=saved_track_ids,
        track_count=len(saved_track_ids),
        removed_binding_count=removed_binding_count,
    )


def bind_curve(
    logfile_path: str,
    *,
    section_id: str,
    track_id: str,
    channel: str,
    physical_ref: dict[str, object] | None = None,
    binding_id: str | None = None,
    label: str | None = None,
    style: dict[str, object] | None = None,
    scale: dict[str, object] | None = None,
    header_display: dict[str, object] | None = None,
    root: str | Path | None = None,
) -> BoundCurveResult:
    """Add one curve binding to a draft logfile and persist the validated result."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_track_ids(current_spec, section_id, [track_id])
    resolved_channel, selected_ref = _admit_new_physical_binding(
        current_spec,
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
        section_id=section_id,
        channel=channel,
        physical_ref=physical_ref,
    )
    bindings = _logfile_mapping_bindings(mapping)
    existing_matches = [
        binding
        for binding in bindings
        if isinstance(binding, dict)
        and str(binding.get("kind", "curve")).strip().lower() == "curve"
        and _binding_target_section_id(current_spec, binding) == section_id
        and str(binding.get("track_id", "")) == track_id
        and str(binding.get("channel", "")).upper() == resolved_channel.upper()
    ]
    if existing_matches and binding_id is None:
        raise TemplateValidationError(
            f"Curve binding for channel {resolved_channel!r} already exists on "
            f"track {track_id!r} in section {section_id!r}."
        )
    if binding_id is not None:
        normalized_binding_id = str(binding_id).strip()
        if not normalized_binding_id:
            raise TemplateValidationError("binding_id must be non-empty when provided.")
    else:
        normalized_binding_id = None

    binding: dict[str, object] = {
        "section": section_id,
        "track_id": track_id,
        "channel": resolved_channel,
        "kind": "curve",
        "physical_ref": selected_ref,
    }
    if normalized_binding_id is not None:
        binding["id"] = normalized_binding_id
    if label is not None:
        binding["label"] = label
    if style is not None:
        binding["style"] = _legacy_style_payload(style)
    if scale is not None:
        binding["scale"] = _legacy_scale_payload(scale)
    if header_display is not None:
        binding["header_display"] = deepcopy(header_display)

    if normalized_binding_id is not None:
        existing_binding = next(
            (
                existing
                for existing in bindings
                if isinstance(existing, dict)
                and str(existing.get("id", "")).strip() == normalized_binding_id
            ),
            None,
        )
        if existing_binding is not None:
            if _canonical_curve_binding_content(mapping, existing_binding) == (
                _canonical_curve_binding_content(mapping, binding)
            ):
                binding_count = _binding_counts_by_section(current_spec)[section_id]["curve"]
                return BoundCurveResult(
                    logfile_path=str(resolved_logfile),
                    section_id=section_id,
                    track_id=track_id,
                    channel=resolved_channel,
                    binding_kind="curve",
                    binding_count=binding_count,
                    changed=False,
                    already_exists=True,
                )
            raise TemplateValidationError(
                f"Curve binding id {normalized_binding_id!r} already exists with "
                "different properties. Use edit_curve_binding(operation='update') "
                "instead of add."
            )

    bindings.append(binding)

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
        validation_level="data",
    )
    binding_count = _binding_counts_by_section(saved_spec)[section_id]["curve"]
    return BoundCurveResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        track_id=track_id,
        channel=resolved_channel,
        binding_kind="curve",
        binding_count=binding_count,
        changed=True,
        already_exists=False,
    )


def add_curve_fill(
    logfile_path: str,
    *,
    section_id: str,
    track_id: str,
    channel: str,
    binding_id: str | None = None,
    kind: str,
    other_channel: str | None = None,
    other_element_id: str | None = None,
    baseline: dict[str, object] | None = None,
    label: str | None = None,
    color: str | None = None,
    alpha: float | None = None,
    crossover: dict[str, object] | None = None,
    root: str | Path | None = None,
) -> CurveFillResult:
    """Add or replace one curve-fill specification on an existing curve binding."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_track_ids(current_spec, section_id, [track_id])
    resolved_channel = _resolve_section_channel_name(
        current_spec,
        logfile_path=resolved_logfile,
        root=server_root,
        section_id=section_id,
        channel=channel,
    )
    bindings = _logfile_mapping_bindings(mapping)
    binding_index = _find_curve_binding_index(
        bindings,
        spec=current_spec,
        section_id=section_id,
        track_id=track_id,
        channel=resolved_channel,
        binding_id=binding_id,
    )
    binding = bindings[binding_index]
    if not isinstance(binding, dict):
        raise RuntimeError("Expected a mapping curve binding entry.")

    normalized_kind = str(kind).strip().lower()
    fill: dict[str, object] = {"kind": normalized_kind}
    if normalized_kind == "between_instances":
        if other_element_id is not None and other_channel is not None:
            raise TemplateValidationError(
                "Provide either other_element_id or other_channel "
                "for between_instances fills, not both."
            )
        if other_element_id is not None:
            fill["other_element_id"] = str(other_element_id).strip()
        elif other_channel is not None:
            resolved_other_channel = _resolve_section_channel_name(
                current_spec,
                logfile_path=resolved_logfile,
                root=server_root,
                section_id=section_id,
                channel=other_channel,
            )
            other_binding_index = _find_curve_binding_index(
                bindings,
                spec=current_spec,
                section_id=section_id,
                track_id=track_id,
                channel=resolved_other_channel,
            )
            _ = _ensure_curve_binding_element_id(
                bindings,
                binding_index=binding_index,
                track_id=track_id,
                channel=resolved_channel,
            )
            fill["other_element_id"] = _ensure_curve_binding_element_id(
                bindings,
                binding_index=other_binding_index,
                track_id=track_id,
                channel=resolved_other_channel,
            )
        else:
            raise TemplateValidationError(
                "between_instances fills require other_element_id or other_channel."
            )
    else:
        if other_channel is not None:
            fill["other_channel"] = _resolve_section_channel_name(
                current_spec,
                logfile_path=resolved_logfile,
                root=server_root,
                section_id=section_id,
                channel=other_channel,
            )
        if other_element_id is not None:
            fill["other_element_id"] = str(other_element_id)
    if baseline is not None:
        fill["baseline"] = deepcopy(baseline)
    if label is not None:
        fill["label"] = str(label)
    if color is not None:
        fill["color"] = str(color)
    if alpha is not None:
        fill["alpha"] = float(alpha)
    if crossover is not None:
        fill["crossover"] = deepcopy(crossover)

    authoring = AuthoringService.from_mapping(mapping)
    canonical_binding_id = _canonical_curve_binding_ref(
        authoring,
        spec=current_spec,
        bindings=bindings,
        binding_index=binding_index,
        section_id=section_id,
        track_id=track_id,
        channel=resolved_channel,
        binding_id=binding_id,
    )
    canonical_other_binding_id: str | None = None
    if normalized_kind in {
        AuthoringCurveFillKind.BETWEEN_CURVES.value,
        AuthoringCurveFillKind.BETWEEN_INSTANCES.value,
    }:
        if other_element_id is not None:
            other_id = str(other_element_id).strip()
            for ref in authoring.list("curve_binding", section_id=section_id, track_id=track_id):
                if ref.object_id == other_id:
                    canonical_other_binding_id = ref.object_id
                    break
            if canonical_other_binding_id is None:
                raise TemplateValidationError(
                    f"Curve binding id {other_element_id!r} was not found on track "
                    f"{track_id!r} in section {section_id!r}."
                )
        elif other_channel is not None:
            resolved_other_channel = _resolve_section_channel_name(
                current_spec,
                logfile_path=resolved_logfile,
                root=server_root,
                section_id=section_id,
                channel=other_channel,
            )
            other_binding_index = _find_curve_binding_index(
                bindings,
                spec=current_spec,
                section_id=section_id,
                track_id=track_id,
                channel=resolved_other_channel,
            )
            canonical_other_binding_id = _canonical_curve_binding_ref(
                authoring,
                spec=current_spec,
                bindings=bindings,
                binding_index=other_binding_index,
                section_id=section_id,
                track_id=track_id,
                channel=resolved_other_channel,
            )
        else:
            raise TemplateValidationError(f"{normalized_kind} fills require another curve binding.")

    canonical_baseline: AuthoringCurveFillBaselineSpec | None = None
    if normalized_kind == AuthoringCurveFillKind.BASELINE_SPLIT.value:
        if not isinstance(baseline, dict) or baseline.get("value") is None:
            raise TemplateValidationError("baseline_split fills require baseline.value.")
        try:
            canonical_baseline = AuthoringCurveFillBaselineSpec.model_validate(baseline)
        except (TypeError, ValueError, ValidationError) as exc:
            raise TemplateValidationError("Invalid baseline styling.") from exc

    try:
        canonical_crossover = AuthoringCurveFillCrossoverSpec.model_validate(crossover or {})
    except ValidationError as exc:
        raise TemplateValidationError("Invalid crossover styling.") from exc

    try:
        canonical_fill = CurveFillSpec(
            kind=AuthoringCurveFillKind(normalized_kind),
            binding_id=canonical_binding_id,
            other_binding_id=canonical_other_binding_id,
            baseline=canonical_baseline,
            label=label,
            color=color,
            alpha=alpha,
            crossover=canonical_crossover,
            extensions={"compatibility": {"legacy_fill": deepcopy(fill)}},
        )
    except (TypeError, ValueError, ValidationError) as exc:
        raise TemplateValidationError("Invalid canonical curve fill.") from exc
    authoring.create(
        CreateFillRequest(
            section_id=section_id,
            track_id=track_id,
            fill=canonical_fill,
        )
    )
    binding["fill"] = fill

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    saved_bindings = _logfile_mapping_bindings(report_to_dict(saved_spec))
    saved_binding_index = _find_curve_binding_index(
        saved_bindings,
        spec=saved_spec,
        section_id=section_id,
        track_id=track_id,
        channel=resolved_channel,
    )
    saved_binding = saved_bindings[saved_binding_index]
    if not isinstance(saved_binding, dict):
        raise RuntimeError("Expected a mapping curve binding entry.")
    saved_fill = saved_binding.get("fill")
    if not isinstance(saved_fill, dict):
        raise RuntimeError("Expected a mapping curve fill after saving.")
    return CurveFillResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        track_id=track_id,
        channel=resolved_channel,
        fill=deepcopy(saved_fill),
    )


def remove_curve_fill(
    logfile_path: str,
    *,
    section_id: str,
    track_id: str,
    channel: str,
    binding_id: str | None = None,
    root: str | Path | None = None,
) -> RemovedCurveFillResult:
    """Remove one explicit curve-fill specification from an existing curve binding."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_track_ids(current_spec, section_id, [track_id])
    bindings = _logfile_mapping_bindings(mapping)
    binding_index = _find_curve_binding_index(
        bindings,
        spec=current_spec,
        section_id=section_id,
        track_id=track_id,
        channel=channel,
        binding_id=binding_id,
    )
    binding = bindings[binding_index]
    if not isinstance(binding, dict):
        raise RuntimeError("Expected a mapping curve binding entry.")
    if "fill" not in binding:
        raise TemplateValidationError(
            f"Curve binding for channel {channel!r} on track {track_id!r} in "
            f"section {section_id!r} does not define a fill."
        )
    removed_channel = str(binding.get("channel", channel))
    authoring = AuthoringService.from_mapping(mapping)
    canonical_binding_id = _canonical_curve_binding_ref(
        authoring,
        spec=current_spec,
        bindings=bindings,
        binding_index=binding_index,
        section_id=section_id,
        track_id=track_id,
        channel=removed_channel,
        binding_id=binding_id,
    )
    fill_refs = [
        ref
        for ref in authoring.list("fill", section_id=section_id, track_id=track_id)
        if authoring.get(
            AuthoringTarget(
                object_kind="fill",
                object_id=ref.object_id,
                section_id=section_id,
                track_id=track_id,
            )
        ).binding_id
        == canonical_binding_id
    ]
    if len(fill_refs) != 1:
        raise TemplateValidationError(
            f"Expected one canonical fill for curve binding {removed_channel!r}; "
            f"found {len(fill_refs)}."
        )
    authoring.remove(
        RemoveRequest(
            target=AuthoringTarget(
                object_kind="fill",
                object_id=fill_refs[0].object_id,
                section_id=section_id,
                track_id=track_id,
            )
        )
    )
    binding.pop("fill", None)

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    saved_bindings = _logfile_mapping_bindings(report_to_dict(saved_spec))
    saved_binding_index = _find_curve_binding_index(
        saved_bindings,
        spec=saved_spec,
        section_id=section_id,
        track_id=track_id,
        channel=removed_channel,
        binding_id=binding_id,
    )
    saved_binding = saved_bindings[saved_binding_index]
    if not isinstance(saved_binding, dict):
        raise RuntimeError("Expected a mapping curve binding entry.")
    if "fill" in saved_binding:
        raise RuntimeError("Expected the curve fill to be removed after saving.")
    return RemovedCurveFillResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        track_id=track_id,
        channel=removed_channel,
    )


def bind_raster(
    logfile_path: str,
    *,
    section_id: str,
    track_id: str,
    channel: str,
    physical_ref: dict[str, object] | None = None,
    binding_id: str | None = None,
    label: str | None = None,
    style: dict[str, object] | None = None,
    profile: str | None = None,
    normalization: str | None = None,
    waveform_normalization: str | None = None,
    clip_percentiles: list[float] | tuple[float, float] | None = None,
    interpolation: str | None = None,
    show_raster: bool | None = None,
    raster_alpha: float | None = None,
    color_limits: list[float] | tuple[float, float] | None = None,
    colorbar: dict[str, object] | bool | None = None,
    sample_axis: dict[str, object] | bool | None = None,
    waveform: dict[str, object] | bool | None = None,
    root: str | Path | None = None,
) -> BoundRasterResult:
    """Add one raster binding to a draft logfile and persist the validated result."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_track_ids(current_spec, section_id, [track_id])
    resolved_channel, selected_ref = _admit_new_physical_binding(
        current_spec,
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
        section_id=section_id,
        channel=channel,
        physical_ref=physical_ref,
    )
    bindings = _logfile_mapping_bindings(mapping)
    if binding_id is None and any(
        isinstance(existing, dict)
        and str(existing.get("kind", "")).casefold() == "raster"
        and _binding_target_section_id(current_spec, existing) == section_id
        and str(existing.get("track_id", "")) == track_id
        and existing.get("physical_ref") == selected_ref
        for existing in bindings
    ):
        raise TemplateValidationError(
            f"Raster binding for channel {resolved_channel!r} already exists on "
            f"track {track_id!r} in section {section_id!r}."
        )

    binding: dict[str, object] = {
        "section": section_id,
        "track_id": track_id,
        "channel": resolved_channel,
        "kind": "raster",
        "physical_ref": selected_ref,
    }
    if binding_id is not None:
        binding["id"] = binding_id
    advanced_raster_fields = (
        waveform_normalization,
        clip_percentiles,
        interpolation,
        show_raster,
        color_limits,
        colorbar,
        sample_axis,
        waveform,
    )
    if all(value is None for value in advanced_raster_fields):
        canonical_style = None
        if style is not None:
            canonical_style = _canonical_style_patch(style)
            if canonical_style is None:
                raise TemplateValidationError(
                    "Unsupported style keys for canonical raster binding."
                )
        authoring = AuthoringService.from_mapping(mapping)
        existing_ids = {
            ref.object_id
            for ref in authoring.list("curve_binding", section_id=section_id, track_id=track_id)
        }
        existing_ids.update(
            ref.object_id
            for ref in authoring.list("raster_binding", section_id=section_id, track_id=track_id)
        )
        base_id = f"{section_id}.{track_id}.{resolved_channel}.raster"
        generated_id = binding_id or base_id
        suffix = 2
        if binding_id is not None and binding_id in existing_ids:
            raise TemplateValidationError(f"Binding id {binding_id!r} already exists.")
        while generated_id in existing_ids:
            generated_id = f"{base_id}.{suffix}"
            suffix += 1
        try:
            typed_binding = RasterBindingSpec(
                binding_id=generated_id,
                channel=resolved_channel,
                physical_ref=selected_ref,
                label=label,
                style=AuthoringStyle.model_validate(canonical_style or {}),
                profile=profile or "generic",
                normalization=normalization or "auto",
                alpha=1.0 if raster_alpha is None else raster_alpha,
            )
        except (TypeError, ValueError, ValidationError) as exc:
            raise TemplateValidationError("Invalid canonical raster binding.") from exc
        authoring.create(
            CreateRasterBindingRequest(
                section_id=section_id,
                track_id=track_id,
                binding=typed_binding,
            )
        )
        binding["id"] = generated_id
    if label is not None:
        binding["label"] = label
    if style is not None:
        binding["style"] = _legacy_style_payload(style)
    if profile is not None:
        binding["profile"] = str(profile)
    if normalization is not None:
        binding["normalization"] = str(normalization)
    if waveform_normalization is not None:
        binding["waveform_normalization"] = str(waveform_normalization)
    if clip_percentiles is not None:
        binding["clip_percentiles"] = list(clip_percentiles)
    if interpolation is not None:
        binding["interpolation"] = str(interpolation)
    if show_raster is not None:
        binding["show_raster"] = bool(show_raster)
    if raster_alpha is not None:
        binding["raster_alpha"] = float(raster_alpha)
    if color_limits is not None:
        binding["color_limits"] = list(color_limits)
    if colorbar is not None:
        binding["colorbar"] = deepcopy(colorbar)
    if sample_axis is not None:
        binding["sample_axis"] = _legacy_sample_axis_payload(sample_axis)
    if waveform is not None:
        binding["waveform"] = deepcopy(waveform)
    bindings.append(binding)

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
        validation_level="data",
    )
    binding_count = _binding_counts_by_section(saved_spec)[section_id]["raster"]
    return BoundRasterResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        track_id=track_id,
        channel=resolved_channel,
        binding_kind="raster",
        binding_count=binding_count,
    )


def update_curve_binding(
    logfile_path: str,
    *,
    section_id: str,
    track_id: str,
    channel: str,
    binding_id: str | None = None,
    replacement_channel: str | None = None,
    physical_ref: dict[str, object] | None = None,
    patch: dict[str, object],
    root: str | Path | None = None,
) -> UpdatedCurveBindingResult:
    """Patch one curve binding in a draft logfile and persist the validated result."""
    allowed_keys = {
        "label",
        "style",
        "scale",
        "header_display",
        "fill",
        "reference_overlay",
        "value_labels",
        "wrap",
        "render_mode",
        "callouts",
    }
    invalid = sorted(key for key in patch if key not in allowed_keys)
    if invalid:
        raise TemplateValidationError(
            f"Unsupported curve-binding patch keys {invalid}. Allowed keys: {sorted(allowed_keys)}."
        )

    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_track_ids(current_spec, section_id, [track_id])
    bindings = _logfile_mapping_bindings(mapping)
    binding_index = _find_curve_binding_index(
        bindings,
        spec=current_spec,
        section_id=section_id,
        track_id=track_id,
        channel=channel,
        binding_id=binding_id,
    )
    binding = bindings[binding_index]
    if not isinstance(binding, dict):
        raise RuntimeError("Expected a mapping curve binding entry.")
    if replacement_channel is not None or physical_ref is not None:
        replacement_channel, replacement_ref = _admit_new_physical_binding(
            current_spec,
            mapping,
            logfile_path=resolved_logfile,
            root=server_root,
            section_id=section_id,
            channel=replacement_channel or channel,
            physical_ref=physical_ref,
        )
    if not _apply_canonical_curve_binding_update(
        mapping,
        spec=current_spec,
        section_id=section_id,
        track_id=track_id,
        channel=channel,
        binding_id=binding_id,
        binding_index=binding_index,
        bindings=bindings,
        patch=patch,
    ):
        fallback_patch = deepcopy(patch)
        if "style" in fallback_patch:
            fallback_patch["style"] = _legacy_style_payload(fallback_patch["style"])
        bindings[binding_index] = _merge_optional_patch(binding, fallback_patch)

    if replacement_channel is not None:
        replacement = bindings[binding_index]
        replacement["channel"] = replacement_channel
        replacement["physical_ref"] = replacement_ref
        replacement.pop("legacy_mnemonic", None)

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    saved_bindings = _logfile_mapping_bindings(report_to_dict(saved_spec))
    saved_binding_index = _find_curve_binding_index(
        saved_bindings,
        spec=saved_spec,
        section_id=section_id,
        track_id=track_id,
        channel=replacement_channel or channel,
        binding_id=binding_id,
    )
    saved_binding = saved_bindings[saved_binding_index]
    if not isinstance(saved_binding, dict):
        raise RuntimeError("Expected a mapping curve binding entry.")
    return UpdatedCurveBindingResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        track_id=track_id,
        channel=str(saved_binding.get("channel", channel)),
        binding=deepcopy(saved_binding),
    )


def update_raster_binding(
    logfile_path: str,
    *,
    section_id: str,
    track_id: str,
    channel: str,
    binding_id: str | None = None,
    replacement_channel: str | None = None,
    physical_ref: dict[str, object] | None = None,
    patch: dict[str, object],
    root: str | Path | None = None,
) -> UpdatedRasterBindingResult:
    """Patch one raster binding in a draft logfile and persist the validated result."""
    invalid = sorted(key for key in patch if key not in AUTHORING_RASTER_BINDING_PATCH_KEYS)
    if invalid:
        raise TemplateValidationError(
            f"Unsupported raster-binding patch keys {invalid}. "
            f"Allowed keys: {sorted(AUTHORING_RASTER_BINDING_PATCH_KEYS)}."
        )

    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_track_ids(current_spec, section_id, [track_id])
    bindings = _logfile_mapping_bindings(mapping)
    binding_index = _find_raster_binding_index(
        bindings,
        spec=current_spec,
        section_id=section_id,
        track_id=track_id,
        channel=channel,
        binding_id=binding_id,
    )
    binding = bindings[binding_index]
    if not isinstance(binding, dict):
        raise RuntimeError("Expected a mapping raster binding entry.")
    if replacement_channel is not None or physical_ref is not None:
        replacement_channel, replacement_ref = _admit_new_physical_binding(
            current_spec,
            mapping,
            logfile_path=resolved_logfile,
            root=server_root,
            section_id=section_id,
            channel=replacement_channel or channel,
            physical_ref=physical_ref,
        )
    if not _apply_canonical_raster_binding_update(
        mapping,
        section_id=section_id,
        track_id=track_id,
        channel=channel,
        binding=binding,
        patch=patch,
    ):
        bindings[binding_index] = _merge_optional_patch(binding, patch)

    if replacement_channel is not None:
        replacement = bindings[binding_index]
        replacement["channel"] = replacement_channel
        replacement["physical_ref"] = replacement_ref
        replacement.pop("legacy_mnemonic", None)

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    saved_bindings = _logfile_mapping_bindings(report_to_dict(saved_spec))
    saved_binding_index = _find_raster_binding_index(
        saved_bindings,
        spec=saved_spec,
        section_id=section_id,
        track_id=track_id,
        channel=replacement_channel or channel,
        binding_id=binding_id,
    )
    saved_binding = saved_bindings[saved_binding_index]
    if not isinstance(saved_binding, dict):
        raise RuntimeError("Expected a mapping raster binding entry.")
    return UpdatedRasterBindingResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        track_id=track_id,
        channel=str(saved_binding.get("channel", channel)),
        binding=deepcopy(saved_binding),
    )


def remove_curve_binding(
    logfile_path: str,
    *,
    section_id: str,
    track_id: str,
    channel: str,
    binding_id: str | None = None,
    root: str | Path | None = None,
) -> RemovedCurveBindingResult:
    """Remove one existing curve binding from a draft logfile."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_track_ids(current_spec, section_id, [track_id])
    bindings = _logfile_mapping_bindings(mapping)
    binding_index = _find_curve_binding_index(
        bindings,
        spec=current_spec,
        section_id=section_id,
        track_id=track_id,
        channel=channel,
        binding_id=binding_id,
    )
    binding = bindings[binding_index]
    if not isinstance(binding, dict):
        raise RuntimeError("Expected a mapping curve binding entry.")
    removed_channel = str(binding.get("channel", channel))
    bindings.pop(binding_index)

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    binding_count = _binding_counts_by_section(saved_spec)[section_id]["curve"]
    return RemovedCurveBindingResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        track_id=track_id,
        channel=removed_channel,
        binding_kind="curve",
        binding_count=binding_count,
    )


def remove_raster_binding(
    logfile_path: str,
    *,
    section_id: str,
    track_id: str,
    channel: str,
    binding_id: str | None = None,
    root: str | Path | None = None,
) -> RemovedRasterBindingResult:
    """Remove one existing raster binding from a draft logfile."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_track_ids(current_spec, section_id, [track_id])
    bindings = _logfile_mapping_bindings(mapping)
    binding_index = _find_raster_binding_index(
        bindings,
        spec=current_spec,
        section_id=section_id,
        track_id=track_id,
        channel=channel,
        binding_id=binding_id,
    )
    binding = bindings[binding_index]
    if not isinstance(binding, dict):
        raise RuntimeError("Expected a mapping raster binding entry.")
    removed_channel = str(binding.get("channel", channel))
    bindings.pop(binding_index)

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    binding_count = _binding_counts_by_section(saved_spec)[section_id]["raster"]
    return RemovedRasterBindingResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        track_id=track_id,
        channel=removed_channel,
        binding_kind="raster",
        binding_count=binding_count,
    )


def clear_track_bindings(
    logfile_path: str,
    *,
    section_id: str,
    track_id: str,
    root: str | Path | None = None,
) -> ClearedTrackBindingsResult:
    """Remove all curve and raster bindings that target one track."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_track_ids(current_spec, section_id, [track_id])
    bindings = _logfile_mapping_bindings(mapping)

    retained_bindings: list[dict[str, object]] = []
    removed_curve_binding_count = 0
    removed_raster_binding_count = 0
    for binding in bindings:
        if not isinstance(binding, dict):
            retained_bindings.append(binding)
            continue
        if not _binding_targets_track(
            current_spec,
            binding,
            section_id=section_id,
            track_id=track_id,
        ):
            retained_bindings.append(binding)
            continue
        kind = str(binding.get("kind", "curve")).strip().lower()
        if kind == "raster":
            removed_raster_binding_count += 1
        else:
            removed_curve_binding_count += 1

    if removed_curve_binding_count == 0 and removed_raster_binding_count == 0:
        raise TemplateValidationError(
            f"Track {track_id!r} in section {section_id!r} does not have any bindings to clear."
        )

    binding_container = mapping.setdefault("document", {}).setdefault("bindings", {})
    if not isinstance(binding_container, dict):
        raise RuntimeError("Expected document.bindings to be a mapping.")
    binding_container["channels"] = retained_bindings

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    binding_counts = _binding_counts_by_section(saved_spec)[section_id]
    return ClearedTrackBindingsResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        track_id=track_id,
        removed_curve_binding_count=removed_curve_binding_count,
        removed_raster_binding_count=removed_raster_binding_count,
        remaining_curve_binding_count=binding_counts["curve"],
        remaining_raster_binding_count=binding_counts["raster"],
    )


def move_track(
    logfile_path: str,
    *,
    section_id: str,
    track_id: str,
    before_track_id: str | None = None,
    after_track_id: str | None = None,
    position: int | None = None,
    root: str | Path | None = None,
) -> MovedTrackResult:
    """Reorder one track inside a draft logfile and persist the validated result."""
    target_count = sum(value is not None for value in (before_track_id, after_track_id, position))
    if target_count != 1:
        raise ValueError("Provide exactly one of before_track_id, after_track_id, or position.")

    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    _ensure_known_track_ids(current_spec, section_id, [track_id])
    section = _logfile_mapping_section(mapping, section_id)
    tracks = _logfile_mapping_section_tracks(section, section_id=section_id)
    track_ids = [str(track.get("id", "")) for track in tracks if isinstance(track, dict)]
    source_index = track_ids.index(track_id)
    moving_track = tracks.pop(source_index)
    remaining_track_ids = [str(track.get("id", "")) for track in tracks if isinstance(track, dict)]

    insert_index: int
    if before_track_id is not None:
        if before_track_id == track_id:
            raise TemplateValidationError("before_track_id must differ from track_id.")
        if before_track_id not in remaining_track_ids:
            raise TemplateValidationError(
                "Unknown before_track_id "
                f"{before_track_id!r}. Available tracks: {remaining_track_ids}."
            )
        insert_index = remaining_track_ids.index(before_track_id)
    elif after_track_id is not None:
        if after_track_id == track_id:
            raise TemplateValidationError("after_track_id must differ from track_id.")
        if after_track_id not in remaining_track_ids:
            raise TemplateValidationError(
                "Unknown after_track_id "
                f"{after_track_id!r}. Available tracks: {remaining_track_ids}."
            )
        insert_index = remaining_track_ids.index(after_track_id) + 1
    else:
        assert position is not None
        if position < 1 or position > len(track_ids):
            raise ValueError(f"position must be between 1 and {len(track_ids)}.")
        insert_index = position - 1

    tracks.insert(insert_index, moving_track)
    _renumber_section_track_positions(tracks)

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    saved_section = _section_map_from_spec(saved_spec)[section_id]
    saved_track_ids = [
        str(track.get("id", ""))
        for track in list(saved_section.get("tracks", []))
        if isinstance(track, dict)
    ]
    return MovedTrackResult(
        logfile_path=str(resolved_logfile),
        section_id=section_id,
        track_id=track_id,
        track_ids=saved_track_ids,
        track_count=len(saved_track_ids),
    )


def set_heading_content(
    logfile_path: str,
    *,
    patch: dict[str, object],
    root: str | Path | None = None,
) -> HeadingContentResult:
    """Patch the report heading block inside a draft logfile."""
    allowed_keys = {
        "enabled",
        "provider_name",
        "general_fields",
        "service_titles",
        "detail",
        "tail_enabled",
    }
    invalid = sorted(key for key in patch if key not in allowed_keys)
    if invalid:
        raise TemplateValidationError(
            f"Unsupported heading patch keys {invalid}. Allowed keys: {sorted(allowed_keys)}."
        )

    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    _, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    layout = _logfile_mapping_layout(mapping)
    current_heading = layout.get("heading")
    if not isinstance(current_heading, dict):
        current_heading = {}
    updated_heading = _merge_optional_patch(current_heading, patch)
    if "enabled" not in updated_heading:
        updated_heading["enabled"] = True
    layout["heading"] = updated_heading

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    saved_layout = dict(saved_spec.document.get("layout", {}))
    saved_heading = deepcopy(dict(saved_layout.get("heading", {})))
    return HeadingContentResult(
        logfile_path=str(resolved_logfile),
        has_heading=bool(saved_heading),
        has_tail=_layout_has_tail(saved_layout),
        heading=saved_heading,
    )


def update_header_slot(
    logfile_path: str,
    *,
    slot_id: str,
    patch: dict[str, object],
    root: str | Path | None = None,
) -> UpdatedHeaderObjectResult:
    """Update one general/detail header value without replacing its header."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    _, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    authoring = AuthoringService.from_mapping(mapping)
    updated = authoring.update(
        UpdateHeaderSlotRequest(
            slot_id=slot_id,
            patch=HeaderValuePatch.model_validate(patch),
        )
    )
    canonical_mapping = authoring_document_to_logfile_mapping(authoring.document)
    _persist_validated_logfile_mapping(
        canonical_mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    return UpdatedHeaderObjectResult(
        logfile_path=str(resolved_logfile),
        object_kind="header_slot",
        slot_id=slot_id,
        object=updated.model_dump(mode="json", exclude={"extensions"}),
    )


def update_service_title(
    logfile_path: str,
    *,
    slot_id: str,
    patch: dict[str, object],
    root: str | Path | None = None,
) -> UpdatedHeaderObjectResult:
    """Update one service title without replacing sibling header objects."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    _, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    authoring = AuthoringService.from_mapping(mapping)
    updated = authoring.update(
        UpdateServiceTitleRequest(
            slot_id=slot_id,
            patch=ServiceTitlePatch.model_validate(patch),
        )
    )
    canonical_mapping = authoring_document_to_logfile_mapping(authoring.document)
    _persist_validated_logfile_mapping(
        canonical_mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    return UpdatedHeaderObjectResult(
        logfile_path=str(resolved_logfile),
        object_kind="service_title",
        slot_id=slot_id,
        object=updated.model_dump(mode="json", exclude={"extensions"}),
    )


def set_remarks_content(
    logfile_path: str,
    *,
    remarks: list[dict[str, object]],
    root: str | Path | None = None,
) -> RemarksContentResult:
    """Replace the first-page remarks block inside a draft logfile."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    _, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    if not _apply_canonical_remarks(mapping, remarks=remarks):
        layout = _logfile_mapping_layout(mapping)
        layout["remarks"] = deepcopy(remarks)

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    saved_layout = dict(saved_spec.document.get("layout", {}))
    saved_remarks = deepcopy(list(saved_layout.get("remarks", [])))
    return RemarksContentResult(
        logfile_path=str(resolved_logfile),
        remarks_count=len(saved_remarks),
        remarks=saved_remarks,
    )


def _preserve_literal_heading_values(
    previous_heading: dict[str, object],
    next_heading: dict[str, object],
) -> int:
    """Copy literal heading values into one replacement heading scaffold when possible."""
    previous_targets = _heading_target_descriptors(
        previous_heading,
        slot_prefix="document.layout.heading",
    )
    next_targets = _heading_target_descriptors(
        next_heading,
        slot_prefix="document.layout.heading",
    )
    next_by_identity = {
        (target.target_kind, _normalize_header_lookup(target.target_key)): target
        for target in next_targets
    }
    next_by_lookup: dict[str, list[_HeaderAssignmentTarget]] = {}
    for target in next_targets:
        for lookup_key in target.lookup_keys:
            next_by_lookup.setdefault(lookup_key, []).append(target)

    preserved = 0
    for previous_target in previous_targets:
        if not _header_slot_is_filled(
            previous_target.current_mode,
            previous_target.current_value,
        ):
            continue
        if previous_target.current_value is None:
            continue
        matching_target = next_by_identity.get(
            (
                previous_target.target_kind,
                _normalize_header_lookup(previous_target.target_key),
            )
        )
        if matching_target is None:
            lookup_matches: list[_HeaderAssignmentTarget] = []
            for lookup_key in previous_target.lookup_keys:
                lookup_matches.extend(next_by_lookup.get(lookup_key, []))
            unique_matches = []
            seen_ids: set[int] = set()
            for candidate in lookup_matches:
                candidate_id = id(candidate)
                if candidate_id in seen_ids:
                    continue
                seen_ids.add(candidate_id)
                unique_matches.append(candidate)
            if len(unique_matches) == 1:
                matching_target = unique_matches[0]
        if matching_target is None:
            continue
        _apply_header_target_value(next_heading, matching_target, previous_target.current_value)
        matching_target.current_mode = "literal"
        matching_target.current_value = previous_target.current_value
        preserved += 1
    return preserved


def inspect_header_archetypes(
    *,
    archetype_id: str | None = None,
) -> HeaderArchetypesResult:
    """Return one deterministic header-archetype catalog or a single selected entry."""
    if archetype_id is None:
        archetypes = _header_archetypes_catalog()
        selected_archetype_id = None
    else:
        selected_heading = header_archetype_heading(archetype_id)
        catalog_entry = next(
            entry
            for entry in _header_archetypes_catalog()
            if str(entry.get("id", "")).strip().lower() == str(archetype_id).strip().lower()
        )
        catalog_entry["heading"] = selected_heading
        archetypes = [catalog_entry]
        selected_archetype_id = str(catalog_entry["id"])
    return HeaderArchetypesResult(
        selected_archetype_id=selected_archetype_id,
        archetypes=archetypes,
        resource_uris=[
            "wellplot://authoring/catalog/header-archetypes.json",
            "wellplot://authoring/catalog/header-fields.json",
            "wellplot://authoring/catalog/header-key-aliases.json",
        ],
    )


def inspect_packet_blueprints(
    *,
    blueprint_id: str | None = None,
) -> PacketBlueprintsResult:
    """Return one deterministic packet-blueprint catalog or a selected entry."""
    if blueprint_id is None:
        blueprints = packet_blueprint_catalog()
        selected_blueprint_id = None
    else:
        selected_blueprint = packet_blueprint_spec(blueprint_id)
        blueprints = [selected_blueprint]
        selected_blueprint_id = str(selected_blueprint["id"])
    return PacketBlueprintsResult(
        selected_blueprint_id=selected_blueprint_id,
        blueprints=blueprints,
        resource_uris=["wellplot://authoring/catalog/packet-blueprints.json"],
    )


def apply_header_archetype(
    logfile_path: str,
    *,
    archetype_id: str,
    preserve_existing_values: bool = True,
    root: str | Path | None = None,
) -> AppliedHeaderArchetypeResult:
    """Replace one draft heading scaffold with a shipped deterministic archetype."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    _, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    layout = _logfile_mapping_layout(mapping)
    current_heading_raw = layout.get("heading")
    current_heading = dict(current_heading_raw) if isinstance(current_heading_raw, dict) else {}
    next_heading = header_archetype_heading(archetype_id)
    preserved_assignment_count = 0
    if preserve_existing_values and current_heading:
        preserved_assignment_count = _preserve_literal_heading_values(current_heading, next_heading)
    layout["heading"] = next_heading

    _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
    )
    heading_slots = inspect_heading_slots(logfile_path=str(resolved_logfile), root=server_root)
    return AppliedHeaderArchetypeResult(
        logfile_path=str(resolved_logfile),
        archetype_id=str(archetype_id).strip(),
        preserved_assignment_count=preserved_assignment_count,
        heading_summary=_heading_summary_payload(heading_slots),
    )


def inspect_heading_slots(
    *,
    logfile_path: str | None = None,
    template_path: str | None = None,
    root: str | Path | None = None,
) -> HeadingSlotsResult:
    """Inspect precise heading, detail-table, and remarks slots for one target."""
    if logfile_path is not None and template_path is not None:
        raise ValueError("Provide at most one of logfile_path or template_path.")

    server_root = resolve_server_root(root)
    target_kind = "catalog"
    target_path: str | None = None
    layout: dict[str, object] = {}
    if logfile_path is not None:
        target_kind = "logfile"
        resolved_logfile = _resolve_user_path(
            logfile_path,
            root=server_root,
            context="logfile_path",
        )
        _, mapping = _normalize_logfile_mapping_from_path(
            resolved_logfile,
            allowed_root=server_root,
        )
        layout = _logfile_mapping_layout(mapping)
        target_path = str(resolved_logfile)
    elif template_path is not None:
        target_kind = "template"
        resolved_template = _resolve_user_path(
            template_path,
            root=server_root,
            context="template_path",
        )
        layout = _logfile_mapping_layout(_raw_yaml_mapping_from_path(resolved_template))
        target_path = str(resolved_template)

    heading_raw = layout.get("heading")
    heading = dict(heading_raw) if isinstance(heading_raw, dict) else {}
    remarks_raw = layout.get("remarks")
    remarks = deepcopy(list(remarks_raw)) if isinstance(remarks_raw, list) else []
    tail_raw = layout.get("tail")
    tail = deepcopy(dict(tail_raw)) if isinstance(tail_raw, dict) else {}
    slot_prefix = "document.layout.heading"
    return HeadingSlotsResult(
        target_kind=target_kind,
        target_path=target_path,
        has_heading=bool(heading),
        has_remarks=bool(remarks),
        has_tail=_layout_has_tail(layout),
        provider_slots=_heading_provider_slots(heading, slot_prefix=slot_prefix),
        general_field_slots=_heading_general_field_slots(
            heading,
            slot_prefix=slot_prefix,
            target_kind=target_kind,
        ),
        service_title_slots=_heading_service_title_slots(
            heading,
            slot_prefix=slot_prefix,
            target_kind=target_kind,
        ),
        detail_slots=_heading_detail_slots(heading, slot_prefix=slot_prefix),
        remarks_capabilities=_remarks_capabilities(layout),
        current_values={
            "heading": deepcopy(heading),
            "remarks": remarks,
            "tail": tail,
        },
        resource_uris=_heading_slot_resource_uris(),
    )


def preview_header_mapping(
    logfile_path: str,
    *,
    values: dict[str, object],
    overwrite_policy: str = "fill_empty",
    root: str | Path | None = None,
) -> HeaderMappingPreviewResult:
    """Dry-run heading/report value assignment without mutating the draft logfile."""
    if overwrite_policy not in AUTHORING_HEADER_OVERWRITE_POLICIES:
        raise ValueError(
            f"overwrite_policy must be one of {list(AUTHORING_HEADER_OVERWRITE_POLICIES)}."
        )
    if not isinstance(values, dict):
        raise ValueError("values must be a mapping of extracted header keys to values.")

    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    _, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    layout = _logfile_mapping_layout(mapping)
    current_heading_raw = layout.get("heading")
    current_heading = dict(current_heading_raw) if isinstance(current_heading_raw, dict) else {}
    predicted_heading = deepcopy(current_heading)
    targets = _heading_target_descriptors(predicted_heading, slot_prefix="document.layout.heading")
    targets_by_lookup: dict[str, list[_HeaderAssignmentTarget]] = {}
    for target in targets:
        for lookup_key in target.lookup_keys:
            targets_by_lookup.setdefault(lookup_key, []).append(target)

    warnings: list[str] = []
    if overwrite_policy == "merge_lists":
        warnings.append(
            "overwrite_policy='merge_lists' currently behaves like 'replace' for scalar "
            "heading and detail slots."
        )

    resolved_assignments: list[dict[str, object]] = []
    unmatched_values: list[dict[str, object]] = []
    conflicting_values: list[dict[str, object]] = []
    effective_policy = "replace" if overwrite_policy == "merge_lists" else overwrite_policy

    for input_key, raw_value in values.items():
        input_value = _coerce_header_assignment_value(raw_value)
        if input_value is None:
            unmatched_values.append(
                {
                    "input_key": str(input_key),
                    "input_value": raw_value,
                    "reason": "Unsupported value type. Use scalar string, number, or boolean data.",
                }
            )
            continue

        lookup_key = _normalize_header_lookup(input_key)
        matches = _resolve_header_targets(str(input_key), targets, targets_by_lookup)
        exact_matches = targets_by_lookup.get(lookup_key, [])
        if exact_matches and _should_mirror_header_matches(lookup_key, exact_matches):
            matches = exact_matches
        if not matches:
            unmatched_values.append(
                {
                    "input_key": str(input_key),
                    "input_value": input_value,
                }
            )
            continue

        if len(matches) > 1 and not _should_mirror_header_matches(lookup_key, matches):
            clarification_question, candidate_labels = _header_ambiguity_question(
                input_key,
                input_value,
                matches,
            )
            conflicting_values.append(
                {
                    "input_key": str(input_key),
                    "input_value": input_value,
                    "reason": clarification_question,
                    "clarification_question": clarification_question,
                    "candidate_labels": candidate_labels,
                    "candidate_targets": [
                        {
                            "target_kind": match.target_kind,
                            "target_key": match.target_key,
                            "display_label": match.display_label,
                            "slot_path": match.slot_path,
                        }
                        for match in matches
                    ],
                }
            )
            continue

        for target in matches:
            if target.current_value == input_value:
                resolved_assignments.append(
                    {
                        "input_key": str(input_key),
                        "input_value": input_value,
                        "target_kind": target.target_kind,
                        "target_key": target.target_key,
                        "display_label": target.display_label,
                        "slot_path": target.slot_path,
                        "previous_mode": target.current_mode,
                        "previous_value": target.current_value,
                        "action": "unchanged",
                    }
                )
                continue

            if effective_policy == "fill_empty" and _header_slot_is_filled(
                target.current_mode,
                target.current_value,
            ):
                conflicting_values.append(
                    {
                        "input_key": str(input_key),
                        "input_value": input_value,
                        "target_kind": target.target_kind,
                        "target_key": target.target_key,
                        "display_label": target.display_label,
                        "slot_path": target.slot_path,
                        "existing_value": target.current_value,
                        "reason": "Target already has an explicit literal value.",
                    }
                )
                continue

            action = "replace" if target.current_value not in (None, "") else "set"
            _apply_header_target_value(predicted_heading, target, input_value)
            resolved_assignments.append(
                {
                    "input_key": str(input_key),
                    "input_value": input_value,
                    "target_kind": target.target_kind,
                    "target_key": target.target_key,
                    "display_label": target.display_label,
                    "slot_path": target.slot_path,
                    "previous_mode": target.current_mode,
                    "previous_value": target.current_value,
                    "action": action,
                }
            )
            target.current_mode = "literal"
            target.current_value = input_value

    if not targets:
        warnings.append("The draft does not expose any heading slots that can receive values.")

    return HeaderMappingPreviewResult(
        logfile_path=str(resolved_logfile),
        overwrite_policy=overwrite_policy,
        resolved_assignments=resolved_assignments,
        unmatched_values=unmatched_values,
        conflicting_values=conflicting_values,
        warnings=warnings,
        predicted_heading_patch=_predicted_heading_patch(current_heading, predicted_heading),
    )


def _heading_summary_payload(slots: HeadingSlotsResult) -> dict[str, object]:
    return {
        "has_heading": slots.has_heading,
        "has_remarks": slots.has_remarks,
        "has_tail": slots.has_tail,
        "provider_slots": deepcopy(slots.provider_slots),
        "general_field_slots": deepcopy(slots.general_field_slots),
        "service_title_slots": deepcopy(slots.service_title_slots),
        "detail_slots": deepcopy(slots.detail_slots),
        "remarks_capabilities": deepcopy(slots.remarks_capabilities),
        "current_values": deepcopy(slots.current_values),
    }


def apply_header_values(
    logfile_path: str,
    *,
    values: dict[str, object],
    overwrite_policy: str = "fill_empty",
    root: str | Path | None = None,
) -> AppliedHeaderValuesResult:
    """Apply deterministic heading/report value assignment to a mutable draft logfile."""
    preview = preview_header_mapping(
        logfile_path,
        values=values,
        overwrite_policy=overwrite_policy,
        root=root,
    )
    warnings = list(preview.warnings)
    applied_assignments = [
        deepcopy(entry)
        for entry in preview.resolved_assignments
        if str(entry.get("action", "")).strip().lower() != "unchanged"
    ]
    skipped_assignments: list[dict[str, object]] = [
        {
            "input_key": str(entry.get("input_key", "")),
            "input_value": deepcopy(entry.get("input_value")),
            "status": "unchanged",
            "reason": "Target already contains the requested value.",
            "target_kind": entry.get("target_kind"),
            "target_key": entry.get("target_key"),
            "display_label": entry.get("display_label"),
            "slot_path": entry.get("slot_path"),
        }
        for entry in preview.resolved_assignments
        if str(entry.get("action", "")).strip().lower() == "unchanged"
    ]
    skipped_assignments.extend(
        {
            "input_key": str(entry.get("input_key", "")),
            "input_value": deepcopy(entry.get("input_value")),
            "status": "unmatched",
            "reason": str(entry.get("reason", "No matching heading slot was found.")),
        }
        for entry in preview.unmatched_values
    )
    skipped_assignments.extend(
        {
            "input_key": str(entry.get("input_key", "")),
            "input_value": deepcopy(entry.get("input_value")),
            "status": "conflict",
            "reason": str(entry.get("reason", "The target could not be updated safely.")),
            "target_kind": entry.get("target_kind"),
            "target_key": entry.get("target_key"),
            "display_label": entry.get("display_label"),
            "slot_path": entry.get("slot_path"),
            "existing_value": deepcopy(entry.get("existing_value")),
            "clarification_question": entry.get("clarification_question"),
            "candidate_labels": deepcopy(entry.get("candidate_labels")),
            "candidate_targets": deepcopy(entry.get("candidate_targets")),
        }
        for entry in preview.conflicting_values
    )

    if preview.predicted_heading_patch:
        set_heading_content(
            preview.logfile_path,
            patch=preview.predicted_heading_patch,
            root=root,
        )
    else:
        warnings.append("No header values were applied.")

    heading_slots = inspect_heading_slots(
        logfile_path=preview.logfile_path,
        root=root,
    )
    return AppliedHeaderValuesResult(
        logfile_path=preview.logfile_path,
        overwrite_policy=overwrite_policy,
        applied_assignments=applied_assignments,
        skipped_assignments=skipped_assignments,
        warnings=warnings,
        heading_summary=_heading_summary_payload(heading_slots),
    )


def parse_key_value_text(
    source_text: str,
    *,
    format_hint: str | None = None,
) -> ParsedKeyValueTextResult:
    """Parse a simple key-value text block into ordered pairs without slot mapping."""
    normalized_hint = _normalize_key_value_format_hint(format_hint)
    warnings: list[str] = []
    if normalized_hint == "auto":
        candidates = ["colon", "equals", "tsv", "csv"]
        ranked: list[
            tuple[int, int, int, str, list[dict[str, object]], list[dict[str, object]]]
        ] = []
        for rank, candidate in enumerate(candidates):
            pairs, unparsed_lines = _parse_key_value_text_with_format(
                source_text,
                format_name=candidate,
            )
            ranked.append(
                (len(pairs), -len(unparsed_lines), -rank, candidate, pairs, unparsed_lines)
            )
        best = max(ranked, key=lambda item: item[:3])
        pairs = best[4]
        unparsed_lines = best[5]
        if best[0] == 0:
            warnings.append("No supported key-value pattern was detected in the provided text.")
            return ParsedKeyValueTextResult(
                pairs=[],
                unparsed_lines=unparsed_lines,
                format_detected="unknown",
                warnings=warnings,
            )
        format_detected = best[3]
        if unparsed_lines:
            warnings.append(
                f"Auto-detected `{format_detected}` format, but {len(unparsed_lines)} "
                "non-empty lines were left unparsed."
            )
    else:
        format_detected = normalized_hint
        pairs, unparsed_lines = _parse_key_value_text_with_format(
            source_text,
            format_name=format_detected,
        )
        if unparsed_lines:
            warnings.append(
                f"{len(unparsed_lines)} non-empty lines did not match the requested "
                f"`{format_detected}` format."
            )

    normalized_keys: dict[str, int] = {}
    duplicate_keys: list[str] = []
    for pair in pairs:
        normalized_key = _normalize_header_lookup(pair["key"])
        pair["normalized_key"] = normalized_key
        count = normalized_keys.get(normalized_key, 0) + 1
        normalized_keys[normalized_key] = count
        if count == 2:
            duplicate_keys.append(str(pair["key"]))
    if duplicate_keys:
        warnings.append(
            "Duplicate keys were preserved in order: "
            + ", ".join(sorted(set(duplicate_keys), key=duplicate_keys.index))
            + "."
        )

    return ParsedKeyValueTextResult(
        pairs=pairs,
        unparsed_lines=unparsed_lines,
        format_detected=format_detected,
        warnings=warnings,
    )


def inspect_style_presets(
    *,
    preset_family: str | None = None,
) -> StylePresetsResult:
    """Return curated style presets, optionally filtered to one family."""
    available_families = _style_preset_families()
    selected_family = str(preset_family).strip() if preset_family is not None else None
    if selected_family is not None and selected_family not in available_families:
        raise ValueError(
            f"preset_family must be one of {available_families}, got {preset_family!r}."
        )
    presets = [
        preset
        for preset in _style_presets_catalog()
        if selected_family is None or str(preset.get("family", "")) == selected_family
    ]
    return StylePresetsResult(
        available_families=available_families,
        selected_family=selected_family,
        presets=presets,
        resource_uris=["wellplot://authoring/catalog/style-presets.json"],
    )


def _style_preset_entry(preset_id: str) -> dict[str, object]:
    normalized_preset_id = str(preset_id).strip()
    return style_preset_by_id(normalized_preset_id)


def _channel_alias_entry_by_id(alias_id: str) -> dict[str, object]:
    normalized_alias_id = str(alias_id).strip().lower()
    for entry in AUTHORING_CHANNEL_ALIASES:
        if str(entry.get("id", "")).strip().lower() == normalized_alias_id:
            return deepcopy(dict(entry))
    raise TemplateValidationError(f"Unknown channel alias id {alias_id!r}.")


def _dataset_available_channels_for_section(
    *,
    spec: LogFileSpec,
    logfile_path: Path,
    section_id: str,
    root: Path,
) -> list[str]:
    (
        dataset,
        _resolved_source,
        _detected_format,
        _resolved_logfile,
        resolved_section_id,
        _warnings,
    ) = _logfile_channel_target(
        str(logfile_path),
        section_id=section_id,
        root=root,
    )
    if resolved_section_id != section_id:
        raise RuntimeError("Resolved section id did not match the requested section.")
    return list(dataset.channels)


def _resolve_preset_template_channel(
    *,
    template: dict[str, object],
    available_channels: list[str],
    channel_overrides: dict[str, str],
) -> tuple[str | None, dict[str, object] | None]:
    alias_id = str(template.get("alias_id", "")).strip()
    if not alias_id:
        return None, {"reason": "missing_alias_id"}

    override = channel_overrides.get(alias_id)
    if override is not None:
        normalized_override = _normalize_channel_token(override)
        matching_channels = [
            channel
            for channel in available_channels
            if _normalize_channel_token(channel) == normalized_override
        ]
        if len(matching_channels) == 1:
            return matching_channels[0], None
        return None, {
            "alias_id": alias_id,
            "reason": "invalid_override",
            "requested_channel": override,
            "available_channels": available_channels,
        }

    alias_entry = _channel_alias_entry_by_id(alias_id)
    mnemonics = {
        _normalize_channel_token(str(value))
        for value in alias_entry.get("mnemonics", [])
        if str(value).strip()
    }
    matching_channels = [
        channel for channel in available_channels if _normalize_channel_token(channel) in mnemonics
    ]
    if len(matching_channels) == 1:
        return matching_channels[0], None
    if len(matching_channels) > 1:
        return None, {
            "alias_id": alias_id,
            "reason": "ambiguous_channel_match",
            "matched_channels": matching_channels,
        }
    return None, {
        "alias_id": alias_id,
        "reason": "channel_not_found",
        "available_channels": available_channels,
    }


def _binding_template_kind(template: dict[str, object]) -> str:
    render_mode = str(template.get("render_mode", "")).strip().lower()
    if render_mode == "raster":
        return "raster"
    return str(template.get("kind", "curve")).strip().lower() or "curve"


def _apply_style_template_fill_channels(
    fill: dict[str, object],
    *,
    current_spec: LogFileSpec,
    logfile_path: Path,
    root: Path,
    section_id: str,
) -> dict[str, object]:
    patched_fill = deepcopy(fill)
    other_channel = patched_fill.get("other_channel")
    if isinstance(other_channel, str) and other_channel.strip():
        patched_fill["other_channel"] = _resolve_section_channel_name(
            current_spec,
            logfile_path=logfile_path,
            root=root,
            section_id=section_id,
            channel=other_channel,
        )
    return patched_fill


def apply_style_preset(
    logfile_path: str,
    *,
    preset_id: str,
    section_id: str | None = None,
    track_id: str | None = None,
    channel_overrides: dict[str, str] | None = None,
    clear_existing_bindings: bool = False,
    root: str | Path | None = None,
) -> AppliedStylePresetResult:
    """Apply one curated style preset to a draft, optionally targeting one track."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(logfile_path, root=server_root, context="logfile_path")
    preset = _style_preset_entry(preset_id)
    track_patch = preset.get("track_patch")
    binding_templates = preset.get("binding_templates")
    heading_patch = preset.get("heading_patch")
    remarks_patch = preset.get("remarks_patch")

    requires_track_target = track_patch is not None or binding_templates is not None
    if requires_track_target and (section_id is None or track_id is None):
        raise TemplateValidationError(
            "section_id and track_id are required for presets that modify track or binding state."
        )
    if not requires_track_target and clear_existing_bindings:
        raise TemplateValidationError(
            "clear_existing_bindings is only supported for presets that target one track."
        )

    channel_overrides = {} if channel_overrides is None else dict(channel_overrides)
    current_spec, mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    warnings: list[str] = []
    skipped_templates: list[dict[str, object]] = []
    applied_bindings: list[dict[str, object]] = []
    saved_track: dict[str, object] | None = None

    if heading_patch is not None:
        layout = _logfile_mapping_layout(mapping)
        heading = layout.get("heading")
        if not isinstance(heading, dict):
            heading = {}
            layout["heading"] = heading
        layout["heading"] = _merge_optional_patch(heading, deepcopy(dict(heading_patch)))

    if remarks_patch is not None:
        layout = _logfile_mapping_layout(mapping)
        layout["remarks"] = deepcopy(list(remarks_patch))

    bindings = _logfile_mapping_bindings(mapping)
    if requires_track_target:
        assert section_id is not None and track_id is not None
        _ensure_known_track_ids(current_spec, section_id, [track_id])
        section = _logfile_mapping_section(mapping, section_id)
        tracks = _logfile_mapping_section_tracks(section, section_id=section_id)
        track_index = _find_track_index(tracks, section_id=section_id, track_id=track_id)
        track = tracks[track_index]
        if not isinstance(track, dict):
            raise RuntimeError("Expected a mapping track entry.")
        if isinstance(track_patch, dict):
            tracks[track_index] = _merge_optional_patch(track, deepcopy(track_patch))

        if clear_existing_bindings:
            retained_bindings: list[object] = []
            for binding in bindings:
                if not isinstance(binding, dict):
                    retained_bindings.append(binding)
                    continue
                if _binding_targets_track(
                    current_spec,
                    binding,
                    section_id=section_id,
                    track_id=track_id,
                ):
                    continue
                retained_bindings.append(binding)
            binding_container = mapping.setdefault("document", {}).setdefault("bindings", {})
            if not isinstance(binding_container, dict):
                raise RuntimeError("Expected document.bindings to be a mapping.")
            binding_container["channels"] = retained_bindings
            bindings = _logfile_mapping_bindings(mapping)

        if isinstance(binding_templates, list):
            available_channels = _dataset_available_channels_for_section(
                spec=current_spec,
                logfile_path=resolved_logfile,
                section_id=section_id,
                root=server_root,
            )
            for template in binding_templates:
                if not isinstance(template, dict):
                    continue
                resolved_channel, skip = _resolve_preset_template_channel(
                    template=template,
                    available_channels=available_channels,
                    channel_overrides=channel_overrides,
                )
                if resolved_channel is None:
                    if skip is not None:
                        skipped_templates.append(skip)
                        alias_id = skip.get("alias_id")
                        if isinstance(alias_id, str):
                            warnings.append(
                                f"Preset template for alias {alias_id!r} could not be resolved: "
                                f"{skip.get('reason', 'unknown_reason')}."
                            )
                    continue

                binding_kind = _binding_template_kind(template)
                template_patch = {
                    key: deepcopy(value)
                    for key, value in template.items()
                    if key
                    not in {
                        "alias_id",
                        "render_mode",
                        "kind",
                        "label_template",
                        "scale_variants",
                    }
                }
                label = template_patch.get("label")
                label_template = template.get("label_template")
                if isinstance(label, str) and isinstance(label_template, str):
                    template_patch["label"] = label_template.replace("{label}", label).replace(
                        "{channel}", resolved_channel
                    )
                if binding_kind == "curve" and isinstance(template_patch.get("fill"), dict):
                    template_patch["fill"] = _apply_style_template_fill_channels(
                        template_patch["fill"],
                        current_spec=current_spec,
                        logfile_path=resolved_logfile,
                        root=server_root,
                        section_id=section_id,
                    )

                if binding_kind == "raster":
                    try:
                        binding_index = _find_raster_binding_index(
                            bindings,
                            spec=current_spec,
                            section_id=section_id,
                            track_id=track_id,
                            channel=resolved_channel,
                        )
                    except TemplateValidationError:
                        new_binding: dict[str, object] = {
                            "section": section_id,
                            "track_id": track_id,
                            "channel": resolved_channel,
                            "kind": "raster",
                        }
                        new_binding.update(template_patch)
                        bindings.append(new_binding)
                        action = "created"
                    else:
                        binding = bindings[binding_index]
                        if not isinstance(binding, dict):
                            raise RuntimeError("Expected a mapping raster binding entry.")
                        bindings[binding_index] = _merge_optional_patch(binding, template_patch)
                        action = "updated"
                else:
                    try:
                        binding_index = _find_curve_binding_index(
                            bindings,
                            spec=current_spec,
                            section_id=section_id,
                            track_id=track_id,
                            channel=resolved_channel,
                        )
                    except TemplateValidationError:
                        new_binding = {
                            "section": section_id,
                            "track_id": track_id,
                            "channel": resolved_channel,
                            "kind": "curve",
                        }
                        new_binding.update(template_patch)
                        bindings.append(new_binding)
                        action = "created"
                    else:
                        binding = bindings[binding_index]
                        if not isinstance(binding, dict):
                            raise RuntimeError("Expected a mapping curve binding entry.")
                        bindings[binding_index] = _merge_optional_patch(binding, template_patch)
                        action = "updated"

                applied_bindings.append(
                    {
                        "alias_id": str(template.get("alias_id", "")),
                        "channel": resolved_channel,
                        "binding_kind": binding_kind,
                        "action": action,
                    }
                )

    saved_spec = _persist_validated_logfile_mapping(
        mapping,
        logfile_path=resolved_logfile,
        root=server_root,
        validation_level="data" if applied_bindings else "structural",
    )
    if requires_track_target:
        assert section_id is not None and track_id is not None
        saved_section = _section_map_from_spec(saved_spec)[section_id]
        saved_tracks = list(saved_section.get("tracks", []))
        saved_track_index = _find_track_index(
            saved_tracks,
            section_id=section_id,
            track_id=track_id,
        )
        saved_track = deepcopy(saved_tracks[saved_track_index])

    return AppliedStylePresetResult(
        logfile_path=str(resolved_logfile),
        preset_id=str(preset.get("id", preset_id)),
        preset_family=str(preset.get("family", "")),
        section_id=section_id,
        track_id=track_id,
        clear_existing_bindings=bool(clear_existing_bindings),
        heading_applied=isinstance(heading_patch, dict),
        remarks_applied=isinstance(remarks_patch, list),
        track=saved_track,
        applied_bindings=applied_bindings,
        skipped_templates=skipped_templates,
        warnings=warnings,
    )


def inspect_authoring_vocab(
    *,
    logfile_path: str | None = None,
    template_path: str | None = None,
    root: str | Path | None = None,
) -> AuthoringVocabularyResult:
    """Return deterministic authoring vocabularies and optional target context."""
    if logfile_path is not None and template_path is not None:
        raise ValueError("Provide at most one of logfile_path or template_path.")

    server_root = resolve_server_root(root)
    target_summary: dict[str, object] | None = None
    if logfile_path is not None:
        resolved_logfile = _resolve_user_path(
            logfile_path, root=server_root, context="logfile_path"
        )
        summary = summarize_logfile_draft(str(resolved_logfile), root=server_root)
        _, mapping = _normalize_logfile_mapping_from_path(
            resolved_logfile,
            allowed_root=server_root,
        )
        layout = _logfile_mapping_layout(mapping)
        annotation_summaries = _annotation_track_summaries_from_mapping(mapping)
        target_summary = {
            "target_kind": "logfile",
            "target_path": str(resolved_logfile),
            "section_ids": list(summary.section_ids),
            "track_ids_by_section": {
                section.id: list(section.track_ids) for section in summary.sections
            },
            "bindings_by_track": {
                section.id: deepcopy(section.bindings_by_track) for section in summary.sections
            },
            "annotation_track_ids_by_section": {
                section_id: sorted(track_map)
                for section_id, track_map in annotation_summaries.items()
            },
            "annotations_by_track": annotation_summaries,
            "available_channels_by_section": {
                section.id: list(section.available_channels) for section in summary.sections
            },
            "dataset_loaded_by_section": {
                section.id: bool(section.dataset_loaded) for section in summary.sections
            },
            "heading_general_field_keys": _heading_general_field_keys_from_layout(layout),
            "has_heading": summary.has_heading,
            "has_remarks": summary.has_remarks,
            "has_tail": summary.has_tail,
        }
    elif template_path is not None:
        resolved_template = _resolve_user_path(
            template_path,
            root=server_root,
            context="template_path",
        )
        mapping = _raw_yaml_mapping_from_path(resolved_template)
        layout = _logfile_mapping_layout(mapping)
        annotation_summaries = _annotation_track_summaries_from_mapping(mapping)
        target_summary = {
            "target_kind": "template",
            "target_path": str(resolved_template),
            "section_ids": list(_section_track_ids_from_mapping(mapping)),
            "track_ids_by_section": _section_track_ids_from_mapping(mapping),
            "bindings_by_track": _binding_summaries_from_mapping(mapping),
            "annotation_track_ids_by_section": {
                section_id: sorted(track_map)
                for section_id, track_map in annotation_summaries.items()
            },
            "annotations_by_track": annotation_summaries,
            "heading_general_field_keys": _heading_general_field_keys_from_layout(layout),
            "has_heading": bool(layout.get("heading")),
            "has_remarks": bool(layout.get("remarks")),
            "has_tail": _layout_has_tail(layout),
        }

    return AuthoringVocabularyResult(
        track_kinds=_enum_values(TrackKind),
        scale_kinds=_enum_values(ScaleKind),
        curve_fill_kinds=_enum_values(CurveFillKind),
        report_detail_kinds=_enum_values(ReportDetailKind),
        track_header_object_kinds=_enum_values(TrackHeaderObjectKind),
        annotation_object_kinds=list(AUTHORING_ANNOTATION_OBJECT_KINDS),
        depth_axis_patch_keys=list(AUTHORING_DEPTH_AXIS_PATCH_KEYS),
        section_patch_keys=list(AUTHORING_SECTION_PATCH_KEYS),
        page_patch_keys=list(AUTHORING_PAGE_PATCH_KEYS),
        render_patch_keys=list(AUTHORING_RENDER_PATCH_KEYS),
        heading_patch_keys=list(AUTHORING_HEADING_PATCH_KEYS),
        track_patch_keys=list(AUTHORING_TRACK_PATCH_KEYS),
        annotation_patch_keys=list(AUTHORING_ANNOTATION_PATCH_KEYS),
        curve_binding_patch_keys=list(AUTHORING_CURVE_BINDING_PATCH_KEYS),
        raster_binding_patch_keys=list(AUTHORING_RASTER_BINDING_PATCH_KEYS),
        canonical_patch_keys=_canonical_patch_keys(),
        move_track_selectors=list(AUTHORING_MOVE_TRACK_SELECTORS),
        heading_field_catalog=_heading_field_catalog(),
        header_archetypes=_header_archetypes_catalog(),
        track_archetypes=_track_archetypes_catalog(),
        resource_uris=list(AUTHORING_RESOURCE_URIS),
        target_summary=target_summary,
    )


def inspect_curve_family_defaults(
    *,
    mnemonic: str | None = None,
    unit: str | None = None,
    family_name: str | None = None,
) -> dict[str, object]:
    """Expose the same normalized curve-family defaults used by reconciliation."""
    return _inspect_curve_family_defaults(
        mnemonic=mnemonic,
        unit=unit,
        family_name=family_name,
    )


def summarize_logfile_changes(
    logfile_path: str,
    *,
    previous_text: str | None = None,
    root: str | Path | None = None,
) -> LogfileChangeSummaryResult:
    """Summarize structural draft changes relative to an optional previous YAML snapshot."""
    server_root = resolve_server_root(root)
    resolved_logfile = _resolve_user_path(
        logfile_path,
        root=server_root,
        context="logfile_path",
    )
    current_spec, current_mapping = _normalize_logfile_mapping_from_path(
        resolved_logfile,
        allowed_root=server_root,
    )
    current_section_ids = _section_ids_from_spec(current_spec)

    if previous_text is None:
        message = (
            "No previous_text snapshot was provided. Capture the draft text before edits "
            "if you want a structural change summary."
        )
        return LogfileChangeSummaryResult(
            logfile_path=str(resolved_logfile),
            changed=False,
            message=message,
            section_ids=current_section_ids,
            added_tracks_by_section={},
            removed_tracks_by_section={},
            reordered_tracks_by_section={},
            added_curve_bindings=[],
            removed_curve_bindings=[],
            updated_curve_bindings=[],
            heading_changed=False,
            remarks_changed=False,
            render_output_changed=False,
            summary_lines=[message],
        )

    previous_spec, previous_mapping = _normalized_logfile_mapping_from_text(
        previous_text,
        base_dir=resolved_logfile.parent,
        root=server_root,
    )

    previous_track_ids = {
        section_id: [
            str(track.get("id", ""))
            for track in list(section.get("tracks", []))
            if isinstance(track, dict)
        ]
        for section_id, section in _section_map_from_spec(previous_spec).items()
    }
    current_track_ids = {
        section_id: [
            str(track.get("id", ""))
            for track in list(section.get("tracks", []))
            if isinstance(track, dict)
        ]
        for section_id, section in _section_map_from_spec(current_spec).items()
    }
    section_union = sorted(set(previous_track_ids) | set(current_track_ids))

    added_tracks_by_section: dict[str, list[str]] = {}
    removed_tracks_by_section: dict[str, list[str]] = {}
    reordered_tracks_by_section: dict[str, list[str]] = {}
    for section_id in section_union:
        previous_ids = previous_track_ids.get(section_id, [])
        current_ids = current_track_ids.get(section_id, [])
        added = [track_id for track_id in current_ids if track_id not in previous_ids]
        removed = [track_id for track_id in previous_ids if track_id not in current_ids]
        reordered = _reordered_track_ids(previous_ids, current_ids)
        if added:
            added_tracks_by_section[section_id] = added
        if removed:
            removed_tracks_by_section[section_id] = removed
        if reordered:
            reordered_tracks_by_section[section_id] = reordered

    previous_bindings = _curve_bindings_by_key(previous_spec)
    current_bindings = _curve_bindings_by_key(current_spec)
    previous_keys = set(previous_bindings)
    current_keys = set(current_bindings)
    added_curve_bindings = [
        _binding_ref(
            section_id,
            track_id,
            str(current_bindings[(section_id, track_id, channel)]["channel"]),
        )
        for section_id, track_id, channel in sorted(current_keys - previous_keys)
    ]
    removed_curve_bindings = [
        _binding_ref(
            section_id,
            track_id,
            previous_bindings[(section_id, track_id, channel)]["channel"],
        )
        for section_id, track_id, channel in sorted(previous_keys - current_keys)
    ]
    updated_curve_bindings = [
        _binding_ref(
            section_id,
            track_id,
            current_bindings[(section_id, track_id, channel)]["channel"],
        )
        for section_id, track_id, channel in sorted(previous_keys & current_keys)
        if previous_bindings[(section_id, track_id, channel)]
        != current_bindings[(section_id, track_id, channel)]
    ]

    previous_layout = _logfile_mapping_layout(previous_mapping)
    current_layout = _logfile_mapping_layout(current_mapping)
    previous_heading = previous_layout.get("heading")
    current_heading = current_layout.get("heading")
    previous_remarks = previous_layout.get("remarks")
    current_remarks = current_layout.get("remarks")
    heading_changed = (dict(previous_heading) if isinstance(previous_heading, dict) else {}) != (
        dict(current_heading) if isinstance(current_heading, dict) else {}
    )
    remarks_changed = (list(previous_remarks) if isinstance(previous_remarks, list) else []) != (
        list(current_remarks) if isinstance(current_remarks, list) else []
    )
    render_output_changed = previous_spec.render_output_path != current_spec.render_output_path

    summary_lines: list[str] = []
    for section_id in section_union:
        if section_id in added_tracks_by_section:
            summary_lines.append(
                f"Section {section_id}: added tracks {added_tracks_by_section[section_id]}."
            )
        if section_id in removed_tracks_by_section:
            summary_lines.append(
                f"Section {section_id}: removed tracks {removed_tracks_by_section[section_id]}."
            )
        if section_id in reordered_tracks_by_section:
            summary_lines.append(
                f"Section {section_id}: reordered tracks {reordered_tracks_by_section[section_id]}."
            )
    if added_curve_bindings:
        summary_lines.append(
            "Added curve bindings: "
            + ", ".join(
                f"{entry['section_id']}/{entry['track_id']}/{entry['channel']}"
                for entry in added_curve_bindings
            )
            + "."
        )
    if removed_curve_bindings:
        summary_lines.append(
            "Removed curve bindings: "
            + ", ".join(
                f"{entry['section_id']}/{entry['track_id']}/{entry['channel']}"
                for entry in removed_curve_bindings
            )
            + "."
        )
    if updated_curve_bindings:
        summary_lines.append(
            "Updated curve bindings: "
            + ", ".join(
                f"{entry['section_id']}/{entry['track_id']}/{entry['channel']}"
                for entry in updated_curve_bindings
            )
            + "."
        )
    if heading_changed:
        summary_lines.append("Heading content changed.")
    if remarks_changed:
        summary_lines.append("Remarks content changed.")
    if render_output_changed:
        summary_lines.append("Render output_path changed.")

    changed = bool(summary_lines)
    if not changed:
        summary_lines.append("No structural changes detected.")
    message = (
        f"Detected {len(summary_lines)} structural change summaries."
        if changed
        else "No structural changes detected."
    )
    return LogfileChangeSummaryResult(
        logfile_path=str(resolved_logfile),
        changed=changed,
        message=message,
        section_ids=current_section_ids,
        added_tracks_by_section=added_tracks_by_section,
        removed_tracks_by_section=removed_tracks_by_section,
        reordered_tracks_by_section=reordered_tracks_by_section,
        added_curve_bindings=added_curve_bindings,
        removed_curve_bindings=removed_curve_bindings,
        updated_curve_bindings=updated_curve_bindings,
        heading_changed=heading_changed,
        remarks_changed=remarks_changed,
        render_output_changed=render_output_changed,
        summary_lines=summary_lines,
    )


def format_logfile_text(
    yaml_text: str,
    *,
    base_dir: str | Path | None = None,
    root: str | Path | None = None,
) -> FormattedLogfileTextResult:
    """Normalize valid logfile YAML text through the canonical serializer path."""
    server_root = resolve_server_root(root)
    resolved_base_dir = _resolve_base_dir(base_dir, root=server_root)
    spec = _load_validated_logfile_text_spec(
        yaml_text,
        base_dir=resolved_base_dir,
        root=server_root,
    )
    normalized_yaml = report_to_yaml(spec)
    if not isinstance(normalized_yaml, str):
        raise RuntimeError("Expected canonical YAML text from report_to_yaml().")
    return FormattedLogfileTextResult(
        name=spec.name,
        render_backend=spec.render_backend,
        section_ids=_section_ids_from_spec(spec),
        yaml_text=normalized_yaml,
    )


def save_logfile_text(
    yaml_text: str,
    output_path: str,
    *,
    overwrite: bool = False,
    base_dir: str | Path | None = None,
    root: str | Path | None = None,
) -> SavedLogfileTextResult:
    """Validate, normalize, and save logfile YAML text under the server root."""
    server_root = resolve_server_root(root)
    resolved_output_path = _resolve_user_path(output_path, root=server_root, context="output_path")
    if resolved_output_path.exists() and not overwrite:
        raise FileExistsError(f"Output path already exists: {resolved_output_path}")

    resolved_base_dir = _resolve_base_dir(
        base_dir,
        root=server_root,
        fallback=resolved_output_path.parent,
    )
    spec = _load_validated_logfile_text_spec(
        yaml_text,
        base_dir=resolved_base_dir,
        root=server_root,
    )
    saved_spec = _persist_rebased_logfile_mapping(
        report_to_dict(spec),
        from_base_dir=resolved_base_dir,
        output_path=resolved_output_path,
        root=server_root,
    )
    return SavedLogfileTextResult(
        name=saved_spec.name,
        render_backend=saved_spec.render_backend,
        section_ids=_section_ids_from_spec(saved_spec),
        output_path=str(resolved_output_path),
    )


def save_authoring_document(
    document: Mapping[str, object],
    output_path: str,
    *,
    overwrite: bool = False,
    base_dir: str | Path | None = None,
    root: str | Path | None = None,
) -> SavedAuthoringDocumentResult:
    """Validate and save a canonical authoring document through the render adapter."""
    server_root = resolve_server_root(root)
    resolved_output_path = _resolve_user_path(output_path, root=server_root, context="output_path")
    if resolved_output_path.exists() and not overwrite:
        raise FileExistsError(f"Output path already exists: {resolved_output_path}")

    resolved_base_dir = _resolve_base_dir(
        base_dir,
        root=server_root,
        fallback=resolved_output_path.parent,
    )
    authoring = AuthoringService.from_mapping(document)
    normalized_mapping = authoring_document_to_logfile_mapping(authoring.document)
    saved_spec = _persist_rebased_logfile_mapping(
        normalized_mapping,
        from_base_dir=resolved_base_dir,
        output_path=resolved_output_path,
        root=server_root,
    )
    return SavedAuthoringDocumentResult(
        name=saved_spec.name,
        render_backend=saved_spec.render_backend,
        section_ids=_section_ids_from_spec(saved_spec),
        output_path=str(resolved_output_path),
    )


def review_logfile_prompt(logfile_path: str) -> str:
    """Return the guided prompt text for logfile review workflows."""
    return (
        "Review this wellplot logfile through the stable MCP surface.\n\n"
        f"Logfile path: {logfile_path}\n\n"
        "Workflow:\n"
        "1. Call validate_logfile(...), using the render tier when the next step is rendering.\n"
        "2. Call inspect_authoring(...) for the section or track scope relevant to the review.\n"
        "3. Call inspect_source(...) only when source metadata or channel availability matters.\n"
        "4. Summarize validated issues, the inspected state, and the smallest next edit "
        "or preview.\n"
    )


def preview_logfile_prompt(logfile_path: str, focus: str | None = None) -> str:
    """Return the guided prompt text for logfile preview workflows."""
    focus_text = "Preview focus: full report." if focus is None else f"Preview focus: {focus}"
    return (
        "Preview this wellplot logfile through the stable MCP surface.\n\n"
        f"Logfile path: {logfile_path}\n"
        f"{focus_text}\n\n"
        "Workflow:\n"
        "1. Call validate_logfile(...).\n"
        "2. Call inspect_authoring(...) to identify the relevant section or track.\n"
        "3. Call preview_logfile(...) with the relevant section, track, or page scope.\n"
        "4. Briefly explain the preview and the smallest next refinement, if any.\n"
    )


def start_from_example_prompt(example_id: str, goal: str) -> str:
    """Return the guided prompt text for adapting a packaged production example."""
    _production_asset_path(example_id, "README.md")
    return (
        f"Adapt the packaged wellplot production example `{example_id}` for this goal:\n"
        f"{goal}\n\n"
        "Read resources only as needed:\n"
        f"- wellplot://examples/production/{example_id}/README.md\n"
        f"- wellplot://examples/production/{example_id}/base.template.yaml\n"
        f"- wellplot://examples/production/{example_id}/full_reconstruction.log.yaml\n\n"
        "Workflow:\n"
        "1. Call create_draft(...) with the packaged example as the starter.\n"
        "2. Call inspect_authoring(...) before changing existing sections, tracks, or bindings.\n"
        "3. Use the narrow edit tool that owns each requested object.\n"
        "4. Call validate_logfile(...) and preview_logfile(...) before a final render.\n"
    )


def author_plot_from_request_prompt(
    goal: str,
    logfile_path: str | None = None,
    example_id: str | None = None,
) -> str:
    """Return the guided prompt text for deterministic MCP authoring from freeform goals."""
    seed_lines: list[str] = []
    if logfile_path is not None:
        seed_lines.append(f"- existing draft logfile: {logfile_path}")
    if example_id is not None:
        seed_lines.append(f"- packaged example seed: {example_id}")
    if not seed_lines:
        seed_lines.append("- no explicit draft seed was provided")
    seed_block = "\n".join(seed_lines)
    return (
        "Translate this plotting request into deterministic wellplot MCP authoring steps.\n\n"
        f"Goal:\n{goal}\n\n"
        "Available starting point:\n"
        f"{seed_block}\n\n"
        "Workflow:\n"
        "1. Call inspect_authoring(...) for the requested header, section, track, "
        "or binding scope.\n"
        "2. Call inspect_source(...) before choosing or binding source channels.\n"
        "3. Call inspect_vocab(...) only when the requested object family or value is unclear.\n"
        "4. Use edit_header(...), edit_remarks(...), or edit_report_settings(...) "
        "for report content and report-wide settings.\n"
        "5. Use edit_section(...) and edit_track(...) to create or change structure. Build the "
        "source section before calling replicate_section_structure(...).\n"
        "6. Use edit_curve_binding(...), edit_raster_binding(...), edit_fill(...), and "
        "edit_annotation(...) only for the matching child object.\n"
        "   Every curve or raster mutation must include logfile_path, section_id, and "
        "track_id in the same call; binding_id never replaces track_id. For raster "
        "bindings, omit sample_axis unless its label and unit are non-empty.\n"
        "7. Call validate_logfile(...) after mutations. Call preview_logfile(...) before calling "
        "render_logfile(...).\n"
        "8. Trust a successful mutation result: do not immediately call inspect_authoring(...) "
        "just to verify changed=true or a successful no-op with already_exists=true. Re-inspect "
        "only when the mutation did not return the state needed by a dependent operation.\n"
        "9. Treat an error result as a blocker. Do not claim an edit succeeded until "
        "its tool reports success.\n"
    )


def revise_plot_from_feedback_prompt(logfile_path: str, feedback: str) -> str:
    """Return the guided prompt text for revising one draft logfile from user feedback."""
    return (
        "Revise this wellplot draft through deterministic MCP edit operations.\n\n"
        f"Logfile path: {logfile_path}\n"
        f"Feedback:\n{feedback}\n\n"
        "Workflow:\n"
        "1. Call inspect_authoring(...) for every object the feedback changes.\n"
        "2. Call inspect_source(...) before adding or rebinding source channels.\n"
        "3. Use edit_header(...), edit_remarks(...), and edit_report_settings(...) "
        "for report content or report-wide settings.\n"
        "4. Use edit_section(...), edit_track(...), and replicate_section_structure(...) "
        "for layout.\n"
        "5. Use edit_curve_binding(...), edit_raster_binding(...), edit_fill(...), or "
        "edit_annotation(...) for child content.\n"
        "   Every curve or raster mutation must include logfile_path, section_id, and "
        "track_id in the same call; binding_id never replaces track_id. For raster "
        "bindings, omit sample_axis unless its label and unit are non-empty.\n"
        "6. Trust successful mutation results, including changed=true and successful no-ops "
        "with already_exists=true; do not immediately re-inspect solely to verify them. "
        "Re-inspect only when a dependent operation needs unknown state.\n"
        "7. Call validate_logfile(...) and preview_logfile(...) after the smallest "
        "valid edit sequence.\n"
    )


def ingest_header_text_prompt(
    logfile_path: str,
    source_text: str,
    source_description: str | None = None,
) -> str:
    """Return the guided prompt text for deterministic report-header ingestion."""
    description_line = (
        "Source description: copied header packet."
        if source_description is None
        else f"Source description: {source_description}"
    )
    return (
        "Ingest this report-header text into a wellplot draft through deterministic MCP steps.\n\n"
        f"Logfile path: {logfile_path}\n"
        f"{description_line}\n\n"
        "Source text\n"
        "```text\n"
        f"{source_text}\n"
        "```\n\n"
        "Workflow:\n"
        "1. Call inspect_authoring(...) with header-slot and service-title scopes to inspect the "
        "existing archetype.\n"
        "2. If the requested header family differs, call edit_header(...) with the apply-archetype "
        "operation before assigning values.\n"
        "3. Apply only unambiguous values with edit_header(...). Leave unmatched values unchanged "
        "and explain the skipped source text.\n"
        "4. If the source includes a freeform note block, add it separately with "
        "edit_remarks(...).\n"
        "5. Call validate_logfile(...) and preview_logfile(...) before the final render.\n"
    )
