"""HTTP-mocked rehearsal of the canonical CBL notebook-smoke launcher path."""

from __future__ import annotations

import asyncio
import hashlib
import json
import subprocess
from dataclasses import asdict, replace
from pathlib import Path

import httpx
import pytest
from scripts import nlp_d5_live_semantic_qualification as d5
from tests.test_nlp_d5_live_semantic_qualification import (
    PROJECT_CONFIG,
    REPO_ROOT,
    _authorization,
)

from wellplot.agent.session import AgentSessionConfig
from wellplot.authoring import authoring_document_to_logfile_mapping, load_authoring_document


def _proposal() -> dict[str, object]:
    """Load the frozen smoke stimulus without changing its authority status."""
    return json.loads((REPO_ROOT / d5.CBL_NOTEBOOK_SMOKE_PROPOSAL_PATH).read_text())


def _smoke_004_responses() -> dict[str, str]:
    """Load exact assistant content retained from the terminal Smoke 004 archive."""
    fixture = json.loads(
        (REPO_ROOT / "tests/fixtures/cbl_engineering_smoke_004_responses.json").read_text(
            encoding="utf-8"
        )
    )
    responses = {role: value["content"] for role, value in fixture["responses"].items()}
    for role, value in fixture["responses"].items():
        assert hashlib.sha256(responses[role].encode("utf-8")).hexdigest() == value["sha256"]
    return responses


def _build_smoke_context(
    proposal: dict[str, object], artifact_root: Path
) -> tuple[d5.D5Authorization, dict[str, object]]:
    """Create a provider-free copy of the explicit Smoke 004 proposal."""
    runtime = proposal["runtime"]
    runtime_fixture = json.loads(
        (REPO_ROOT / "tests/fixtures/cbl_runtime_defaults_diagnostic.json").read_text(
            encoding="utf-8"
        )
    )
    model_path = "/srv/models/Qwen4-35B-A3B-UD-Q4_K_XL.gguf"
    chat_template = "synthetic-Qwen4-template"
    props = {
        "model_path": model_path,
        "default_generation_settings": runtime_fixture["raw_default_generation_settings"],
        "build_info": runtime["service_build_reference"],
        "total_slots": 1,
        "chat_template": chat_template,
        "gguf_byte_identity": "NOT_AVAILABLE",
    }
    runtime_defaults_sha256 = str(runtime["runtime_defaults_sha256"])
    endpoint_identity = {
        "model_catalog": [runtime["model"]],
        "model_path_basename": "Qwen4-35B-A3B-UD-Q4_K_XL.gguf",
        "model_path_fingerprint_sha256": hashlib.sha256(model_path.encode("utf-8")).hexdigest(),
        "context_size": 65536,
        "build_info": runtime["service_build_reference"],
        "total_slots": 1,
        "chat_template_sha256": hashlib.sha256(chat_template.encode("utf-8")).hexdigest(),
        "runtime_defaults_sha256": runtime_defaults_sha256,
        "structured_output_contract": "json_schema",
        "gguf_byte_identity": "NOT_AVAILABLE",
    }
    authorization = replace(
        _authorization(
            campaign_id=str(proposal["namespace"]),
            artifact_root=str(artifact_root),
        ),
        authorization_id=str(proposal["authority_id"]),
        provider=str(runtime["provider"]),
        model=str(runtime["model"]),
        thinking_control_options=dict(runtime["thinking_controls"]),
        thinking_control_options_sha256=d5._sha256_json(runtime["thinking_controls"]),
        sdk_max_retries=0,
        minimum_context_size=int(runtime["context_tokens"]),
        runtime_defaults_sha256=runtime_defaults_sha256,
        endpoint_identity=endpoint_identity,
        notebook_smoke_mode=d5.CBL_NOTEBOOK_SMOKE_MODE,
        notebook_smoke_proposal_sha256=d5._sha256_file(
            REPO_ROOT / d5.CBL_NOTEBOOK_SMOKE_PROPOSAL_PATH
        ),
        notebook_smoke_harness_sha256=d5._notebook_smoke_harness_sha256(REPO_ROOT),
        notebook_smoke_worktree_porcelain_sha256=hashlib.sha256(
            d5._git_porcelain_raw(REPO_ROOT).encode("utf-8")
        ).hexdigest(),
        notebook_smoke_logical_call_ceiling=6,
        notebook_smoke_physical_attempt_ceiling=6,
        notebook_smoke_role_call_limits=dict(d5.CBL_NOTEBOOK_SMOKE_ROLE_LIMITS),
    )
    return authorization, props


def _mock_generation_transport(
    *,
    proposal: dict[str, object],
    captured_planner_response: str,
    requests: list[dict[str, object]],
    handler_errors: list[str],
    reject_planner: bool = False,
    captured_responses: dict[str, str] | None = None,
    correct_section_binding_identity: bool = False,
) -> object:
    """Build only the provider HTTP transport; all notebook work stays real."""

    async def respond(request: httpx.Request) -> httpx.Response:
        try:
            body = json.loads(request.content)
            requests.append(body)
            schema = body["response_format"]["json_schema"]["name"]
            content: str | None = None
            if schema == "PlannerWirePlan":
                if captured_responses is not None and not reject_planner:
                    content = captured_responses["planner"]
                else:
                    value = (
                        {"invalid": "planner"}
                        if reject_planner
                        else json.loads(captured_planner_response)
                    )
            elif schema == "ReportSemanticResponse":
                if captured_responses is not None:
                    content = captured_responses["report_worker"]
                else:
                    value = {
                        "general_fields": [
                            {"slot_id": "general.well", "value": "CBL Engineering Smoke"}
                        ]
                    }
            elif schema == "AddBindingAction":
                context = json.loads(body["messages"][1]["content"])
                contract = context["section_work_contract"]
                (binding,) = contract["required_bindings"]
                if captured_responses is not None:
                    content = captured_responses["section_worker"]
                    if correct_section_binding_identity:
                        old = '"semantic_id":"source-1.CBL"'
                        new = f'"semantic_id":{json.dumps(binding["handle"])}'
                        if content.count(old) != 1:
                            raise AssertionError("captured section response identity changed")
                        content = content.replace(old, new, 1)
                else:
                    value = {
                        "action": "add_binding",
                        "target": {"handle": contract["target_handle"]},
                        "binding": {"semantic_id": binding["handle"], "channel": "CBL"},
                    }
            elif schema in {"ReconstructSectionAction", "SectionSpecialistObservation"}:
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
                raise AssertionError(f"unexpected schema: {schema}")
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": content if content is not None else json.dumps(value),
                            },
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 100,
                        "completion_tokens": 20,
                        "total_tokens": 120,
                    },
                },
            )
        except Exception as error:
            handler_errors.append(repr(error))
            raise

    def factory(observer: object) -> httpx.AsyncClient:
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(respond),
            event_hooks={"request": [observer.on_request], "response": [observer.on_response]},
        )
        client._platform = "Linux"
        return client

    return factory


def _run_notebook_smoke(
    *,
    tmp_path: Path,
    reject_planner: bool = False,
    readiness_failure: bool = False,
    static_failure: bool = False,
    consumed_namespace: bool = False,
    captured_responses: dict[str, str] | None = None,
    correct_section_binding_identity: bool = False,
) -> tuple[dict[str, object], d5.EvidencePaths, list[dict[str, object]], list[bool]]:
    proposal = _proposal()
    planner_response = (
        (REPO_ROOT / "tests/fixtures/cbl_engineering_smoke_002_planner_response.json")
        .read_text(encoding="utf-8")
        .strip()
    )
    assert hashlib.sha256(planner_response.encode()).hexdigest() == (
        "d448f9c09e9a9bccfde357329cd2f7f44179df8ac8310f459ec3510de2f600b9"
    )
    assert all("source_hints" not in task for task in json.loads(planner_response)["section_tasks"])
    paths = d5.EvidencePaths(tmp_path / "evidence", str(proposal["namespace"]))
    authorization, props = _build_smoke_context(proposal, paths.root)
    if consumed_namespace:
        paths.root.mkdir(parents=True)
        paths.terminal.write_text("consumed", encoding="utf-8")

    requests: list[dict[str, object]] = []
    handler_errors: list[str] = []
    run_calls: list[bool] = []
    runtime = proposal["runtime"]
    http_factory = _mock_generation_transport(
        proposal=proposal,
        captured_planner_response=planner_response,
        requests=requests,
        handler_errors=handler_errors,
        reject_planner=reject_planner,
        captured_responses=captured_responses,
        correct_section_binding_identity=correct_section_binding_identity,
    )
    adapters: list[object] = []

    def provider_factory(repo_root: Path, artifact_root: Path, token: str) -> object:
        try:
            assert token == "synthetic-only"
            adapter = d5.create_live_adapter(
                repo_root=repo_root,
                artifact_root=artifact_root,
                api_key=token,
                project_config=PROJECT_CONFIG,
                base_url="http://mock.invalid/v1",
                model=str(runtime["model"]),
                request_options=runtime["thinking_controls"],
                require_thinking_control=True,
                notebook_smoke_mode=d5.CBL_NOTEBOOK_SMOKE_MODE,
                max_retries_override=0,
                logical_call_ceiling=6,
                mixed_role_observation=True,
                session_config=AgentSessionConfig(
                    timeout_seconds=900.0,
                    planner_temperature=0.0,
                    temperature=0.0,
                    max_output_tokens=4096,
                ),
                http_client_factory=http_factory,
            )
            adapters.append(adapter)
            return adapter
        except Exception as error:
            handler_errors.append(f"provider construction: {error!r}")
            raise

    readiness_urls: list[str] = []

    def endpoint_get(url: str, token: str) -> object:
        assert token == "synthetic-only"
        readiness_urls.append(url)
        if url.endswith("/v1/models"):
            return {"data": [{"id": runtime["model"]}]}
        if url.endswith("/props"):
            if readiness_failure:
                changed = dict(props)
                changed["build_info"] = "different runtime"
                return changed
            return props
        raise AssertionError(f"unexpected readiness URL: {url}")

    def static_checker(*_args: object) -> dict[str, str]:
        if static_failure:
            raise d5.D5StaticPreflightError("synthetic static rejection")
        return {"status": "PASS"}

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(
            d5,
            "_load_planner_population",
            lambda *_: (_ for _ in ()).throw(
                AssertionError("scientific population access is forbidden")
            ),
        )
        result = d5.execute_live_notebook_smoke(
            repo_root=REPO_ROOT,
            authorization=authorization,
            artifact_root=paths.root,
            endpoint_get=endpoint_get,
            api_key_loader=lambda: "synthetic-only",
            static_checker=static_checker,
            provider_factory=provider_factory,
        )
    result["_test_readiness_urls"] = readiness_urls
    result["_test_handler_errors"] = handler_errors
    run_calls.extend([True] * int(result.get("notebook_run_invocations", 0)))
    return result, paths, requests, run_calls


def test_cbl_engineering_notebook_smoke_uses_canonical_runner_and_custody(
    tmp_path: Path,
) -> None:
    """Run one canonical notebook call and all persisted postconditions over mock HTTP."""
    result, paths, requests, run_calls = _run_notebook_smoke(tmp_path=tmp_path)
    proposal = _proposal()
    assert result["status"] == "SMOKE_PASS", json.dumps(result, indent=2)
    assert run_calls == [True]
    assert result["logical_calls_by_role"] == {
        "planner": 1,
        "report_worker": 1,
        "section_worker": 1,
        "response_agent": 0,
    }
    assert result["logical_generation_calls"] == 3
    assert result["physical_generation_attempts"] == 3
    assert result["notebook_run_invocations"] == 1
    assert result["effective_provider_controls"] == {
        "model": proposal["runtime"]["model"],
        "request_options": proposal["runtime"]["thinking_controls"],
        "sdk_max_retries": 0,
        "logical_call_ceiling": 6,
        "mixed_role_observation": True,
        "planner_temperature": 0.0,
        "worker_temperature": 0.0,
        "max_output_tokens": 4096,
    }
    assert result["publication_count"] == 1
    assert result["campaign_consumed"] is True
    assert result["client_cleanup"] == {"status": "CLOSED"}
    assert result["transaction_postconditions"]["status"] == "PASS"
    assert result["transaction_postconditions"]["failures"] == []
    assert result["_test_readiness_urls"] == [
        "http://192.168.2.140:8080/v1/models",
        "http://192.168.2.140:8080/props",
    ]
    assert result["_test_handler_errors"] == []
    assert paths.notebook_report_preview.is_file()
    assert paths.notebook_section_preview.is_file()

    saved_yaml = paths.notebook_saved_document.read_text(encoding="utf-8")
    saved_document = load_authoring_document(paths.notebook_saved_document)
    seed_document = load_authoring_document(paths.notebook_starting_scaffold)
    assert (
        result["transaction_postconditions"]["saved_document_sha256"]
        == hashlib.sha256(saved_yaml.encode("utf-8")).hexdigest()
    )
    saved_sections = authoring_document_to_logfile_mapping(saved_document)["document"]["layout"][
        "log_sections"
    ]
    seed_sections = authoring_document_to_logfile_mapping(seed_document)["document"]["layout"][
        "log_sections"
    ]
    assert saved_sections[1] == seed_sections[1]
    assert any(
        item.slot_id == "general.well" and item.value.value == "CBL Engineering Smoke"
        for item in saved_document.header.general_fields
    )
    saved_combo = next(
        track for track in saved_document.sections[0].tracks if track.title == "Combo"
    )
    assert [binding.channel for binding in saved_combo.bindings].count("CBL") == 1
    (saved_cbl,) = [binding for binding in saved_combo.bindings if binding.channel == "CBL"]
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
    assert (
        physical_ref.address.frame_fingerprint
        == proposal["source"]["physical_channel"]["frame_fingerprint"]
    )
    assert len(requests) == 3
    schemas = [item["response_format"]["json_schema"]["name"] for item in requests]
    assert schemas == ["PlannerWirePlan", "ReportSemanticResponse", "AddBindingAction"]
    assert all(item["model"] == proposal["runtime"]["model"] for item in requests)
    assert all(item["temperature"] == 0 for item in requests)
    assert all(item["max_completion_tokens"] == 4096 for item in requests)
    assert all(
        item["chat_template_kwargs"] == {"enable_thinking": False}
        and item["reasoning_effort"] == "off"
        for item in requests
    )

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
    section_context = json.loads(requests[2]["messages"][1]["content"])
    source_facts = section_context["section_work_contract"]["source_facts"]
    assert [source["name"] for source in source_facts] == ["CBL_Main.dlis"]
    assert any(
        channel["mnemonic"] == "CBL" and channel["unit"] == "mV"
        for source in source_facts
        for channel in source["channels"]
    )

    model_io_rows = [
        json.loads(line) for line in paths.model_io.read_text().splitlines() if line.strip()
    ]
    request_rows = [row for row in model_io_rows if row.get("event") == "physical_request"]
    response_rows = [row for row in model_io_rows if row.get("event") == "physical_response"]
    assert len(request_rows) == len(response_rows) == 3
    assert all(row["http_status"] == 200 for row in response_rows)
    terminal = json.loads(paths.terminal.read_text())
    state = json.loads(paths.state.read_text())
    assert d5.verify_custody_artifacts(paths)["model_io_sha256"]
    assert terminal["logical_generation_calls"] == terminal["physical_generation_attempts"] == 3
    assert state["logical_call_ceiling"] == 6
    assert state["physical_attempt_upper_bound"] == 6
    assert state["client_closed"] is True
    assert state["client_cleanup"] == {"status": "CLOSED"}
    assert terminal["decision"] == "PASS"
    assert terminal["campaign_consumed"] is True
    assert state["model"] == proposal["runtime"]["model"]


@pytest.mark.parametrize("correct_binding_identity", [False, True])
def test_smoke_004_captured_responses_replay_through_canonical_notebook(
    tmp_path: Path,
    correct_binding_identity: bool,
) -> None:
    """Preserve the live failure and isolate only its host-handle mismatch."""
    captured = _smoke_004_responses()
    original_section = captured["section_worker"]
    result, paths, requests, run_calls = _run_notebook_smoke(
        tmp_path=tmp_path,
        captured_responses=captured,
        correct_section_binding_identity=correct_binding_identity,
    )

    assert run_calls == [True]
    assert result["notebook_run_invocations"] == 1
    assert result["logical_generation_calls"] <= 6
    assert result["physical_generation_attempts"] <= 6
    assert len(requests) == result["logical_generation_calls"]
    assert result["campaign_consumed"] is True
    assert result["_test_handler_errors"] == []
    assert [request["response_format"]["json_schema"]["name"] for request in requests[:3]] == [
        "PlannerWirePlan",
        "ReportSemanticResponse",
        "AddBindingAction",
    ]
    section_context = json.loads(requests[2]["messages"][1]["content"])
    contract = section_context["section_work_contract"]
    (required_binding,) = contract["required_bindings"]
    assert required_binding["handle"] != contract["source_handle"]
    assert required_binding["channel"] == "CBL"
    system_prompt = requests[2]["messages"][0]["content"]
    assert "required_bindings[].handle verbatim" in system_prompt
    assert "source_handle and the channel mnemonic are not binding identities" in system_prompt
    assert (
        "source_handle identifies a source only"
        in section_context["authority_rules"]["binding_identity"]
    )
    assert "source-1.CBL" not in system_prompt
    assert "request.binding.1" not in system_prompt

    model_io_rows = [
        json.loads(line) for line in paths.model_io.read_text(encoding="utf-8").splitlines()
    ]
    section_response = next(
        row["response_json"]["choices"][0]["message"]["content"]
        for row in model_io_rows
        if row.get("event") == "physical_response" and row.get("role") == "section_worker"
    )
    if not correct_binding_identity:
        assert section_response == original_section
        assert result["status"] == "SMOKE_FAIL"
        assert result["publication_count"] == 0
        assert result["transaction_postconditions"]["diagnostics"]
        (diagnostic,) = result["transaction_postconditions"]["diagnostics"]
        assert diagnostic["code"] == "worker_contract_binding_mismatch"
        assert diagnostic["worker_kind"] == "section"
        assert result["transaction_postconditions"]["failed_stage"] == diagnostic["stage"]
        assert result["transaction_postconditions"]["failed_stage"] is not None
        turn_record = json.loads(paths.evidence.read_text(encoding="utf-8").splitlines()[-1])
        assert turn_record["transaction_postconditions"]["diagnostics"] == [diagnostic]
        assert turn_record["transaction_postconditions"]["failed_stage"] == diagnostic["stage"]
    else:
        expected_corrected = original_section.replace(
            '"semantic_id":"source-1.CBL"',
            f'"semantic_id":{json.dumps(required_binding["handle"])}',
            1,
        )
        assert section_response == expected_corrected
        assert json.loads(section_response)["binding"]["semantic_id"] == required_binding["handle"]
        assert result["status"] == "SMOKE_PASS", json.dumps(result, indent=2)
        assert result["publication_count"] == 1
        assert result["transaction_postconditions"]["status"] == "PASS"
        assert result["transaction_postconditions"]["failures"] == []
        assert paths.notebook_saved_document.is_file()
        assert paths.notebook_report_preview.is_file()
        assert paths.notebook_section_preview.is_file()


def test_smoke_004_fixture_retains_exact_captured_assistant_content() -> None:
    """The regression fixture pins all three assistant strings independently."""
    responses = _smoke_004_responses()
    assert hashlib.sha256(responses["section_worker"].encode("utf-8")).hexdigest() == (
        "d8479ddbfa87a6a3ca865e7212174b3fa37ea866c20f7351b3a09a0a4023925d"
    )


def test_notebook_smoke_fails_closed_without_physical_attempt_observation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A completed logical call cannot synthesize an unobserved HTTP attempt."""
    monkeypatch.setattr(
        d5.D5CampaignCustody,
        "record_physical_attempt",
        lambda _self, _index=None: None,
    )
    result, paths, requests, run_calls = _run_notebook_smoke(tmp_path=tmp_path)

    assert run_calls == [True]
    assert len(requests) == 1
    assert result["status"] == "SMOKE_HARNESS_FAIL"
    assert result["logical_generation_calls"] == 1
    assert result["physical_generation_attempts"] == 0
    terminal = json.loads(paths.terminal.read_text(encoding="utf-8"))
    assert terminal["decision"] == "FAIL"
    assert terminal["logical_generation_calls"] == 1
    assert terminal["physical_generation_attempts"] == 0
    assert d5.verify_custody_artifacts(paths)["journal_sha256"]


def test_notebook_smoke_cleanup_failure_preserves_terminal_outcome(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A close error is sealed separately without replacing a successful transaction."""
    from openai import AsyncOpenAI

    original_close = AsyncOpenAI.close

    async def close_then_fail(client: AsyncOpenAI) -> None:
        await original_close(client)
        raise RuntimeError("synthetic close failure")

    monkeypatch.setattr(AsyncOpenAI, "close", close_then_fail)
    result, paths, requests, run_calls = _run_notebook_smoke(tmp_path=tmp_path)

    assert run_calls == [True]
    assert len(requests) == 3
    assert result["status"] == "SMOKE_PASS"
    assert result["transaction_postconditions"]["status"] == "PASS"
    assert result["client_cleanup"] == {
        "status": "FAILED",
        "exception_type": "RuntimeError",
        "exception_module": "builtins",
    }
    terminal = json.loads(paths.terminal.read_text(encoding="utf-8"))
    state = json.loads(paths.state.read_text(encoding="utf-8"))
    assert terminal["decision"] == "PASS"
    assert terminal["physical_generation_attempts"] == 3
    assert state["client_closed"] is False
    assert state["client_cleanup"] == result["client_cleanup"]
    journal = [json.loads(line) for line in paths.journal.read_text().splitlines()]
    cleanup_events = [row for row in journal if row.get("event") == "client_cleanup_failure"]
    assert len(cleanup_events) == 1
    assert cleanup_events[0]["primary_transaction_decision"] == "PASS"
    assert d5.verify_custody_artifacts(paths)["journal_sha256"]


def test_notebook_smoke_closes_client_in_generation_event_loop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Async client cleanup remains on the loop that performed its HTTP calls."""
    from openai import AsyncOpenAI

    original_request = AsyncOpenAI.request
    original_close = AsyncOpenAI.close
    request_loops: list[asyncio.AbstractEventLoop] = []

    async def record_request_loop(client: AsyncOpenAI, *args: object, **kwargs: object) -> object:
        request_loops.append(asyncio.get_running_loop())
        return await original_request(client, *args, **kwargs)

    async def require_same_loop(client: AsyncOpenAI) -> None:
        assert request_loops
        assert asyncio.get_running_loop() is request_loops[0]
        await original_close(client)

    monkeypatch.setattr(AsyncOpenAI, "request", record_request_loop)
    monkeypatch.setattr(AsyncOpenAI, "close", require_same_loop)
    result, paths, requests, run_calls = _run_notebook_smoke(tmp_path=tmp_path)

    assert result["status"] == "SMOKE_PASS", json.dumps(result, indent=2)
    assert len(request_loops) == len(requests) == 3
    assert all(loop is request_loops[0] for loop in request_loops)
    assert result["client_cleanup"] == {"status": "CLOSED"}
    assert result["transaction_postconditions"]["status"] == "PASS"
    assert run_calls == [True]
    state = json.loads(paths.state.read_text(encoding="utf-8"))
    assert state["client_closed"] is True


def test_cbl_notebook_smoke_failed_transaction_is_sealed_and_consumed(
    tmp_path: Path,
) -> None:
    """A model/planner failure is terminal, accounted, and never replayed."""
    result, paths, requests, run_calls = _run_notebook_smoke(
        tmp_path=tmp_path,
        reject_planner=True,
    )
    assert len(run_calls) == 1
    assert result["status"] in {"SMOKE_FAIL", "SMOKE_HARNESS_FAIL"}
    assert result["logical_calls_by_role"]["planner"] == 2
    assert result["logical_calls_by_role"]["response_agent"] == 0
    assert result["logical_generation_calls"] == 2
    assert result["physical_generation_attempts"] == 2
    assert len(requests) == 2
    assert result["publication_count"] == 0
    assert result["campaign_consumed"] is True
    terminal = json.loads(paths.terminal.read_text())
    assert terminal["decision"] in {"FAIL", "INCONCLUSIVE"}
    assert terminal["campaign_consumed"] is True
    assert d5.verify_custody_artifacts(paths)["model_io_sha256"]


def test_cbl_notebook_smoke_static_readiness_and_namespace_gates_precede_run(
    tmp_path: Path,
) -> None:
    """Static, runtime, and consumed-namespace failures never reach notebook.run."""
    with pytest.raises(d5.D5StaticPreflightError, match="synthetic static rejection"):
        _run_notebook_smoke(tmp_path=tmp_path / "static", static_failure=True)

    not_ready, paths, requests, run_calls = _run_notebook_smoke(
        tmp_path=tmp_path / "readiness",
        readiness_failure=True,
    )
    assert not_ready["status"] == "SMOKE_NOT_READY"
    assert not_ready["campaign_consumed"] is False
    assert not_ready["logical_generation_calls"] == 0
    assert not_ready["physical_generation_attempts"] == 0
    assert requests == []
    assert run_calls == []
    not_ready_terminal = json.loads(paths.terminal.read_text())
    assert not_ready_terminal["campaign_consumed"] is False
    assert not_ready_terminal["logical_generation_call_limit"] == 6
    assert not_ready_terminal["physical_generation_attempt_limit"] == 6

    with pytest.raises(d5.D5StaticPreflightError, match="namespace is not fresh"):
        _run_notebook_smoke(tmp_path=tmp_path / "consumed", consumed_namespace=True)


def test_cbl_default_static_preflight_uses_the_bound_worktree_allowlist() -> None:
    """The actual preflight accepts its digest-pinned dirty tree without allocating evidence."""
    proposal = _proposal()
    artifact_root = (REPO_ROOT / "workspace/evaluations" / str(proposal["namespace"])).resolve()
    paths = d5.EvidencePaths(artifact_root, str(proposal["namespace"]))
    assert not artifact_root.exists()

    authorization, _props = _build_smoke_context(proposal, artifact_root)
    authorization = replace(
        authorization,
        implementation_checkpoint=d5._git(REPO_ROOT, "rev-parse", "HEAD"),
        minimum_context_size=int(proposal["runtime"]["context_tokens"]),
    )

    result = d5._default_cbl_notebook_smoke_static_checks(
        REPO_ROOT,
        authorization,
        paths,
    )

    assert result["status"] == "PASS"
    assert result["scientific_population_loaded"] is False
    assert result["scientific_campaign_started"] is False
    assert (
        result["thinking_control_options_sha256"] == authorization.thinking_control_options_sha256
    )
    assert result["thinking_control_options_sha256"] == d5._sha256_json(
        d5.CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS
    )
    assert result["thinking_control_options_sha256"] != d5.THINKING_CONTROL_OPTIONS_SHA256
    assert not artifact_root.exists()


def test_notebook_smoke_authority_rejects_wrong_mode_before_readiness(tmp_path: Path) -> None:
    """Wrong or missing notebook-smoke mode cannot build a provider or query LAN."""
    proposal = _proposal()
    artifact_root = tmp_path / "evidence"
    authorization, _props = _build_smoke_context(proposal, artifact_root)
    ordinary = _authorization(campaign_id=authorization.campaign_id)
    calls = []
    with pytest.raises(d5.D5StaticPreflightError, match="not for notebook-smoke"):
        d5.execute_live_notebook_smoke(
            repo_root=REPO_ROOT,
            authorization=ordinary,
            artifact_root=artifact_root,
            endpoint_get=lambda *args: calls.append(args),
            api_key_loader=lambda: calls.append("credential"),
            static_checker=lambda *_args: {"status": "PASS"},
        )
    assert calls == []
    with pytest.raises(d5.D5StaticPreflightError, match="unknown notebook-smoke"):
        replace(authorization, notebook_smoke_mode="other")
    payload = asdict(authorization)
    parsed = d5.D5Authorization.from_mapping(payload)
    assert parsed.thinking_control_options == proposal["runtime"]["thinking_controls"]
    assert parsed.thinking_control_options_sha256 == d5._sha256_json(
        proposal["runtime"]["thinking_controls"]
    )
    payload["thinking_control_options"] = {
        "chat_template_kwargs": {"enable_thinking": False},
        "reasoning_effort": "low",
    }
    with pytest.raises(d5.D5StaticPreflightError, match="thinking-off request control"):
        d5.D5Authorization.from_mapping(payload)


def test_canonical_launcher_dispatches_notebook_mode_without_population(tmp_path: Path) -> None:
    """The supported shell mode reaches the dedicated runner branch, pre-generation."""
    proposal = _proposal()
    artifact_root = REPO_ROOT / "workspace/evaluations" / str(proposal["namespace"])
    authorization, _props = _build_smoke_context(proposal, artifact_root)
    payload = asdict(authorization)
    payload["implementation_checkpoint"] = d5._git(REPO_ROOT, "rev-parse", "HEAD")
    payload["notebook_smoke_proposal_sha256"] = "0" * 64
    descriptor = tmp_path / "smoke-auth.json"
    descriptor.write_text(json.dumps(payload), encoding="utf-8")
    completed = subprocess.run(
        [
            "bash",
            str(REPO_ROOT / "scripts/run_d5_live_campaign.sh"),
            "notebook-smoke",
            "cbl",
            str(descriptor),
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert completed.returncode == 2
    assert "SMOKE_PREFLIGHT_REJECTED" in completed.stdout
    assert "CBL notebook-smoke proposal custody drifted" in completed.stdout
    assert "--population" not in completed.stdout
    assert not artifact_root.exists()


@pytest.mark.parametrize("mode", ["preflight", "planner-smoke"])
def test_canonical_launcher_preserves_existing_modes(
    tmp_path: Path,
    mode: str,
) -> None:
    """Existing D5 launcher modes still pass their population to the runner."""
    descriptor = tmp_path / "invalid-auth.json"
    descriptor.write_text("{}", encoding="utf-8")
    completed = subprocess.run(
        [
            "bash",
            "-x",
            str(REPO_ROOT / "scripts/run_d5_live_campaign.sh"),
            mode,
            "d4",
            str(descriptor),
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert completed.returncode == 1
    assert "authorization is missing" in completed.stderr
    assert "--population d4" in completed.stderr


def test_canonical_launcher_rejects_missing_authority_descriptor(tmp_path: Path) -> None:
    """The launch surface rejects absent authority before entering the runner."""
    missing = tmp_path / "absent.json"
    completed = subprocess.run(
        [
            "bash",
            str(REPO_ROOT / "scripts/run_d5_live_campaign.sh"),
            "notebook-smoke",
            "cbl",
            str(missing),
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert completed.returncode == 66
    assert "Authorization descriptor not found" in completed.stderr


def test_notebook_smoke_role_limits_match_authority() -> None:
    """The shared D5 ledger rejects a third call per role and all response calls."""
    ledger = d5.D5LogicalCallLedger(
        max_logical_calls=6,
        max_physical_attempts=6,
        role_call_limits=d5.CBL_NOTEBOOK_SMOKE_ROLE_LIMITS,
    )
    ledger.begin_turn("cbl-engineering-smoke")
    assert ledger.reserve("planner") == 1
    assert ledger.reserve("planner") == 2
    with pytest.raises(d5.D5CallCapExceeded):
        ledger.reserve("planner")
    assert ledger.reserve("report_worker") == 3
    assert ledger.reserve("report_worker") == 4
    assert ledger.reserve("section_worker") == 5
    assert ledger.reserve("section_worker") == 6
    with pytest.raises(d5.D5CallCapExceeded):
        ledger.reserve("response_agent")
    budget_ledger = d5.D5LogicalCallLedger(
        max_logical_calls=6,
        max_physical_attempts=6,
        role_call_limits={"planner": 7},
    )
    for _ in range(6):
        logical_index = budget_ledger.reserve("planner")
        budget_ledger.physical_attempt(logical_index)
    assert budget_ledger.logical_calls == budget_ledger.physical_attempts == 6
    with pytest.raises(d5.D5CallCapExceeded):
        budget_ledger.reserve("planner")
    with pytest.raises(d5.D5CallCapExceeded):
        budget_ledger.physical_attempt(1)
