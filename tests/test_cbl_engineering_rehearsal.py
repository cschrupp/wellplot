"""HTTP-only rehearsal of the proposed canonical CBL engineering smoke."""

import asyncio
import hashlib
import json
import tempfile
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import httpx
import yaml
from scripts import nlp_d4_live_acceptance as d4
from scripts import nlp_d5_live_semantic_qualification as d5
from tests.test_nlp_d5_live_semantic_qualification import (
    PROJECT_CONFIG,
    REPO_ROOT,
    _authorization,
    _paths,
)

from wellplot.agent.direct_notebook import _canonical_document_sha256
from wellplot.agent.results import AuthoringResult
from wellplot.agent.session import AgentSessionConfig
from wellplot.authoring import (
    authoring_document_to_logfile_mapping,
    load_authoring_document,
)
from wellplot.mcp import service as mcp_service


def test_cbl_engineering_notebook_http_rehearsal(tmp_path: Path) -> None:
    """Run real compilation, publication, previews and custody with HTTP mocked."""
    proposal = json.loads(
        (
            REPO_ROOT / "docs/research/WELLPLOT_CBL_CONSTRUCT_ENGINEERING_SMOKE_PROPOSAL.json"
        ).read_text()
    )
    runtime_model = proposal["runtime"]["model"]
    requests = []
    handler_errors = []
    publication_calls = []
    publication_candidates = []
    with tempfile.TemporaryDirectory(prefix="cbl-rehearsal-", dir=REPO_ROOT) as directory:
        root = Path(directory)
        scaffold, output = root / "seed.log.yaml", root / "smoke.log.yaml"
        d4.D4CampaignAdapter(REPO_ROOT, root, None, None)._write_cbl_scaffold(scaffold)

        async def respond(request: httpx.Request) -> httpx.Response:
            try:
                return await make_response(request)
            except Exception as exc:
                handler_errors.append(repr(exc))
                raise

        async def make_response(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            requests.append(body)
            name = body["response_format"]["json_schema"]["name"]
            if name == "PlannerWirePlan":
                value = {
                    "version": "wellplot.semantic-plan.v2",
                    "summary": "Set the well field and plot CBL in Main Pass on Combo.",
                    "report_task": {
                        "goal": "Set the well value to CBL Engineering Smoke.",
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
                            "goal": "Plot CBL on Combo in Main Pass.",
                            "existing_section_hint": "Main Pass",
                            "source_hints": ["CBL_Main.dlis"],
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
            elif name == "AddBindingAction":
                context = json.loads(body["messages"][1]["content"])
                contract = context["section_work_contract"]
                (binding,) = contract["required_bindings"]
                value = {
                    "action": "add_binding",
                    "target": {"handle": contract["target_handle"]},
                    "binding": {
                        "semantic_id": binding["handle"],
                        "channel": "CBL",
                    },
                }
            elif name in {"ReconstructSectionAction", "SectionSpecialistObservation"}:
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
            model=runtime_model,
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
        mock_readiness = d5.D5ReadinessProjection(
            model_catalog=(runtime_model,),
            model_path_basename=f"{runtime_model}.gguf",
            model_path_fingerprint_sha256="a" * 64,
            context_size=proposal["runtime"]["context_tokens"],
            build_info="synthetic rehearsal identity; no endpoint checked",
            total_slots=1,
            chat_template_sha256=d4.sha256_text("synthetic-Qwen4-template"),
            runtime_defaults_sha256="b" * 64,
            thinking_off=True,
            structured_output_contract="json_schema",
        )
        mock_authorization = replace(
            _authorization(campaign_id=paths.campaign_id),
            model=runtime_model,
            sdk_max_retries=0,
            minimum_context_size=proposal["runtime"]["context_tokens"],
            runtime_defaults_sha256=mock_readiness.runtime_defaults_sha256,
            endpoint_identity=mock_readiness.as_dict(),
        )
        custody = d5.D5CampaignCustody.prepare(
            paths,
            authorization=mock_authorization,
            provenance={"mock_http": True, "mock_readiness": True},
            readiness=mock_readiness,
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
                original_publish = mcp_service.persist_authoring_document

                def counted_publish(document: object, *args: object, **kwargs: object) -> object:
                    publication_calls.append(True)
                    publication_candidates.append(document)
                    return original_publish(document, *args, **kwargs)

                with patch.object(
                    mcp_service, "persist_authoring_document", side_effect=counted_publish
                ):
                    return await adapter.inner.session.run(
                        goal=proposal["stimulus"],
                        output_logfile=output,
                        source_logfile_path=scaffold,
                    )
            finally:
                await adapter.inner.call_source.backends[0].delegate.client.close()

        result = asyncio.run(execute())
        assert result.report_facts["success"], json.dumps(
            {
                "schemas": [item["response_format"]["json_schema"]["name"] for item in requests],
                "handler_errors": handler_errors,
                "result": result.report_facts,
            },
            indent=2,
        )
        assert result.report_preview_png and result.section_preview_png
        assert result.report_facts["host_stage_evidence"]["render"] == "PASS"
        assert result.report_facts["host_stage_evidence"]["persistence"] == "PASS"
        assert result.report_facts["host_stage_evidence"]["reload"] == "PASS"
        assert publication_calls == [True]
        saved_mapping = yaml.safe_load(output.read_text())
        saved_document = load_authoring_document(output)
        seed_document = load_authoring_document(scaffold)
        (private_candidate,) = publication_candidates
        assert (
            _canonical_document_sha256(private_candidate)
            == result.report_facts["private_candidate_sha256"]
        )
        expected_saved_mapping = authoring_document_to_logfile_mapping(private_candidate)
        assert saved_mapping == expected_saved_mapping
        assert result.draft_text == output.read_text()
        saved_sections = saved_mapping["document"]["layout"]["log_sections"]
        seed_projection = authoring_document_to_logfile_mapping(seed_document)
        seed_sections = seed_projection["document"]["layout"]["log_sections"]
        assert saved_sections[1] == seed_sections[1]
        assert any(
            item.slot_id == "general.well" and item.value.value == "CBL Engineering Smoke"
            for item in saved_document.header.general_fields
        )
        main_tracks = saved_sections[0]["tracks"]
        combo = next(track for track in main_tracks if track["title"] == "Combo")
        seed_combo = next(
            track for track in seed_sections[0]["tracks"] if track["title"] == "Combo"
        )
        assert combo == seed_combo
        saved_combo = next(
            track for track in saved_document.sections[0].tracks if track.title == "Combo"
        )
        assert [binding.channel for binding in saved_combo.bindings].count("CBL") == 1
        (saved_cbl,) = [
            binding
            for binding in saved_document.sections[0].tracks[0].bindings
            if binding.channel == "CBL"
        ]
        physical_ref = saved_cbl.physical_ref
        assert physical_ref is not None
        assert Path(physical_ref.source_id).name == "CBL_Main.dlis"
        assert physical_ref.source_sha256 == proposal["source"]["sha256"]
        assert (
            physical_ref.address.channel_fingerprint
            == proposal["source"]["physical_channel"]["object_fingerprint"]
        )
        assert (
            physical_ref.address.logical_file_index
            == proposal["source"]["physical_channel"]["logical_file_index"]
        )
        assert physical_ref.address.frame_fingerprint == "T.FRAME-I.60B-O.62-C.0"
        assert len(requests) == 3
        schemas = [item["response_format"]["json_schema"]["name"] for item in requests]
        assert schemas == ["PlannerWirePlan", "ReportSemanticResponse", "AddBindingAction"]
        planner_prompt = requests[0]["messages"][1]["content"]
        compiled_context = json.loads(
            planner_prompt.split("COMPILED REQUEST FACTS (authoritative):\n", 1)[1]
        )
        compiled_facts = compiled_context["facts"]
        assert any(
            fact["planner_task"] == "report_task"
            and fact["owner_ref"] == "well"
            and fact["field"] == "metadata"
            and fact["value"] == "CBL Engineering Smoke"
            for fact in compiled_facts
        )
        assert any(
            fact["planner_task"] == "section_tasks"
            and fact["owner_kind"] == "section"
            and fact["owner_ref"] == "Main Pass"
            for fact in compiled_facts
        )
        assert any(
            fact["planner_task"] == "section_tasks"
            and fact["owner_kind"] == "track"
            and fact["owner_ref"] == "Combo"
            for fact in compiled_facts
        )
        assert "both report_task and the matching section_tasks" in compiled_context["guidance"]
        assert all(item["model"] == proposal["runtime"]["model"] for item in requests)
        assert all(item["temperature"] == 0 for item in requests)
        assert all(item["max_completion_tokens"] == 4096 for item in requests)
        assert all(
            item["chat_template_kwargs"] == {"enable_thinking": False}
            and item["reasoning_effort"] == "off"
            for item in requests
        )
        roles = [call["role"] for call in custody.ledger.calls]
        assert roles == ["planner", "report_worker", "section_worker"]
        assert all(call["physical_attempt_count"] == 1 for call in custody.ledger.calls)
        model_io_rows = [
            json.loads(line) for line in paths.model_io.read_text().splitlines() if line.strip()
        ]
        request_rows = [row for row in model_io_rows if row.get("event") == "physical_request"]
        response_rows = [row for row in model_io_rows if row.get("event") == "physical_response"]
        assert len(request_rows) == len(response_rows) == 3
        assert [row["role"] for row in request_rows] == roles
        assert [row["role"] for row in response_rows] == roles
        assert all(row["http_status"] == 200 for row in response_rows)
        for request_row in request_rows:
            captured = json.loads(request_row["request_body"])
            assert (
                captured["response_format"]["json_schema"]["name"]
                == schemas[request_row["logical_call_index"] - 1]
            )
        turn_record = {
            "turn_id": "engineering",
            "outcome": "PASS",
            "stimulus_sha256": hashlib.sha256(proposal["stimulus"].encode()).hexdigest(),
            "logical_calls_by_role": {role: roles.count(role) for role in sorted(set(roles))},
            "publication_count": len(publication_calls),
            "readback": "PASS",
            "rendering": "PASS",
            "preservation": "PASS",
        }
        custody.append_turn(turn_record)
        custody.finish(
            "PASS",
            attribution="PROVIDER_FREE_ENGINEERING_REHEARSAL",
            rows=[turn_record],
        )
        d5.verify_custody_artifacts(paths)
        terminal = json.loads(paths.terminal.read_text())
        assert (
            terminal["logical_generation_calls"]
            == terminal["physical_generation_attempts"]
            == len(requests)
        )
        assert terminal["completed_turns"] == 1
        assert terminal["decision"] == "PASS"
        assert terminal["model_io_sha256"]
        assert json.loads(paths.state.read_text())["model"] == runtime_model
