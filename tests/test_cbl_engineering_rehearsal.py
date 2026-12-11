"""HTTP-only rehearsal of the proposed canonical CBL engineering smoke."""

import asyncio
import json
import tempfile
from dataclasses import replace
from pathlib import Path

import httpx
from scripts import nlp_d4_live_acceptance as d4
from scripts import nlp_d5_live_semantic_qualification as d5
from tests.test_nlp_d5_live_semantic_qualification import (
    PROJECT_CONFIG,
    REPO_ROOT,
    _authorization,
    _paths,
    _ready,
)

from wellplot.agent.results import AuthoringResult
from wellplot.agent.session import AgentSessionConfig
from wellplot.mcp.service import create_logfile_draft


def test_cbl_engineering_notebook_http_rehearsal(tmp_path: Path) -> None:
    """Run real compilation, publication, previews and custody with HTTP mocked."""
    proposal = json.loads(
        (
            REPO_ROOT / "docs/research/WELLPLOT_CBL_CONSTRUCT_ENGINEERING_SMOKE_PROPOSAL.json"
        ).read_text()
    )
    requests = []
    with tempfile.TemporaryDirectory(prefix="cbl-rehearsal-", dir=REPO_ROOT) as directory:
        root = Path(directory)
        scaffold, output = root / "seed.log.yaml", root / "smoke.log.yaml"
        d4.D4CampaignAdapter(REPO_ROOT, root, None, None)._write_cbl_scaffold(scaffold)

        async def respond(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            requests.append(body)
            name = body["response_format"]["json_schema"]["name"]
            if name == "PlannerWirePlan":
                value = {
                    "version": "wellplot.semantic-plan.v2",
                    "summary": "Set well and plot CBL on Main Combo; preserve Repeat.",
                    "report_task": {
                        "goal": "Set well to CBL Engineering Smoke.",
                        "capability_ids": ["report.standard"],
                        "operations": [
                            {
                                "local_ref": "well",
                                "scope_ref": "report",
                                "verb": "SET",
                                "object_kind": "report_field",
                                "target_clue": "well",
                                "field_values": [
                                    {
                                        "field": "metadata",
                                        "state": "SET",
                                        "value": "CBL Engineering Smoke",
                                    }
                                ],
                            }
                        ],
                    },
                    "section_tasks": [
                        {
                            "goal": "Plot CBL on existing Combo track.",
                            "existing_section_hint": "Main Pass",
                            "source_hints": [],
                            "scope_ref": "main_pass",
                            "capability_ids": ["section.log_plot", "track.normal", "binding.curve"],
                            "operations": [
                                {
                                    "local_ref": "cbl",
                                    "scope_ref": "main_pass",
                                    "verb": "CREATE",
                                    "object_kind": "binding",
                                    "semantic_ref": "cbl",
                                    "target_clue": "Combo",
                                    "field_values": [
                                        {"field": "channel", "state": "SET", "value": "CBL"}
                                    ],
                                }
                            ],
                        }
                    ],
                }
            elif name == "ReportSemanticResponse":
                value = {
                    "general_fields": [
                        {"slot_id": "general.well", "value": "CBL Engineering Smoke"}
                    ]
                }
            elif name == "ReconstructSectionAction":
                context = json.loads(body["messages"][1]["content"])
                contract = context["section_work_contract"]
                value = {
                    "action": "reconstruct",
                    "section": {
                        "title": "Main Pass",
                        "source_candidate": contract["source_handle"],
                        "tracks": [
                            {
                                "semantic_id": "combo",
                                "kind": "normal",
                                "title": "Combo",
                                "width_mm": 50,
                                "bindings": [{"semantic_id": "cbl", "channel": "CBL"}],
                            }
                        ],
                    },
                }
            else:
                raise AssertionError(name)
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {"role": "assistant", "content": json.dumps(value)},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
                },
            )

        def factory(observer: object) -> httpx.AsyncClient:
            client = httpx.AsyncClient(
                transport=httpx.MockTransport(respond),
                event_hooks={"request": [observer.on_request], "response": [observer.on_response]},
            )
            client._platform = "Linux"
            return client

        adapter = d5.create_live_adapter(
            repo_root=REPO_ROOT,
            artifact_root=root,
            api_key="synthetic-only",
            project_config=PROJECT_CONFIG,
            base_url="http://mock.invalid/v1",
            model=proposal["runtime"]["model"],
            request_options=proposal["runtime"]["thinking_controls"],
            max_retries_override=0,
            logical_call_ceiling=6,
            mixed_role_observation=True,
            http_client_factory=factory,
        )
        adapter.inner.session = replace(
            adapter.inner.session,
            session=replace(
                adapter.inner.session.session,
                config=AgentSessionConfig(
                    temperature=0.0, planner_temperature=0.0, max_output_tokens=4096
                ),
            ),
        )
        paths = _paths(tmp_path, "cbl-http-rehearsal")
        custody = d5.D5CampaignCustody.prepare(
            paths,
            authorization=_authorization(campaign_id=paths.campaign_id),
            provenance={"mock_http": True},
            readiness=_ready().projection,
            mode="smoke",
            logical_call_ceiling=6,
            physical_attempt_ceiling=6,
        )
        custody.begin_turn("engineering")
        adapter.bind_call_started(custody.record_call_started)
        adapter.bind_call_completed(custody.record_call_completed)
        adapter.observer.callback = custody.record_physical_attempt
        adapter.observer.model_io_callback = custody.record_model_io

        async def execute() -> AuthoringResult:
            try:
                return await adapter.inner.session.run(
                    goal=proposal["stimulus"], output_logfile=output, source_logfile_path=scaffold
                )
            finally:
                await adapter.inner.call_source.backends[0].delegate.client.close()

        result = asyncio.run(execute())
        assert not result.report_facts["success"]
        assert not result.report_facts["changed"]
        assert result.submitted_intent is None
        diagnostics = result.report_facts["compilation"]["diagnostics"]
        assert [item["code"] for item in diagnostics] == ["planner.missing_requested_scope"]
        expected = root / "expected.log.yaml"
        create_logfile_draft(
            str(expected), source_logfile_path=str(scaffold), overwrite=True, root=REPO_ROOT
        )
        assert output.read_bytes() == expected.read_bytes()
        assert all(
            body["response_format"]["json_schema"]["name"] == "PlannerWirePlan" for body in requests
        )
        custody.finish("FAIL", attribution="REQUEST_SCOPE_ADMISSION", rows=[])
        d5.verify_custody_artifacts(paths)
        terminal = json.loads(paths.terminal.read_text())
        assert (
            terminal["logical_generation_calls"]
            == terminal["physical_generation_attempts"]
            == len(requests)
        )
