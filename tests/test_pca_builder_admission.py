"""Programmatic source-backed bindings require physical admission."""

from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from wellplot.api.builder import LogBuilder
from wellplot.io.las import load_las
from wellplot.mcp.service import PhysicalChannelSelectionError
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
