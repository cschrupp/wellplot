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

"""Channel data structures used by the dataset layer."""

from __future__ import annotations

from dataclasses import dataclass, field
from re import fullmatch

import numpy as np
from numpy.typing import ArrayLike
from pydantic import ConfigDict, StrictInt

from ..errors import DatasetValidationError
from ..units import DEFAULT_UNITS, SimpleUnitRegistry

ChannelMetadata = dict[str, object]


def is_dlis_frame_fingerprint(value: str) -> bool:
    """Recognize a complete DLIS FRAME object fingerprint."""
    return fullmatch(r"T\.FRAME-I\..+-O\.-?\d+-C\.\d+", value) is not None


@dataclass(frozen=True, slots=True)
class LASChannelAddress:
    """Original zero-based LAS column; column zero is the shared index."""

    __pydantic_config__ = ConfigDict(extra="forbid")

    curve_index: StrictInt

    def __post_init__(self) -> None:
        """Reject index columns and noninteger addresses."""
        if type(self.curve_index) is not int or self.curve_index < 1:
            raise ValueError("LAS data curve index must be a positive integer.")


@dataclass(frozen=True, slots=True)
class DLISChannelAddress:
    """A CHANNEL sampled in one exact FRAME, scoped to its logical file."""

    __pydantic_config__ = ConfigDict(extra="forbid")

    logical_file_index: StrictInt
    channel_fingerprint: str
    frame_fingerprint: str

    def __post_init__(self) -> None:
        """Reject addresses that do not identify a CHANNEL and FRAME."""
        if type(self.logical_file_index) is not int or self.logical_file_index < 0:
            raise ValueError("DLIS logical file index must be a nonnegative integer.")
        if not fullmatch(
            r"T\.CHANNEL-I\..+-O\.-?\d+-C\.\d+", self.channel_fingerprint
        ) or not is_dlis_frame_fingerprint(self.frame_fingerprint):
            raise ValueError("DLIS address requires CHANNEL and FRAME fingerprints.")


@dataclass(frozen=True, slots=True)
class PhysicalChannelRef:
    """Exact address and a separate content pin in one declared source."""

    __pydantic_config__ = ConfigDict(extra="forbid")

    source_id: str
    address: LASChannelAddress | DLISChannelAddress
    source_sha256: str

    def __post_init__(self) -> None:
        """Require the declared source and a canonical content digest."""
        if not self.source_id.strip() or not fullmatch(r"[0-9a-f]{64}", self.source_sha256):
            raise ValueError("Physical channel references require a source and SHA-256 pin.")


def _as_float_array(values: ArrayLike, *, name: str, ndim: int) -> np.ndarray:
    array = np.asarray(values, dtype=float)
    if array.ndim != ndim:
        raise ValueError(f"{name} must be a {ndim}D array, got shape {array.shape}.")
    if array.size == 0:
        raise ValueError(f"{name} cannot be empty.")
    return array


@dataclass(slots=True)
class BaseChannel:
    """Common metadata and reference-axis behavior shared by all channels."""

    mnemonic: str
    depth: np.ndarray
    depth_unit: str
    value_unit: str | None = None
    description: str = ""
    null_value: float | None = None
    source: str | None = None
    metadata: ChannelMetadata = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Normalize the depth axis and validate the shared channel contract."""
        self.depth = _as_float_array(self.depth, name="depth", ndim=1)
        self.validate()

    @property
    def depth_min(self) -> float:
        """Return the minimum reference-axis value."""
        return float(np.nanmin(self.depth))

    @property
    def depth_max(self) -> float:
        """Return the maximum reference-axis value."""
        return float(np.nanmax(self.depth))

    def depth_in(self, unit: str, registry: SimpleUnitRegistry = DEFAULT_UNITS) -> np.ndarray:
        """Return the reference axis converted to another unit."""
        if registry.normalize(self.depth_unit) == registry.normalize(unit):
            return self.depth.copy()
        return np.asarray([registry.convert(value, self.depth_unit, unit) for value in self.depth])

    def validate(self) -> None:
        """Validate the shared channel contract."""
        if not str(self.mnemonic).strip():
            raise DatasetValidationError("Channel mnemonic cannot be empty.")
        if not str(self.depth_unit).strip():
            raise DatasetValidationError(f"Channel {self.mnemonic} must declare a depth unit.")
        depth = np.asarray(self.depth, dtype=float)
        if depth.ndim != 1:
            raise DatasetValidationError(
                f"Channel {self.mnemonic} depth axis must be 1D, got shape {depth.shape}."
            )
        if depth.size == 0:
            raise DatasetValidationError(f"Channel {self.mnemonic} depth axis cannot be empty.")
        diffs = np.diff(depth)
        monotonic_up = np.all(diffs >= 0)
        monotonic_down = np.all(diffs <= 0)
        if not (monotonic_up or monotonic_down):
            raise DatasetValidationError(f"Depth for {self.mnemonic} must be monotonic.")


@dataclass(slots=True)
class ScalarChannel(BaseChannel):
    """One-dimensional sampled channel aligned to a reference axis."""

    values: np.ndarray = field(default_factory=lambda: np.asarray([], dtype=float))

    def __post_init__(self) -> None:
        """Normalize scalar samples before running the base channel validation."""
        self.values = _as_float_array(self.values, name="values", ndim=1)
        BaseChannel.__post_init__(self)

    def masked_values(self) -> np.ndarray:
        """Return a float copy with declared null values replaced by NaN."""
        masked = self.values.astype(float, copy=True)
        if self.null_value is not None:
            masked[np.isclose(masked, self.null_value, equal_nan=False)] = np.nan
        return masked

    def validate(self) -> None:
        """Validate scalar-channel shape compatibility."""
        BaseChannel.validate(self)
        values = np.asarray(self.values, dtype=float)
        if values.ndim != 1:
            raise DatasetValidationError(
                f"Scalar channel {self.mnemonic} values must be 1D, got shape {values.shape}."
            )
        if values.shape[0] != np.asarray(self.depth, dtype=float).shape[0]:
            raise DatasetValidationError(
                f"Scalar channel {self.mnemonic} depth/value length mismatch: "
                f"{np.asarray(self.depth, dtype=float).shape[0]} vs {values.shape[0]}."
            )


@dataclass(slots=True)
class ArrayChannel(BaseChannel):
    """Two-dimensional channel with a secondary sample axis per reference sample."""

    values: np.ndarray = field(default_factory=lambda: np.empty((0, 0), dtype=float))
    sample_axis: np.ndarray = field(default_factory=lambda: np.asarray([], dtype=float))
    sample_unit: str | None = None
    sample_label: str = "sample"

    def __post_init__(self) -> None:
        """Normalize array samples and sample-axis values before validation."""
        self.values = _as_float_array(self.values, name="values", ndim=2)
        self.sample_axis = _as_float_array(self.sample_axis, name="sample_axis", ndim=1)
        BaseChannel.__post_init__(self)

    def validate(self) -> None:
        """Validate array-channel shape compatibility."""
        BaseChannel.validate(self)
        values = np.asarray(self.values, dtype=float)
        sample_axis = np.asarray(self.sample_axis, dtype=float)
        depth = np.asarray(self.depth, dtype=float)
        if values.ndim != 2:
            raise DatasetValidationError(
                f"Array channel {self.mnemonic} values must be 2D, got shape {values.shape}."
            )
        if sample_axis.ndim != 1:
            raise DatasetValidationError(
                f"Array channel {self.mnemonic} sample axis must be 1D, "
                f"got shape {sample_axis.shape}."
            )
        if values.shape[0] != depth.shape[0]:
            raise DatasetValidationError(
                f"Array channel {self.mnemonic} must have one row per depth sample."
            )
        if values.shape[1] != sample_axis.shape[0]:
            raise DatasetValidationError(
                f"Array channel {self.mnemonic} sample axis length must match column count."
            )


@dataclass(slots=True)
class RasterChannel(ArrayChannel):
    """Array channel intended for raster-style rendering."""

    colormap: str = "viridis"
