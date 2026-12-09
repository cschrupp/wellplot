"""Programmatic source-backed bindings require physical admission."""

from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pytest
import yaml

from dlis_synthetic import build as build_dlis
from wellplot.api.builder import LogBuilder
from wellplot.authoring import authoring_document_to_logfile_mapping
from wellplot.errors import DatasetValidationError, TemplateValidationError
from wellplot.io.dlis import load_dlis
from wellplot.io.las import load_las
from wellplot.mcp.service import (
    PhysicalChannelSelectionError,
    _persist_validated_logfile_mapping,
    persist_authoring_document,
)
from wellplot.model.authoring import AuthoringDocumentSpec, CurveBindingSpec
from wellplot.model.channels import LASChannelAddress, PhysicalChannelRef


def test_builder_duplicate_las_requires_selection() -> None:
    """A source-backed builder cannot serialize or build an ambiguous binding."""
    with TemporaryDirectory(dir=Path.cwd()) as temporary:
        source = Path(temporary) / "source.las"
        source.write_text(
            "~Version\nVERS. 2.0 :\nWRAP. NO :\n"
            "~Well\nSTRT.FT 1000 :\nSTOP.FT 1001 :\nSTEP.FT 1 :\nNULL. -999.25 :\n"
            "~Curve\nDEPT.FT :\nGR.GAPI :\nGR.GAPI :\nCALI.IN :\n"
            "~Ascii\n1000 20 50 8\n1001 30 60 9\n"
        )
        builder = LogBuilder(name="test")
        section = builder.add_section(
            "main", dataset=load_las(source), title="Main", source_path=source
        )
        section.add_track(id="track", title="Track", kind="normal", width_mm=30)
        section.add_curve(channel="GR", track_id="track")
        with pytest.raises(PhysicalChannelSelectionError) as error:
            builder.save_yaml()
        assert error.value.state == "AMBIGUOUS" and len(error.value.candidates) == 2
        builder._bindings.clear()
        ref = asdict(
            PhysicalChannelRef(
                str(source), LASChannelAddress(2), sha256(source.read_bytes()).hexdigest()
            )
        )
        section.add_curve(channel="GR", track_id="track", physical_ref=ref)
        report = builder.build()
        assert report.to_mapping()["document"]["bindings"]["channels"][0]["physical_ref"] == ref
        assert (
            report.build_documents()[0].tracks[0].elements[0].physical_ref.address.curve_index == 2
        )
        builder._bindings.clear()
        section.add_curve(channel="CALI", track_id="track")
        unique = builder.build().to_mapping()["document"]["bindings"]["channels"][0]
        assert unique["physical_ref"]["address"]["curve_index"] == 3
        builder._bindings.clear()
        stale = ref | {"source_sha256": "0" * 64}
        section.add_curve(channel="GR", track_id="track", physical_ref=stale)
        with pytest.raises(PhysicalChannelSelectionError):
            builder.build()
        builder._bindings.clear()
        foreign = ref | {"source_id": str(source.parent / "foreign.las")}
        section.add_curve(channel="GR", track_id="track", physical_ref=foreign)
        with pytest.raises(PhysicalChannelSelectionError):
            builder.save_yaml()


def test_publication_distinguishes_historical_and_new_legacy_bindings(tmp_path: Path) -> None:
    """A candidate cannot authorize a new binding by calling it legacy."""
    source = tmp_path / "test.las"
    source.write_text(
        "~Version\nVERS. 2.0 :\nWRAP. NO :\n"
        "~Well\nSTRT.FT 1 :\nSTOP.FT 2 :\nSTEP.FT 1 :\nNULL. -999.25 :\n"
        "~Curve\nDEPT.FT :\nGR.GAPI :\n~Ascii\n1 10\n2 20\n"
    )
    document = AuthoringDocumentSpec.model_validate(
        {
            "name": "test",
            "sections": [
                {
                    "id": "main",
                    "title": "Main",
                    "data_source": {"source_path": str(source), "source_format": "las"},
                    "tracks": [
                        {
                            "id": "track",
                            "title": "Main",
                            "kind": "normal",
                            "width_mm": 30,
                            "bindings": [{"kind": "curve", "binding_id": "old", "channel": "GR"}],
                        }
                    ],
                }
            ],
        }
    )
    saved = tmp_path / "document.yaml"
    saved.write_text(yaml.safe_dump(authoring_document_to_logfile_mapping(document)))
    document.sections[0].tracks[0].bindings[0].label = "Preserved"
    persist_authoring_document(document, logfile_path=saved, root=tmp_path)
    before = saved.read_bytes()
    document.sections[0].tracks[0].bindings.append(CurveBindingSpec(binding_id="new", channel="GR"))
    with pytest.raises(TemplateValidationError, match="require a physical reference"):
        persist_authoring_document(document, logfile_path=saved, root=tmp_path)
    assert saved.read_bytes() == before
    forged = authoring_document_to_logfile_mapping(document)
    forged["version"] = 2
    for binding in forged["document"]["bindings"]["channels"]:
        binding["legacy_mnemonic"] = True
    with pytest.raises(TemplateValidationError, match="require a physical reference"):
        _persist_validated_logfile_mapping(forged, logfile_path=saved, root=tmp_path)
    assert saved.read_bytes() == before


def test_builder_dlis_selection_and_authorized_root(tmp_path: Path) -> None:
    """DLIS builder paths preserve selected samples and enforce the authorized root."""
    source = tmp_path / "source.dlis"
    first = [[1.0, 2.0], [3.0, 4.0]]
    second = [[10.0, 20.0], [30.0, 40.0]]
    depth = [1000.0, 1001.0]
    source.write_bytes(
        build_dlis(
            [
                ("A", 0, [("DEPTH", 0, 1, depth), ("VDL", 0, 2, first)]),
                ("B", 1, [("DEPTH", 1, 1, depth), ("VDL", 1, 2, second)]),
            ]
        )
    )
    dataset = load_dlis(source)
    builder = LogBuilder(name="dlis", source_root=tmp_path)
    section = builder.add_section("main", dataset=dataset, title="Main", source_path=source)
    section.add_track(id="track", title="VDL", kind="array", width_mm=30)
    section.add_raster(channel="VDL", track_id="track")
    for operation in (builder.build, builder.save_yaml):
        with pytest.raises(PhysicalChannelSelectionError) as error:
            operation()
        assert error.value.state == "AMBIGUOUS" and len(error.value.candidates) == 2
    ref = error.value.candidates[1]
    builder._bindings.clear()
    section.add_raster(channel="VDL", track_id="track", physical_ref=ref)
    report = builder.build()
    assert report.to_mapping()["document"]["bindings"]["channels"][0]["physical_ref"] == ref
    assert ref["source_sha256"] in builder.save_yaml()
    element = report.build_documents()[0].tracks[0].elements[0]
    np.testing.assert_array_equal(dataset.get_channel(element.physical_ref).values, second)
    bad_root = LogBuilder(name="dlis", source_root=tmp_path / "outside")
    bad_section = bad_root.add_section("main", dataset=dataset, title="Main", source_path=source)
    bad_section.add_track(id="track", title="VDL", kind="array", width_mm=30)
    bad_section.add_raster(channel="VDL", track_id="track", physical_ref=ref)
    with pytest.raises(TemplateValidationError, match="outside"):
        bad_root.build()
    mismatch = LogBuilder(name="dlis", source_root=tmp_path)
    wrong_section = mismatch.add_section(
        "main", dataset=dataset, title="Main", source_path=tmp_path / "other.dlis"
    )
    wrong_section.add_track(id="track", title="VDL", kind="array", width_mm=30)
    wrong_section.add_raster(channel="VDL", track_id="track", physical_ref=ref)
    with pytest.raises(TemplateValidationError, match="differs"):
        mismatch.build()


def test_publication_rejects_invalid_foreign_and_stale_refs(tmp_path: Path) -> None:
    """Publication validates the exact source and keeps prior bytes on failure."""
    source = tmp_path / "test.las"
    source.write_text(
        "~Version\nVERS. 2.0 :\nWRAP. NO :\n"
        "~Well\nSTRT.FT 1 :\nSTOP.FT 2 :\nSTEP.FT 1 :\nNULL. -999.25 :\n"
        "~Curve\nDEPT.FT :\nGR.GAPI :\n~Ascii\n1 10\n2 20\n"
    )
    digest = sha256(source.read_bytes()).hexdigest()
    valid = PhysicalChannelRef(str(source), LASChannelAddress(1), digest)
    document = AuthoringDocumentSpec.model_validate(
        {
            "name": "test",
            "sections": [
                {
                    "id": "main",
                    "title": "Main",
                    "data_source": {"source_path": str(source), "source_format": "las"},
                    "tracks": [
                        {
                            "id": "track",
                            "title": "Main",
                            "kind": "normal",
                            "width_mm": 30,
                            "bindings": [
                                {
                                    "kind": "curve",
                                    "binding_id": "gr",
                                    "channel": "GR",
                                    "physical_ref": asdict(valid),
                                }
                            ],
                        }
                    ],
                }
            ],
        }
    )
    saved = tmp_path / "document.yaml"
    persist_authoring_document(document, logfile_path=saved, root=tmp_path)
    before = saved.read_bytes()
    foreign = tmp_path / "other.las"
    foreign.write_bytes(source.read_bytes())
    for ref in (
        PhysicalChannelRef(str(source), LASChannelAddress(9), digest),
        PhysicalChannelRef(str(foreign), LASChannelAddress(1), digest),
        PhysicalChannelRef(str(source), LASChannelAddress(1), "0" * 64),
    ):
        document.sections[0].tracks[0].bindings[0].physical_ref = ref
        with pytest.raises((DatasetValidationError, TemplateValidationError, ValueError, KeyError)):
            persist_authoring_document(document, logfile_path=saved, root=tmp_path)
        assert saved.read_bytes() == before
