"""Physical binding lifecycle over the registered MCP stdio transport."""

import asyncio
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from wellplot.agent.mcp import LocalStdioMcpRuntime
from wellplot.authoring import load_authoring_document
from wellplot.mcp.service import persist_authoring_document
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
