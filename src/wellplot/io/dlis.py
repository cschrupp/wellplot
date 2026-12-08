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

"""DLIS ingestion helpers that normalize scalar and raster channels."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from ..errors import DependencyUnavailableError
from ..model import BaseChannel, RasterChannel, ScalarChannel, WellDataset
from ..model.channels import DLISChannelAddress
from ..units import DEFAULT_UNITS

_DEPTH_MNEMONICS = {"DEPT", "DEPTH", "MD", "TDEP"}
_LENGTH_UNITS = {"mm", "cm", "m", "in", "ft"}
_EXACT_FRAME_CACHE_MAX_BYTES = 32 * 1024 * 1024
_SCALED_UNIT_PATTERN = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s*([A-Za-z]+)\s*$"
)


def _normalize_depth_unit(unit_raw: str | None, *, strict: bool = False) -> tuple[str, float]:
    text = str(unit_raw or "").strip()
    if not text:
        if strict:
            raise ValueError("Exact DLIS access requires a declared depth unit.")
        return "m", 1.0

    match = _SCALED_UNIT_PATTERN.match(text)
    if match is not None:
        factor = float(match.group(1))
        base_unit = DEFAULT_UNITS.normalize(match.group(2))
        if base_unit in _LENGTH_UNITS:
            return base_unit, factor

    normalized = DEFAULT_UNITS.normalize(text)
    if normalized in _LENGTH_UNITS:
        return normalized, 1.0
    if strict:
        raise ValueError("Exact DLIS access requires a supported depth unit.")
    return "m", 1.0


def _normalize_value_unit(unit_raw: str | None) -> str | None:
    text = str(unit_raw or "").strip()
    return text or None


def _parameter_value(parameter: object) -> object | None:
    values = getattr(parameter, "values", None)
    if values is None or len(values) == 0:
        return None
    return values[0]


def _parameter_float(parameter: object) -> float | None:
    value = _parameter_value(parameter)
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _micro_time_axis_from_axis(
    axis_obj: object, sample_count: int
) -> tuple[np.ndarray, str | None] | None:
    coordinates = list(getattr(axis_obj, "coordinates", []) or [])
    start = float(coordinates[0]) if coordinates else 0.0

    spacing = getattr(axis_obj, "spacing", None)
    step: float | None = None
    if spacing not in (None, ""):
        try:
            step = float(spacing)
        except (TypeError, ValueError):
            step = None
    if step is None and len(coordinates) >= 2:
        step = float(coordinates[1]) - float(coordinates[0])
    if step is None or np.isclose(step, 0.0):
        return None

    units = _normalize_value_unit(getattr(axis_obj, "units", None))
    axis_id = str(getattr(axis_obj, "axis_id", "") or "").strip().upper()
    if units is None and axis_id == "MICRO_TIME":
        units = "us"
    sample_axis = start + abs(step) * np.arange(sample_count, dtype=float)
    return sample_axis, units


def _micro_time_axis_from_tool(
    channel_obj: object,
    logical_file: object,
    sample_count: int,
) -> tuple[np.ndarray | None, str | None, dict[str, object]]:
    source_tool = getattr(channel_obj, "source", None)
    if source_tool is None or not hasattr(source_tool, "parameters"):
        return None, None, {}

    parameters = {
        str(parameter.name): parameter for parameter in getattr(source_tool, "parameters", [])
    }
    metadata: dict[str, object] = {}
    for name in ("DSIN", "TSTE", "DWCO", "TLL_UT", "TUL_UT", "TWID_UT", "VDM"):
        parameter = parameters.get(name)
        if parameter is None:
            continue
        value = _parameter_value(parameter)
        if value is not None:
            metadata[name] = value

    digitizer_word_count = _parameter_float(parameters.get("DWCO"))
    if digitizer_word_count is not None and int(round(digitizer_word_count)) != sample_count:
        return None, None, metadata

    tool_origin = getattr(source_tool, "origin", None)
    for axis_obj in getattr(logical_file, "axes", []) or []:
        axis_id = str(getattr(axis_obj, "axis_id", "") or "").strip().upper()
        if axis_id != "MICRO_TIME":
            continue
        axis_origin = getattr(axis_obj, "origin", None)
        if tool_origin is not None and axis_origin is not None and tool_origin != axis_origin:
            continue
        axis_result = _micro_time_axis_from_axis(axis_obj, sample_count)
        if axis_result is not None:
            sample_axis, sample_unit = axis_result
            metadata["sample_axis_source"] = "tool_axis"
            return sample_axis, sample_unit, metadata

    digitizer_sample_interval = _parameter_float(parameters.get("DSIN"))
    if digitizer_sample_interval is None or np.isclose(digitizer_sample_interval, 0.0):
        return None, None, metadata
    sample_axis = abs(digitizer_sample_interval) * np.arange(sample_count, dtype=float)
    metadata["sample_axis_source"] = "digitizer_interval"
    return sample_axis, "us", metadata


def _derive_raster_sample_axis(
    channel_obj: object,
    logical_file: object,
    values_2d: np.ndarray,
) -> tuple[np.ndarray, str | None, str, dict[str, object]]:
    sample_count = values_2d.shape[1]
    axis_candidates = list(getattr(channel_obj, "axis", []) or [])
    for axis_obj in axis_candidates:
        axis_id = str(getattr(axis_obj, "axis_id", "") or "").strip().upper()
        if axis_id not in {"MICRO_TIME", "TIME"}:
            continue
        axis_result = _micro_time_axis_from_axis(axis_obj, sample_count)
        if axis_result is None:
            continue
        sample_axis, sample_unit = axis_result
        return sample_axis, sample_unit, "time", {"sample_axis_source": "channel_axis"}

    sample_axis, sample_unit, metadata = _micro_time_axis_from_tool(
        channel_obj,
        logical_file,
        sample_count,
    )
    if sample_axis is not None:
        return sample_axis, sample_unit, "time", metadata

    return np.arange(sample_count, dtype=float), None, "sample", {}


def _extract_well_metadata(logical_file: object) -> dict[str, str]:
    metadata: dict[str, str] = {}
    origins = getattr(logical_file, "origins", []) or []
    if not origins:
        return metadata

    origin = origins[0]
    mapping = {
        "WELL": ("well_name",),
        "COMP": ("company",),
        "FIELD": ("field_name",),
        "WELL_ID": ("well_id",),
        "FILE_ID": ("file_id",),
    }
    for target, candidates in mapping.items():
        for candidate in candidates:
            value = getattr(origin, candidate, None)
            if value in (None, ""):
                continue
            metadata[target] = str(value)
            break
    return metadata


def _build_scalar_channel(
    *,
    channel_name: str,
    channel_obj: object,
    depth: np.ndarray,
    depth_unit: str,
    values: np.ndarray,
    source: str,
) -> ScalarChannel:
    return ScalarChannel(
        mnemonic=channel_name,
        depth=depth,
        depth_unit=depth_unit,
        values=np.asarray(values, dtype=float),
        value_unit=_normalize_value_unit(getattr(channel_obj, "units", None)),
        description=str(getattr(channel_obj, "long_name", "") or ""),
        source=source,
        metadata={
            "original_mnemonic": channel_name,
            "dimension": list(getattr(channel_obj, "dimension", []) or []),
            "reprc": getattr(channel_obj, "reprc", None),
            "properties": list(getattr(channel_obj, "properties", []) or []),
            "source_object": str(getattr(channel_obj, "source", "") or ""),
            "channel_type": "scalar",
        },
    )


def _build_raster_channel(
    *,
    channel_name: str,
    channel_obj: object,
    logical_file: object,
    depth: np.ndarray,
    depth_unit: str,
    values: np.ndarray,
    source: str,
) -> RasterChannel:
    values_2d = np.asarray(values, dtype=float)
    if values_2d.ndim > 2:
        values_2d = values_2d.reshape(values_2d.shape[0], -1)
    sample_axis, sample_unit, sample_label, axis_metadata = _derive_raster_sample_axis(
        channel_obj,
        logical_file,
        values_2d,
    )
    return RasterChannel(
        mnemonic=channel_name,
        depth=depth,
        depth_unit=depth_unit,
        values=values_2d,
        value_unit=_normalize_value_unit(getattr(channel_obj, "units", None)),
        sample_axis=sample_axis,
        sample_unit=sample_unit,
        sample_label=sample_label,
        description=str(getattr(channel_obj, "long_name", "") or ""),
        source=source,
        metadata={
            "original_mnemonic": channel_name,
            "dimension": list(getattr(channel_obj, "dimension", []) or []),
            "reprc": getattr(channel_obj, "reprc", None),
            "properties": list(getattr(channel_obj, "properties", []) or []),
            "source_object": str(getattr(channel_obj, "source", "") or ""),
            "channel_type": "raster",
            **axis_metadata,
        },
    )


def _should_replace_channel(existing: BaseChannel | None, candidate: BaseChannel) -> bool:
    if existing is None:
        return True
    if candidate.depth.shape[0] > existing.depth.shape[0]:
        return True
    if candidate.depth.shape[0] < existing.depth.shape[0]:
        return False
    return isinstance(existing, ScalarChannel) and isinstance(candidate, RasterChannel)


def _open_dlis(path: Path) -> object:
    try:
        from dlisio import dlis
    except ImportError as exc:
        raise DependencyUnavailableError(
            "DLIS ingestion requires dlisio. Install wellplot[dlis]."
        ) from exc

    return dlis.load(str(path))


def read_dlis_channel(
    path: Path,
    address: DLISChannelAddress,
    *,
    frame_cache: dict[tuple[Path, str, int, str], np.ndarray] | None = None,
    source_sha256: str | None = None,
) -> BaseChannel:
    """Decode only the chosen frame and select its exact channel and index."""
    with _open_dlis(path) as logical_files:
        if address.logical_file_index >= len(logical_files):
            raise KeyError(address.logical_file_index)
        logical = logical_files[address.logical_file_index]
        frames = [
            frame for frame in logical.frames if frame.fingerprint == address.frame_fingerprint
        ]
        if len(frames) != 1:
            raise KeyError(address.frame_fingerprint)
        (frame,) = frames
        channels = [
            item for item in frame.channels if item.fingerprint == address.channel_fingerprint
        ]
        if len(channels) != 1:
            raise KeyError(address.channel_fingerprint)
        (channel,) = channels
        if frame.index_type != "BOREHOLE-DEPTH" or not frame.channels:
            raise ValueError("Exact DLIS access requires a supported borehole depth index.")
        index = frame.channels[0]
        if channel.fingerprint == index.fingerprint:
            raise ValueError("The native frame index is not a data curve.")
        depth_unit, depth_factor = _normalize_depth_unit(index.units, strict=True)
        frame_key = (
            path.resolve(),
            source_sha256 or "",
            address.logical_file_index,
            address.frame_fingerprint,
        )
        cache = frame_cache if source_sha256 is not None else None
        data = cache.get(frame_key) if cache is not None else None
        if data is None:
            data = frame.curves(strict=True)
            if cache is not None and data.nbytes <= _EXACT_FRAME_CACHE_MAX_BYTES:
                cache.clear()
                data.setflags(write=False)
                cache[frame_key] = data
        depth = np.asarray(data[index.fingerprint], dtype=float) * depth_factor
        values = np.array(data[channel.fingerprint], dtype=float, copy=True)
        kwargs = {
            "channel_name": channel.name,
            "channel_obj": channel,
            "depth": depth,
            "depth_unit": depth_unit,
            "values": values,
            "source": str(path),
        }
        if values.ndim == 1:
            return _build_scalar_channel(**kwargs)
        if values.ndim == 2:
            return _build_raster_channel(logical_file=logical, **kwargs)
        raise ValueError("Unsupported DLIS channel sample shape.")


def load_dlis(path: str | Path) -> WellDataset:
    """Load a DLIS file and normalize its first logical file into a dataset."""
    dlis_path = Path(path)
    logical_files = _open_dlis(dlis_path)
    if not logical_files:
        raise ValueError(f"No logical files found in DLIS source: {dlis_path}")

    logical_file = logical_files[0]
    well_metadata = _extract_well_metadata(logical_file)
    dataset = WellDataset(
        name=str(well_metadata.get("WELL") or dlis_path.stem),
        well_metadata=well_metadata,
        provenance={
            "source_path": str(dlis_path),
            "format": "DLIS",
            "logical_files": len(logical_files),
        },
    )

    frame_count = 0
    loaded_channels = 0
    selected_addresses: dict[str, tuple[str, str]] = {}
    collision_candidates: dict[str, list[tuple[str, str]]] = {}
    for frame in getattr(logical_file, "frames", []) or []:
        frame_count += 1
        curves = frame.curves()
        dtype_names = set(curves.dtype.names or ())
        if not dtype_names:
            continue

        index_name = str(getattr(frame, "index", ""))
        if not index_name or index_name not in dtype_names:
            continue

        frame_channels = list(getattr(frame, "channels", []) or [])
        frame_channel_map = {str(channel.name): channel for channel in frame_channels}
        index_channel = frame_channel_map.get(index_name)
        depth_unit, depth_factor = _normalize_depth_unit(
            getattr(index_channel, "units", None) if index_channel is not None else None
        )
        depth = np.asarray(curves[index_name], dtype=float) * depth_factor

        for channel in frame_channels:
            channel_name = str(channel.name)
            if channel_name not in dtype_names:
                continue
            if channel_name.upper() == "FRAMENO":
                continue
            if channel_name == index_name:
                continue

            values = np.asarray(curves[channel_name], dtype=float)
            if values.ndim == 1:
                if channel_name.upper() in _DEPTH_MNEMONICS and np.allclose(
                    values, depth, equal_nan=True
                ):
                    continue
                candidate = _build_scalar_channel(
                    channel_name=channel_name,
                    channel_obj=channel,
                    depth=depth,
                    depth_unit=depth_unit,
                    values=values,
                    source=str(dlis_path),
                )
            else:
                candidate = _build_raster_channel(
                    channel_name=channel_name,
                    channel_obj=channel,
                    logical_file=logical_file,
                    depth=depth,
                    depth_unit=depth_unit,
                    values=values,
                    source=str(dlis_path),
                )

            existing = dataset.channels.get(channel_name)
            address = (channel.fingerprint, frame.fingerprint)
            if existing is not None:
                candidates = collision_candidates.setdefault(
                    channel_name, [selected_addresses[channel_name]]
                )
                if address not in candidates:
                    candidates.append(address)
            if _should_replace_channel(existing, candidate):
                dataset.add_channel(candidate)
                selected_addresses[channel_name] = address
                loaded_channels += 1

    dataset.provenance["frames_processed"] = frame_count
    dataset.provenance["channels_loaded"] = len(dataset.channels)
    if collision_candidates:
        dataset.provenance["legacy_channel_collisions"] = {
            name: {
                "code": "LEGACY_MNEMONIC_COLLISION",
                "logical_file_index": 0,
                "selected": selected_addresses[name],
                "candidates": tuple(candidates),
            }
            for name, candidates in collision_candidates.items()
            if len(candidates) > 1
        }
    if not dataset.channels:
        raise ValueError(f"No channels could be normalized from DLIS source: {dlis_path}")
    return dataset
