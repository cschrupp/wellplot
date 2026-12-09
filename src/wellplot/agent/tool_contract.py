"""Stable, compact model-facing tool profile for agent authoring."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache, reduce
from importlib.resources import files
from operator import or_
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator

from wellplot.authoring_service import (
    HeaderValuePatch,
    UpdateCurveBindingRequest,
    UpdateRasterBindingRequest,
    UpdateRemarkRequest,
    UpdateSectionRequest,
    UpdateTrackRequest,
)
from wellplot.model.authoring import AuthoringRemarkSpec

ASSET_PACKAGE = "wellplot.mcp.assets"
CONTRACT_ASSET = "defaults/stable_tool_contract.yaml"
Schema = dict[str, Any]
_STRING: Schema = {"type": "string", "minLength": 1}


@dataclass(frozen=True)
class StableToolProfile:
    """One bounded model-facing responsibility."""

    name: str
    description: str
    input_model: type[BaseModel]
    input_schema: Schema
    wire_input_schema: Schema
    output_model: type[BaseModel] | None
    output_schema: Schema | None
    annotations: dict[str, bool]


class _StableResult(BaseModel):
    """Common schema for compact structured stable-tool responses."""

    model_config = ConfigDict(extra="forbid")

    warnings: list[str]
    next_steps: list[str]
    revision: str | None = None


class StableInspectionResult(_StableResult):
    """Structured result for scoped deterministic inspection tools."""

    ok: bool
    items: list[dict[str, Any]]


class StableValidationResult(_StableResult):
    """Structured result for deterministic validation tools."""

    ok: bool
    valid: bool
    errors: list[str]
    validation_level: str


class StableArtifactResult(_StableResult):
    """Structured result for persisted artifact tools."""

    ok: bool
    artifact: str


class StableRenderArtifactResult(StableArtifactResult):
    """Structured result for persisted renders with renderer metadata."""

    output_path: str
    backend: str
    page_count: int


class StableDraftCreationResult(_StableResult):
    """Compact result for persisted draft creation, cloning, or saving."""

    ok: bool
    changed: bool
    logfile_path: str
    starter: str
    section_ids: list[str]
    section_count: int


class StableMutationResult(_StableResult):
    """Structured result for one persisted authoring mutation."""

    ok: bool
    changed: bool
    target: dict[str, Any]
    changed_fields: list[str]
    before: dict[str, Any]
    after: dict[str, Any]
    already_exists: bool = False
    id_map: dict[str, str] = Field(default_factory=dict)
    code: str | None = None
    candidates: list[dict[str, Any]] = Field(default_factory=list)


class StableHeaderMutationResult(StableMutationResult):
    """Structured result for header fills with assignment evidence."""

    logfile_path: str | None = None
    overwrite_policy: str | None = None
    applied_assignments: list[dict[str, Any]] = Field(default_factory=list)
    skipped_assignments: list[dict[str, Any]] = Field(default_factory=list)
    heading_summary: dict[str, Any] = Field(default_factory=dict)


class StableSourceInspectionResult(StableInspectionResult):
    """Structured result for source inspection and channel discovery."""

    source_path: str | None = None
    source_format_detected: str | None = None
    channel_count: int | None = None
    available_channels: list[str] = Field(default_factory=list)


def _resolve(value: object, root: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        return {}
    reference = value.get("$ref")
    definitions = root.get("$defs")
    if isinstance(reference, str) and isinstance(definitions, Mapping):
        resolved = definitions.get(reference.rsplit("/", 1)[-1])
        if isinstance(resolved, Mapping):
            return resolved
    return value


def _compact(value: object, root: Mapping[str, object], depth: int = 0) -> Schema:
    """Keep validation constraints while dropping generated model metadata."""
    resolved = _resolve(value, root)
    if depth > 3:
        return {"type": "object"}
    result = {
        key: resolved[key]
        for key in (
            "type",
            "enum",
            "minimum",
            "maximum",
            "exclusiveMinimum",
            "minLength",
            "default",
        )
        if key in resolved
    }
    for key in ("anyOf", "oneOf"):
        variants = resolved.get(key)
        if isinstance(variants, list):
            result[key] = [_compact(item, root, depth + 1) for item in variants]
    properties = resolved.get("properties")
    if isinstance(properties, Mapping):
        result["type"] = "object"
        result["properties"] = {
            str(name): _compact(item, root, depth + 1)
            for name, item in properties.items()
            if str(name) != "extensions"
        }
    required = resolved.get("required")
    if isinstance(required, list):
        result["required"] = [str(item) for item in required if str(item) != "extensions"]
    if resolved.get("additionalProperties") is False:
        result["additionalProperties"] = False
    return result or {"type": "object"}


def _fields(model: type[BaseModel], field_name: str, names: tuple[str, ...]) -> dict[str, Schema]:
    root = model.model_json_schema()
    if field_name:
        field = root.get("properties", {}).get(field_name)
        properties = _resolve(_resolve(field, root), root).get("properties", {})
    else:
        properties = root.get("properties", {})
    if not isinstance(properties, Mapping):
        return {}
    return {name: _compact(properties[name], root) for name in names if name in properties}


def _field_schema(value: object) -> Schema:
    if isinstance(value, Mapping):
        schema: Schema = {}
        for key in (
            "type",
            "enum",
            "minimum",
            "maximum",
            "exclusiveMinimum",
            "minLength",
            "minItems",
            "default",
            "required",
            "additionalProperties",
        ):
            if key in value:
                schema[key] = value[key]
        properties = value.get("properties")
        if isinstance(properties, Mapping):
            schema["type"] = "object"
            schema["properties"] = {
                str(name): _field_schema(item) for name, item in properties.items()
            }
        for key in ("anyOf", "oneOf"):
            variants = value.get(key)
            if isinstance(variants, list):
                schema[key] = [
                    _field_schema(item)
                    for item in variants
                    if isinstance(item, Mapping)
                ]
        items = value.get("items")
        if isinstance(items, Mapping):
            schema["items"] = _field_schema(items)
        return schema or {"type": "object"}
    if value == "string":
        return dict(_STRING)
    if value == "string_list":
        return {"type": "array", "items": dict(_STRING)}
    if value == "boolean":
        return {"type": "boolean"}
    if value == "number":
        return {"type": "number"}
    if value == "index":
        return {"type": "integer", "minimum": 0}
    if value == "object":
        return {"type": "object"}
    if value == "object_list":
        return {"type": "array", "items": {"type": "object"}}
    if isinstance(value, list):
        return {"type": "string", "enum": list(value)}
    return {"type": "object"}


def _union(variants: list[object]) -> object:
    """Build one runtime union annotation from JSON-schema variants."""
    if not variants:
        return Any
    if len(variants) == 1:
        return variants[0]
    return reduce(or_, variants)


def _schema_annotation(schema: Mapping[str, object], model_name: str) -> object:
    """Translate the compact contract schema into one Pydantic field annotation."""
    variants = schema.get("anyOf") or schema.get("oneOf")
    has_object_properties = (
        schema.get("type") == "object" and isinstance(schema.get("properties"), Mapping)
    )
    if isinstance(variants, list) and not has_object_properties:
        return _union(
            [
                _schema_annotation(item, f"{model_name}Variant{index}")
                for index, item in enumerate(variants)
                if isinstance(item, Mapping)
            ]
        )

    schema_type = schema.get("type")
    enum = schema.get("enum")
    if isinstance(enum, list) and enum:
        annotation: object = Literal[tuple(enum)]
    elif schema_type == "string":
        annotation = str
    elif schema_type == "boolean":
        annotation = bool
    elif schema_type == "integer":
        annotation = int
    elif schema_type == "number":
        annotation = float
    elif schema_type == "null":
        annotation = type(None)
    elif schema_type == "array":
        items = schema.get("items")
        item_annotation = (
            _schema_annotation(items, f"{model_name}Item") if isinstance(items, Mapping) else Any
        )
        annotation = list[item_annotation]
    elif schema_type == "object":
        properties = schema.get("properties")
        annotation = (
            _model_from_schema(model_name, schema, extra="forbid")
            if isinstance(properties, Mapping)
            else dict[str, Any]
        )
    else:
        annotation = Any

    constraints: dict[str, object] = {}
    if isinstance(schema.get("minLength"), int):
        constraints["min_length"] = schema["minLength"]
    if isinstance(schema.get("minItems"), int):
        constraints["min_length"] = schema["minItems"]
    if isinstance(schema.get("minimum"), (int, float)):
        constraints["ge"] = schema["minimum"]
    if isinstance(schema.get("maximum"), (int, float)):
        constraints["le"] = schema["maximum"]
    if isinstance(schema.get("exclusiveMinimum"), (int, float)):
        constraints["gt"] = schema["exclusiveMinimum"]
    return Annotated[annotation, Field(**constraints)] if constraints else annotation


def _model_from_schema(
    model_name: str,
    schema: Mapping[str, object],
    *,
    extra: str,
) -> type[BaseModel]:
    """Create one typed Pydantic model from the compact stable contract schema."""
    properties = schema.get("properties")
    if not isinstance(properties, Mapping):
        raise ValueError(f"{model_name} requires an object schema with properties.")
    required = {str(item) for item in schema.get("required", []) if isinstance(item, str)}
    fields: dict[str, object] = {}
    for field_name, raw_schema in properties.items():
        if not isinstance(raw_schema, Mapping):
            continue
        name = str(field_name)
        annotation = _schema_annotation(raw_schema, f"{model_name}{name.title().replace('_', '')}")
        if name in required:
            fields[name] = (annotation, ...)
            continue
        fields[name] = (annotation | None, raw_schema.get("default"))
    model_config: dict[str, object] = {"extra": extra}
    for conditional_key in ("anyOf", "oneOf", "allOf"):
        conditional_schema = schema.get(conditional_key)
        if isinstance(conditional_schema, list):
            model_config["json_schema_extra"] = {conditional_key: conditional_schema}
            break
    operation_variants = schema.get("operation_variants")
    validators: dict[str, object] = {}
    if isinstance(operation_variants, Mapping):
        validators["validate_operation_variant"] = _operation_variant_validator(
            model_name,
            operation_variants,
        )
    return create_model(
        model_name,
        __config__=ConfigDict(**model_config),
        __validators__=validators,
        **fields,
    )


def _operation_variant_validator(
    model_name: str,
    variants: Mapping[str, object],
) -> object:
    """Create a validator for operation-specific required fields."""
    normalized_variants = {
        str(operation): dict(rule)
        for operation, rule in variants.items()
        if isinstance(rule, Mapping)
    }

    @model_validator(mode="after")
    def validate_operation_variant(model: BaseModel) -> BaseModel:
        operation = str(getattr(model, "operation", ""))
        rule = normalized_variants.get(operation)
        if rule is None:
            return model

        missing = [
            str(field)
            for field in rule.get("required", [])
            if isinstance(field, str) and getattr(model, field, None) is None
        ]
        if missing:
            raise ValueError(
                f"{model_name}(operation={operation!r}) requires "
                f"{', '.join(missing)} in the same call. "
                f"Missing: {', '.join(missing)}."
            )

        any_required = rule.get("any_required", [])
        if isinstance(any_required, list) and any_required:
            available = [
                str(field)
                for field in any_required
                if isinstance(field, str) and getattr(model, field, None) is not None
            ]
            if not available:
                joined = ", ".join(str(field) for field in any_required)
                raise ValueError(
                    f"{model_name}(operation={operation!r}) requires at least one of: "
                    f"{joined}."
                )
        return model

    return validate_operation_variant


def _operation_variant_schema(
    variants: Mapping[str, object],
) -> list[Schema]:
    """Build compact conditional rules for operation-specific requirements."""
    branches: list[Schema] = []
    for operation, raw_rule in variants.items():
        if not isinstance(raw_rule, Mapping):
            continue
        required = [
            str(field)
            for field in raw_rule.get("required", [])
            if isinstance(field, str)
        ]
        then_schema: Schema = {"required": required}
        any_required = raw_rule.get("any_required", [])
        if isinstance(any_required, list) and any_required:
            then_schema["anyOf"] = [
                {"required": [str(field)]}
                for field in any_required
                if isinstance(field, str)
            ]
        branches.append(
            {
                "if": {
                    "properties": {"operation": {"const": str(operation)}},
                },
                "then": then_schema,
            }
        )
    return branches


def _output_model(name: str, mode: str) -> type[BaseModel] | None:
    """Return the single typed output envelope for one stable responsibility."""
    if name == "preview_logfile":
        return None
    if name == "create_draft":
        return StableDraftCreationResult
    if name == "inspect_source":
        return StableSourceInspectionResult
    if name == "edit_header":
        return StableHeaderMutationResult
    if name == "render_logfile":
        return StableRenderArtifactResult
    if mode == "inspection":
        return StableInspectionResult
    if mode == "validation":
        return StableValidationResult
    if mode == "artifact":
        return StableArtifactResult
    return StableMutationResult


@lru_cache(maxsize=1)
def _canonical_fields() -> dict[str, dict[str, Schema]]:
    return {
        "header": _fields(
            HeaderValuePatch, "", ("value", "source_key", "unit", "provenance", "availability")
        ),
        "section": _fields(UpdateSectionRequest, "patch", ("title", "subtitle", "depth_range")),
        "track": _fields(UpdateTrackRequest, "patch", ("title", "width_mm", "x_scale")),
        "curve": _fields(
            UpdateCurveBindingRequest, "patch", ("label", "scale", "style", "render_mode", "wrap")
        ),
        "raster": _fields(
            UpdateRasterBindingRequest,
            "patch",
            (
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
            ),
        ),
        "remark": _fields(
            UpdateRemarkRequest,
            "patch",
            ("title", "text", "lines", "alignment", "font_size", "border"),
        ),
    }


@lru_cache(maxsize=1)
def _contract_data() -> tuple[dict[str, object], ...]:
    payload = yaml.safe_load(files(ASSET_PACKAGE).joinpath(CONTRACT_ASSET).read_text())
    if not isinstance(payload, Mapping) or payload.get("version") != 1:
        raise ValueError(f"{CONTRACT_ASSET} must declare version 1.")
    tools = payload.get("tools")
    if not isinstance(tools, list) or len(tools) != 17:
        raise ValueError(f"{CONTRACT_ASSET} must define exactly 17 tools.")
    if not all(isinstance(item, Mapping) for item in tools):
        raise ValueError(f"{CONTRACT_ASSET} tools must be mappings.")
    return tuple(dict(item) for item in tools)


@lru_cache(maxsize=1)
def stable_tool_profile() -> tuple[StableToolProfile, ...]:
    """Return the bounded model-facing profile without registering MCP tools."""
    canonical = _canonical_fields()
    profile: list[StableToolProfile] = []
    for entry in _contract_data():
        fields = {
            str(name): _field_schema(value) for name, value in dict(entry.get("fields", {})).items()
        }
        canonical_name = entry.get("canonical_fields")
        if isinstance(canonical_name, str) and canonical_name in {
            "header",
            "track",
            "curve",
            "raster",
        }:
            # Canonical Pydantic constraints are authoritative for the high-risk
            # nested fields that providers repeatedly mis-shaped. YAML may add
            # tool-only fields, but it must not downgrade these typed fields to
            # unconstrained objects/strings. Keep the selection narrow to protect
            # the MCP schema budget.
            fields = {**fields, **canonical.get(canonical_name, {})}
        if entry.get("id") == "edit_remarks":
            remark_properties = _fields(
                AuthoringRemarkSpec,
                "",
                (
                    "remark_id",
                    "title",
                    "text",
                    "lines",
                    "alignment",
                    "font_size",
                    "title_font_size",
                    "border",
                ),
            )
            remark_properties["text"] = {"type": "string", "minLength": 1}
            remark_properties["lines"] = {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 1,
            }
            fields["remark"] = {
                "type": "object",
                "additionalProperties": False,
                "properties": remark_properties,
                "anyOf": [
                    {"required": ["text"]},
                    {"required": ["lines"]},
                ],
            }
        mode = str(entry.get("mode", "mutation"))
        operations = entry.get("operations")
        if isinstance(operations, list):
            fields = {"operation": {"type": "string", "enum": operations}, **fields}
            fields["logfile_path"] = _STRING
            required = ["logfile_path", "operation"]
            required.extend(
                str(item)
                for item in entry.get("required", [])
                if isinstance(item, str) and item not in required
            )
        else:
            required = [str(item) for item in entry.get("required", [])]
        input_schema_definition: Schema = {
            "type": "object",
            "properties": fields,
            "required": required,
        }
        operation_variants = entry.get("operation_variants")
        if isinstance(operation_variants, Mapping):
            input_schema_definition["operation_variants"] = operation_variants
            input_schema_definition["allOf"] = _operation_variant_schema(
                operation_variants,
            )
        annotations = {
            "readOnlyHint": bool(entry.get("read_only", False)),
            "idempotentHint": bool(entry.get("idempotent", False)),
            "destructiveHint": bool(entry.get("destructive", False)),
            "openWorldHint": bool(entry.get("open_world", False)),
        }
        model_schema = dict(input_schema_definition)
        model_schema.pop("allOf", None)
        input_model = _model_from_schema(
            f"{entry['id']}Arguments",
            model_schema,
            # FastMCP builds the public top-level parameter model from a callable
            # signature with its default extra-value behavior. Keep this model in
            # lockstep so the profile matches the stdio schema byte-for-byte.
            extra="ignore",
        )
        input_schema = input_model.model_json_schema(by_alias=True)
        wire_input_schema = dict(input_schema)
        if isinstance(operation_variants, Mapping):
            wire_input_schema["allOf"] = _operation_variant_schema(operation_variants)
        output_model = _output_model(str(entry["id"]), mode)
        profile.append(
            StableToolProfile(
                name=str(entry["id"]),
                description=str(entry["description"]),
                input_model=input_model,
                input_schema=input_schema,
                wire_input_schema=wire_input_schema,
                output_model=output_model,
                output_schema=(
                    output_model.model_json_schema(by_alias=True)
                    if output_model is not None
                    else None
                ),
                annotations=annotations,
            )
        )
    return tuple(profile)


def stable_tool_budget() -> dict[str, int]:
    """Return machine-checkable profile counts and serialized schema sizes."""
    profile = stable_tool_profile()
    return {
        "tool_count": len(profile),
        "input_schema_chars": sum(
            len(json.dumps(item.input_schema, sort_keys=True)) for item in profile
        ),
        "output_schema_chars": sum(
            len(json.dumps(item.output_schema, sort_keys=True))
            for item in profile
            if item.output_schema is not None
        ),
        "description_chars": sum(len(item.description) for item in profile),
        "combined_schema_chars": sum(
            len(json.dumps({"input": item.input_schema, "output": item.output_schema}))
            for item in profile
        ),
    }
