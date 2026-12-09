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

"""Service-layer tests for the optional wellplot MCP support."""

from __future__ import annotations

import importlib.util
import json
import os
import re
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import yaml

try:
    from tests._mcp_fixtures import REPO_ROOT, create_mcp_fixture_paths
except ModuleNotFoundError:  # pragma: no cover - exercised by unittest discovery mode
    from _mcp_fixtures import REPO_ROOT, create_mcp_fixture_paths

from wellplot.agent.tool_contract import stable_tool_profile
from wellplot.authoring import load_authoring_document
from wellplot.authoring_service import (
    AuthoringService,
    CurveBindingPatch,
    DepthPatch,
    PagePatch,
    RasterBindingPatch,
    RemarkPatch,
    SectionPatch,
    TrackPatch,
)
from wellplot.errors import (
    AuthoringPublicationRecoveryError,
    AuthoringSnapshotConflictError,
    PathAccessError,
    TemplateValidationError,
)
from wellplot.mcp import service

HAS_LAS = importlib.util.find_spec("lasio") is not None
_PROMPT_TOOL_REFERENCE = re.compile(r"\b([a-z][a-z0-9_]*)\(\.\.\.\)")


class McpServiceTests(unittest.TestCase):
    """Verify the pure-Python MCP service helpers."""

    @classmethod
    def setUpClass(cls) -> None:
        """Create synthetic LAS-backed logfile fixtures once for the test class."""
        super().setUpClass()
        cls._fixture_tmpdir = tempfile.TemporaryDirectory(dir=REPO_ROOT, prefix="mcp-service-")
        cls._fixture_paths = create_mcp_fixture_paths(Path(cls._fixture_tmpdir.name))

    @classmethod
    def tearDownClass(cls) -> None:
        """Remove the shared synthetic fixture directory after all tests finish."""
        cls._fixture_tmpdir.cleanup()
        super().tearDownClass()

    def _seed_header_mapping_draft(self, draft_path: Path) -> None:
        """Create one draft with deterministic heading slots for ingestion tests."""
        service.create_logfile_draft(
            str(draft_path),
            source_logfile_path=self._fixture_paths.single_logfile_relative,
            root=REPO_ROOT,
        )
        service.set_heading_content(
            str(draft_path),
            patch={
                "provider_name": "Company",
                "general_fields": [
                    {
                        "key": "company",
                        "label": "Company",
                        "source_key": "COMP",
                    },
                    {
                        "key": "well",
                        "label": "Well",
                        "source_key": "WELL",
                    },
                    {
                        "key": "service_company",
                        "label": "Service Company",
                        "value": "Legacy Header Service",
                    },
                ],
                "service_titles": [
                    {
                        "value": "Legacy Title",
                        "alignment": "left",
                        "bold": True,
                    }
                ],
                "detail": {
                    "kind": "open_hole",
                    "rows": [
                        {
                            "label": "Date",
                            "values": [
                                {"source_key": "DATE"},
                                "",
                            ],
                        },
                        {
                            "label_cells": ["Run", "Direction"],
                            "columns": [
                                {"cells": [""]},
                                {"cells": [""]},
                            ],
                        },
                        {
                            "label": "Service Company",
                            "values": ["Legacy Detail Service", ""],
                        },
                    ],
                },
            },
            root=REPO_ROOT,
        )

    def _canonical_logfile_hash(self, logfile_path: Path) -> str:
        """Validate one saved draft and return its deterministic canonical fingerprint."""
        spec = service.load_logfile(logfile_path, allowed_root=REPO_ROOT)
        canonical = AuthoringService.from_mapping(service.report_to_dict(spec))
        validation = canonical.validate()
        self.assertTrue(validation.valid, validation.errors)
        payload = canonical.document.model_dump(mode="json")
        return sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

    def _round_trip_logfile(self, logfile_path: Path) -> str:
        """Exercise serialize/reload validation independently of persistence helpers."""
        spec = service.load_logfile(logfile_path, allowed_root=REPO_ROOT)
        serialized = service.report_to_yaml(spec)
        self.assertIsInstance(serialized, str)
        reloaded = service.load_logfile_text(
            serialized,
            base_dir=logfile_path.parent,
            allowed_root=REPO_ROOT,
        )
        canonical = AuthoringService.from_mapping(service.report_to_dict(reloaded))
        validation = canonical.validate()
        self.assertTrue(validation.valid, validation.errors)
        return self._canonical_logfile_hash(logfile_path)

    def _create_transaction_draft(self) -> tuple[tempfile.TemporaryDirectory[str], Path]:
        """Create an isolated logfile for transaction-boundary regressions."""
        temporary = tempfile.TemporaryDirectory(dir=REPO_ROOT, prefix="authoring-transaction-")
        logfile_path = Path(temporary.name) / "draft.log.yaml"
        service.create_logfile_draft(
            str(logfile_path),
            source_logfile_path=self._fixture_paths.single_logfile_relative,
            root=REPO_ROOT,
        )
        return temporary, logfile_path

    def test_authoring_persistence_rejects_stale_file_revision(self) -> None:
        """Do not overwrite file edits made after the authoring snapshot was loaded."""
        temporary, logfile_path = self._create_transaction_draft()
        with temporary:
            original_bytes = logfile_path.read_bytes()
            expected_revision = sha256(original_bytes).hexdigest()
            spec = service.load_logfile(logfile_path, allowed_root=REPO_ROOT)
            document = AuthoringService.from_mapping(service.report_to_dict(spec)).document
            concurrent_bytes = b"# concurrent edit\n" + original_bytes
            logfile_path.write_bytes(concurrent_bytes)

            with self.assertRaises(AuthoringSnapshotConflictError):
                service.persist_authoring_document(
                    document.model_copy(update={"title": "Should Not Publish"}),
                    logfile_path=logfile_path,
                    root=REPO_ROOT,
                    expected_file_sha256=expected_revision,
                )

            self.assertEqual(logfile_path.read_bytes(), concurrent_bytes)

    def test_authoring_persistence_round_trips_before_atomic_publish(self) -> None:
        """Publish only a validated, reloadable canonical YAML candidate."""
        temporary, logfile_path = self._create_transaction_draft()
        with temporary:
            expected_revision = sha256(logfile_path.read_bytes()).hexdigest()
            spec = service.load_logfile(logfile_path, allowed_root=REPO_ROOT)
            document = AuthoringService.from_mapping(service.report_to_dict(spec)).document
            updated = document.model_copy(update={"title": "Transactionally Updated"})

            service.persist_authoring_document(
                updated,
                logfile_path=logfile_path,
                root=REPO_ROOT,
                expected_file_sha256=expected_revision,
            )

            persisted = service.load_logfile(logfile_path, allowed_root=REPO_ROOT)
            persisted_document = AuthoringService.from_mapping(
                service.report_to_dict(persisted)
            ).document
            self.assertEqual(persisted_document.title, "Transactionally Updated")
            self.assertTrue(
                all(path.name == "draft.log.yaml" for path in Path(temporary.name).iterdir())
            )

    def test_authoring_persistence_replace_failure_preserves_public_file(self) -> None:
        """A failed atomic replace leaves the prior public YAML untouched."""
        temporary, logfile_path = self._create_transaction_draft()
        with temporary:
            original_bytes = logfile_path.read_bytes()
            spec = service.load_logfile(logfile_path, allowed_root=REPO_ROOT)
            mapping = service.report_to_dict(spec)
            with (
                patch.object(service.os, "replace", side_effect=OSError("injected replace")),
                self.assertRaisesRegex(OSError, "injected replace"),
            ):
                service._persist_validated_logfile_mapping(
                    mapping,
                    logfile_path=logfile_path,
                    root=REPO_ROOT,
                )

            self.assertEqual(logfile_path.read_bytes(), original_bytes)
            self.assertEqual(list(Path(temporary.name).iterdir()), [logfile_path])

    def test_authoring_persistence_reload_failure_rolls_back_publication(self) -> None:
        """Restore the exact prior file if post-publication reload fails."""
        temporary, logfile_path = self._create_transaction_draft()
        with temporary:
            original_bytes = logfile_path.read_bytes()
            spec = service.load_logfile(logfile_path, allowed_root=REPO_ROOT)
            mapping = service.report_to_dict(spec)
            real_load = service.load_logfile
            call_count = 0

            def fail_published_reload(path: object, *, allowed_root: object = None) -> object:
                nonlocal call_count
                call_count += 1
                if call_count == 2:
                    raise TemplateValidationError("injected reload failure")
                return real_load(path, allowed_root=allowed_root)

            with (
                patch.object(service, "load_logfile", side_effect=fail_published_reload),
                self.assertRaisesRegex(TemplateValidationError, "injected reload failure"),
            ):
                service._persist_validated_logfile_mapping(
                    mapping,
                    logfile_path=logfile_path,
                    root=REPO_ROOT,
                )

            self.assertEqual(logfile_path.read_bytes(), original_bytes)
            self.assertEqual(list(Path(temporary.name).iterdir()), [logfile_path])

    def test_authoring_persistence_classifies_restore_failure(self) -> None:
        """Expose a distinct recovery error when the old bytes cannot be restored."""
        temporary, logfile_path = self._create_transaction_draft()
        with temporary:
            original_bytes = logfile_path.read_bytes()
            spec = service.load_logfile(logfile_path, allowed_root=REPO_ROOT)
            mapping = service.report_to_dict(spec)
            mapping["name"] = "Changed before injected recovery failure"
            real_load = service.load_logfile
            real_replace = service.os.replace
            load_count = 0
            replace_count = 0

            def fail_published_reload(path: object, *, allowed_root: object = None) -> object:
                nonlocal load_count
                load_count += 1
                if load_count == 2:
                    raise TemplateValidationError("injected reload failure")
                return real_load(path, allowed_root=allowed_root)

            def fail_restore_replace(source: object, destination: object) -> None:
                nonlocal replace_count
                replace_count += 1
                if replace_count == 2:
                    raise OSError("injected restoration failure")
                real_replace(source, destination)

            with (
                patch.object(service, "load_logfile", side_effect=fail_published_reload),
                patch.object(service.os, "replace", side_effect=fail_restore_replace),
                self.assertRaises(AuthoringPublicationRecoveryError) as raised,
            ):
                service._persist_validated_logfile_mapping(
                    mapping,
                    logfile_path=logfile_path,
                    root=REPO_ROOT,
                )

            self.assertEqual(raised.exception.publication_error_type, "TemplateValidationError")
            self.assertEqual(raised.exception.recovery_error_type, "OSError")
            self.assertIn("recovery could not restore", str(raised.exception))
            self.assertNotEqual(logfile_path.read_bytes(), original_bytes)

    def _seed_structural_raster_binding(self, draft_path: Path, *, track_id: str) -> None:
        """Admit a real synthetic raster in the existing compatibility fixture."""
        from dlis_synthetic import build

        service.update_track(
            str(draft_path),
            section_id="main",
            track_id=track_id,
            patch={"kind": "array"},
            root=REPO_ROOT,
        )
        mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
        source = draft_path.parent / "raster.dlis"
        depth = [1000.0, 1001.0, 1002.0]
        source.write_bytes(
            build(
                [
                    (
                        "FRAME",
                        0,
                        [
                            ("DEPTH", 0, 1, depth),
                            *[
                                (name, 0, 1, [1.0, 2.0, 3.0])
                                for name in ("GR", "CALI", "RT", "CBL")
                            ],
                            ("VDL", 0, 4, [[1.0, 2.0, 3.0, 4.0]] * 3),
                        ],
                    )
                ]
            )
        )
        mapping["document"]["layout"]["log_sections"][0]["data"] = {
            "source_path": str(source),
            "source_format": "dlis",
        }
        for binding in mapping["document"]["bindings"]["channels"]:
            if binding.get("channel") == "VDL" and binding.get("kind", "curve") == "curve":
                binding["channel"] = "CBL"
        draft_path.write_text(yaml.safe_dump(mapping, sort_keys=False), encoding="utf-8")
        service.bind_raster(
            str(draft_path), section_id="main", track_id=track_id, channel="VDL", root=REPO_ROOT
        )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_validate_logfile_success(self) -> None:
        """Validate a real example logfile under the repository root."""
        result = service.validate_logfile(
            self._fixture_paths.single_logfile_relative,
            root=REPO_ROOT,
        )

        self.assertTrue(result.valid)
        self.assertEqual(result.name, "MCP Single Fixture")
        self.assertEqual(result.render_backend, "matplotlib")
        self.assertEqual(result.section_ids, ["main"])

    def test_validate_logfile_returns_invalid_for_schema_error(self) -> None:
        """Return a structured invalid result for logfile/schema failures."""
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            logfile_path = root / "broken.log.yaml"
            logfile_path.write_text("- not-a-mapping\n", encoding="utf-8")

            result = service.validate_logfile(str(logfile_path), root=root)

        self.assertFalse(result.valid)
        self.assertEqual(result.name, "")
        self.assertEqual(result.render_backend, "")
        self.assertEqual(result.section_ids, [])
        self.assertIn("root must be a mapping", result.message)

    def test_validation_tiers_isolate_source_and_render_requirements(self) -> None:
        """Allow structural edits while data and render tiers reject an unavailable source."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )
            mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            mapping["document"]["layout"]["log_sections"][0]["data"]["source_path"] = (
                "missing-source.las"
            )
            draft_path.write_text(yaml.safe_dump(mapping, sort_keys=False), encoding="utf-8")

            service.set_remarks_content(
                str(draft_path),
                remarks=[{"title": "Structural", "lines": ["Source may be repaired later."]}],
                root=REPO_ROOT,
            )

            structural = service.validate_logfile(
                str(draft_path),
                level="structural",
                root=REPO_ROOT,
            )
            data = service.validate_logfile(
                str(draft_path),
                level="data",
                root=REPO_ROOT,
            )
            render = service.validate_logfile(
                str(draft_path),
                level="render",
                root=REPO_ROOT,
            )

        self.assertTrue(structural.valid, structural.message)
        self.assertEqual(structural.validation_level, "structural")
        self.assertFalse(data.valid)
        self.assertEqual(data.validation_level, "data")
        self.assertIn("missing-source.las", data.message)
        self.assertFalse(render.valid)
        self.assertEqual(render.validation_level, "render")
        self.assertIn("missing-source.las", render.message)

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_data_validation_rejects_unresolved_binding_channels(self) -> None:
        """Require each persisted binding channel to resolve at the data tier."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )
            mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            mapping["document"]["bindings"]["channels"].append(
                {
                    "section": "main",
                    "track_id": "cbl",
                    "channel": "UNKNOWN_CURVE",
                    "kind": "curve",
                }
            )
            service._persist_validated_logfile_mapping(
                mapping,
                logfile_path=draft_path,
                root=REPO_ROOT,
            )

            structural = service.validate_logfile(
                str(draft_path),
                level="structural",
                root=REPO_ROOT,
            )
            data = service.validate_logfile(
                str(draft_path),
                level="data",
                root=REPO_ROOT,
            )

        self.assertTrue(structural.valid, structural.message)
        self.assertFalse(data.valid)
        self.assertIn("UNKNOWN_CURVE", data.message)

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_validate_logfile_text_success(self) -> None:
        """Validate unsaved logfile text relative to the provided base directory."""
        result = service.validate_logfile_text(
            self._fixture_paths.single_logfile_text,
            base_dir=self._fixture_paths.fixture_dir.relative_to(REPO_ROOT),
            root=REPO_ROOT,
        )

        self.assertTrue(result.valid)
        self.assertEqual(result.name, "MCP Single Fixture")
        self.assertEqual(result.render_backend, "matplotlib")
        self.assertEqual(result.section_ids, ["main"])

    def test_validate_logfile_text_returns_invalid_for_schema_error(self) -> None:
        """Return a structured invalid result for broken logfile text."""
        result = service.validate_logfile_text(
            "- not-a-mapping\n",
            root=REPO_ROOT,
        )

        self.assertFalse(result.valid)
        self.assertEqual(result.name, "")
        self.assertEqual(result.render_backend, "")
        self.assertEqual(result.section_ids, [])
        self.assertIn("root must be a mapping", result.message)

    def test_validate_logfile_blocks_template_outside_root(self) -> None:
        """Reject template inheritance paths that escape the allowed server root."""
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            outside_template = Path(tempfile.gettempdir()) / "outside-template.log.yaml"
            logfile_path = root / "job.log.yaml"
            logfile_path.write_text(
                "\n".join(
                    [
                        "template:",
                        f"  path: {outside_template}",
                        "version: 1",
                        "name: Escaping template",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            with self.assertRaises(PathAccessError):
                service.validate_logfile(str(logfile_path), root=root)

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_inspect_data_source_returns_channel_metadata(self) -> None:
        """Inspect one raw LAS source before draft authoring starts."""
        result = service.inspect_data_source(
            str(self._fixture_paths.las_path),
            root=REPO_ROOT,
        )

        self.assertEqual(result.source_path, str(self._fixture_paths.las_path))
        self.assertEqual(result.source_format_detected, "las")
        self.assertEqual(result.dataset_name, "MCP FIXTURE-01")
        self.assertEqual(result.index.depth_unit, "m")
        self.assertEqual(result.index.depth_min, 1000.0)
        self.assertEqual(result.index.depth_max, 1020.0)
        self.assertEqual(result.index.sample_count, 11)
        self.assertTrue(result.index.shared_axis)
        self.assertEqual(result.channel_count, 5)
        self.assertIn("COMP", result.metadata_keys)
        self.assertIn("FLD", result.metadata_keys)
        self.assertIn("WELL", result.metadata_keys)
        self.assertIn("source_path", result.provenance)
        gr_summary = next(channel for channel in result.channels if channel.mnemonic == "GR")
        self.assertEqual(gr_summary.kind, "scalar")
        self.assertEqual(gr_summary.value_shape, [11])
        self.assertEqual(gr_summary.value_unit, "gAPI")
        self.assertEqual(gr_summary.value_min, 70.0)
        self.assertEqual(gr_summary.value_max, 90.0)

    def test_inspect_data_source_blocks_path_outside_root(self) -> None:
        """Reject raw source inspection when the path escapes the server root."""
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            with self.assertRaises(PathAccessError):
                service.inspect_data_source("../outside.las", root=root)

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_check_channel_availability_from_source_supports_aliases(self) -> None:
        """Resolve exact and alias channel requests against one raw source."""
        result = service.check_channel_availability(
            ["GR", "gamma ray", "NPHI"],
            source_path=str(self._fixture_paths.las_path),
            root=REPO_ROOT,
        )

        self.assertEqual(result.target_kind, "source")
        self.assertEqual(result.source_format_detected, "las")
        self.assertEqual(result.available_channels, ["CBL", "VDL", "GR", "CALI", "RT"])
        self.assertEqual(result.found_channels, ["GR"])
        self.assertEqual(result.missing_channels, ["NPHI"])
        self.assertEqual(result.alias_matches[0]["requested_channel"], "gamma ray")
        self.assertEqual(result.alias_matches[0]["matched_channels"], ["GR"])
        self.assertEqual(result.resolutions[0].status, "exact")
        self.assertEqual(result.resolutions[1].status, "alias")
        self.assertEqual(result.resolutions[2].status, "missing")
        self.assertEqual(result.resolutions[2].canonical_alias_id, "neutron_porosity")

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_check_channel_availability_from_logfile_uses_section_dataset(self) -> None:
        """Resolve requested channels through one logfile-backed section dataset."""
        result = service.check_channel_availability(
            ["gamma ray", "RT"],
            logfile_path=self._fixture_paths.single_logfile_relative,
            root=REPO_ROOT,
        )

        self.assertEqual(result.target_kind, "logfile")
        self.assertEqual(result.logfile_path, str(self._fixture_paths.single_logfile))
        self.assertEqual(result.section_id, "main")
        self.assertEqual(result.found_channels, ["GR", "RT"])
        self.assertEqual(result.missing_channels, [])

    def test_check_channel_availability_requires_one_target(self) -> None:
        """Reject missing or conflicting target arguments for channel checks."""
        with self.assertRaises(ValueError):
            service.check_channel_availability(["GR"], root=REPO_ROOT)

        with self.assertRaises(ValueError):
            service.check_channel_availability(
                ["GR"],
                source_path=str(self._fixture_paths.las_path),
                logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_inspect_logfile_returns_multisection_metadata(self) -> None:
        """Inspect a multisection fixture and expose section/source summaries."""
        result = service.inspect_logfile(
            self._fixture_paths.multi_logfile_relative,
            root=REPO_ROOT,
        )

        self.assertEqual(result.name, "MCP Multi Fixture")
        self.assertEqual(result.render_backend, "matplotlib")
        self.assertEqual(result.section_ids, ["main_pass", "repeat_pass"])
        self.assertTrue(result.has_remarks)
        self.assertEqual(len(result.sections), 2)
        self.assertEqual(result.sections[0].id, "main_pass")
        self.assertEqual(result.sections[0].source_path, str(self._fixture_paths.las_path))
        self.assertIn("depth", result.sections[0].track_ids)

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_preview_logfile_png_returns_png_bytes(self) -> None:
        """Render a PNG preview from a real logfile path."""
        png_bytes = service.preview_logfile_png(
            self._fixture_paths.single_logfile_relative,
            dpi=96,
            root=REPO_ROOT,
        )

        self.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"))

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_preview_section_png_returns_png_bytes(self) -> None:
        """Render a section-scoped PNG preview from a real logfile path."""
        png_bytes = service.preview_section_png(
            self._fixture_paths.single_logfile_relative,
            section_id="main",
            dpi=96,
            root=REPO_ROOT,
        )

        self.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"))

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_preview_track_png_returns_png_bytes(self) -> None:
        """Render a track-scoped PNG preview from a real logfile path."""
        inspection = service.inspect_logfile(
            self._fixture_paths.single_logfile_relative,
            root=REPO_ROOT,
        )
        png_bytes = service.preview_track_png(
            self._fixture_paths.single_logfile_relative,
            section_id=inspection.sections[0].id,
            track_ids=[inspection.sections[0].track_ids[1]],
            dpi=96,
            root=REPO_ROOT,
        )

        self.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"))

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_preview_window_png_returns_png_bytes(self) -> None:
        """Render a depth-window PNG preview from a real logfile path."""
        inspection = service.inspect_logfile(
            self._fixture_paths.multi_logfile_relative,
            root=REPO_ROOT,
        )
        top_depth = inspection.sections[0].depth_range[0]
        png_bytes = service.preview_window_png(
            self._fixture_paths.multi_logfile_relative,
            depth_range=(top_depth, top_depth + 8.0),
            section_ids=[inspection.sections[0].id],
            dpi=96,
            root=REPO_ROOT,
        )

        self.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"))

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_preview_section_png_rejects_unknown_section(self) -> None:
        """Reject explicit section preview requests for missing section ids."""
        with self.assertRaises(TemplateValidationError):
            service.preview_section_png(
                self._fixture_paths.single_logfile_relative,
                section_id="missing",
                root=REPO_ROOT,
            )

    def test_preview_track_png_rejects_empty_track_selection(self) -> None:
        """Reject track-scoped preview requests without track ids."""
        with self.assertRaises(ValueError):
            service.preview_track_png(
                "examples/cbl_main.log.yaml",
                section_id="main",
                track_ids=[],
                root=REPO_ROOT,
            )

    def test_preview_window_png_rejects_zero_height_depth_range(self) -> None:
        """Reject depth-window previews whose interval has no height."""
        with self.assertRaises(ValueError):
            service.preview_window_png(
                "examples/cbl_main.log.yaml",
                depth_range=(100.0, 100.0),
                root=REPO_ROOT,
            )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_render_logfile_to_file_writes_pdf(self) -> None:
        """Render a real logfile to an explicit output file path."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            output_path = Path(tmpdir) / "mcp-render.pdf"
            result = service.render_logfile_to_file(
                self._fixture_paths.single_logfile_relative,
                str(output_path),
                root=REPO_ROOT,
            )

            self.assertEqual(result.backend, "matplotlib")
            self.assertEqual(result.output_path, str(output_path))
            self.assertTrue(output_path.exists())
            self.assertGreater(output_path.stat().st_size, 0)

    def test_render_logfile_to_file_rejects_existing_path_without_overwrite(self) -> None:
        """Protect existing files unless overwrite is explicitly enabled."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            output_path = Path(tmpdir) / "mcp-render.pdf"
            output_path.write_bytes(b"existing")

            with self.assertRaises(FileExistsError):
                service.render_logfile_to_file(
                    "examples/cbl_main.log.yaml",
                    str(output_path),
                    root=REPO_ROOT,
                )

    def test_export_example_bundle_writes_packaged_files(self) -> None:
        """Export one packaged example bundle into a writable directory."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            output_dir = Path(tmpdir) / "example-bundle"
            result = service.export_example_bundle(
                "cbl_log_example",
                str(output_dir),
                root=REPO_ROOT,
            )

            self.assertEqual(result.example_id, "cbl_log_example")
            self.assertEqual(result.output_dir, str(output_dir))
            self.assertEqual(
                [Path(path).name for path in result.written_files],
                list(service.PRODUCTION_EXAMPLE_FILES),
            )
            for filename in service.PRODUCTION_EXAMPLE_FILES:
                self.assertTrue((output_dir / filename).exists())

    def test_export_example_bundle_rejects_existing_target_without_overwrite(self) -> None:
        """Protect example bundle writes unless overwrite is explicitly enabled."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            output_dir = Path(tmpdir) / "example-bundle"
            output_dir.mkdir(parents=True, exist_ok=True)
            (output_dir / "README.md").write_text("existing\n", encoding="utf-8")

            with self.assertRaises(FileExistsError):
                service.export_example_bundle(
                    "cbl_log_example",
                    str(output_dir),
                    root=REPO_ROOT,
                )

    def test_export_example_bundle_blocks_output_outside_root(self) -> None:
        """Reject example bundle writes that escape the configured server root."""
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            with self.assertRaises(PathAccessError):
                service.export_example_bundle(
                    "cbl_log_example",
                    "../outside",
                    root=root,
                )

    def test_create_logfile_draft_requires_exactly_one_seed_source(self) -> None:
        """Reject missing or conflicting draft seed arguments."""
        with self.assertRaises(ValueError):
            service.create_logfile_draft("draft.log.yaml", root=REPO_ROOT)

        with self.assertRaises(ValueError):
            service.create_logfile_draft(
                "draft.log.yaml",
                example_id="cbl_log_example",
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

    def test_create_logfile_draft_clones_existing_logfile(self) -> None:
        """Clone an existing logfile into a rebased normalized authoring draft."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            output_path = Path(tmpdir) / "drafts" / "single-draft.log.yaml"
            result = service.create_logfile_draft(
                str(output_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            self.assertEqual(result.output_path, str(output_path))
            self.assertEqual(result.name, "MCP Single Fixture")
            self.assertEqual(result.section_ids, ["main"])
            self.assertEqual(result.seed_kind, "logfile")
            self.assertEqual(result.seed_value, str(self._fixture_paths.single_logfile))
            self.assertTrue(output_path.exists())

            saved_text = output_path.read_text(encoding="utf-8")
            self.assertIn("version: 1", saved_text)
            self.assertNotIn("\ntemplate:\n", saved_text)
            expected_source_path = Path(
                os.path.relpath(self._fixture_paths.las_path, start=output_path.parent)
            ).as_posix()
            self.assertIn(f"source_path: {expected_source_path}", saved_text)
            self._round_trip_logfile(output_path)

    def test_create_logfile_draft_from_packaged_example_writes_normalized_yaml(self) -> None:
        """Create one normalized draft logfile directly from a packaged example."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            output_path = Path(tmpdir) / "drafts" / "example-draft.log.yaml"
            result = service.create_logfile_draft(
                str(output_path),
                example_id="cbl_log_example",
                root=REPO_ROOT,
            )

            self.assertEqual(result.output_path, str(output_path))
            self.assertEqual(result.seed_kind, "example")
            self.assertEqual(result.seed_value, "cbl_log_example")
            self.assertTrue(output_path.exists())

            saved_text = output_path.read_text(encoding="utf-8")
            self.assertIn("CBL Log Example Full Reconstruction", saved_text)
            self.assertNotIn("\ntemplate:\n", saved_text)
            expected_render_path = (
                REPO_ROOT / "workspace" / "renders" / "CBL_log_example_full_reconstruction.pdf"
            )
            expected_output_path = Path(
                os.path.relpath(expected_render_path, start=output_path.parent)
            ).as_posix()
            expected_main_source_path = REPO_ROOT / "workspace" / "data" / "CBL_Main.dlis"
            expected_main_source = Path(
                os.path.relpath(expected_main_source_path, start=output_path.parent)
            ).as_posix()
            self.assertIn(f"output_path: {expected_output_path}", saved_text)
            self.assertIn(f"source_path: {expected_main_source}", saved_text)

    def test_packaged_examples_create_and_round_trip_canonically(self) -> None:
        """Require every shipped example to enter and remain in canonical state."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            for example_id in service.PRODUCTION_EXAMPLE_IDS:
                with self.subTest(example_id=example_id):
                    draft_path = Path(tmpdir) / f"{example_id}.log.yaml"
                    result = service.create_logfile_draft(
                        str(draft_path),
                        example_id=example_id,
                        root=REPO_ROOT,
                    )

                    self.assertTrue(draft_path.exists())
                    self.assertEqual(result.seed_value, example_id)
                    self._round_trip_logfile(draft_path)

    def test_forge_between_instances_fill_survives_unrelated_remarks_mutation(self) -> None:
        """Keep local fill references valid after canonical id deduplication and reload."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "forge.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                example_id="forge16b_porosity_example",
                root=REPO_ROOT,
            )

            def porosity_binding(section_id: str, channel: str) -> dict[str, object]:
                mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
                return next(
                    binding
                    for binding in mapping["document"]["bindings"]["channels"]
                    if binding.get("section") == section_id
                    and binding.get("track_id") == "porosity"
                    and binding.get("channel") == channel
                )

            initial_nphi = porosity_binding("lower_review", "NPHI")
            initial_rhob = porosity_binding("lower_review", "RHOB")
            self.assertEqual(
                initial_nphi["fill"]["other_element_id"],
                initial_rhob["id"],
            )

            remarks = [
                {
                    "title": "Round-trip check",
                    "lines": ["Unrelated remarks mutation must preserve porosity fills."],
                    "alignment": "left",
                }
            ]
            service.set_remarks_content(str(draft_path), remarks=remarks, root=REPO_ROOT)
            first_hash = self._round_trip_logfile(draft_path)

            saved_nphi = porosity_binding("lower_review", "NPHI")
            saved_rhob = porosity_binding("lower_review", "RHOB")
            self.assertEqual(saved_nphi["fill"]["other_element_id"], saved_rhob["id"])

            service.set_remarks_content(str(draft_path), remarks=remarks, root=REPO_ROOT)
            self.assertEqual(first_hash, self._round_trip_logfile(draft_path))

    def test_packaged_mutation_families_remain_canonical(self) -> None:
        """Require applicable mutation families to persist canonical packaged drafts."""

        def add_annotation(draft_path: Path) -> None:
            service.add_track(
                str(draft_path),
                section_id="main_pass",
                id="round_trip_notes",
                title="Round-trip Notes",
                kind="annotation",
                width_mm=14.0,
                root=REPO_ROOT,
            )
            service.add_annotation_object(
                str(draft_path),
                section_id="main_pass",
                track_id="round_trip_notes",
                annotation={
                    "kind": "text",
                    "depth": 500.0,
                    "text": "Round-trip validation",
                    "lane_start": 0.0,
                    "lane_end": 1.0,
                },
                root=REPO_ROOT,
            )

        def update_forge_fill(draft_path: Path) -> None:
            mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            nphi_binding = next(
                binding
                for binding in mapping["document"]["bindings"]["channels"]
                if binding.get("section") == "lower_review"
                and binding.get("track_id") == "porosity"
                and binding.get("channel") == "NPHI"
            )
            fill = dict(nphi_binding["fill"])
            fill["label"] = "Round-trip crossover"
            service.update_curve_binding(
                str(draft_path),
                section_id="lower_review",
                track_id="porosity",
                channel="NPHI",
                binding_id=str(nphi_binding["id"]),
                patch={"fill": fill},
                root=REPO_ROOT,
            )

        cbl_mutations = [
            (
                "header",
                lambda draft_path: service.set_heading_content(
                    str(draft_path),
                    patch={"provider_name": "Round-trip Logging"},
                    root=REPO_ROOT,
                ),
            ),
            (
                "report_settings",
                lambda draft_path: service.set_page_layout(
                    str(draft_path),
                    page_patch={"margin_top_mm": 12.0},
                    root=REPO_ROOT,
                ),
            ),
            (
                "remarks",
                lambda draft_path: service.set_remarks_content(
                    str(draft_path),
                    remarks=[
                        {
                            "title": "Round-trip remarks",
                            "lines": ["Canonical persistence mutation smoke test."],
                            "alignment": "left",
                        }
                    ],
                    root=REPO_ROOT,
                ),
            ),
            (
                "section",
                lambda draft_path: service.update_section(
                    str(draft_path),
                    section_id="main_pass",
                    subtitle="Round-trip main pass",
                    root=REPO_ROOT,
                ),
            ),
            (
                "track",
                lambda draft_path: service.update_track(
                    str(draft_path),
                    section_id="main_pass",
                    track_id="cbl",
                    patch={"title": "Round-trip CBL"},
                    root=REPO_ROOT,
                ),
            ),
            (
                "curve_binding",
                lambda draft_path: service.update_curve_binding(
                    str(draft_path),
                    section_id="main_pass",
                    track_id="cbl",
                    channel="CBL",
                    binding_id="cbl_0_100_main",
                    patch={"label": "Round-trip CBL amplitude"},
                    root=REPO_ROOT,
                ),
            ),
            (
                "raster_binding",
                lambda draft_path: service.update_raster_binding(
                    str(draft_path),
                    section_id="main_pass",
                    track_id="vdl",
                    channel="VDL",
                    patch={"label": "Round-trip VDL"},
                    root=REPO_ROOT,
                ),
            ),
            ("annotation", add_annotation),
        ]
        forge_mutations = [("fill", update_forge_fill)]

        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            for example_id, mutations in (
                ("cbl_log_example", cbl_mutations),
                ("forge16b_porosity_example", forge_mutations),
            ):
                for mutation_family, mutate in mutations:
                    with self.subTest(
                        example_id=example_id,
                        mutation_family=mutation_family,
                    ):
                        draft_path = Path(tmpdir) / f"{example_id}-{mutation_family}.log.yaml"
                        service.create_logfile_draft(
                            str(draft_path),
                            example_id=example_id,
                            root=REPO_ROOT,
                        )
                        mutate(draft_path)
                        self._round_trip_logfile(draft_path)

    def test_forge_common_mutation_families_remain_canonical(self) -> None:
        """Exercise Forge's applicable non-raster mutation families after creation."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "forge-common-mutations.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                example_id="forge16b_porosity_example",
                root=REPO_ROOT,
            )

            mutations = [
                lambda: service.set_heading_content(
                    str(draft_path),
                    patch={"provider_name": "Round-trip Logging"},
                    root=REPO_ROOT,
                ),
                lambda: service.set_page_layout(
                    str(draft_path),
                    page_patch={"margin_top_mm": 12.0},
                    root=REPO_ROOT,
                ),
                lambda: service.set_remarks_content(
                    str(draft_path),
                    remarks=[
                        {
                            "title": "Round-trip remarks",
                            "lines": ["Canonical persistence mutation smoke test."],
                            "alignment": "left",
                        }
                    ],
                    root=REPO_ROOT,
                ),
                lambda: service.update_section(
                    str(draft_path),
                    section_id="upper_review",
                    subtitle="Round-trip upper review",
                    root=REPO_ROOT,
                ),
                lambda: service.update_track(
                    str(draft_path),
                    section_id="upper_review",
                    track_id="porosity",
                    patch={"title": "Round-trip porosity"},
                    root=REPO_ROOT,
                ),
                lambda: service.update_curve_binding(
                    str(draft_path),
                    section_id="upper_review",
                    track_id="porosity",
                    channel="RHOB",
                    binding_id="rhob_overlay",
                    patch={"label": "Round-trip density"},
                    root=REPO_ROOT,
                ),
            ]
            for mutate in mutations:
                mutate()
                self._round_trip_logfile(draft_path)

            service.add_track(
                str(draft_path),
                section_id="upper_review",
                id="round_trip_notes",
                title="Round-trip Notes",
                kind="annotation",
                width_mm=14.0,
                root=REPO_ROOT,
            )
            service.add_annotation_object(
                str(draft_path),
                section_id="upper_review",
                track_id="round_trip_notes",
                annotation={
                    "kind": "text",
                    "depth": 2500.0,
                    "text": "Round-trip validation",
                    "lane_start": 0.0,
                    "lane_end": 1.0,
                },
                root=REPO_ROOT,
            )
            self._round_trip_logfile(draft_path)

    def test_summarize_logfile_draft_returns_authoring_metadata(self) -> None:
        """Summarize one draft logfile for deterministic authoring planning."""
        result = service.summarize_logfile_draft(
            self._fixture_paths.single_logfile_relative,
            root=REPO_ROOT,
        )

        self.assertEqual(result.name, "MCP Single Fixture")
        self.assertEqual(result.render_backend, "matplotlib")
        self.assertEqual(result.section_count, 1)
        self.assertEqual(result.section_ids, ["main"])
        section = result.sections[0]
        self.assertEqual(section.id, "main")
        self.assertEqual(section.curve_binding_count, 5)
        self.assertEqual(section.raster_binding_count, 0)
        self.assertIn("depth", section.track_ids)
        self.assertIn("gr", section.track_ids)
        self.assertIn("gr", section.bindings_by_track)
        self.assertEqual(section.bindings_by_track["gr"][0]["channel"], "GR")
        self.assertEqual(section.bindings_by_track["rt"][0]["channel"], "RT")
        if HAS_LAS:
            self.assertTrue(section.dataset_loaded)
            self.assertEqual(section.dataset_message, "")
            self.assertIn("GR", section.available_channels)
        else:
            self.assertFalse(section.dataset_loaded)
            self.assertIn("lasio", section.dataset_message)

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_set_section_data_source_replaces_one_draft_source(self) -> None:
        """Replace one draft section source path and persist the validated result."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            replacement_las = Path(tmpdir) / "replacement.las"
            replacement_text = self._fixture_paths.las_path.read_text(encoding="utf-8").replace(
                "MCP FIXTURE-01",
                "MCP REPLACEMENT-01",
            )
            replacement_las.write_text(replacement_text, encoding="utf-8")
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            result = service.set_section_data_source(
                str(draft_path),
                section_id="main",
                source_path=str(replacement_las),
                subtitle="Replacement LAS Source",
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertEqual(result.section_id, "main")
            self.assertEqual(result.source_path, str(replacement_las))
            self.assertEqual(result.source_format, "las")
            self.assertEqual(result.subtitle, "Replacement LAS Source")
            self.assertIn("GR", result.available_channels)
            self.assertIn("WELL", result.metadata_keys)
            self.assertEqual(result.depth_unit, "m")
            self.assertEqual(result.sample_count, 11)

            summary = service.summarize_logfile_draft(str(draft_path), root=REPO_ROOT)
            self.assertEqual(summary.sections[0].source_path, str(replacement_las))
            self.assertEqual(summary.sections[0].source_format, "las")

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_update_section_persists_title_subtitle_and_depth_range(self) -> None:
        """Patch one section's display metadata and normalize the depth range."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.multi_logfile_relative,
                root=REPO_ROOT,
            )

            result = service.update_section(
                str(draft_path),
                section_id="repeat_pass",
                title="Repeat Review",
                subtitle="Focused Window",
                depth_range=(100400.0, 101400.0),
                depth_range_unit="cm",
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertEqual(result.section_id, "repeat_pass")
            self.assertEqual(result.title, "Repeat Review")
            self.assertEqual(result.subtitle, "Focused Window")
            self.assertEqual(result.depth_range, [1004.0, 1014.0])
            self.assertEqual(result.depth_range_unit, "m")
            self.assertIn("depth", result.track_ids)

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            sections = saved_mapping["document"]["layout"]["log_sections"]
            saved_section = next(section for section in sections if section["id"] == "repeat_pass")
            self.assertEqual(saved_section["title"], "Repeat Review")
            self.assertEqual(saved_section["subtitle"], "Focused Window")
            self.assertEqual(saved_section["depth_range"], [1004.0, 1014.0])

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_update_section_requires_actual_section_edits(self) -> None:
        """Reject empty section updates and unit-only depth requests."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            with self.assertRaises(TemplateValidationError):
                service.update_section(
                    str(draft_path),
                    section_id="main",
                    root=REPO_ROOT,
                )

            with self.assertRaises(TemplateValidationError):
                service.update_section(
                    str(draft_path),
                    section_id="main",
                    depth_range_unit="ft",
                    root=REPO_ROOT,
                )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_set_depth_axis_updates_document_depth(self) -> None:
        """Persist one document-level depth-axis update for later previews and renders."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            result = service.set_depth_axis(
                str(draft_path),
                unit="ft",
                scale=240.0,
                major_step=10.0,
                minor_step=2.0,
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertEqual(result.depth_axis["unit"], "ft")
            self.assertEqual(result.depth_axis["scale"], 240.0)
            self.assertEqual(result.depth_axis["major_step"], 10.0)
            self.assertEqual(result.depth_axis["minor_step"], 2.0)

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            self.assertEqual(saved_mapping["document"]["depth"]["unit"], "ft")
            self.assertEqual(saved_mapping["document"]["depth"]["scale"], 240.0)

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_set_depth_axis_requires_one_value(self) -> None:
        """Reject empty depth-axis edits before mutating a draft."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            with self.assertRaises(TemplateValidationError):
                service.set_depth_axis(str(draft_path), root=REPO_ROOT)

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_set_section_view_updates_section_depth_axis_and_page_layout(self) -> None:
        """Persist one composite section-view edit through one validated save."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            result = service.set_section_view(
                str(draft_path),
                section_id="main",
                title="Composite Review",
                subtitle="Focused Window",
                depth_range=(3300.0, 3320.0),
                depth_range_unit="ft",
                unit="ft",
                scale=240.0,
                major_step=20.0,
                minor_step=5.0,
                page_patch={
                    "size": "Letter",
                    "width_mm": 279.4,
                    "height_mm": 215.9,
                    "orientation": "landscape",
                    "continuous": True,
                },
                render_patch={
                    "dpi": 200,
                    "output_path": "./section-view.pdf",
                },
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertEqual(result.section_id, "main")
            self.assertEqual(result.title, "Composite Review")
            self.assertEqual(result.subtitle, "Focused Window")
            self.assertEqual(result.depth_range, [3300.0, 3320.0])
            self.assertEqual(result.depth_range_unit, "ft")
            self.assertEqual(result.depth_axis["unit"], "ft")
            self.assertEqual(result.depth_axis["scale"], 240.0)
            self.assertEqual(result.page["size"], "Letter")
            self.assertEqual(result.page["orientation"], "landscape")
            self.assertEqual(result.page["continuous"], True)
            self.assertEqual(result.render["dpi"], 200)
            self.assertEqual(result.render["output_path"], "section-view.pdf")

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            saved_section = saved_mapping["document"]["layout"]["log_sections"][0]
            self.assertEqual(saved_section["title"], "Composite Review")
            self.assertEqual(saved_section["subtitle"], "Focused Window")
            self.assertEqual(saved_section["depth_range"], [3300.0, 3320.0])
            self.assertEqual(saved_mapping["document"]["depth"]["unit"], "ft")
            self.assertEqual(saved_mapping["document"]["page"]["size"], "Letter")
            self.assertEqual(saved_mapping["render"]["output_path"], "section-view.pdf")

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_replicate_section_structure_backfills_section_on_existing_bindings(self) -> None:
        """Replication should materialize explicit section ids on pre-existing bindings."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            initial_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            initial_bindings = initial_mapping["document"]["bindings"]["channels"]
            for binding in initial_bindings:
                binding.pop("section", None)
            draft_path.write_text(
                yaml.safe_dump(initial_mapping, sort_keys=False),
                encoding="utf-8",
            )
            self.assertTrue(any("section" not in binding for binding in initial_bindings))

            result = service.replicate_section_structure(
                str(draft_path),
                source_section_id="main",
                target_section_id="repeat",
                include_bindings=False,
                root=REPO_ROOT,
            )

            self.assertEqual(result.source_section_id, "main")
            self.assertEqual(result.target_section_id, "repeat")

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            saved_bindings = saved_mapping["document"]["bindings"]["channels"]
            self.assertTrue(saved_bindings)
            self.assertTrue(all(binding.get("section") == "main" for binding in saved_bindings))
            self.assertEqual(
                [section["id"] for section in saved_mapping["document"]["layout"]["log_sections"]],
                ["main", "repeat"],
            )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_set_section_view_requires_actual_or_supported_patches(self) -> None:
        """Reject empty composite edits and unsupported nested patch keys."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            with self.assertRaises(TemplateValidationError):
                service.set_section_view(
                    str(draft_path),
                    section_id="main",
                    root=REPO_ROOT,
                )

            with self.assertRaises(TemplateValidationError):
                service.set_section_view(
                    str(draft_path),
                    section_id="main",
                    depth_range_unit="ft",
                    root=REPO_ROOT,
                )

            with self.assertRaises(TemplateValidationError):
                service.set_section_view(
                    str(draft_path),
                    section_id="main",
                    page_patch={"unknown": 1},
                    root=REPO_ROOT,
                )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_set_page_layout_updates_page_and_render_settings(self) -> None:
        """Persist page and render layout changes for later preview and render steps."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            result = service.set_page_layout(
                str(draft_path),
                page_patch={
                    "size": "Letter",
                    "width_mm": 279.4,
                    "height_mm": 215.9,
                    "orientation": "landscape",
                    "continuous": True,
                    "track_header_height_mm": 24.0,
                },
                render_patch={
                    "dpi": 200,
                    "output_path": "./updated-render.pdf",
                    "continuous_strip_page_height_mm": 350.0,
                },
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertEqual(result.page["size"], "Letter")
            self.assertEqual(result.page["width_mm"], 279.4)
            self.assertEqual(result.page["height_mm"], 215.9)
            self.assertEqual(result.page["orientation"], "landscape")
            self.assertEqual(result.page["continuous"], True)
            self.assertEqual(result.page["track_header_height_mm"], 24.0)
            self.assertEqual(result.render["dpi"], 200)
            self.assertEqual(result.render["output_path"], "updated-render.pdf")
            self.assertEqual(result.render["continuous_strip_page_height_mm"], 350.0)

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            self.assertEqual(saved_mapping["document"]["page"]["size"], "Letter")
            self.assertEqual(saved_mapping["document"]["page"]["width_mm"], 279.4)
            self.assertEqual(saved_mapping["document"]["page"]["height_mm"], 215.9)
            self.assertEqual(saved_mapping["document"]["page"]["orientation"], "landscape")
            self.assertEqual(saved_mapping["render"]["dpi"], 200)
            self.assertEqual(saved_mapping["render"]["output_path"], "updated-render.pdf")

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_set_page_layout_rejects_empty_or_unknown_patches(self) -> None:
        """Reject empty layout edits and unsupported patch keys."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            with self.assertRaises(TemplateValidationError):
                service.set_page_layout(str(draft_path), root=REPO_ROOT)

            with self.assertRaises(TemplateValidationError):
                service.set_page_layout(
                    str(draft_path),
                    page_patch={"unknown": 1},
                    root=REPO_ROOT,
                )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_set_page_layout_blocks_output_path_outside_root(self) -> None:
        """Reject render output defaults that escape the configured server root."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            with self.assertRaises(PathAccessError):
                service.set_page_layout(
                    str(draft_path),
                    render_patch={"output_path": "../../../outside.pdf"},
                    root=REPO_ROOT,
                )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_set_matplotlib_style_updates_report_wide_grid_style(self) -> None:
        """Persist one report-wide Matplotlib style patch for later previews and renders."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            result = service.set_matplotlib_style(
                str(draft_path),
                style_patch={
                    "grid": {
                        "depth_major_color": "#555555",
                        "depth_minor_color": "#9a9a9a",
                        "x_major_linewidth": 0.8,
                        "x_minor_linewidth": 0.45,
                    }
                },
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertEqual(result.style["grid"]["depth_major_color"], "#555555")
            self.assertEqual(result.style["grid"]["depth_minor_color"], "#9a9a9a")
            self.assertEqual(result.style["grid"]["x_major_linewidth"], 0.8)
            self.assertEqual(result.style["grid"]["x_minor_linewidth"], 0.45)

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            saved_style = saved_mapping["render"]["matplotlib"]["style"]
            self.assertEqual(saved_style["grid"]["depth_major_color"], "#555555")
            self.assertEqual(saved_style["grid"]["depth_minor_color"], "#9a9a9a")
            self.assertEqual(saved_style["grid"]["x_major_linewidth"], 0.8)
            self.assertEqual(saved_style["grid"]["x_minor_linewidth"], 0.45)

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_set_matplotlib_style_rejects_empty_patch(self) -> None:
        """Reject empty report-wide style edits before mutating a draft."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            with self.assertRaises(TemplateValidationError):
                service.set_matplotlib_style(
                    str(draft_path),
                    style_patch={},
                    root=REPO_ROOT,
                )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_add_track_appends_one_track_to_draft(self) -> None:
        """Append one track to a cloned draft and persist the updated order."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            result = service.add_track(
                str(draft_path),
                section_id="main",
                id="porosity",
                title="Porosity",
                kind="normal",
                width_mm=32.0,
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertEqual(result.section_id, "main")
            self.assertEqual(result.track_id, "porosity")
            self.assertEqual(result.track_ids[-1], "porosity")
            self.assertEqual(result.track_count, 7)

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            tracks = saved_mapping["document"]["layout"]["log_sections"][0]["tracks"]
            self.assertEqual(tracks[-1]["id"], "porosity")
            self.assertEqual(tracks[-1]["position"], 7)

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_add_track_is_idempotent_for_equivalent_track_definition(self) -> None:
        """Treat a retry of an equivalent track add as a successful no-op."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            original = draft_path.read_bytes()
            result = service.add_track(
                str(draft_path),
                section_id="main",
                id="gr",
                title="GR",
                kind="normal",
                width_mm=28.0,
                root=REPO_ROOT,
            )

            self.assertFalse(result.changed)
            self.assertTrue(result.already_exists)
            self.assertEqual(draft_path.read_bytes(), original)

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_add_track_rejects_conflicting_duplicate_track_id(self) -> None:
        """Reject a duplicate track whose requested definition conflicts."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            with self.assertRaisesRegex(
                TemplateValidationError,
                "different properties .*operation='update'",
            ):
                service.add_track(
                    str(draft_path),
                    section_id="main",
                    id="gr",
                    title="Different GR",
                    kind="normal",
                    width_mm=28.0,
                    root=REPO_ROOT,
                )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_update_track_merges_patch_and_persists(self) -> None:
        """Patch one existing track without forcing the agent to add a replacement."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            result = service.update_track(
                str(draft_path),
                section_id="main",
                track_id="rt",
                patch={
                    "title": "Resistivity",
                    "width_mm": 30.0,
                    "x_scale": {
                        "kind": "log",
                        "min": 0.2,
                        "max": 2000.0,
                    },
                    "grid": {
                        "vertical_main_color": "#333333",
                        "vertical_main_scale": "logarithmic",
                        "vertical_main_spacing_mode": "scale",
                        "vertical_main_line_count": 5,
                    },
                    "track_header": {
                        "objects": [
                            {"kind": "title", "enabled": True, "line_units": 1},
                            {"kind": "scale", "enabled": False, "line_units": 1},
                            {"kind": "legend", "enabled": True, "line_units": 2},
                            {
                                "kind": "divisions",
                                "enabled": True,
                                "reserve_space": True,
                                "line_units": 1,
                            },
                        ]
                    },
                },
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertEqual(result.section_id, "main")
            self.assertEqual(result.track_id, "rt")
            self.assertEqual(result.track["title"], "Resistivity")
            self.assertEqual(result.track["width_mm"], 30.0)
            self.assertEqual(result.track["x_scale"]["kind"], "log")
            self.assertEqual(result.track["grid"]["vertical"]["main"]["color"], "#333333")
            self.assertEqual(
                result.track["grid"]["vertical"]["main"]["spacing_mode"],
                "scale",
            )
            self.assertFalse(result.track["track_header"]["objects"][1]["enabled"])

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            tracks = saved_mapping["document"]["layout"]["log_sections"][0]["tracks"]
            saved_track = next(track for track in tracks if track["id"] == "rt")
            self.assertEqual(saved_track["title"], "Resistivity")
            self.assertEqual(saved_track["x_scale"]["max"], 2000.0)
            self.assertEqual(saved_track["grid"]["vertical"]["main"]["line_count"], 5)
            self.assertEqual(saved_track["grid"]["vertical"]["main"]["scale"], "logarithmic")
            self.assertTrue(saved_track["track_header"]["objects"][3]["enabled"])

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_update_reference_track_projects_typed_presentation(self) -> None:
        """Persist reference-track presentation through the MCP service boundary."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )
            service.add_track(
                str(draft_path),
                section_id="main",
                id="depth_custom",
                title="Depth",
                kind="reference",
                width_mm=12.0,
                root=REPO_ROOT,
            )

            result = service.update_track(
                str(draft_path),
                section_id="main",
                track_id="depth_custom",
                patch={
                    "reference": {
                        "scale_ratio": 500,
                        "major_step": 50,
                        "minor_step": 10,
                        "secondary_grid_display": False,
                        "display_unit_in_header": False,
                        "number_format": "fixed",
                        "precision": 1,
                        "events": [{"depth": 1002.0, "label": "Casing Foot"}],
                    }
                },
                root=REPO_ROOT,
            )

            reference = result.track["reference"]
            self.assertEqual(reference["scale_ratio"], 500)
            self.assertEqual(reference["major_step"], 50.0)
            self.assertFalse(reference["secondary_grid"]["display"])
            self.assertFalse(reference["header"]["display_unit"])
            self.assertEqual(reference["number_format"]["format"], "fixed")
            self.assertEqual(reference["events"][0]["label"], "Casing Foot")

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_update_track_rejects_unknown_patch_key(self) -> None:
        """Reject track patches outside the supported editable surface."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            with self.assertRaises(TemplateValidationError):
                service.update_track(
                    str(draft_path),
                    section_id="main",
                    track_id="rt",
                    patch={"unsupported": True},
                    root=REPO_ROOT,
                )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_inspect_track_bindings_returns_explicit_binding_inventory(self) -> None:
        """Expose current bindings and scales for one existing track."""
        result = service.inspect_track_bindings(
            self._fixture_paths.single_logfile_relative,
            section_id="main",
            track_id="rt",
            root=REPO_ROOT,
        )

        self.assertEqual(result.section_id, "main")
        self.assertEqual(result.track_id, "rt")
        self.assertEqual(result.track["title"], "RT")
        self.assertEqual(result.curve_binding_count, 1)
        self.assertEqual(result.raster_binding_count, 0)
        self.assertEqual(result.bindings[0]["channel"], "RT")
        self.assertEqual(result.bindings[0]["kind"], "curve")
        self.assertIn("RT", result.available_channels)
        self.assertTrue(result.dataset_loaded)

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_set_track_scales_updates_track_and_multiple_curve_scales(self) -> None:
        """Update one track x_scale and multiple curve scales in one deterministic call."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )
            service.add_track(
                str(draft_path),
                section_id="main",
                id="qc",
                title="QC",
                kind="normal",
                width_mm=24.0,
                root=REPO_ROOT,
            )
            service.bind_curve(
                str(draft_path),
                section_id="main",
                track_id="qc",
                channel="GR",
                scale={"kind": "linear", "min": 0.0, "max": 150.0},
                root=REPO_ROOT,
            )
            service.bind_curve(
                str(draft_path),
                section_id="main",
                track_id="qc",
                channel="CALI",
                scale={"kind": "linear", "min": 6.0, "max": 16.0},
                root=REPO_ROOT,
            )

            result = service.set_track_scales(
                str(draft_path),
                section_id="main",
                track_id="qc",
                x_scale={"kind": "linear", "min": 0.0, "max": 200.0, "unit": "gAPI"},
                curve_scale={"kind": "linear", "min": 0.0, "max": 100.0, "unit": "gAPI"},
                channel_scales={
                    "CALI": {
                        "kind": "linear",
                        "min": 5.0,
                        "max": 15.0,
                        "unit": "in",
                    },
                    "GR": {
                        "kind": "linear",
                        "min": 10.0,
                        "max": 110.0,
                        "unit": "gAPI",
                    },
                },
                root=REPO_ROOT,
            )

            self.assertEqual(result.track["x_scale"]["max"], 200.0)
            self.assertEqual(result.updated_channels, ["CALI", "GR"])
            binding_by_channel = {binding["channel"]: binding for binding in result.bindings}
            self.assertEqual(binding_by_channel["CALI"]["scale"]["min"], 5.0)
            self.assertEqual(binding_by_channel["GR"]["scale"]["max"], 110.0)
            self.assertEqual(
                result.track["grid"]["vertical"]["main"]["spacing_mode"],
                "count",
            )

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            tracks = saved_mapping["document"]["layout"]["log_sections"][0]["tracks"]
            saved_track = next(track for track in tracks if track["id"] == "qc")
            self.assertEqual(saved_track["x_scale"]["max"], 200.0)
            self.assertEqual(saved_track["grid"]["vertical"]["main"]["scale"], "linear")
            self.assertEqual(saved_track["grid"]["vertical"]["main"]["spacing_mode"], "count")
            self.assertEqual(
                saved_track["grid"]["vertical"]["secondary"]["scale"],
                "linear",
            )
            self.assertEqual(
                saved_track["grid"]["vertical"]["secondary"]["spacing_mode"],
                "count",
            )
            bindings = saved_mapping["document"]["bindings"]["channels"]
            saved_qc_bindings = {
                binding["channel"]: binding
                for binding in bindings
                if binding.get("section") == "main" and binding.get("track_id") == "qc"
            }
            self.assertEqual(saved_qc_bindings["CALI"]["scale"]["min"], 5.0)
            self.assertEqual(saved_qc_bindings["GR"]["scale"]["max"], 110.0)
            self.assertNotIn("unit", saved_track["x_scale"])
            self.assertNotIn("unit", saved_qc_bindings["CALI"]["scale"])

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_set_track_scales_syncs_vertical_grid_for_log_tracks(self) -> None:
        """Log-scale track updates should also switch the vertical grid convention to scale/log."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )
            service.add_track(
                str(draft_path),
                section_id="main",
                id="res",
                title="Resistivity",
                kind="normal",
                width_mm=28.0,
                root=REPO_ROOT,
            )
            service.bind_curve(
                str(draft_path),
                section_id="main",
                track_id="res",
                channel="RT",
                scale={"kind": "log", "min": 0.2, "max": 2000.0},
                root=REPO_ROOT,
            )

            result = service.set_track_scales(
                str(draft_path),
                section_id="main",
                track_id="res",
                x_scale={"kind": "log", "min": 2.0, "max": 200.0},
                curve_scale={"kind": "log", "min": 2.0, "max": 200.0},
                root=REPO_ROOT,
            )

            self.assertEqual(result.track["x_scale"]["kind"], "log")
            self.assertEqual(result.track["grid"]["vertical"]["main"]["scale"], "logarithmic")
            self.assertEqual(
                result.track["grid"]["vertical"]["main"]["spacing_mode"],
                "scale",
            )
            self.assertEqual(
                result.track["grid"]["vertical"]["secondary"]["scale"],
                "logarithmic",
            )
            self.assertEqual(
                result.track["grid"]["vertical"]["secondary"]["spacing_mode"],
                "scale",
            )

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            tracks = saved_mapping["document"]["layout"]["log_sections"][0]["tracks"]
            saved_track = next(track for track in tracks if track["id"] == "res")
            self.assertEqual(saved_track["x_scale"]["min"], 2.0)
            self.assertEqual(saved_track["x_scale"]["max"], 200.0)
            self.assertEqual(saved_track["grid"]["vertical"]["main"]["scale"], "logarithmic")
            self.assertEqual(saved_track["grid"]["vertical"]["main"]["spacing_mode"], "scale")
            self.assertEqual(
                saved_track["grid"]["vertical"]["secondary"]["scale"],
                "logarithmic",
            )
            self.assertEqual(
                saved_track["grid"]["vertical"]["secondary"]["spacing_mode"],
                "scale",
            )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_add_annotation_object_persists_one_annotation(self) -> None:
        """Append one annotation object to an annotation track and persist it."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )
            service.add_track(
                str(draft_path),
                section_id="main",
                id="notes",
                title="Notes",
                kind="annotation",
                width_mm=18.0,
                root=REPO_ROOT,
            )

            result = service.add_annotation_object(
                str(draft_path),
                section_id="main",
                track_id="notes",
                annotation={
                    "kind": "text",
                    "depth": 1008.0,
                    "text": "Top pay",
                    "lane_start": 0.0,
                    "lane_end": 1.0,
                },
                root=REPO_ROOT,
            )

            self.assertEqual(result.annotation_index, 0)
            self.assertEqual(result.annotation_count, 1)
            self.assertEqual(result.annotation["kind"], "text")
            self.assertEqual(result.annotation["text"], "Top pay")

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            tracks = saved_mapping["document"]["layout"]["log_sections"][0]["tracks"]
            saved_track = next(track for track in tracks if track["id"] == "notes")
            self.assertEqual(saved_track["annotations"][0]["text"], "Top pay")

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_update_annotation_object_merges_patch_and_persists(self) -> None:
        """Patch one annotation object without rewriting the whole track."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )
            service.add_track(
                str(draft_path),
                section_id="main",
                id="notes",
                title="Notes",
                kind="annotation",
                width_mm=18.0,
                annotations=[{"kind": "text", "depth": 1008.0, "text": "Top pay"}],
                root=REPO_ROOT,
            )

            result = service.update_annotation_object(
                str(draft_path),
                section_id="main",
                track_id="notes",
                annotation_index=0,
                patch={"text": "Updated pay", "font_size": 8.5},
                root=REPO_ROOT,
            )

            self.assertEqual(result.annotation_index, 0)
            self.assertEqual(result.annotation_count, 1)
            self.assertEqual(result.annotation["text"], "Updated pay")
            self.assertEqual(result.annotation["font_size"], 8.5)

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            tracks = saved_mapping["document"]["layout"]["log_sections"][0]["tracks"]
            saved_track = next(track for track in tracks if track["id"] == "notes")
            self.assertEqual(saved_track["annotations"][0]["text"], "Updated pay")

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_remove_annotation_object_deletes_one_annotation(self) -> None:
        """Remove one annotation object so notes can be rebuilt cleanly."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )
            service.add_track(
                str(draft_path),
                section_id="main",
                id="notes",
                title="Notes",
                kind="annotation",
                width_mm=18.0,
                annotations=[
                    {"kind": "text", "depth": 1008.0, "text": "Top pay"},
                    {"kind": "text", "depth": 1012.0, "text": "Base pay"},
                ],
                root=REPO_ROOT,
            )

            result = service.remove_annotation_object(
                str(draft_path),
                section_id="main",
                track_id="notes",
                annotation_index=0,
                root=REPO_ROOT,
            )

            self.assertEqual(result.annotation_index, 0)
            self.assertEqual(result.annotation_count, 1)

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            tracks = saved_mapping["document"]["layout"]["log_sections"][0]["tracks"]
            saved_track = next(track for track in tracks if track["id"] == "notes")
            self.assertEqual(len(saved_track["annotations"]), 1)
            self.assertEqual(saved_track["annotations"][0]["text"], "Base pay")

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_add_annotation_object_requires_annotation_track(self) -> None:
        """Reject annotation-object edits on non-annotation tracks."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            with self.assertRaises(TemplateValidationError):
                service.add_annotation_object(
                    str(draft_path),
                    section_id="main",
                    track_id="gr",
                    annotation={"kind": "text", "depth": 1008.0, "text": "Bad track"},
                    root=REPO_ROOT,
                )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_remove_track_removes_track_and_bindings(self) -> None:
        """Remove one track and any bindings that target it by default."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            result = service.remove_track(
                str(draft_path),
                section_id="main",
                track_id="rt",
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertEqual(result.section_id, "main")
            self.assertEqual(result.track_id, "rt")
            self.assertEqual(result.track_ids, ["depth", "cbl", "vdl", "gr", "cali"])
            self.assertEqual(result.track_count, 5)
            self.assertGreaterEqual(result.removed_binding_count, 1)

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            tracks = saved_mapping["document"]["layout"]["log_sections"][0]["tracks"]
            self.assertEqual(
                [track["id"] for track in tracks],
                ["depth", "cbl", "vdl", "gr", "cali"],
            )
            bindings = saved_mapping["document"]["bindings"]["channels"]
            self.assertFalse(
                any(
                    binding.get("track_id") == "rt"
                    and str(binding.get("section", "main")) == "main"
                    for binding in bindings
                )
            )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_remove_track_can_require_explicit_binding_cleanup(self) -> None:
        """Fail clearly when a destructive removal would orphan bindings."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            with self.assertRaises(TemplateValidationError):
                service.remove_track(
                    str(draft_path),
                    section_id="main",
                    track_id="rt",
                    remove_bindings=False,
                    root=REPO_ROOT,
                )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_bind_curve_adds_section_scoped_binding(self) -> None:
        """Add one curve binding to a draft track and persist the result."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )
            service.add_track(
                str(draft_path),
                section_id="main",
                id="porosity",
                title="Porosity",
                kind="normal",
                width_mm=32.0,
                root=REPO_ROOT,
            )

            result = service.bind_curve(
                str(draft_path),
                section_id="main",
                track_id="porosity",
                channel="GR",
                label="Gamma",
                style={"color": "#008000"},
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertEqual(result.section_id, "main")
            self.assertEqual(result.track_id, "porosity")
            self.assertEqual(result.channel, "GR")
            self.assertEqual(result.binding_kind, "curve")
            self.assertEqual(result.binding_count, 6)

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            bindings = saved_mapping["document"]["bindings"]["channels"]
            matching = [
                binding
                for binding in bindings
                if binding.get("section") == "main"
                and binding.get("track_id") == "porosity"
                and binding.get("channel") == "GR"
            ]
            self.assertEqual(len(matching), 1)
            self.assertEqual(matching[0]["label"], "Gamma")
            self.assertEqual(matching[0]["style"]["color"], "#008000")

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_add_curve_fill_persists_fill_spec(self) -> None:
        """Add one explicit curve fill to an existing binding and persist it."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            result = service.add_curve_fill(
                str(draft_path),
                section_id="main",
                track_id="gr",
                channel="GR",
                kind="to_lower_limit",
                label="Gamma Fill",
                color="#8fd19e",
                alpha=0.22,
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertEqual(result.section_id, "main")
            self.assertEqual(result.track_id, "gr")
            self.assertEqual(result.channel, "GR")
            self.assertEqual(result.fill["kind"], "to_lower_limit")
            self.assertEqual(result.fill["label"], "Gamma Fill")
            self.assertEqual(result.fill["color"], "#8fd19e")

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            bindings = saved_mapping["document"]["bindings"]["channels"]
            matching = [
                binding
                for binding in bindings
                if binding.get("track_id") == "gr" and binding.get("channel") == "GR"
            ]
            self.assertEqual(len(matching), 1)
            self.assertEqual(matching[0]["fill"]["kind"], "to_lower_limit")
            self.assertEqual(matching[0]["fill"]["alpha"], 0.22)

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_add_curve_fill_between_instances_can_target_other_channel(self) -> None:
        """Allow between_instances fills to resolve a sibling curve binding by channel."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )
            service.add_track(
                str(draft_path),
                section_id="main",
                id="porosity",
                title="Porosity",
                kind="normal",
                width_mm=32.0,
                root=REPO_ROOT,
            )
            service.bind_curve(
                str(draft_path),
                section_id="main",
                track_id="porosity",
                channel="GR",
                label="GR Proxy",
                scale={"kind": "linear", "min": 0.45, "max": -0.15},
                root=REPO_ROOT,
            )
            service.bind_curve(
                str(draft_path),
                section_id="main",
                track_id="porosity",
                channel="RT",
                label="Proxy Density",
                scale={"kind": "linear", "min": 1.95, "max": 2.95},
                root=REPO_ROOT,
            )

            result = service.add_curve_fill(
                str(draft_path),
                section_id="main",
                track_id="porosity",
                channel="GR",
                kind="between_instances",
                other_channel="RT",
                label="Gas Crossover",
                color="#d1d5db",
                alpha=0.18,
                crossover={
                    "enabled": True,
                    "left_color": "#bfdbfe",
                    "right_color": "#fed7aa",
                    "alpha": 0.28,
                },
                root=REPO_ROOT,
            )

            self.assertEqual(result.fill["kind"], "between_instances")
            self.assertIn("other_element_id", result.fill)
            self.assertNotIn("other_channel", result.fill)

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            bindings = saved_mapping["document"]["bindings"]["channels"]
            gr_binding = next(
                binding
                for binding in bindings
                if binding.get("track_id") == "porosity" and binding.get("channel") == "GR"
            )
            rt_binding = next(
                binding
                for binding in bindings
                if binding.get("track_id") == "porosity" and binding.get("channel") == "RT"
            )
            self.assertTrue(gr_binding.get("id"))
            self.assertTrue(rt_binding.get("id"))
            self.assertEqual(
                gr_binding["fill"]["other_element_id"],
                rt_binding["id"],
            )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_remove_curve_fill_clears_existing_fill(self) -> None:
        """Remove one explicit curve fill without patching the whole binding."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )
            service.add_curve_fill(
                str(draft_path),
                section_id="main",
                track_id="gr",
                channel="GR",
                kind="to_lower_limit",
                label="Gamma Fill",
                color="#8fd19e",
                alpha=0.22,
                root=REPO_ROOT,
            )

            result = service.remove_curve_fill(
                str(draft_path),
                section_id="main",
                track_id="gr",
                channel="GR",
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertEqual(result.section_id, "main")
            self.assertEqual(result.track_id, "gr")
            self.assertEqual(result.channel, "GR")

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            bindings = saved_mapping["document"]["bindings"]["channels"]
            matching = [
                binding
                for binding in bindings
                if binding.get("track_id") == "gr" and binding.get("channel") == "GR"
            ]
            self.assertEqual(len(matching), 1)
            self.assertNotIn("fill", matching[0])

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_remove_curve_fill_requires_existing_fill(self) -> None:
        """Reject fill-removal requests when the target binding has no fill."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            with self.assertRaises(TemplateValidationError):
                service.remove_curve_fill(
                    str(draft_path),
                    section_id="main",
                    track_id="gr",
                    channel="GR",
                    root=REPO_ROOT,
                )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_update_curve_binding_merges_patch_and_persists(self) -> None:
        """Patch one existing curve binding and persist the normalized result."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            result = service.update_curve_binding(
                str(draft_path),
                section_id="main",
                track_id="gr",
                channel="GR",
                patch={
                    "label": "Gamma Ray",
                    "style": {
                        "color": "#00aa00",
                        "line_width": 1.6,
                    },
                    "scale": {
                        "kind": "linear",
                        "min": 0.0,
                        "max": 150.0,
                    },
                    "wrap": True,
                    "render_mode": "value_labels",
                    "value_labels": {"step": 10, "format": "fixed", "precision": 1},
                    "header_display": {"show_color": False},
                    "callouts": [
                        {
                            "depth": 1005,
                            "label": "GR Sand",
                            "placement": "bottom",
                            "distance_from_top": 1.0,
                        }
                    ],
                },
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertEqual(result.section_id, "main")
            self.assertEqual(result.track_id, "gr")
            self.assertEqual(result.channel, "GR")
            self.assertEqual(result.binding["label"], "Gamma Ray")
            self.assertEqual(result.binding["style"]["color"], "#00aa00")
            self.assertEqual(result.binding["scale"]["max"], 150.0)
            self.assertTrue(result.binding["wrap"])
            self.assertEqual(result.binding["render_mode"], "value_labels")
            self.assertEqual(result.binding["value_labels"]["precision"], 1)
            self.assertFalse(result.binding["header_display"]["show_color"])
            self.assertEqual(result.binding["callouts"][0]["label"], "GR Sand")

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            bindings = saved_mapping["document"]["bindings"]["channels"]
            matching = [
                binding
                for binding in bindings
                if binding.get("track_id") == "gr" and binding.get("channel") == "GR"
            ]
            self.assertEqual(len(matching), 1)
            self.assertEqual(matching[0]["label"], "Gamma Ray")
            self.assertEqual(matching[0]["style"]["line_width"], 1.6)
            self.assertEqual(matching[0]["scale"]["max"], 150.0)
            self.assertTrue(matching[0]["wrap"])
            self.assertEqual(matching[0]["render_mode"], "value_labels")

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_update_reference_overlay_uses_canonical_binding_contract(self) -> None:
        """Patch a reference overlay through the typed binding service."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )
            service.add_track(
                str(draft_path),
                section_id="main",
                id="ref_overlay",
                title="Reference Overlay",
                kind="reference",
                width_mm=16.0,
                root=REPO_ROOT,
            )
            service.bind_curve(
                str(draft_path),
                section_id="main",
                track_id="ref_overlay",
                channel="GR",
                root=REPO_ROOT,
            )

            result = service.update_curve_binding(
                str(draft_path),
                section_id="main",
                track_id="ref_overlay",
                channel="GR",
                patch={
                    "reference_overlay": {
                        "mode": "indicator",
                        "lane_start": 0.2,
                        "lane_end": 0.8,
                        "tick_side": "right",
                        "threshold": 1.5,
                    }
                },
                root=REPO_ROOT,
            )

            self.assertEqual(result.binding["reference_overlay"]["mode"], "indicator")
            self.assertEqual(result.binding["reference_overlay"]["tick_side"], "right")
            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            binding = next(
                item
                for item in saved_mapping["document"]["bindings"]["channels"]
                if item.get("track_id") == "ref_overlay"
            )
            self.assertEqual(binding["reference_overlay"]["threshold"], 1.5)

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_update_curve_binding_normalizes_between_instances_fill_reference(self) -> None:
        """Rewrite shorthand between_instances references to persisted sibling curve ids."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )
            service.add_track(
                str(draft_path),
                section_id="main",
                id="porosity",
                title="Porosity",
                kind="normal",
                width_mm=32.0,
                root=REPO_ROOT,
            )
            service.bind_curve(
                str(draft_path),
                section_id="main",
                track_id="porosity",
                channel="GR",
                label="RHOB Proxy",
                scale={"kind": "linear", "min": 1.95, "max": 2.95},
                root=REPO_ROOT,
            )
            service.bind_curve(
                str(draft_path),
                section_id="main",
                track_id="porosity",
                channel="RT",
                label="NPHI Proxy",
                scale={"kind": "linear", "min": 0.45, "max": -0.15},
                root=REPO_ROOT,
            )

            result = service.update_curve_binding(
                str(draft_path),
                section_id="main",
                track_id="porosity",
                channel="RT",
                patch={
                    "fill": {
                        "kind": "between_instances",
                        "other_element_id": "GR",
                        "label": "Crossover",
                        "color": "#ffd54f",
                        "alpha": 0.35,
                    }
                },
                root=REPO_ROOT,
            )

            self.assertEqual(result.binding["fill"]["kind"], "between_instances")
            self.assertNotEqual(result.binding["fill"]["other_element_id"], "GR")

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            bindings = saved_mapping["document"]["bindings"]["channels"]
            gr_binding = next(
                binding
                for binding in bindings
                if binding.get("track_id") == "porosity" and binding.get("channel") == "GR"
            )
            rt_binding = next(
                binding
                for binding in bindings
                if binding.get("track_id") == "porosity" and binding.get("channel") == "RT"
            )
            self.assertTrue(gr_binding.get("id"))
            self.assertTrue(rt_binding.get("id"))
            self.assertEqual(rt_binding["fill"]["other_element_id"], gr_binding["id"])

            png_bytes = service.preview_logfile_png(
                str(draft_path),
                dpi=96,
                root=REPO_ROOT,
            )
            self.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"))

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_remove_curve_binding_deletes_one_binding(self) -> None:
        """Remove one curve binding so later revisions can rebuild the track cleanly."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            result = service.remove_curve_binding(
                str(draft_path),
                section_id="main",
                track_id="rt",
                channel="RT",
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertEqual(result.section_id, "main")
            self.assertEqual(result.track_id, "rt")
            self.assertEqual(result.channel, "RT")
            self.assertEqual(result.binding_kind, "curve")
            self.assertEqual(result.binding_count, 4)

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            bindings = saved_mapping["document"]["bindings"]["channels"]
            self.assertFalse(
                any(
                    binding.get("track_id") == "rt"
                    and str(binding.get("channel", "")).upper() == "RT"
                    for binding in bindings
                )
            )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_bind_raster_rejects_scalar_source_proxy(self) -> None:
        """Reject a scalar LAS proxy when a raster binding requires array data."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            service.update_track(
                str(draft_path),
                section_id="main",
                track_id="vdl",
                patch={"kind": "array"},
                root=REPO_ROOT,
            )
            with self.assertRaisesRegex(TemplateValidationError, "not raster-compatible"):
                service.bind_raster(
                    str(draft_path),
                    section_id="main",
                    track_id="vdl",
                    channel="VDL",
                    root=REPO_ROOT,
                )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_update_raster_binding_merges_patch_and_persists(self) -> None:
        """Patch one raster binding and persist the normalized result."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            self._seed_structural_raster_binding(draft_path, track_id="vdl")
            result = service.update_raster_binding(
                str(draft_path),
                section_id="main",
                track_id="vdl",
                channel="VDL",
                patch={
                    "alpha": 0.45,
                    "waveform_normalization": "trace_maxabs",
                    "clip_percentiles": [1, 99],
                    "interpolation": "bilinear",
                    "show_raster": True,
                    "color_limits": [-1, 1],
                    "colorbar": {
                        "enabled": True,
                        "label": "VDL amp",
                    },
                    "sample_axis": {
                        "enabled": True,
                        "unit": "us",
                        "min": 200,
                        "max": 1200,
                        "ticks": 7,
                    },
                    "waveform": {"enabled": True, "stride": 5},
                },
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertEqual(result.section_id, "main")
            self.assertEqual(result.track_id, "vdl")
            self.assertEqual(result.channel, "VDL")
            self.assertEqual(result.binding["raster_alpha"], 0.45)
            self.assertEqual(result.binding["colorbar"]["label"], "VDL amp")
            self.assertEqual(result.binding["waveform_normalization"], "trace_maxabs")
            self.assertEqual(result.binding["clip_percentiles"], [1.0, 99.0])
            self.assertEqual(result.binding["interpolation"], "bilinear")
            self.assertEqual(result.binding["color_limits"], [-1.0, 1.0])
            self.assertEqual(result.binding["sample_axis"]["max"], 1200.0)
            self.assertEqual(result.binding["waveform"]["stride"], 5)

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            bindings = saved_mapping["document"]["bindings"]["channels"]
            matching = [
                binding
                for binding in bindings
                if binding.get("track_id") == "vdl"
                and binding.get("channel") == "VDL"
                and binding.get("kind") == "raster"
            ]
            self.assertEqual(len(matching), 1)
            self.assertEqual(matching[0]["raster_alpha"], 0.45)

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_remove_raster_binding_deletes_one_binding(self) -> None:
        """Remove one raster binding so array tracks can be rebuilt cleanly."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            self._seed_structural_raster_binding(draft_path, track_id="vdl")
            result = service.remove_raster_binding(
                str(draft_path),
                section_id="main",
                track_id="vdl",
                channel="VDL",
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertEqual(result.section_id, "main")
            self.assertEqual(result.track_id, "vdl")
            self.assertEqual(result.channel, "VDL")
            self.assertEqual(result.binding_kind, "raster")
            self.assertEqual(result.binding_count, 0)

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            bindings = saved_mapping["document"]["bindings"]["channels"]
            self.assertFalse(
                any(
                    binding.get("track_id") == "vdl"
                    and str(binding.get("channel", "")).upper() == "VDL"
                    and binding.get("kind") == "raster"
                    for binding in bindings
                )
            )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_clear_track_bindings_removes_curve_and_raster_bindings(self) -> None:
        """Clear all bindings for one track in one deterministic call."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )
            service.add_track(
                str(draft_path),
                section_id="main",
                id="array_notes",
                title="Array Notes",
                kind="array",
                width_mm=24.0,
                root=REPO_ROOT,
            )

            self._seed_structural_raster_binding(draft_path, track_id="array_notes")
            curve_result = service.clear_track_bindings(
                str(draft_path),
                section_id="main",
                track_id="gr",
                root=REPO_ROOT,
            )
            raster_result = service.clear_track_bindings(
                str(draft_path),
                section_id="main",
                track_id="array_notes",
                root=REPO_ROOT,
            )

            self.assertEqual(curve_result.removed_curve_binding_count, 1)
            self.assertEqual(curve_result.removed_raster_binding_count, 0)
            self.assertEqual(raster_result.removed_curve_binding_count, 0)
            self.assertEqual(raster_result.removed_raster_binding_count, 1)

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            bindings = saved_mapping["document"]["bindings"]["channels"]
            self.assertFalse(
                any(
                    binding.get("track_id") == "gr"
                    and str(binding.get("section", "main")) == "main"
                    for binding in bindings
                )
            )
            self.assertFalse(
                any(
                    binding.get("track_id") == "array_notes"
                    and str(binding.get("section", "main")) == "main"
                    for binding in bindings
                )
            )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_clear_track_bindings_requires_existing_bindings(self) -> None:
        """Reject clear requests for tracks that do not currently have bindings."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )
            service.add_track(
                str(draft_path),
                section_id="main",
                id="notes",
                title="Notes",
                kind="annotation",
                width_mm=18.0,
                root=REPO_ROOT,
            )

            with self.assertRaises(TemplateValidationError):
                service.clear_track_bindings(
                    str(draft_path),
                    section_id="main",
                    track_id="notes",
                    root=REPO_ROOT,
                )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_update_curve_binding_rejects_unknown_patch_key(self) -> None:
        """Reject curve-binding patches outside the supported editable surface."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            with self.assertRaises(TemplateValidationError):
                service.update_curve_binding(
                    str(draft_path),
                    section_id="main",
                    track_id="gr",
                    channel="GR",
                    patch={"unsupported": True},
                    root=REPO_ROOT,
                )

    def test_move_track_requires_exactly_one_target_selector(self) -> None:
        """Reject ambiguous track-move requests before draft mutation starts."""
        with self.assertRaises(ValueError):
            service.move_track(
                "draft.log.yaml",
                section_id="main",
                track_id="gr",
                before_track_id="depth",
                position=1,
                root=REPO_ROOT,
            )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_move_track_reorders_tracks_and_positions(self) -> None:
        """Move one track inside a draft and persist the normalized order."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )
            service.add_track(
                str(draft_path),
                section_id="main",
                id="porosity",
                title="Porosity",
                kind="normal",
                width_mm=32.0,
                root=REPO_ROOT,
            )

            result = service.move_track(
                str(draft_path),
                section_id="main",
                track_id="porosity",
                after_track_id="depth",
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertEqual(result.section_id, "main")
            self.assertEqual(result.track_id, "porosity")
            self.assertEqual(
                result.track_ids,
                ["depth", "porosity", "cbl", "vdl", "gr", "cali", "rt"],
            )
            self.assertEqual(result.track_count, 7)

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            tracks = saved_mapping["document"]["layout"]["log_sections"][0]["tracks"]
            self.assertEqual(
                [track["id"] for track in tracks],
                ["depth", "porosity", "cbl", "vdl", "gr", "cali", "rt"],
            )
            self.assertEqual(
                [track["position"] for track in tracks],
                [1, 2, 3, 4, 5, 6, 7],
            )

    def test_set_heading_content_rejects_unknown_patch_key(self) -> None:
        """Reject heading patches outside the supported editable surface."""
        with self.assertRaises(TemplateValidationError):
            service.set_heading_content(
                "draft.log.yaml",
                patch={"unsupported": True},
                root=REPO_ROOT,
            )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_set_heading_content_persists_heading_and_tail_toggle(self) -> None:
        """Patch heading content and materialize the tail toggle on save."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            result = service.set_heading_content(
                str(draft_path),
                patch={
                    "provider_name": "Acme Logging",
                    "general_fields": [
                        {
                            "key": "well",
                            "label": "Well",
                            "value": "MCP FIXTURE-01",
                        }
                    ],
                    "service_titles": [
                        {
                            "value": "Gamma Ray",
                            "alignment": "left",
                            "bold": True,
                        }
                    ],
                    "detail": {
                        "kind": "open_hole",
                        "rows": [
                            {
                                "label": "Logged Depth",
                                "values": ["1000 m", "1020 m"],
                            }
                        ],
                    },
                    "tail_enabled": True,
                },
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertTrue(result.has_heading)
            self.assertTrue(result.has_tail)
            self.assertEqual(result.heading["enabled"], True)
            self.assertEqual(result.heading["provider_name"], "Acme Logging")
            self.assertEqual(result.heading["general_fields"][0]["key"], "well")
            self.assertEqual(result.heading["service_titles"][0]["value"], "Gamma Ray")
            self.assertEqual(result.heading["detail"]["kind"], "open_hole")
            self.assertEqual(result.heading["tail_enabled"], True)

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            layout = saved_mapping["document"]["layout"]
            self.assertEqual(layout["heading"]["provider_name"], "Acme Logging")
            self.assertEqual(layout["heading"]["general_fields"][0]["value"], "MCP FIXTURE-01")
            self.assertEqual(layout["heading"]["service_titles"][0]["value"], "Gamma Ray")
            self.assertEqual(layout["heading"]["detail"]["kind"], "open_hole")
            self.assertEqual(layout["heading"]["tail_enabled"], True)
            self.assertEqual(layout["tail"]["enabled"], True)

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_header_object_updates_persist_and_preserve_siblings(self) -> None:
        """Patch stable header objects through MCP service wrappers."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            self._seed_header_mapping_draft(draft_path)

            header_slots = service.inspect_authoring_objects(
                str(draft_path),
                object_kind="header_slot",
                root=REPO_ROOT,
            )
            service_titles = service.inspect_authoring_objects(
                str(draft_path),
                object_kind="service_title",
                root=REPO_ROOT,
            )
            self.assertGreaterEqual(header_slots.count, 2)
            self.assertEqual(service_titles.count, 1)

            company_slot = header_slots.objects[0]["ref"]["object_id"]
            well_slot = header_slots.objects[1]["ref"]["object_id"]
            title_slot = service_titles.objects[0]["ref"]["object_id"]
            updated_company = service.update_header_slot(
                str(draft_path),
                slot_id=str(company_slot),
                patch={"value": "Updated Company", "provenance": "user"},
                root=REPO_ROOT,
            )
            updated_title = service.update_service_title(
                str(draft_path),
                slot_id=str(title_slot),
                patch={"value": "Updated Service", "italic": True},
                root=REPO_ROOT,
            )

            self.assertEqual(updated_company.object["value"], "Updated Company")
            self.assertEqual(updated_title.object["value"]["value"], "Updated Service")
            self.assertTrue(updated_title.object["italic"])
            reloaded_slots = service.inspect_authoring_objects(
                str(draft_path),
                object_kind="header_slot",
                root=REPO_ROOT,
            )
            reloaded_titles = service.inspect_authoring_objects(
                str(draft_path),
                object_kind="service_title",
                root=REPO_ROOT,
            )
            values_by_id = {
                str(item["ref"]["object_id"]): item["object"] for item in reloaded_slots.objects
            }
            self.assertEqual(values_by_id[str(company_slot)]["value"], "Updated Company")
            self.assertIsNone(values_by_id[str(well_slot)]["value"])
            self.assertEqual(
                reloaded_titles.objects[0]["object"]["value"]["value"],
                "Updated Service",
            )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_set_remarks_content_replaces_remarks(self) -> None:
        """Replace the first-page remarks block and persist the new content."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            result = service.set_remarks_content(
                str(draft_path),
                remarks=[
                    {
                        "title": "Generated Remarks",
                        "lines": [
                            "Synthetic authoring note 1.",
                            "Synthetic authoring note 2.",
                        ],
                        "alignment": "center",
                    }
                ],
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertEqual(result.remarks_count, 1)
            self.assertEqual(result.remarks[0]["title"], "Generated Remarks")
            self.assertEqual(result.remarks[0]["alignment"], "center")

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            remarks = saved_mapping["document"]["layout"]["remarks"]
            self.assertEqual(len(remarks), 1)
            self.assertEqual(remarks[0]["title"], "Generated Remarks")
            self.assertEqual(
                remarks[0]["lines"],
                ["Synthetic authoring note 1.", "Synthetic authoring note 2."],
            )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_inspect_heading_slots_with_logfile_exposes_precise_slots(self) -> None:
        """Expose provider, field, detail, and remarks slots for one draft/logfile target."""
        result = service.inspect_heading_slots(
            logfile_path=self._fixture_paths.single_logfile_relative,
            root=REPO_ROOT,
        )

        self.assertEqual(result.target_kind, "logfile")
        self.assertEqual(result.target_path, str(self._fixture_paths.single_logfile))
        self.assertTrue(result.has_heading)
        self.assertTrue(result.has_remarks)
        self.assertTrue(result.has_tail)
        self.assertEqual(result.provider_slots[0]["key"], "provider_name")
        self.assertEqual(result.general_field_slots, [])
        self.assertEqual(result.service_title_slots, [])
        self.assertFalse(result.detail_slots["enabled"])
        self.assertEqual(result.remarks_capabilities["existing_block_count"], 1)
        self.assertIn("heading", result.current_values)
        self.assertIn("wellplot://authoring/catalog/header-fields.json", result.resource_uris)
        self.assertIn(
            "wellplot://authoring/catalog/header-key-aliases.json",
            result.resource_uris,
        )

    def test_inspect_heading_slots_with_template_exposes_dataset_backed_fields(self) -> None:
        """Expose source-key backed report slots from one packaged template."""
        result = service.inspect_heading_slots(
            template_path="examples/production/forge16b_porosity_example/base.template.yaml",
            root=REPO_ROOT,
        )

        self.assertEqual(result.target_kind, "template")
        self.assertTrue(result.has_heading)
        self.assertTrue(result.has_remarks)
        self.assertTrue(result.has_tail)
        self.assertEqual(result.provider_slots[0]["current_value"], "Company")
        company_slot = next(slot for slot in result.general_field_slots if slot["key"] == "company")
        self.assertEqual(company_slot["key"], "company")
        self.assertEqual(
            company_slot["value_slot"]["source_key"],
            "COMP",
        )
        self.assertEqual(result.service_title_slots[0]["value_slot"]["value"], "Open Hole Density")
        self.assertEqual(result.detail_slots["kind"], "open_hole")
        self.assertGreater(result.detail_slots["row_count"], 0)
        self.assertEqual(
            result.detail_slots["rows"][0]["column_slots"][0][0]["source_key"],
            "DATE",
        )

    def test_inspect_header_archetypes_exposes_open_and_cased_hole_catalogs(self) -> None:
        """Expose the shipped deterministic header archetypes for agent-guided authoring."""
        result = service.inspect_header_archetypes()

        self.assertIsNone(result.selected_archetype_id)
        archetype_ids = [entry["id"] for entry in result.archetypes]
        self.assertEqual(archetype_ids, ["open_hole", "cased_hole"])
        self.assertIn(
            "wellplot://authoring/catalog/header-archetypes.json",
            result.resource_uris,
        )

        selected = service.inspect_header_archetypes(archetype_id="open_hole")
        self.assertEqual(selected.selected_archetype_id, "open_hole")
        self.assertEqual(selected.archetypes[0]["detail_kind"], "open_hole")
        self.assertIn("RMF @ Measured Temp", selected.archetypes[0]["detail_row_labels"])
        self.assertIn("rm_measured_temp", selected.archetypes[0]["detail_slot_keys"])
        self.assertIn("rm_bottom_temp", selected.archetypes[0]["detail_slot_keys"])
        self.assertIn("heading", selected.archetypes[0])

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_apply_header_archetype_preserves_literal_values_and_enables_rmf_aliases(self) -> None:
        """Apply one richer open-hole scaffold and allow short aliases like RMF to fill it."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            self._seed_header_mapping_draft(draft_path)

            result = service.apply_header_archetype(
                str(draft_path),
                archetype_id="open_hole",
                root=REPO_ROOT,
            )

            self.assertEqual(result.archetype_id, "open_hole")
            self.assertGreaterEqual(result.preserved_assignment_count, 1)
            self.assertEqual(
                result.heading_summary["current_values"]["heading"]["service_titles"][0]["value"],
                "Legacy Title",
            )

            preview = service.preview_header_mapping(
                str(draft_path),
                values={"rmf": "0.5"},
                root=REPO_ROOT,
            )
            self.assertEqual(
                [entry["target_key"] for entry in preview.resolved_assignments],
                ["rmf_measured_temp"],
            )
            rmf_row_index = next(
                index
                for index, row in enumerate(preview.predicted_heading_patch["detail"]["rows"])
                if row.get("label") == "RMF @ Measured Temp"
            )
            self.assertEqual(
                preview.predicted_heading_patch["detail"]["rows"][rmf_row_index]["columns"][0][
                    "cells"
                ][0],
                "0.5",
            )

            applied = service.apply_header_values(
                str(draft_path),
                values={"rmf": "0.01 @ 25"},
                root=REPO_ROOT,
            )
            self.assertEqual(
                applied.applied_assignments[0]["target_key"],
                "rmf_measured_temp",
            )
            self.assertEqual(
                applied.applied_assignments[0]["display_label"],
                "RMF @ Measured Temp",
            )
            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            rmf_row_index = next(
                index
                for index, row in enumerate(
                    saved_mapping["document"]["layout"]["heading"]["detail"]["rows"]
                )
                if row.get("label") == "RMF @ Measured Temp"
            )
            cells = saved_mapping["document"]["layout"]["heading"]["detail"]["rows"][rmf_row_index][
                "columns"
            ][0]["cells"]
            self.assertEqual(cells[0], "0.01")
            self.assertEqual(cells[2], "25")

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_canonical_detail_keys_disambiguate_duplicate_labels(self) -> None:
        """Use stable detail keys to fill both RM rows without guessing."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            self._seed_header_mapping_draft(draft_path)
            service.apply_header_archetype(
                str(draft_path),
                archetype_id="open_hole",
                root=REPO_ROOT,
            )

            slots = service.inspect_heading_slots(logfile_path=str(draft_path), root=REPO_ROOT)
            detail_rows = slots.detail_slots["rows"]
            self.assertIn("rm_measured_temp", {row.get("key") for row in detail_rows})
            self.assertIn("rm_bottom_temp", {row.get("key") for row in detail_rows})

            preview = service.preview_header_mapping(
                str(draft_path),
                values={
                    "detail.rm_measured_temp": "0.005 @ 35",
                    "detail.rm_bottom_temp": "0.005 @ 35",
                },
                root=REPO_ROOT,
            )

            self.assertEqual(
                [entry["target_key"] for entry in preview.resolved_assignments],
                ["rm_measured_temp", "rm_bottom_temp"],
            )
            self.assertEqual(preview.conflicting_values, [])

            shortened_preview = service.preview_header_mapping(
                str(draft_path),
                values={"rm measured": "0.005 @ 35"},
                root=REPO_ROOT,
            )
            self.assertEqual(
                [entry["target_key"] for entry in shortened_preview.resolved_assignments],
                ["rm_measured_temp"],
            )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_header_phrase_resolver_uses_qualifiers_without_requiring_canonical_keys(self) -> None:
        """Resolve qualified human phrases while retaining ambiguity for an unqualified RM."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            self._seed_header_mapping_draft(draft_path)
            service.apply_header_archetype(
                str(draft_path),
                archetype_id="open_hole",
                root=REPO_ROOT,
            )

            result = service.preview_header_mapping(
                str(draft_path),
                values={
                    "RM measured temperature": "0.01 @ 25",
                    "RM": "0.005 @ 35",
                },
                root=REPO_ROOT,
            )

            self.assertEqual(
                [entry["target_key"] for entry in result.resolved_assignments],
                ["rm_measured_temp"],
            )
            self.assertEqual(result.unmatched_values, [])
            self.assertEqual(len(result.conflicting_values), 1)
            self.assertEqual(result.conflicting_values[0]["input_key"], "RM")
            self.assertEqual(
                {
                    candidate["target_key"]
                    for candidate in result.conflicting_values[0]["candidate_targets"]
                },
                {"rm_measured_temp", "rm_bottom_temp"},
            )

            bottom_result = service.preview_header_mapping(
                str(draft_path),
                values={"RM at bottom temperature": "0.010 @ 100"},
                root=REPO_ROOT,
            )
            self.assertEqual(
                [entry["target_key"] for entry in bottom_result.resolved_assignments],
                ["rm_bottom_temp"],
            )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_open_hole_archetype_resolves_common_ticket_aliases_without_rebuilding_layout(
        self,
    ) -> None:
        """Map copied packet keys onto the richer open-hole scaffold and ignore the rest."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            self._seed_header_mapping_draft(draft_path)
            service.apply_header_archetype(
                str(draft_path),
                archetype_id="open_hole",
                root=REPO_ROOT,
            )

            preview = service.preview_header_mapping(
                str(draft_path),
                values={
                    "service_title_1": "Cement Bond Log",
                    "service_title_2": "Variable Density Log",
                    "service_title_3": "Gamma Ray - CCL",
                    "Section": "NWSW 32",
                    "Township": "26",
                    "Range": "9",
                    "Footage": "972' FSL & 523' FWL",
                    "Latitude": "38.501242",
                    "Longitude": "-112.882661",
                    "K.B.": "5445.50 ft",
                    "G.L.": "5415.00 ft",
                    "D.F.": "5445.00 ft",
                    "Log Measured From": "Kelly Bushing",
                    "Drilling Measured From": "Kelly Bushing",
                    "Run Number": "ONE",
                    "Depth Driller": "4980.00 ft",
                    "Max Recorded Temperature": "177.2 degF",
                    "Recorded By": "D. May / D. Jones",
                    "Unit Number": "TAM",
                    "Unit Location": "Fort Morgan, CO",
                },
                overwrite_policy="replace",
                root=REPO_ROOT,
            )

            resolved_target_keys = {entry["target_key"] for entry in preview.resolved_assignments}
            self.assertTrue(
                {
                    "service_title_1",
                    "service_title_2",
                    "service_title_3",
                    "section",
                    "township",
                    "range",
                    "footage",
                    "latitude",
                    "longitude",
                    "elevation_kb",
                    "elevation_gl",
                    "elevation_df",
                    "log_measured_from",
                    "measured_from",
                    "run_number",
                    "driller_depth",
                    "maximum_temperature",
                    "logged_by",
                    "equipment_number",
                    "base",
                }.issubset(resolved_target_keys)
            )

            applied = service.apply_header_values(
                str(draft_path),
                values={
                    "Section": "NWSW 32",
                    "Township": "26",
                    "Range": "9",
                    "Footage": "972' FSL & 523' FWL",
                    "Latitude": "38.501242",
                    "Longitude": "-112.882661",
                    "K.B.": "5445.50 ft",
                    "G.L.": "5415.00 ft",
                    "D.F.": "5445.00 ft",
                    "Log Measured From": "Kelly Bushing",
                    "Drilling Measured From": "Kelly Bushing",
                    "Run Number": "ONE",
                    "Depth Driller": "4980.00 ft",
                    "Max Recorded Temperature": "177.2 degF",
                    "Recorded By": "D. May / D. Jones",
                    "Unit Number": "TAM",
                    "Unit Location": "Fort Morgan, CO",
                },
                overwrite_policy="replace",
                root=REPO_ROOT,
            )

            heading = applied.heading_summary["current_values"]["heading"]
            general_fields = {
                item["key"]: item.get("value")
                for item in heading["general_fields"]
                if isinstance(item, dict) and "key" in item
            }
            self.assertEqual(general_fields["section"], "NWSW 32")
            self.assertEqual(general_fields["township"], "26")
            self.assertEqual(general_fields["range"], "9")
            self.assertEqual(general_fields["footage"], "972' FSL & 523' FWL")
            self.assertEqual(general_fields["latitude"], "38.501242")
            self.assertEqual(general_fields["longitude"], "-112.882661")
            self.assertEqual(general_fields["elevation_kb"], "5445.50 ft")
            self.assertEqual(general_fields["elevation_gl"], "5415.00 ft")
            self.assertEqual(general_fields["elevation_df"], "5445.00 ft")
            self.assertEqual(general_fields["log_measured_from"], "Kelly Bushing")
            self.assertEqual(general_fields["measured_from"], "Kelly Bushing")

    def test_cased_hole_archetype_resolves_packet_date_density_and_temperature_aliases(
        self,
    ) -> None:
        """Map common cased-hole packet keys without leaving date/density/temperature unresolved."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            self._seed_header_mapping_draft(draft_path)
            service.apply_header_archetype(
                str(draft_path),
                archetype_id="cased_hole",
                root=REPO_ROOT,
            )

            preview = service.preview_header_mapping(
                str(draft_path),
                values={
                    "Date": "08-May-2023",
                    "Density": "8.4 lbm/gal",
                    "Max Recorded Temperature": "177.2 degF",
                },
                overwrite_policy="replace",
                root=REPO_ROOT,
            )

            self.assertEqual(preview.unmatched_values, [])
            self.assertEqual(preview.conflicting_values, [])
            resolved_target_keys = {entry["target_key"] for entry in preview.resolved_assignments}
            self.assertTrue(
                {"logging_date", "date", "fluid_density", "bottom_temperature"}.issubset(
                    resolved_target_keys
                )
            )

    def test_inspect_heading_slots_rejects_conflicting_targets(self) -> None:
        """Reject simultaneous logfile and template targets."""
        with self.assertRaises(ValueError):
            service.inspect_heading_slots(
                logfile_path=self._fixture_paths.single_logfile_relative,
                template_path="examples/production/forge16b_porosity_example/base.template.yaml",
                root=REPO_ROOT,
            )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_preview_header_mapping_resolves_fillable_heading_slots(self) -> None:
        """Dry-run provider, field, detail, and explicit title assignments."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            self._seed_header_mapping_draft(draft_path)

            result = service.preview_header_mapping(
                str(draft_path),
                values={
                    "provider": "Acme Logging",
                    "company": "Acme Energy",
                    "well": "Demo-01",
                    "date": "2026-04-30",
                    "run": "ONE",
                    "direction": "Up",
                    "service_title_1": "Gamma Ray Review",
                    "unknown_header_key": "ignored",
                },
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertEqual(result.overwrite_policy, "fill_empty")
            self.assertEqual(
                [entry["target_key"] for entry in result.resolved_assignments],
                ["company", "well", "Date", "Run", "Direction"],
            )
            self.assertEqual(
                result.unmatched_values,
                [
                    {
                        "input_key": "unknown_header_key",
                        "input_value": "ignored",
                    }
                ],
            )
            self.assertEqual(
                [entry["target_key"] for entry in result.conflicting_values],
                ["provider_name", "service_title_1"],
            )
            self.assertEqual(
                result.predicted_heading_patch["general_fields"][0]["value"],
                "Acme Energy",
            )
            self.assertNotIn(
                "source_key",
                result.predicted_heading_patch["general_fields"][0],
            )
            self.assertEqual(
                result.predicted_heading_patch["detail"]["rows"][0]["values"][0],
                "2026-04-30",
            )
            self.assertEqual(
                result.predicted_heading_patch["detail"]["rows"][1]["columns"][0]["cells"][0],
                "ONE",
            )
            self.assertEqual(
                result.predicted_heading_patch["detail"]["rows"][1]["columns"][1]["cells"][0],
                "Up",
            )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_preview_header_mapping_reports_ambiguous_matches(self) -> None:
        """Report ambiguous human-readable keys instead of guessing one slot."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            self._seed_header_mapping_draft(draft_path)

            result = service.preview_header_mapping(
                str(draft_path),
                values={"service company": "Acme Wireline"},
                root=REPO_ROOT,
            )

            self.assertEqual(result.resolved_assignments, [])
            self.assertEqual(result.unmatched_values, [])
            self.assertEqual(len(result.conflicting_values), 1)
            self.assertEqual(
                result.conflicting_values[0]["reason"],
                "Which header field should receive value 'Acme Wireline' for `service company`? "
                "Choose one: `Service Company (general field)` or "
                "`Service Company (detail field)`.",
            )
            self.assertEqual(
                result.conflicting_values[0]["clarification_question"],
                result.conflicting_values[0]["reason"],
            )
            self.assertEqual(
                result.conflicting_values[0]["candidate_labels"],
                ["Service Company (general field)", "Service Company (detail field)"],
            )
            self.assertEqual(
                {
                    candidate["target_kind"]
                    for candidate in result.conflicting_values[0]["candidate_targets"]
                },
                {"general_field", "detail_field"},
            )
            self.assertTrue(
                all(
                    candidate["display_label"] == "Service Company"
                    for candidate in result.conflicting_values[0]["candidate_targets"]
                )
            )
            self.assertEqual(result.predicted_heading_patch, {})

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_header_ambiguity_does_not_discard_unambiguous_values(self) -> None:
        """Apply clear assignments while returning a clarification for one ambiguous value."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            self._seed_header_mapping_draft(draft_path)
            service.apply_header_archetype(
                str(draft_path),
                archetype_id="open_hole",
                root=REPO_ROOT,
            )

            result = service.apply_header_values(
                str(draft_path),
                values={
                    "RM": "0.005 @ 35",
                    "Company": "Acme Energy",
                },
                root=REPO_ROOT,
            )

            self.assertEqual(
                [entry["target_key"] for entry in result.applied_assignments],
                ["company"],
            )
            conflicts = [
                entry for entry in result.skipped_assignments if entry["status"] == "conflict"
            ]
            self.assertEqual(len(conflicts), 1)
            self.assertIn("Which header field should receive", conflicts[0]["reason"])
            self.assertEqual(
                conflicts[0]["candidate_targets"][0]["display_label"],
                "RM @ Measured Temp",
            )

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            company = next(
                item
                for item in saved_mapping["document"]["layout"]["heading"]["general_fields"]
                if item.get("key") == "company"
            )
            self.assertEqual(company["value"], "Acme Energy")

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_preview_header_mapping_replace_overwrites_literal_values(self) -> None:
        """Allow explicit literal replacement when overwrite_policy requests it."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            self._seed_header_mapping_draft(draft_path)

            result = service.preview_header_mapping(
                str(draft_path),
                values={
                    "service_title_1": "Gamma Ray Review",
                    "general_field.service_company": "Acme Wireline",
                },
                overwrite_policy="replace",
                root=REPO_ROOT,
            )

            self.assertEqual(len(result.conflicting_values), 0)
            self.assertEqual(
                [entry["action"] for entry in result.resolved_assignments],
                ["replace", "replace"],
            )
            self.assertEqual(
                result.predicted_heading_patch["service_titles"][0]["value"],
                "Gamma Ray Review",
            )
            self.assertEqual(
                result.predicted_heading_patch["general_fields"][2]["value"],
                "Acme Wireline",
            )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_apply_header_values_persists_fillable_assignments(self) -> None:
        """Persist fillable heading values and report skipped/conflicting inputs."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            self._seed_header_mapping_draft(draft_path)

            result = service.apply_header_values(
                str(draft_path),
                values={
                    "provider": "Acme Logging",
                    "company": "Acme Energy",
                    "well": "Demo-01",
                    "date": "2026-04-30",
                    "run": "ONE",
                    "direction": "Up",
                    "service_title_1": "Gamma Ray Review",
                    "unknown_header_key": "ignored",
                },
                root=REPO_ROOT,
            )

            self.assertEqual(result.logfile_path, str(draft_path))
            self.assertEqual(
                [entry["target_key"] for entry in result.applied_assignments],
                ["company", "well", "Date", "Run", "Direction"],
            )
            skipped_by_key = {entry["input_key"]: entry for entry in result.skipped_assignments}
            self.assertEqual(skipped_by_key["unknown_header_key"]["status"], "unmatched")
            self.assertEqual(skipped_by_key["provider"]["status"], "conflict")
            self.assertEqual(skipped_by_key["service_title_1"]["status"], "conflict")
            self.assertEqual(
                result.heading_summary["current_values"]["heading"]["provider_name"],
                "Company",
            )
            self.assertEqual(
                result.heading_summary["current_values"]["heading"]["general_fields"][0]["value"],
                "Acme Energy",
            )
            self.assertEqual(
                result.heading_summary["current_values"]["heading"]["detail"]["rows"][0]["values"][
                    0
                ],
                "2026-04-30",
            )
            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            heading = saved_mapping["document"]["layout"]["heading"]
            self.assertEqual(heading["provider_name"], "Company")
            self.assertEqual(heading["general_fields"][0]["value"], "Acme Energy")
            self.assertEqual(heading["detail"]["rows"][1]["columns"][0]["cells"][0], "ONE")

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_apply_header_values_replace_overwrites_literal_values(self) -> None:
        """Persist literal replacement when overwrite_policy requests it."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            self._seed_header_mapping_draft(draft_path)

            result = service.apply_header_values(
                str(draft_path),
                values={
                    "provider": "Acme Logging",
                    "company": "Acme Energy",
                    "service_title_1": "Gamma Ray Review",
                    "general_field.service_company": "Acme Wireline",
                },
                overwrite_policy="replace",
                root=REPO_ROOT,
            )

            self.assertEqual(
                [entry["target_key"] for entry in result.applied_assignments],
                ["provider_name", "company", "service_title_1", "service_company"],
            )
            self.assertEqual(result.skipped_assignments, [])
            self.assertEqual(
                result.heading_summary["current_values"]["heading"]["provider_name"],
                "Acme Logging",
            )
            self.assertEqual(
                result.heading_summary["current_values"]["heading"]["service_titles"][0]["value"],
                "Gamma Ray Review",
            )
            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            heading = saved_mapping["document"]["layout"]["heading"]
            self.assertEqual(heading["provider_name"], "Acme Logging")
            self.assertEqual(heading["general_fields"][2]["value"], "Acme Wireline")
            self.assertEqual(heading["service_titles"][0]["value"], "Gamma Ray Review")

    def test_parse_key_value_text_auto_detects_colon_format(self) -> None:
        """Auto-detect colon-separated packets and preserve ordered pairs."""
        result = service.parse_key_value_text(
            "\n".join(
                [
                    "Company: Acme Energy",
                    "Well: Demo-01",
                    "",
                    "# ignored comment",
                    "Logging Date: 2026-04-30",
                ]
            )
        )

        self.assertEqual(result.format_detected, "colon")
        self.assertEqual(
            result.pairs,
            [
                {
                    "key": "Company",
                    "value": "Acme Energy",
                    "line_number": 1,
                    "normalized_key": "COMPANY",
                },
                {
                    "key": "Well",
                    "value": "Demo-01",
                    "line_number": 2,
                    "normalized_key": "WELL",
                },
                {
                    "key": "Logging Date",
                    "value": "2026-04-30",
                    "line_number": 5,
                    "normalized_key": "LOGGINGDATE",
                },
            ],
        )
        self.assertEqual(result.unparsed_lines, [])
        self.assertEqual(result.warnings, [])

    def test_parse_key_value_text_supports_requested_equals_format(self) -> None:
        """Parse equals-separated text when the caller provides an explicit hint."""
        result = service.parse_key_value_text(
            "\n".join(
                [
                    "Company = Acme Energy",
                    "Well = Demo-01",
                    "Malformed line",
                ]
            ),
            format_hint="equals",
        )

        self.assertEqual(result.format_detected, "equals")
        self.assertEqual(
            [pair["key"] for pair in result.pairs],
            ["Company", "Well"],
        )
        self.assertEqual(len(result.unparsed_lines), 1)
        self.assertEqual(result.unparsed_lines[0]["line_number"], 3)
        self.assertTrue(result.warnings)

    def test_parse_key_value_text_supports_tsv_and_duplicate_warnings(self) -> None:
        """Parse tab-separated packets and keep duplicate keys in order."""
        result = service.parse_key_value_text(
            "Company\tAcme Energy\nCompany\tAcme Wireline\n",
            format_hint="tab",
        )

        self.assertEqual(result.format_detected, "tsv")
        self.assertEqual(len(result.pairs), 2)
        self.assertEqual(result.pairs[1]["value"], "Acme Wireline")
        self.assertEqual(result.unparsed_lines, [])
        self.assertIn("Duplicate keys were preserved in order", result.warnings[0])

    def test_parse_key_value_text_rejects_unknown_format_hint(self) -> None:
        """Reject unsupported parse hints instead of guessing a format."""
        with self.assertRaises(ValueError):
            service.parse_key_value_text("Company: Acme Energy", format_hint="yaml")

    def test_inspect_style_presets_returns_all_families(self) -> None:
        """Expose curated style preset families for deterministic authoring guidance."""
        result = service.inspect_style_presets()

        self.assertIn("porosity_overlays", result.available_families)
        self.assertIn("gamma_ray_defaults", result.available_families)
        self.assertIn("resistivity_log_conventions", result.available_families)
        self.assertIn("cbl_vdl_variants", result.available_families)
        self.assertIn("report_page_styles", result.available_families)
        self.assertIsNone(result.selected_family)
        self.assertTrue(result.presets)
        resistivity = next(
            preset for preset in result.presets if preset.get("id") == "triple_combo_resistivity"
        )
        self.assertEqual(resistivity["track_patch"]["x_scale"]["kind"], "log")
        self.assertEqual(resistivity["track_patch"]["x_scale"]["min"], 0.2)
        self.assertIn("wellplot://authoring/catalog/style-presets.json", result.resource_uris)

    def test_inspect_style_presets_can_filter_one_family(self) -> None:
        """Filter the preset catalog to one requested family."""
        result = service.inspect_style_presets(preset_family="cbl_vdl_variants")

        self.assertEqual(result.selected_family, "cbl_vdl_variants")
        self.assertEqual(
            {preset["family"] for preset in result.presets},
            {"cbl_vdl_variants"},
        )
        self.assertEqual(
            {preset["id"] for preset in result.presets},
            {"cbl_vdl_high_contrast", "cbl_vdl_print_safe"},
        )

    def test_inspect_style_presets_rejects_unknown_family(self) -> None:
        """Reject unsupported preset-family filters."""
        with self.assertRaises(ValueError):
            service.inspect_style_presets(preset_family="unknown")

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_apply_style_preset_applies_resistivity_convention_to_track(self) -> None:
        """Apply one resistivity preset in one deterministic save."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )
            service.add_track(
                str(draft_path),
                section_id="main",
                id="res",
                title="Resistivity",
                kind="normal",
                width_mm=28.0,
                root=REPO_ROOT,
            )

            result = service.apply_style_preset(
                str(draft_path),
                preset_id="triple_combo_resistivity",
                section_id="main",
                track_id="res",
                root=REPO_ROOT,
            )

            self.assertEqual(result.preset_id, "triple_combo_resistivity")
            self.assertEqual(result.section_id, "main")
            self.assertEqual(result.track_id, "res")
            assert result.track is not None
            self.assertEqual(result.track["x_scale"]["kind"], "log")
            self.assertEqual(result.track["x_scale"]["max"], 2000.0)
            self.assertEqual(len(result.applied_bindings), 1)
            self.assertEqual(result.applied_bindings[0]["alias_id"], "deep_resistivity")
            self.assertEqual(result.applied_bindings[0]["channel"], "RT")
            self.assertEqual(result.applied_bindings[0]["action"], "created")
            self.assertEqual(
                {item["alias_id"] for item in result.skipped_templates},
                {"medium_resistivity", "shallow_resistivity"},
            )

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            section = saved_mapping["document"]["layout"]["log_sections"][0]
            saved_track = next(track for track in section["tracks"] if track.get("id") == "res")
            self.assertEqual(saved_track["x_scale"]["kind"], "log")
            self.assertEqual(saved_track["grid"]["vertical"]["main"]["scale"], "logarithmic")
            self.assertEqual(saved_track["grid"]["vertical"]["main"]["spacing_mode"], "scale")
            self.assertEqual(
                saved_track["grid"]["vertical"]["secondary"]["scale"],
                "logarithmic",
            )
            self.assertEqual(
                saved_track["grid"]["vertical"]["secondary"]["spacing_mode"],
                "scale",
            )
            bindings = saved_mapping["document"]["bindings"]["channels"]
            matching = [
                binding
                for binding in bindings
                if binding.get("section") == "main"
                and binding.get("track_id") == "res"
                and binding.get("channel") == "RT"
            ]
            self.assertEqual(len(matching), 1)
            self.assertEqual(matching[0]["label"], "RDEEP (RT)")
            self.assertEqual(matching[0]["style"]["color"], "#111827")
            self.assertEqual(matching[0]["style"]["line_width"], 1.3)
            self.assertEqual(matching[0]["scale"]["kind"], "log")

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_apply_style_preset_can_apply_report_page_preset_without_track_target(self) -> None:
        """Apply heading and remarks patches from one report-page style preset."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )

            result = service.apply_style_preset(
                str(draft_path),
                preset_id="report_header_clean",
                root=REPO_ROOT,
            )

            self.assertEqual(result.preset_family, "report_page_styles")
            self.assertEqual(result.section_id, None)
            self.assertEqual(result.track_id, None)
            self.assertEqual(result.heading_applied, True)
            self.assertEqual(result.remarks_applied, True)
            self.assertEqual(result.track, None)
            self.assertEqual(result.applied_bindings, [])

            saved_mapping = yaml.safe_load(draft_path.read_text(encoding="utf-8"))
            heading = saved_mapping["document"]["layout"]["heading"]
            remarks = saved_mapping["document"]["layout"]["remarks"]
            self.assertEqual(heading["service_titles"][0]["value"], "Primary Interpretation")
            self.assertTrue(remarks)

    def test_inspect_authoring_vocab_returns_static_catalogs(self) -> None:
        """Expose stable authoring vocabularies even without a target draft."""
        result = service.inspect_authoring_vocab(root=REPO_ROOT)

        self.assertIn("reference", result.track_kinds)
        self.assertIn("normal", result.track_kinds)
        self.assertIn("array", result.track_kinds)
        self.assertIn("annotation", result.track_kinds)
        self.assertIn("linear", result.scale_kinds)
        self.assertIn("log", result.scale_kinds)
        self.assertIn("between_curves", result.curve_fill_kinds)
        self.assertIn("open_hole", result.report_detail_kinds)
        self.assertIn("title", result.track_header_object_kinds)
        self.assertIn("text", result.annotation_object_kinds)
        self.assertIn("unit", result.depth_axis_patch_keys)
        self.assertIn("provider_name", result.heading_patch_keys)
        self.assertIn("width_mm", result.track_patch_keys)
        self.assertIn("text", result.annotation_patch_keys)
        self.assertIn("fill", result.curve_binding_patch_keys)
        self.assertIn("sample_axis", result.raster_binding_patch_keys)
        self.assertIn("width_mm", result.canonical_patch_keys["page"])
        self.assertIn("height_mm", result.canonical_patch_keys["page"])
        self.assertIn("style", result.canonical_patch_keys["curve_binding"])
        self.assertIn("alpha", result.canonical_patch_keys["raster_binding"])
        self.assertIn("text", result.canonical_patch_keys["annotation"]["text"])
        self.assertIn("lines", result.canonical_patch_keys["remark"])
        self.assertIn("after_track_id", result.move_track_selectors)
        self.assertTrue(result.track_archetypes)
        self.assertIn(
            "wellplot://authoring/catalog/track-archetypes.json",
            result.resource_uris,
        )
        self.assertIn(
            "wellplot://authoring/catalog/header-key-aliases.json",
            result.resource_uris,
        )
        self.assertIn(
            "wellplot://authoring/catalog/header-archetypes.json",
            result.resource_uris,
        )
        self.assertIn(
            "wellplot://authoring/catalog/style-presets.json",
            result.resource_uris,
        )
        self.assertIn(
            "wellplot://authoring/catalog/channel-aliases.json",
            result.resource_uris,
        )
        self.assertTrue(result.header_archetypes)
        self.assertIsNone(result.target_summary)

    def test_inspect_authoring_hierarchy_is_parent_scoped(self) -> None:
        """Expose one hierarchy node without unrelated object schemas."""
        result = service.inspect_authoring_hierarchy(object_kind="header")

        self.assertEqual(result.object_kind, "header")
        self.assertEqual(result.root_object_kind, "report")
        self.assertEqual(len(result.nodes), 1)
        node = result.nodes[0]
        self.assertEqual(node["parent"]["object_kind"], "report")
        self.assertNotIn("sections", node["canonical_schema"]["properties"])
        self.assertNotIn("track", node["children"])

    def test_authoring_hierarchy_resource_is_generated_json(self) -> None:
        """Expose the generated hierarchy catalog as an MCP resource."""
        resource = service.authoring_hierarchy_resource()
        payload = json.loads(resource.text)

        self.assertEqual(resource.mime_type, "application/json")
        self.assertEqual(payload["root_object_kind"], "report")
        self.assertIn("track", {node["object_kind"] for node in payload["nodes"]})

    def test_canonical_patch_catalog_matches_typed_service_models(self) -> None:
        """Keep MCP canonical patch discovery synchronized with service models."""
        result = service.inspect_authoring_vocab(root=REPO_ROOT)

        expected = {
            "page": sorted(PagePatch.model_fields),
            "depth": sorted(DepthPatch.model_fields),
            "section": sorted(SectionPatch.model_fields),
            "track": sorted(TrackPatch.model_fields),
            "curve_binding": sorted(CurveBindingPatch.model_fields),
            "raster_binding": sorted(RasterBindingPatch.model_fields),
            "remark": sorted(RemarkPatch.model_fields),
        }
        for object_kind, field_names in expected.items():
            self.assertEqual(result.canonical_patch_keys[object_kind], field_names)

        for field_names in result.canonical_patch_keys["annotation"].values():
            self.assertNotIn("annotation_id", field_names)
            self.assertIn("kind", field_names)

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_inspect_authoring_vocab_with_logfile_exposes_target_context(self) -> None:
        """Expose section, track, and channel context for one draft logfile."""
        result = service.inspect_authoring_vocab(
            logfile_path=self._fixture_paths.single_logfile_relative,
            root=REPO_ROOT,
        )

        self.assertEqual(result.target_summary["target_kind"], "logfile")
        self.assertEqual(result.target_summary["section_ids"], ["main"])
        self.assertIn("gr", result.target_summary["track_ids_by_section"]["main"])
        self.assertIn("GR", result.target_summary["available_channels_by_section"]["main"])
        self.assertEqual(
            result.target_summary["bindings_by_track"]["main"]["gr"][0]["channel"],
            "GR",
        )
        self.assertEqual(result.target_summary["annotation_track_ids_by_section"], {})

    def test_inspect_authoring_vocab_with_template_exposes_heading_context(self) -> None:
        """Expose heading-field expectations from one packaged example template."""
        result = service.inspect_authoring_vocab(
            template_path="examples/production/cbl_log_example/base.template.yaml",
            root=REPO_ROOT,
        )

        self.assertEqual(result.target_summary["target_kind"], "template")
        self.assertTrue(result.target_summary["has_heading"])
        self.assertIn("company", result.target_summary["heading_general_field_keys"])
        self.assertEqual(result.target_summary["annotation_track_ids_by_section"], {})

    def test_summarize_logfile_changes_without_previous_text_returns_hint(self) -> None:
        """Explain how to use change summaries when no prior snapshot is provided."""
        result = service.summarize_logfile_changes(
            self._fixture_paths.single_logfile_relative,
            root=REPO_ROOT,
        )

        self.assertFalse(result.changed)
        self.assertEqual(result.section_ids, ["main"])
        self.assertIn("No previous_text snapshot", result.message)
        self.assertEqual(len(result.summary_lines), 1)

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_summarize_logfile_changes_detects_authoring_edits(self) -> None:
        """Summarize reordered tracks, binding edits, and report-text changes."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            draft_path = Path(tmpdir) / "draft.log.yaml"
            service.create_logfile_draft(
                str(draft_path),
                source_logfile_path=self._fixture_paths.single_logfile_relative,
                root=REPO_ROOT,
            )
            previous_text = draft_path.read_text(encoding="utf-8")

            service.add_track(
                str(draft_path),
                section_id="main",
                id="porosity",
                title="Porosity",
                kind="normal",
                width_mm=32.0,
                root=REPO_ROOT,
            )
            service.bind_curve(
                str(draft_path),
                section_id="main",
                track_id="porosity",
                channel="GR",
                label="Gamma",
                root=REPO_ROOT,
            )
            service.update_curve_binding(
                str(draft_path),
                section_id="main",
                track_id="gr",
                channel="GR",
                patch={"label": "Gamma Ray"},
                root=REPO_ROOT,
            )
            service.move_track(
                str(draft_path),
                section_id="main",
                track_id="gr",
                after_track_id="depth",
                root=REPO_ROOT,
            )
            service.set_heading_content(
                str(draft_path),
                patch={"provider_name": "Acme Logging", "tail_enabled": True},
                root=REPO_ROOT,
            )
            service.set_remarks_content(
                str(draft_path),
                remarks=[
                    {
                        "title": "Generated Remarks",
                        "lines": ["Synthetic authoring note 1."],
                        "alignment": "center",
                    }
                ],
                root=REPO_ROOT,
            )

            result = service.summarize_logfile_changes(
                str(draft_path),
                previous_text=previous_text,
                root=REPO_ROOT,
            )

            self.assertTrue(result.changed)
            self.assertEqual(result.added_tracks_by_section["main"], ["porosity"])
            self.assertEqual(result.reordered_tracks_by_section["main"], ["gr"])
            self.assertEqual(result.added_curve_bindings[0]["track_id"], "porosity")
            self.assertEqual(result.updated_curve_bindings[0]["track_id"], "gr")
            self.assertTrue(result.heading_changed)
            self.assertTrue(result.remarks_changed)
            self.assertTrue(
                any(line == "Heading content changed." for line in result.summary_lines)
            )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_format_logfile_text_returns_normalized_yaml(self) -> None:
        """Return canonical logfile YAML text through the serializer path."""
        result = service.format_logfile_text(
            self._fixture_paths.single_logfile_text,
            base_dir=self._fixture_paths.fixture_dir.relative_to(REPO_ROOT),
            root=REPO_ROOT,
        )

        self.assertEqual(result.name, "MCP Single Fixture")
        self.assertEqual(result.render_backend, "matplotlib")
        self.assertEqual(result.section_ids, ["main"])
        self.assertIn("version: 1", result.yaml_text)
        self.assertIn("render:", result.yaml_text)
        self.assertNotIn("\ntemplate:\n", result.yaml_text)

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_save_logfile_text_writes_rebased_normalized_yaml(self) -> None:
        """Write normalized logfile YAML that still validates from the new location."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            output_path = Path(tmpdir) / "saved" / "normalized.log.yaml"
            result = service.save_logfile_text(
                self._fixture_paths.single_logfile_text,
                str(output_path),
                base_dir=self._fixture_paths.fixture_dir.relative_to(REPO_ROOT),
                root=REPO_ROOT,
            )

            self.assertEqual(result.name, "MCP Single Fixture")
            self.assertEqual(result.output_path, str(output_path))
            self.assertTrue(output_path.exists())
            saved_text = output_path.read_text(encoding="utf-8")
            self.assertIn("version: 1", saved_text)
            self.assertNotIn("\ntemplate:\n", saved_text)
            validated = service.validate_logfile(str(output_path), root=REPO_ROOT)
            self.assertTrue(validated.valid)

    def test_save_logfile_text_rejects_existing_path_without_overwrite(self) -> None:
        """Protect saved logfile writes unless overwrite is explicitly enabled."""
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            output_path = Path(tmpdir) / "normalized.log.yaml"
            output_path.write_text("existing\n", encoding="utf-8")

            with self.assertRaises(FileExistsError):
                service.save_logfile_text(
                    self._fixture_paths.single_logfile_text,
                    str(output_path),
                    base_dir=self._fixture_paths.fixture_dir.relative_to(REPO_ROOT),
                    root=REPO_ROOT,
                )

    @unittest.skipUnless(HAS_LAS, "lasio is not installed")
    def test_save_authoring_document_converts_canonical_state_to_renderable_logfile(self) -> None:
        """Persist canonical authoring objects through the renderer compatibility adapter."""
        document = load_authoring_document(
            self._fixture_paths.single_logfile,
            allowed_root=REPO_ROOT,
        )
        payload = {
            "version": 1,
            "name": document.name,
            "document": document.model_dump(mode="json"),
        }
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as tmpdir:
            output_path = Path(tmpdir) / "canonical-save.log.yaml"
            result = service.save_authoring_document(
                payload,
                str(output_path),
                base_dir=self._fixture_paths.fixture_dir.relative_to(REPO_ROOT),
                root=REPO_ROOT,
            )

            self.assertEqual(result.name, document.name)
            self.assertEqual(result.section_ids, ["main"])
            validated = service.validate_logfile(str(output_path), root=REPO_ROOT)
            self.assertTrue(validated.valid, validated.message)

    def test_schema_resource_is_json(self) -> None:
        """Expose the packaged schema resource as JSON text."""
        resource = service.schema_resource()
        payload = json.loads(resource.text)

        self.assertEqual(resource.mime_type, "application/json")
        self.assertIsInstance(payload, dict)
        self.assertIn("$schema", payload)

    def test_production_example_manifest_lists_examples(self) -> None:
        """Expose the packaged production example manifest."""
        resource = service.production_example_manifest_resource()
        payload = json.loads(resource.text)

        self.assertEqual(resource.mime_type, "application/json")
        example_ids = [item["id"] for item in payload["examples"]]
        self.assertEqual(example_ids, list(service.PRODUCTION_EXAMPLE_IDS))

    def test_production_example_resource_returns_packaged_text(self) -> None:
        """Load packaged example assets through the resource helper."""
        resource = service.production_example_resource("cbl_log_example", "README.md")

        self.assertEqual(resource.mime_type, "text/markdown")
        self.assertIn("CBL/VDL Reconstruction Example", resource.text)

    def test_authoring_catalog_resources_are_json(self) -> None:
        """Expose authoring catalog resources as JSON payloads."""
        patch_resource = service.authoring_patch_schema_resource()
        canonical_resource = service.authoring_canonical_schema_resource()
        operations_resource = service.authoring_operations_schema_resource()
        hierarchy_resource = service.authoring_hierarchy_resource()
        fill_resource = service.authoring_fill_kinds_resource()
        style_resource = service.authoring_style_presets_resource()
        header_archetype_resource = service.authoring_header_archetypes_resource()
        header_resource = service.authoring_header_fields_resource()
        header_alias_resource = service.authoring_header_key_aliases_resource()
        channel_alias_resource = service.authoring_channel_aliases_resource()

        self.assertEqual(patch_resource.mime_type, "application/json")
        canonical_payload = json.loads(canonical_resource.text)
        self.assertEqual(canonical_resource.mime_type, "application/json")
        self.assertIn("$defs", canonical_payload)
        self.assertIn("sections", canonical_payload["properties"])
        operations_payload = json.loads(operations_resource.text)
        self.assertEqual(operations_resource.mime_type, "application/json")
        self.assertIn("update", operations_payload)
        self.assertIn("UpdatePageRequest", operations_payload["update"]["$defs"])
        hierarchy_payload = json.loads(hierarchy_resource.text)
        self.assertEqual(hierarchy_resource.mime_type, "application/json")
        self.assertIn("nodes", hierarchy_payload)
        self.assertIn("heading_patch_keys", json.loads(patch_resource.text))
        self.assertIn("annotation_object_kinds", json.loads(patch_resource.text))
        self.assertIn("annotation_patch_keys", json.loads(patch_resource.text))
        self.assertIn("depth_axis_patch_keys", json.loads(patch_resource.text))
        self.assertIn("section_patch_keys", json.loads(patch_resource.text))
        self.assertIn("page_patch_keys", json.loads(patch_resource.text))
        self.assertIn("render_patch_keys", json.loads(patch_resource.text))
        self.assertIn("canonical_patch_keys", json.loads(patch_resource.text))
        self.assertEqual(fill_resource.mime_type, "application/json")
        self.assertIn("curve_fill_kinds", json.loads(fill_resource.text))
        self.assertEqual(style_resource.mime_type, "application/json")
        self.assertIn("style_presets", json.loads(style_resource.text))
        self.assertEqual(header_archetype_resource.mime_type, "application/json")
        self.assertIn("header_archetypes", json.loads(header_archetype_resource.text))
        self.assertEqual(header_resource.mime_type, "application/json")
        self.assertIn("general_field_keys", json.loads(header_resource.text))
        self.assertEqual(header_alias_resource.mime_type, "application/json")
        self.assertIn("provider_aliases", json.loads(header_alias_resource.text))
        self.assertEqual(channel_alias_resource.mime_type, "application/json")
        self.assertIn("channel_aliases", json.loads(channel_alias_resource.text))

    def test_inspect_authoring_objects_returns_typed_binding_values(self) -> None:
        """Expose canonical object fields without requiring clients to parse legacy YAML."""
        result = service.inspect_authoring_objects(
            "examples/production/cbl_log_example/full_reconstruction.log.yaml",
            object_kind="curve_binding",
            section_id="main_pass",
            track_id="cbl",
            root=REPO_ROOT,
        )

        self.assertEqual(result.count, 2)
        first = result.objects[0]["object"]
        self.assertIsInstance(first, dict)
        self.assertEqual(first["channel"], "CBL")
        self.assertEqual(first["scale"]["maximum"], 100.0)
        self.assertEqual(first["style"]["color"], "#111111")

    def _assert_prompt_uses_only_stable_tools(self, prompt: str) -> None:
        """Ensure shipped prompt tool references remain within the registered surface."""
        references = set(_PROMPT_TOOL_REFERENCE.findall(prompt))
        self.assertTrue(references)
        self.assertLessEqual(references, {tool.name for tool in stable_tool_profile()})

    def test_review_and_preview_prompts_use_only_stable_tools(self) -> None:
        """Keep operational guidance aligned with the registered MCP surface."""
        review = service.review_logfile_prompt("drafts/demo.log.yaml")
        preview = service.preview_logfile_prompt("drafts/demo.log.yaml", focus="main section")

        self.assertIn("validate_logfile(...)", review)
        self.assertIn("inspect_authoring(...)", review)
        self.assertIn("inspect_source(...)", review)
        self.assertIn("preview_logfile(...)", preview)
        self._assert_prompt_uses_only_stable_tools(review)
        self._assert_prompt_uses_only_stable_tools(preview)

    def test_start_from_example_prompt_references_resources_without_inlining_them(self) -> None:
        """Keep packaged-example guidance short and resource-backed."""
        prompt = service.start_from_example_prompt(
            "forge16b_porosity_example",
            "Create a variant with simplified headers.",
        )

        self.assertIn("Create a variant with simplified headers.", prompt)
        self.assertIn("wellplot://examples/production/forge16b_porosity_example/README.md", prompt)
        self.assertIn("base.template.yaml", prompt)
        self.assertIn("full_reconstruction.log.yaml", prompt)
        self.assertNotIn("```", prompt)
        self.assertLess(len(prompt), 2_000)
        self._assert_prompt_uses_only_stable_tools(prompt)

    def test_author_plot_from_request_prompt_mentions_authoring_tools(self) -> None:
        """Guide clients toward deterministic authoring tools for freeform requests."""
        prompt = service.author_plot_from_request_prompt(
            "Add a porosity track and simplify the header.",
            logfile_path="drafts/demo.log.yaml",
            example_id="forge16b_porosity_example",
        )

        for tool_name in (
            "inspect_authoring",
            "inspect_source",
            "inspect_vocab",
            "edit_header",
            "edit_remarks",
            "edit_report_settings",
            "edit_section",
            "edit_track",
            "replicate_section_structure",
            "edit_curve_binding",
            "edit_raster_binding",
            "edit_fill",
            "edit_annotation",
            "validate_logfile",
            "preview_logfile",
            "render_logfile",
        ):
            self.assertIn(f"{tool_name}(...)", prompt)
        self.assertIn("Trust a successful mutation result", prompt)
        self.assertIn("already_exists=true", prompt)
        self.assertIn("binding_id never replaces track_id", prompt)
        self.assertIn("omit sample_axis unless its label and unit are non-empty", prompt)
        self._assert_prompt_uses_only_stable_tools(prompt)

    def test_revise_plot_from_feedback_prompt_mentions_change_summary(self) -> None:
        """Guide revision workflows toward previews and structural change summaries."""
        prompt = service.revise_plot_from_feedback_prompt(
            "drafts/demo.log.yaml",
            "Move caliper next to depth and shorten the remarks.",
        )

        for tool_name in (
            "inspect_authoring",
            "inspect_source",
            "edit_header",
            "edit_remarks",
            "edit_report_settings",
            "edit_section",
            "edit_track",
            "replicate_section_structure",
            "edit_curve_binding",
            "edit_raster_binding",
            "edit_fill",
            "edit_annotation",
            "validate_logfile",
            "preview_logfile",
        ):
            self.assertIn(f"{tool_name}(...)", prompt)
        self.assertIn("Trust successful mutation results", prompt)
        self.assertIn("already_exists=true", prompt)
        self.assertIn("binding_id never replaces track_id", prompt)
        self.assertIn("omit sample_axis unless its label and unit are non-empty", prompt)
        self._assert_prompt_uses_only_stable_tools(prompt)

    def test_ingest_header_text_prompt_uses_stable_header_operations(self) -> None:
        """Guide clients toward the stable header and remarks operations."""
        prompt = service.ingest_header_text_prompt(
            "drafts/demo.log.yaml",
            "Company: Acme Energy\nWell: Demo-01\n",
            source_description="Copied contractor header packet",
        )

        self.assertIn("Copied contractor header packet", prompt)
        self.assertIn("inspect_authoring(...)", prompt)
        self.assertIn("edit_header(...)", prompt)
        self.assertIn("edit_remarks(...)", prompt)
        self.assertIn("validate_logfile(...)", prompt)
        self.assertIn("preview_logfile(...)", prompt)
        self._assert_prompt_uses_only_stable_tools(prompt)


if __name__ == "__main__":
    unittest.main()
