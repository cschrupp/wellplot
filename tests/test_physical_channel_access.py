"""Source-level qualification of exact sample and native index access."""

from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from shutil import copyfile

import numpy as np
import pytest
import yaml

from wellplot.agent.code_mode.enrichment import SourceContext, _channel_candidate
from wellplot.agent.code_mode.source_loader import LogfileSourceLoader
from wellplot.authoring import (
    authoring_document_from_mapping,
    authoring_document_to_logfile_mapping,
    authoring_document_to_mapping,
    load_authoring_document,
)
from wellplot.authoring_context import (
    AuthoringChannelInventory,
    ExplicitPhysicalChannelSelector,
    PhysicalChannelResolutionState,
    resolve_physical_channel,
)
from wellplot.authoring_executor import execute_authoring_plan
from wellplot.authoring_reconciler import reconcile_authoring
from wellplot.authoring_service import AuthoringService
from wellplot.capabilities.bindings import CurveBindingArgs, compile_binding_curve
from wellplot.errors import DatasetValidationError, TemplateValidationError
from wellplot.io import dlis as dlis_reader
from wellplot.io.dlis import load_dlis
from wellplot.io.las import load_las
from wellplot.logfile import build_documents_for_logfile, logfile_from_mapping
from wellplot.mcp.service import (
    PhysicalChannelSelectionError,
    _find_raster_binding_index,
    bind_curve,
    bind_raster,
    persist_authoring_document,
    update_curve_binding,
    update_raster_binding,
)
from wellplot.model import WellDataset
from wellplot.model.authoring import AuthoringDocumentSpec
from wellplot.model.channels import DLISChannelAddress, LASChannelAddress, PhysicalChannelRef
from wellplot.model.intent import AuthoringDocumentIntent
from wellplot.renderers.matplotlib import MatplotlibRenderer
from wellplot.renderers.plotly import PlotlyRenderer


def test_raster_lookup_requires_identity_for_duplicate_mnemonics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Same-name raster presentations cannot silently select the first instance."""
    from wellplot.mcp import service

    monkeypatch.setattr(service, "_binding_target_section_id", lambda spec, binding: "main")
    items = [
        {"id": "first", "kind": "raster", "track_id": "track", "channel": "VDL"},
        {"id": "second", "kind": "raster", "track_id": "track", "channel": "VDL"},
    ]
    with pytest.raises(TemplateValidationError, match="Multiple raster bindings"):
        _find_raster_binding_index(
            items, spec=None, section_id="main", track_id="track", channel="VDL"
        )
    assert (
        _find_raster_binding_index(
            items,
            spec=None,
            section_id="main",
            track_id="track",
            channel="VDL",
            binding_id="second",
        )
        == 1
    )


def test_mcp_raster_replacement_preserves_presentation(tmp_path: Path) -> None:
    """Replacement preserves the raster presentation and binding identity."""
    source = (
        Path(__file__).resolve().parents[1]
        / "workspace/tutorials/agent_cbl_log_example_from_prompt/CBL_Repeat.dlis"
    )
    if not source.is_file():
        pytest.skip("qualified local source unavailable")
    local_source = tmp_path / "repeat.dlis"
    copyfile(source, local_source)
    source = local_source
    document = AuthoringDocumentSpec.model_validate(
        {
            "name": "test",
            "sections": [
                {
                    "id": "main",
                    "title": "Main",
                    "data_source": {"source_path": str(source), "source_format": "dlis"},
                    "tracks": [{"id": "track", "kind": "array", "title": "Main", "width_mm": 30}],
                }
            ],
        }
    )
    saved = tmp_path / "raster.yaml"
    persist_authoring_document(document, logfile_path=saved, root=tmp_path)
    bind_raster(
        str(saved),
        section_id="main",
        track_id="track",
        channel="VDL",
        binding_id="raster-1",
        label="My raster",
        root=tmp_path,
    )
    before = load_authoring_document(saved).sections[0].tracks[0].bindings[0]
    update_raster_binding(
        str(saved),
        section_id="main",
        track_id="track",
        channel="VDL",
        binding_id="raster-1",
        replacement_channel="WF1",
        patch={},
        root=tmp_path,
    )
    after = load_authoring_document(saved).sections[0].tracks[0].bindings[0]
    assert after.binding_id == before.binding_id and after.label == before.label
    assert after.style == before.style and after.channel == "WF1"
    assert after.physical_ref != before.physical_ref
    update_raster_binding(
        str(saved),
        section_id="main",
        track_id="track",
        channel="WF1",
        binding_id="raster-1",
        patch={"label": "Updated"},
        root=tmp_path,
    )
    edited = load_authoring_document(saved).sections[0].tracks[0].bindings[0]
    assert edited.physical_ref == after.physical_ref
    unchanged = saved.read_bytes()
    with pytest.raises(PhysicalChannelSelectionError):
        update_raster_binding(
            str(saved),
            section_id="main",
            track_id="track",
            channel="WF1",
            binding_id="raster-1",
            replacement_channel="VDL",
            physical_ref=asdict(after.physical_ref),
            patch={},
            root=tmp_path,
        )
    assert saved.read_bytes() == unchanged


def test_mcp_create_requires_exact_physical_selection(tmp_path: Path) -> None:
    """Public binding creation preserves the selected LAS column and fails closed."""
    source = tmp_path / "source.las"
    source.write_text(
        "~Version\nVERS. 2.0 :\nWRAP. NO :\n"
        "~Well\nSTRT.FT 1000 :\nSTOP.FT 1001 :\nSTEP.FT 1 :\nNULL. -999.25 :\n"
        "~Curve\nDEPT.FT :\nGR.GAPI :\nGR.GAPI :\nCALI.IN :\n"
        "~Ascii\n1000 20 50 8\n1001 30 60 9\n"
    )
    document = AuthoringDocumentSpec.model_validate(
        {
            "name": "test",
            "sections": [
                {
                    "id": "main",
                    "title": "Main",
                    "data_source": {"source_path": str(source), "source_format": "las"},
                    "tracks": [{"id": "track", "kind": "normal", "title": "Main", "width_mm": 30}],
                }
            ],
        }
    )
    saved = tmp_path / "draft.yaml"
    persist_authoring_document(document, logfile_path=saved, root=tmp_path)
    bind_curve(str(saved), section_id="main", track_id="track", channel="CALI", root=tmp_path)
    bindings = load_authoring_document(saved).sections[0].tracks[0].bindings
    assert bindings[0].physical_ref.address == LASChannelAddress(3)
    before = saved.read_bytes()
    with pytest.raises(PhysicalChannelSelectionError) as ambiguous:
        bind_curve(str(saved), section_id="main", track_id="track", channel="GR", root=tmp_path)
    assert ambiguous.value.state == "AMBIGUOUS"
    assert len(ambiguous.value.candidates) == 2
    assert saved.read_bytes() == before
    digest = sha256(source.read_bytes()).hexdigest()
    for column in (1, 2):
        ref = asdict(PhysicalChannelRef(str(source), LASChannelAddress(column), digest))
        bind_curve(
            str(saved),
            section_id="main",
            track_id="track",
            channel="GR",
            binding_id=f"gr-{column}",
            physical_ref=ref,
            root=tmp_path,
        )
    bindings = load_authoring_document(saved).sections[0].tracks[0].bindings
    assert [item.physical_ref.address.curve_index for item in bindings] == [3, 1, 2]
    replacement = asdict(PhysicalChannelRef(str(source), LASChannelAddress(2), digest))
    update_curve_binding(
        str(saved),
        section_id="main",
        track_id="track",
        channel="GR",
        binding_id="gr-1",
        physical_ref=replacement,
        patch={"label": "Selected GR"},
        root=tmp_path,
    )
    bindings = load_authoring_document(saved).sections[0].tracks[0].bindings
    assert bindings[1].binding_id == "gr-1"
    assert bindings[1].physical_ref.address == LASChannelAddress(2)
    assert bindings[1].label == "Selected GR"
    update_curve_binding(
        str(saved),
        section_id="main",
        track_id="track",
        channel="GR",
        binding_id="gr-1",
        patch={"label": "Presentation only"},
        root=tmp_path,
    )
    bindings = load_authoring_document(saved).sections[0].tracks[0].bindings
    assert bindings[1].physical_ref.address == LASChannelAddress(2)
    unchanged = saved.read_bytes()
    with pytest.raises(PhysicalChannelSelectionError):
        update_curve_binding(
            str(saved),
            section_id="main",
            track_id="track",
            channel="GR",
            binding_id="gr-1",
            replacement_channel="GR",
            patch={},
            root=tmp_path,
        )
    assert saved.read_bytes() == unchanged
    before = saved.read_bytes()
    ref = asdict(PhysicalChannelRef(str(source), LASChannelAddress(1), digest))
    with pytest.raises(PhysicalChannelSelectionError):
        bind_curve(
            str(saved),
            section_id="main",
            track_id="track",
            channel="CALI",
            binding_id="wrong",
            physical_ref=ref,
            root=tmp_path,
        )
    source.write_text(source.read_text().replace("1001 30 60 9", "1001 30 61 9"))
    with pytest.raises(PhysicalChannelSelectionError):
        bind_curve(
            str(saved),
            section_id="main",
            track_id="track",
            channel="GR",
            binding_id="stale",
            physical_ref=ref,
            root=tmp_path,
        )
    assert saved.read_bytes() == before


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
    opened = []
    open_dlis = dlis_reader._open_dlis

    def counted_open(path: Path) -> object:
        opened.append(path)
        return open_dlis(path)

    def counted(self: object, *, strict: bool = True) -> np.ndarray:
        calls.append(1)
        return decode(self, strict=strict)

    monkeypatch.setattr(type(frame), "curves", counted)
    monkeypatch.setattr(dlis_reader, "_open_dlis", counted_open)
    ref = PhysicalChannelRef(str(source), address, sha256(source.read_bytes()).hexdigest())
    dataset = WellDataset("cache", provenance={"source_path": str(source), "format": "DLIS"})
    first = dataset.get_channel(ref)
    original = first.values.copy()
    depth = first.depth.copy()
    first.values[:] = 0
    first.depth[:] = 0
    second = dataset.get_channel(ref)
    np.testing.assert_array_equal(second.values, original)
    np.testing.assert_array_equal(second.depth, depth)
    assert calls == [1]
    assert opened == [source]
    with source.open("ab") as stream:
        stream.write(b"changed")
    with pytest.raises(DatasetValidationError, match="stale"):
        dataset.get_channel(ref)
    assert not dataset._exact_frame_cache
    assert not dataset._exact_dlis_channels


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
    conflicting = resolve_physical_channel(
        "OTHER",
        candidates,
        inventory_complete=True,
        require_representation=True,
        explicit=ExplicitPhysicalChannelSelector(
            mnemonic="GR", physical_identity={"format": "LAS", "curve_index": 1}
        ),
    )
    assert conflicting.state == PhysicalChannelResolutionState.INVALID_SELECTOR
    assert conflicting.resolved_ref is None
    assert (
        resolve_physical_channel(
            "GR", candidates, inventory_complete=True, logical_file_index=0
        ).state
        == PhysicalChannelResolutionState.INVALID_SELECTOR
    )
    document = AuthoringDocumentSpec.model_validate(
        {
            "name": "LAS pin",
            "sections": [
                {
                    "id": "main",
                    "title": "Main",
                    "data_source": {"source_path": str(source), "source_format": "las"},
                    "tracks": [
                        {
                            "id": "main",
                            "kind": "normal",
                            "title": "Main",
                            "width_mm": 30,
                            "bindings": [
                                {
                                    "kind": "curve",
                                    "binding_id": "actual-gr",
                                    "channel": "GR",
                                    "physical_ref": refs[1],
                                }
                            ],
                        }
                    ],
                }
            ],
        }
    )
    saved = tmp_path / "las.log.yaml"
    persist_authoring_document(document, logfile_path=saved, root=tmp_path)
    original = saved.read_bytes()
    source.write_text(source.read_text().replace("1000 40 70", "1000 40 71"))
    with pytest.raises(DatasetValidationError, match="stale"):
        dataset.get_channel(refs[1])
    with pytest.raises(DatasetValidationError, match="stale"):
        persist_authoring_document(document, logfile_path=saved, root=tmp_path)
    assert saved.read_bytes() == original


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
    bindings = [
        {
            "kind": "curve",
            "binding_id": f"tens-{number}",
            "label": f"TENS {number}",
            "channel": "TENS",
            "physical_ref": ref,
        }
        for number, ref in enumerate(ambiguous.candidate_refs)
    ]
    authoring = AuthoringDocumentSpec.model_validate(
        {
            "name": "tension",
            "sections": [
                {
                    "id": "main",
                    "title": "Tension",
                    "data_source": {"source_path": str(source), "source_format": "dlis"},
                    "tracks": [
                        {
                            "id": "curves",
                            "kind": "normal",
                            "title": "Tension",
                            "width_mm": 60,
                            "bindings": bindings,
                        }
                    ],
                }
            ],
        }
    )
    raw = yaml.safe_load(yaml.safe_dump(authoring_document_to_mapping(authoring)))
    assert raw["version"] == 2
    reloaded = authoring_document_from_mapping(raw)
    assert reloaded == authoring
    with pytest.raises(TemplateValidationError, match="require a version 2 envelope"):
        authoring_document_from_mapping(raw["document"])
    seed = authoring.model_copy(deep=True)
    seed.sections[0].tracks[0].bindings.clear()
    without_selector = CurveBindingArgs(
        section_id="main", track_id="curves", channel="TENS", id_hint="new-tension"
    )
    channels = {
        "main": AuthoringChannelInventory(
            channels=tuple(candidates), complete=True, source_revision=digest
        )
    }
    blocked = reconcile_authoring(
        compile_binding_curve(without_selector), existing=seed, available_channels=channels
    )
    assert any(issue.code == "channel_ambiguous" for issue in blocked.issues)
    issue = next(issue for issue in blocked.issues if issue.code == "channel_ambiguous")
    assert set(issue.candidate_refs) == set(ambiguous.candidate_refs)
    assert "candidate_refs" not in issue.model_dump(mode="json")
    selected = without_selector.model_copy(update={"physical_ref": ambiguous.candidate_refs[1]})
    admitted = reconcile_authoring(
        compile_binding_curve(selected), existing=seed, available_channels=channels
    )
    assert not admitted.issues
    (operation,) = admitted.operations
    assert operation.payload["object"]["physical_ref"] == asdict(ambiguous.candidate_refs[1])
    service = AuthoringService(seed)
    execute_authoring_plan(service, admitted)
    (created,) = service.document.sections[0].tracks[0].bindings
    assert created.physical_ref == ambiguous.candidate_refs[1]
    if pass_name == "Repeat":
        output = tmp_path / "tension.log.yaml"
        persist_authoring_document(
            reloaded, logfile_path=output, root=Path("/"), validation_level="data"
        )
        persisted = load_authoring_document(output)
        assert [
            binding.physical_ref for binding in persisted.sections[0].tracks[0].bindings
        ] == list(ambiguous.candidate_refs)
        persisted_track = persisted.sections[0].tracks[0]
        edit = CurveBindingArgs(
            operation="update",
            section_id="main",
            track_id="curves",
            binding_id=persisted_track.bindings[1].binding_id,
            label="Revised tension presentation",
        )
        plan = reconcile_authoring(
            compile_binding_curve(edit), existing=persisted, available_channels=channels
        )
        assert plan.ready
        (presentation,) = plan.operations
        assert presentation.payload == {"patch": {"label": edit.label}}
        old = persisted.model_copy(deep=True)
        old_track = old.sections[0].tracks[0]
        for binding in old_track.bindings:
            binding.physical_ref = None
        assert authoring_document_to_mapping(old)["version"] == 1
        migration = AuthoringDocumentIntent.model_validate(
            {
                "curve_bindings": [
                    {
                        "kind": "curve",
                        "section_id": "main",
                        "track_id": "curves",
                        "binding_id": old_track.bindings[1].binding_id,
                        "physical_ref": asdict(ambiguous.candidate_refs[1]),
                    }
                ]
            }
        )
        migration_plan = reconcile_authoring(migration, existing=old, available_channels=channels)
        assert migration_plan.ready
        migration_service = AuthoringService(old)
        execute_authoring_plan(migration_service, migration_plan)
        migrated = migration_service.document
        migrated_raw = authoring_document_to_mapping(migrated)
        assert migrated_raw["version"] == 2
        first, second = migrated_raw["document"]["sections"][0]["tracks"][0]["bindings"]
        assert first["legacy_mnemonic"] is True
        assert second["physical_ref"] == asdict(ambiguous.candidate_refs[1])
        assert authoring_document_from_mapping(migrated_raw) == migrated
        first.pop("legacy_mnemonic")
        with pytest.raises(TemplateValidationError, match="require one address mode"):
            authoring_document_from_mapping(migrated_raw)
    raw["version"] = 1
    with pytest.raises(TemplateValidationError, match="require version 2"):
        authoring_document_from_mapping(raw)
    spec = logfile_from_mapping(authoring_document_to_logfile_mapping(reloaded))
    (document,) = build_documents_for_logfile(spec, legacy, source_path=source)
    assert document.tracks[0].elements[0].physical_ref == ambiguous.candidate_refs[0]
    assert document.tracks[0].elements[1].physical_ref == ambiguous.candidate_refs[1]
    renderer = MatplotlibRenderer()
    track = document.tracks[0]
    for element, ref in zip(track.elements, ambiguous.candidate_refs, strict=True):
        expected = dataset.get_channel(ref)
        data = renderer._curve_plot_data(
            track, element, document, legacy, independent_curve_scales=False
        )
        np.testing.assert_array_equal(data.plot_values, expected.masked_values())
        np.testing.assert_array_equal(data.depth, expected.depth_in(document.depth_axis.unit))
    output = tmp_path / "tension.pdf"
    top = max(
        float(dataset.get_channel(ref).depth_in(document.depth_axis.unit).min())
        for ref in ambiguous.candidate_refs
    )
    bounded = replace(document, depth_range=(top, top + 5.0))
    renderer.render(bounded, legacy, output_path=output)
    assert output.read_bytes().startswith(b"%PDF")
    pytest.importorskip("plotly")
    figure = PlotlyRenderer().render(bounded, legacy).artifact
    for trace, ref in zip(figure.data, ambiguous.candidate_refs, strict=True):
        expected = dataset.get_channel(ref)
        valid = np.isfinite(expected.masked_values())
        np.testing.assert_array_equal(trace.x, expected.masked_values())
        np.testing.assert_array_equal(
            trace.y, np.where(valid, expected.depth_in(document.depth_axis.unit), np.nan)
        )
    if pass_name == "Repeat":
        projections = {}
        for mnemonic in ("CBL", "VDL"):
            inspected = [
                _channel_candidate(channel, source=context, inspection_snapshot_id="test")
                for channel in inventory.channels
                if channel.mnemonic == mnemonic
            ]
            selected = resolve_physical_channel(
                mnemonic, inspected, inventory_complete=True, require_representation=True
            )
            assert selected.resolved_ref is not None
            projections[mnemonic] = asdict(selected.resolved_ref)
        secondary = authoring.model_dump(mode="json")
        tracks = secondary["sections"][0]["tracks"]
        tracks[0]["fills"] = [
            {
                "kind": "between_instances",
                "fill_id": "tension-comparison",
                "binding_id": "tens-0",
                "other_binding_id": "tens-1",
                "color": "blue",
            }
        ]
        tracks[0]["bindings"].extend(
            {
                "kind": "curve",
                "binding_id": f"cbl-{number}",
                "channel": "CBL",
                "physical_ref": projections["CBL"],
                "scale": {"kind": "linear", "minimum": 0, "maximum": maximum},
            }
            for number, maximum in enumerate((100, 10))
        )
        tracks.append(
            {
                "kind": "array",
                "id": "vdl",
                "title": "VDL",
                "width_mm": 35,
                "bindings": [
                    {
                        "kind": "raster",
                        "binding_id": "vdl",
                        "channel": "VDL",
                        "physical_ref": projections["VDL"],
                        "normalization": "none",
                    }
                ],
            }
        )
        with_secondary = AuthoringDocumentSpec.model_validate(secondary)
        secondary_spec = logfile_from_mapping(authoring_document_to_logfile_mapping(with_secondary))
        (renderable,) = build_documents_for_logfile(secondary_spec, legacy, source_path=source)
        bounded_secondary = replace(renderable, depth_range=bounded.depth_range)
        output = tmp_path / "secondary.pdf"
        renderer.render(bounded_secondary, legacy, output_path=output)
        assert output.read_bytes().startswith(b"%PDF")
        curve_track, array_track = bounded_secondary.tracks
        cbl_a, cbl_b = curve_track.elements[-2:]
        assert cbl_a.physical_ref == cbl_b.physical_ref
        assert cbl_a.id != cbl_b.id
        assert cbl_a.scale != cbl_b.scale
        (raster,) = array_track.elements
        exact_vdl = dataset.get_channel(raster.physical_ref)
        secondary_figure = PlotlyRenderer().render(bounded_secondary, legacy).artifact
        heatmap = secondary_figure.data[-1]
        np.testing.assert_array_equal(heatmap.z, exact_vdl.values)
        np.testing.assert_array_equal(heatmap.x, exact_vdl.sample_axis)
        np.testing.assert_array_equal(
            heatmap.y, exact_vdl.depth_in(bounded_secondary.depth_axis.unit)
        )
