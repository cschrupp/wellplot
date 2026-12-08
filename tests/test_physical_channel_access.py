"""Source-level qualification of exact sample and native index access."""

from hashlib import sha256
from pathlib import Path

import numpy as np
import pytest

from wellplot.agent.code_mode.enrichment import SourceContext, _channel_candidate
from wellplot.agent.code_mode.source_loader import LogfileSourceLoader
from wellplot.authoring_context import (
    ExplicitPhysicalChannelSelector,
    PhysicalChannelResolutionState,
    resolve_physical_channel,
)
from wellplot.errors import DatasetValidationError
from wellplot.io.dlis import load_dlis
from wellplot.io.las import load_las
from wellplot.model import WellDataset
from wellplot.model.channels import DLISChannelAddress, LASChannelAddress, PhysicalChannelRef


def test_exact_dlis_keeps_identical_fingerprints_in_distinct_logical_files(tmp_path: Path) -> None:
    """An object fingerprint is local to one logical file, not the container."""
    dlis = pytest.importorskip("dlisio.dlis")
    path = (
        Path(__file__).parent / "fixtures/a09_d2_metadata/multifile_repeated_mnemonics.dlis"
    ).resolve()
    digest = sha256(path.read_bytes()).hexdigest()
    inventory = LogfileSourceLoader(runtime_root=tmp_path).load(path, "dlis")
    assert [lf.ordinal for lf in inventory.dlis_logical_files] == [0, 1]
    dataset = WellDataset("multi", provenance={"source_path": str(path), "format": "DLIS"})
    with dlis.load(str(path)) as source:
        for index in (0, 1):
            frame = source[index].frames[0]
            index_channel, channel = frame.channels
            address = DLISChannelAddress(index, channel.fingerprint, frame.fingerprint)
            result = dataset.get_channel(PhysicalChannelRef(str(path), address, digest))
            np.testing.assert_array_equal(result.values, channel.curves())
            np.testing.assert_array_equal(result.depth, index_channel.curves())
            assert any(
                candidate.logical_file_index == index and candidate.fingerprint == frame.fingerprint
                for candidate in inventory.dlis_frames
            )
        invalid = DLISChannelAddress(1, channel.fingerprint, "T.FRAME-I.MISSING-O.0-C.0")
        with pytest.raises(KeyError):
            dataset.get_channel(PhysicalChannelRef(str(path), invalid, digest))


def test_exact_dlis_frame_cache_does_not_reuse_stale_samples(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Repeated reads reuse one decoded frame, never a stale revision."""
    dlis = pytest.importorskip("dlisio.dlis")
    fixture = Path(__file__).parent / "fixtures/a09_d2_metadata/multifile_repeated_mnemonics.dlis"
    source = tmp_path / "cache.dlis"
    source.write_bytes(fixture.read_bytes())
    with dlis.load(str(source)) as content:
        frame = content[0].frames[0]
        address = DLISChannelAddress(0, frame.channels[1].fingerprint, frame.fingerprint)
    decode = type(frame).curves
    calls = []

    def counted(self: object, *, strict: bool = True) -> np.ndarray:
        calls.append(1)
        return decode(self, strict=strict)

    monkeypatch.setattr(type(frame), "curves", counted)
    ref = PhysicalChannelRef(str(source), address, sha256(source.read_bytes()).hexdigest())
    dataset = WellDataset("cache", provenance={"source_path": str(source), "format": "DLIS"})
    first = dataset.get_channel(ref)
    original = first.values.copy()
    first.values[:] = 0
    np.testing.assert_array_equal(dataset.get_channel(ref).values, original)
    assert calls == [1]
    with source.open("ab") as stream:
        stream.write(b"changed")
    with pytest.raises(DatasetValidationError, match="stale"):
        dataset.get_channel(ref)
    assert not dataset._exact_frame_cache


@pytest.mark.parametrize("version", ["1.2", "2.0"])
def test_exact_las_columns_share_native_index(tmp_path: Path, version: str) -> None:
    """Disambiguate duplicate mnemonics by original column, not LASIO suffixes."""
    pytest.importorskip("lasio")
    source = tmp_path / "duplicate.las"
    source.write_text(
        f"~Version\nVERS. {version} :\nWRAP. NO :\n"
        "~Well\nSTRT.FT 1002 :\nSTOP.FT 1000 :\nSTEP.FT -1 :\nNULL. -999.25 :\n"
        "~Curve\nDEPT.FT :\nGR.GAPI :\nGR.GAPI :\n"
        "~Ascii\n1002 20 50\n1001 -999.25 60\n1000 40 70\n"
    )
    dataset = load_las(source)
    digest = sha256(source.read_bytes()).hexdigest()
    refs = [PhysicalChannelRef(str(source), LASChannelAddress(i), digest) for i in (1, 2)]
    first, second = [dataset.get_channel(ref) for ref in refs]
    assert first.mnemonic == second.mnemonic == "GR"
    np.testing.assert_array_equal(first.depth, [1002, 1001, 1000])
    np.testing.assert_array_equal(second.depth, first.depth)
    np.testing.assert_array_equal(first.values, [20, np.nan, 40])
    np.testing.assert_array_equal(second.values, [50, 60, 70])
    assert len(dataset.channels) == 2
    inspected = LogfileSourceLoader(runtime_root=tmp_path).load(source, "las")
    assert not inspected.dlis_frames
    assert not inspected.dlis_logical_files
    assert [channel.physical_identity["curve_index"] for channel in inspected.channels] == [0, 1, 2]
    context = SourceContext(
        candidate_id="las",
        canonical_path=str(source),
        source_format="las",
        source_content_sha256=digest,
    )
    candidates = [
        _channel_candidate(channel, source=context, inspection_snapshot_id="test")
        for channel in inspected.channels[1:]
    ]
    assert resolve_physical_channel("GR", candidates, inventory_complete=True).state == (
        PhysicalChannelResolutionState.AMBIGUOUS
    )
    assert (
        resolve_physical_channel(
            candidates[0].mnemonic, candidates, inventory_complete=True, require_representation=True
        ).state
        == PhysicalChannelResolutionState.ABSENT
    )
    for index in (1, 2, 3):
        selected = resolve_physical_channel(
            "GR",
            candidates,
            inventory_complete=True,
            require_representation=True,
            explicit=ExplicitPhysicalChannelSelector(
                mnemonic="GR", physical_identity={"format": "LAS", "curve_index": index}
            ),
        )
        if index < 3:
            assert selected.candidates == (candidates[index - 1],)
            assert selected.resolved_ref == refs[index - 1]
        else:
            assert selected.state == PhysicalChannelResolutionState.ABSENT
    assert (
        resolve_physical_channel(
            "GR", candidates, inventory_complete=True, logical_file_index=0
        ).state
        == PhysicalChannelResolutionState.INVALID_SELECTOR
    )
    source.write_text(source.read_text().replace("1000 40 70", "1000 40 71"))
    with pytest.raises(DatasetValidationError, match="stale"):
        dataset.get_channel(refs[1])


@pytest.mark.parametrize("pass_name", ["Main", "Repeat"])
def test_exact_dlis_tension_arrays(tmp_path: Path, pass_name: str) -> None:
    """Compare each physical frame with direct DLIS extraction before normalization."""
    dlis = pytest.importorskip("dlisio.dlis")
    root = Path(__file__).resolve().parents[1]
    source = root / f"workspace/tutorials/agent_cbl_log_example_from_prompt/CBL_{pass_name}.dlis"
    if not source.is_file():
        pytest.skip("qualified local CBL development asset is absent")
    inventory = LogfileSourceLoader(runtime_root=tmp_path).load(source, "dlis")
    digest = sha256(source.read_bytes()).hexdigest()
    dataset = WellDataset("CBL", provenance={"source_path": str(source), "format": "DLIS"})
    context = SourceContext(
        candidate_id="cbl",
        canonical_path=str(source),
        source_format="dlis",
        source_content_sha256=digest,
        dlis_frames=inventory.dlis_frames,
    )
    candidates = [
        _channel_candidate(channel, source=context, inspection_snapshot_id="test")
        for channel in inventory.channels
        if channel.mnemonic == "TENS"
    ]
    ambiguous = resolve_physical_channel(
        "TENS", candidates, inventory_complete=True, require_representation=True
    )
    assert ambiguous.state == PhysicalChannelResolutionState.AMBIGUOUS
    assert len(ambiguous.candidate_refs) == 2
    invalid = resolve_physical_channel(
        "TENS", candidates, inventory_complete=True, frame_fingerprint="not a fingerprint"
    )
    assert invalid.state == PhysicalChannelResolutionState.INVALID_SELECTOR
    with dlis.load(str(source)) as logical_files:
        count = 0
        for frame in logical_files[0].frames:
            for channel in frame.channels:
                if channel.name != "TENS":
                    continue
                index = frame.channels[0]
                row = next(
                    item for item in inventory.dlis_frames if item.fingerprint == frame.fingerprint
                )
                assert row.index_channel == index.fingerprint
                assert channel.fingerprint in row.channels
                address = DLISChannelAddress(0, channel.fingerprint, frame.fingerprint)
                resolution = resolve_physical_channel(
                    "TENS",
                    candidates,
                    inventory_complete=True,
                    logical_file_index=0,
                    frame_fingerprint=frame.fingerprint,
                )
                assert resolution.resolved_ref == PhysicalChannelRef(str(source), address, digest)
                result = dataset.get_channel(resolution.resolved_ref)
                np.testing.assert_array_equal(result.values, channel.curves())
                np.testing.assert_array_equal(result.depth, index.curves().astype(float) * 0.1)
                assert result.depth_unit == "in"
                assert result.value_unit == channel.units
                count += 1
        assert count == 2
    legacy = load_dlis(source)
    collision = legacy.provenance["legacy_channel_collisions"]["TENS"]
    assert collision["code"] == "LEGACY_MNEMONIC_COLLISION"
    assert len(collision["candidates"]) == 2
    assert collision["selected"][1].startswith("T.FRAME-I.10B-")
    assert len(legacy.get_channel("TENS").depth) == (100815 if pass_name == "Main" else 2661)
