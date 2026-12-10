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

"""Shared renderer interfaces and render result payloads."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from ..model import LogDocument, RasterChannel, RasterElement, WellDataset


@dataclass(slots=True)
class RenderResult:
    """Summary of a completed render operation."""

    backend: str
    page_count: int
    artifact: Any | None = None
    output_path: Path | None = None


class Renderer(ABC):
    """Abstract renderer contract implemented by concrete backends."""

    def _resolved_raster_sample_axis(
        self, channel: RasterChannel, element: RasterElement
    ) -> np.ndarray:
        sample_count = channel.values.shape[1]
        if (
            element.sample_axis_source_origin is not None
            and element.sample_axis_source_step is not None
        ):
            return float(element.sample_axis_source_origin) + float(
                element.sample_axis_source_step
            ) * np.arange(sample_count, dtype=float)
        if channel.sample_axis.shape[0] == sample_count:
            return np.asarray(channel.sample_axis, dtype=float)
        return np.arange(sample_count, dtype=float)

    @abstractmethod
    def render(
        self,
        document: LogDocument,
        dataset: WellDataset,
        *,
        output_path: str | Path | None = None,
    ) -> RenderResult:
        """Render one document and optionally persist the resulting artifact."""
        raise NotImplementedError
