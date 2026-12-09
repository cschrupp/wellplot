"""Programmatic source-backed bindings require physical admission."""

from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
import yaml

from wellplot.api.builder import LogBuilder
from wellplot.authoring import authoring_document_to_logfile_mapping
from wellplot.errors import TemplateValidationError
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
