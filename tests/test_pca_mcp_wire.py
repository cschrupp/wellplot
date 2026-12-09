"""Physical binding lifecycle over the registered MCP stdio transport."""

import asyncio
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

import numpy as np

from dlis_synthetic import build as build_dlis
from wellplot.agent.mcp import LocalStdioMcpRuntime
from wellplot.authoring import load_authoring_document
from wellplot.mcp.service import persist_authoring_document
from wellplot.model import WellDataset
from wellplot.model.authoring import AuthoringDocumentSpec
from wellplot.model.channels import LASChannelAddress, PhysicalChannelRef


def test_physical_binding_wire(tmp_path: Path) -> None:
    """The actual tool reports ambiguity and preserves exact selection on edits."""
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
    digest = sha256(source.read_bytes()).hexdigest()
    refs = [asdict(PhysicalChannelRef(str(source), LASChannelAddress(i), digest)) for i in (1, 2)]

    async def run() -> None:
        runtime = LocalStdioMcpRuntime(server_root=tmp_path)
        async with runtime.open_session() as session:
            tools = await session.list_tools()
            schemas = {tool.name: tool.inputSchema for tool in tools.tools}
            for name in ("edit_curve_binding", "edit_raster_binding"):
                assert {"physical_ref", "replacement_channel"} <= schemas[name]["properties"].keys()
            common = {"logfile_path": str(saved), "section_id": "main", "track_id": "track"}

            async def call(**kwargs: object) -> dict:
                result = await session.call_tool("edit_curve_binding", common | kwargs)
                payload = result.model_dump(by_alias=True)
                assert payload["structuredContent"] is not None, payload
                return payload["structuredContent"]

            unique = await call(operation="add", channel="CALI", binding_id="cali")
            assert unique["ok"]
            original = saved.read_bytes()
            ambiguous = await call(operation="add", channel="GR", binding_id="g1")
            assert not ambiguous["ok"] and ambiguous["code"] == "physical_channel_ambiguous"
            assert len(ambiguous["candidates"]) == 2 and saved.read_bytes() == original
            for index, ref in enumerate(refs, 1):
                assert (
                    await call(
                        operation="add", channel="GR", binding_id=f"g{index}", physical_ref=ref
                    )
                )["ok"]
            assert (
                await call(
                    operation="update",
                    binding_id="g1",
                    channel="GR",
                    physical_ref=refs[1],
                    label="selected",
                )
            )["ok"]
            bindings = load_authoring_document(saved).sections[0].tracks[0].bindings
            assert bindings[1].physical_ref.address.curve_index == 2
            assert bindings[1].label == "selected"
            assert (
                await call(operation="update", binding_id="g1", channel="GR", label="new label")
            )["ok"]
            assert (
                load_authoring_document(saved)
                .sections[0]
                .tracks[0]
                .bindings[1]
                .physical_ref.address.curve_index
                == 2
            )
            original = saved.read_bytes()
            rejected = await call(
                operation="update",
                binding_id="g1",
                channel="GR",
                replacement_channel="CALI",
                physical_ref=refs[0],
            )
            assert not rejected["ok"] and saved.read_bytes() == original
            foreign = refs[0] | {"source_id": str(tmp_path / "other.las")}
            rejected = await call(
                operation="add", channel="GR", binding_id="foreign", physical_ref=foreign
            )
            assert not rejected["ok"] and saved.read_bytes() == original
            stale = refs[0] | {"source_sha256": "0" * 64}
            rejected = await call(
                operation="add", channel="GR", binding_id="stale", physical_ref=stale
            )
            assert not rejected["ok"] and saved.read_bytes() == original
            assert (await call(operation="remove", binding_id="g2", channel="GR"))["ok"]

    asyncio.run(run())


def test_raster_binding_wire(tmp_path: Path) -> None:
    """Same-mnemonic DLIS rasters stay separately addressable through the registered raster tool."""
    first = [[1.0, 2.0, 3.0, 4.0], [5.0, 6.0, 7.0, 8.0], [9.0, 10.0, 11.0, 12.0]]
    second = [[v + 100.0 for v in row] for row in first]
    depth = [1000.0, 1001.0, 1002.0]
    source = tmp_path / "synthetic.dlis"
    source.write_bytes(
        build_dlis(
            [
                ("FRAME-A", 0, [("DEPTH", 0, 1, depth), ("VDL", 0, 4, first)]),
                ("FRAME-B", 1, [("DEPTH", 1, 1, depth), ("VDL", 1, 4, second)]),
            ]
        )
    )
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
    saved = tmp_path / "draft.yaml"
    persist_authoring_document(document, logfile_path=saved, root=tmp_path)
    expected = {"A": first, "B": second}

    def bindings() -> list:
        return load_authoring_document(saved).sections[0].tracks[0].bindings

    def selected(binding: object) -> np.ndarray:
        dataset = WellDataset(
            "synthetic", provenance={"source_path": str(source), "format": "DLIS"}
        )
        return np.asarray(dataset.get_channel(binding.physical_ref).values)

    async def run() -> None:
        runtime = LocalStdioMcpRuntime(server_root=tmp_path)
        async with runtime.open_session() as session:
            common = {"logfile_path": str(saved), "section_id": "main", "track_id": "track"}

            async def call(**kwargs: object) -> dict:
                result = await session.call_tool("edit_raster_binding", common | kwargs)
                payload = result.model_dump(by_alias=True)
                if payload[
                    "isError"
                ]:  # a refusal raised by the tool: the draft must still be untouched
                    return {"ok": False, "error": payload["content"][0]["text"]}
                assert payload["structuredContent"] is not None, payload
                return payload["structuredContent"]

            # 1. ambiguous creation: both physical candidates, nothing saved
            original = saved.read_bytes()
            ambiguous = await call(operation="add", channel="VDL", binding_id="v1")
            assert not ambiguous["ok"] and ambiguous["code"] == "physical_channel_ambiguous"
            assert saved.read_bytes() == original
            found = ambiguous["candidates"]
            assert [c["address"]["frame_fingerprint"] for c in found] == [
                "T.FRAME-I.FRAME-A-O.1-C.0",
                "T.FRAME-I.FRAME-B-O.1-C.1",
            ]
            refs = {"A": found[0], "B": found[1]}

            # 2. explicit selection creates both physical representations with distinct binding IDs
            for key, binding_id in (("A", "v1"), ("B", "v2")):
                made = await call(
                    operation="add",
                    channel="VDL",
                    binding_id=binding_id,
                    physical_ref=refs[key],
                    label=f"raster {key}",
                    interpolation="nearest",
                    alpha=0.5,
                )
                assert made["ok"], made
            v1, v2 = bindings()
            assert (v1.binding_id, v2.binding_id) == ("v1", "v2")
            for binding, key in ((v1, "A"), (v2, "B")):
                assert asdict(binding.physical_ref) == refs[key]
                np.testing.assert_array_equal(selected(binding), np.asarray(expected[key]))

            # 3. same-mnemonic replacement keeps the binding identity and unrelated presentation
            before = v1
            replaced = await call(
                operation="update", binding_id="v1", channel="VDL", physical_ref=refs["B"]
            )
            assert replaced["ok"], replaced
            after, other = bindings()
            assert after.binding_id == "v1" and after.channel == "VDL"
            assert (after.label, after.interpolation, after.alpha) == (
                before.label,
                before.interpolation,
                before.alpha,
            )
            assert (
                asdict(after.physical_ref) == refs["B"]
                and after.physical_ref != before.physical_ref
            )
            np.testing.assert_array_equal(selected(after), np.asarray(second))
            assert other == v2
            assert (
                await call(
                    operation="update", binding_id="v1", channel="VDL", physical_ref=refs["A"]
                )
            )["ok"]

            # 4. a presentation-only edit keeps the exact physical reference and its freshness pin
            pinned = bindings()[0].physical_ref
            assert (
                await call(operation="update", binding_id="v1", channel="VDL", label="renamed")
            )["ok"]
            edited = bindings()[0]
            assert edited.label == "renamed" and edited.physical_ref == pinned
            assert edited.physical_ref.source_sha256 == refs["A"]["source_sha256"]
            np.testing.assert_array_equal(selected(edited), np.asarray(first))

            # 5. binding-ID-targeted update and removal touch only the selected presentation
            first_binding, second_binding = bindings()
            assert (
                await call(operation="update", binding_id="v2", channel="VDL", label="second only")
            )["ok"]
            now_first, now_second = bindings()
            assert now_first == first_binding and now_second.label == "second only"
            assert now_second.physical_ref == second_binding.physical_ref
            assert (await call(operation="remove", binding_id="v2", channel="VDL"))["ok"]
            (remaining,) = bindings()
            assert remaining == first_binding
            np.testing.assert_array_equal(selected(remaining), np.asarray(first))
            assert (
                await call(operation="add", channel="VDL", binding_id="v2", physical_ref=refs["B"])
            )["ok"]

            # 6. invalid, conflicting and stale selections leave the saved bytes unchanged
            unchanged = saved.read_bytes()
            invalid = refs["A"] | {
                "address": refs["A"]["address"]
                | {"channel_fingerprint": "T.CHANNEL-I.NOPE-O.1-C.0"}
            }
            conflicting = {"channel": "DEPTH", "physical_ref": refs["A"]}
            foreign = refs["A"] | {"source_id": str(tmp_path / "other.dlis")}
            wrong_pin = refs["A"] | {"source_sha256": "0" * 64}
            for label, extra in (
                ("invalid address", {"channel": "VDL", "physical_ref": invalid}),
                ("channel conflict", conflicting),
                ("foreign source", {"channel": "VDL", "physical_ref": foreign}),
                ("wrong pin", {"channel": "VDL", "physical_ref": wrong_pin}),
            ):
                for operation in ("add", "update"):
                    got = await call(
                        operation=operation,
                        binding_id="v1" if operation == "update" else "bad",
                        **extra,
                    )
                    assert not got["ok"], (label, operation, got)
                    assert saved.read_bytes() == unchanged, (label, operation)
            replacement_conflict = await call(
                operation="update",
                binding_id="v1",
                channel="VDL",
                replacement_channel="DEPTH",
                physical_ref=refs["A"],
            )
            assert not replacement_conflict["ok"] and saved.read_bytes() == unchanged
            # a source changed after the pin is stale: refused, the draft is untouched
            source.write_bytes(source.read_bytes() + b"\0" * 2)
            stale = await call(
                operation="update", binding_id="v1", channel="VDL", physical_ref=refs["B"]
            )
            assert not stale["ok"] and saved.read_bytes() == unchanged

    asyncio.run(run())
