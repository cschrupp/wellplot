"""Provider-free rehearsal for the bounded S06 PQ notebook-smoke profile."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError
from scripts import nlp_d5_live_semantic_qualification as d5
from tests.test_nlp_d5_live_semantic_qualification import PROJECT_CONFIG, REPO_ROOT

from wellplot.agent.code_mode.obligations import (
    OwnerKind,
    RequestDependency,
    RequestObligation,
    ScopeDeclaration,
    ScopeDeclarationSet,
    SharedScopeRule,
    compile_request_contract,
)
from wellplot.agent.code_mode.planner import _project_existing_scale_operation_contract
from wellplot.agent.code_mode.semantic_actions import SparseOperationBatchResponse
from wellplot.agent.session import AgentSessionConfig
from wellplot.project_config import ProjectConfig

PQS01_CAPTURED_RESPONSE_PATH = (
    REPO_ROOT / "tests/fixtures/s06_pq/pq_s01_captured_planner_http_response.json"
)
PQS01_CAPTURED_REQUEST_SHA256 = "777a880e8c0c634288060e95da352cf7f3cd7c8e6ade18e6e07f670f1d579ce6"
PQS01_CAPTURED_RESPONSE_SHA256 = "1c602175ddf4017d81ced24feac1820f6c0b77a9df52debeb5e67bcedabedaa1"
PQS01_SMOKE003_PLANNER_RESPONSE_PATH = (
    REPO_ROOT / "tests/fixtures/s06_pq/pq_s01_smoke003_captured_planner_http_response.json"
)
PQS01_SMOKE003_PLANNER_RESPONSE_SHA256 = (
    "61e775314e18f21b8e823790a8be06cd3babadea91acb2120917d0c7bd60145b"
)
PQS01_SMOKE003_SECTION_RESPONSE_PATH = (
    REPO_ROOT / "tests/fixtures/s06_pq/pq_s01_smoke003_captured_section_http_response.json"
)
PQS01_SMOKE003_SECTION_RESPONSE_SHA256 = (
    "1ba7fe02902dde4d7d8921008ea93cb2baeef9257d447c2934f1b1678dfdceb7"
)
PQS02_SMOKE004_PLANNER_RESPONSE_PATH = (
    REPO_ROOT / "tests/fixtures/s06_pq/pq_s02_smoke004_captured_planner_response.json"
)
PQS02_SMOKE004_PLANNER_RESPONSE_CONTENT_SHA256 = (
    "ad01c526be90eb496421e9a12371a348f3080c076ebc694c18b8e39bab1d47c8"
)
PQS02_SMOKE004_HTTP_RESPONSE_SHA256 = (
    "2125df1c187872d4d03dd85446be4c0793322acd70da902f75b538b73e0bb551"
)


def _captured_pq_s01_planner_response() -> dict[str, Any]:
    """Load the unmodified PQ-S01 HTTP response and verify its custody digest.

    Provenance: HA-S06-PQ-CANONICAL-NOTEBOOK-SMOKE-001, namespace
    wellplot-s06-pq-canonical-notebook-smoke-20261221-001; source model-I/O
    JSONL SHA-256 b7cbfa9cfd275dd560513f2fe57176bae724a929d170e242289b6bc4269d134a.
    """
    raw_response = PQS01_CAPTURED_RESPONSE_PATH.read_bytes().removesuffix(b"\n")
    assert hashlib.sha256(raw_response).hexdigest() == PQS01_CAPTURED_RESPONSE_SHA256
    envelope = json.loads(raw_response)
    assert envelope["model"] == d5.CBL_SCIENTIFIC_MODEL
    assert envelope["choices"][0]["finish_reason"] == "stop"
    assert envelope["usage"]["prompt_tokens"] == 6852
    assert envelope["usage"]["completion_tokens"] == 96
    return json.loads(envelope["choices"][0]["message"]["content"])


def _captured_smoke003_http_response(path: Path, expected_sha256: str) -> httpx.Response:
    """Return an exact retained Smoke 003 HTTP body after verifying its digest."""
    raw_response = path.read_bytes()
    assert hashlib.sha256(raw_response).hexdigest() == expected_sha256
    return httpx.Response(
        200,
        content=raw_response,
        headers={"content-type": "application/json"},
    )


def _captured_pq_s02_smoke004_plan() -> dict[str, Any]:
    """Load the exact Smoke 004 assistant content with its evidence provenance.

    Source HTTP body SHA-256 is pinned separately because this fixture contains
    only the exact assistant content, not provider metadata or timing fields.
    """
    raw_response = PQS02_SMOKE004_PLANNER_RESPONSE_PATH.read_bytes().removesuffix(b"\n")
    assert (
        hashlib.sha256(raw_response).hexdigest() == PQS02_SMOKE004_PLANNER_RESPONSE_CONTENT_SHA256
    )
    plan = json.loads(raw_response)
    assert plan["section_tasks"][0]["operations"][0]["verb"] == "ENSURE"
    assert plan["section_tasks"][0]["operations"][1]["verb"] == "UPDATE"
    return plan


def _planner_plan(case_id: str) -> dict[str, Any]:
    """Return the fixed provider-shaped planner response for one frozen request."""
    if case_id == "PQ-S03":
        return {
            "version": "wellplot.semantic-plan.v2",
            "summary": "Set only the compiled report metadata objective.",
            "report_task": {
                "goal": "Set the compiled report metadata.",
                "capability_ids": ["report.standard"],
                "requirements": [],
                "constraints": [],
                "delegation": "compiled_obligations",
                "operations": [],
                "presentation_constraints": [],
            },
            "section_tasks": [],
        }

    if case_id == "PQ-S01":
        operation = {
            "local_ref": "add_gr",
            "scope_ref": "main_log",
            "verb": "CREATE",
            "object_kind": "binding",
            "semantic_ref": "new_gr_binding",
            "target_clue": "Main",
            "field_values": [],
        }
        goal = "Add the requested GR binding to the existing Main track."
    elif case_id == "PQ-S02":
        operation = {
            "local_ref": "expand_gr_scale",
            "scope_ref": "main_log",
            "verb": "SET",
            "object_kind": "binding",
            "target_clue": "GR",
            "field_values": [{"field": "scale_kind", "state": "SET", "value": "linear"}],
        }
        goal = "Expand the existing GR scale around its current midpoint."
    else:
        raise AssertionError(f"unexpected PQ case: {case_id}")

    return {
        "version": "wellplot.semantic-plan.v2",
        "summary": goal,
        "section_tasks": [
            {
                "goal": goal,
                "capability_ids": ["section.log_plot", "track.normal", "binding.curve"],
                "existing_section_hint": "Main Log",
                "requirements": [],
                "constraints": [],
                "scope_ref": "main_log",
                "operations": [operation],
            }
        ],
    }


def _authorization(tmp_path: Path) -> d5.D5Authorization:
    """Bind a synthetic test authority to current source/profile fingerprints."""
    campaign_id = (
        "wellplot-s06-pq-test-" + hashlib.sha256(str(tmp_path).encode("utf-8")).hexdigest()[:10]
    )
    test_root = (
        REPO_ROOT / "workspace/evaluations/.archive-staging" / f"s06-pq-provider-free-{campaign_id}"
    )
    return d5.D5Authorization(
        implementation_checkpoint=d5._git(REPO_ROOT, "rev-parse", "HEAD"),
        authorization_id="HA-S06-PQ-PROVIDER-FREE-TEST",
        campaign_id=campaign_id,
        project_config_fingerprint_sha256=PROJECT_CONFIG.fingerprint_sha256,
        provider=d5.EXPECTED_PROVIDER,
        model=d5.CBL_SCIENTIFIC_MODEL,
        endpoint_identity=dict(d5.CBL_SCIENTIFIC_ENDPOINT_IDENTITY),
        minimum_context_size=d5.S06_PQ_CONTEXT_TOKENS,
        runtime_defaults_sha256=d5.CBL_SCIENTIFIC_RUNTIME_DEFAULTS_SHA256,
        thinking_off=True,
        thinking_control_options=dict(d5.CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS),
        thinking_control_options_sha256=d5._sha256_json(d5.CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS),
        structured_output_contract="json_schema",
        sdk_max_retries=0,
        artifact_root=str((test_root / campaign_id).resolve()),
        notebook_smoke_mode=d5.S06_PQ_NOTEBOOK_SMOKE_MODE,
        notebook_smoke_proposal_sha256=d5.S06_PQ_PROFILE_SHA256,
        notebook_smoke_harness_sha256=d5._s06_pq_notebook_smoke_harness_sha256(REPO_ROOT),
        notebook_smoke_worktree_porcelain_sha256=hashlib.sha256(
            d5._git_porcelain_raw(REPO_ROOT).encode("utf-8")
        ).hexdigest(),
        notebook_smoke_logical_call_ceiling=d5.S06_PQ_LOGICAL_CALL_CEILING,
        notebook_smoke_physical_attempt_ceiling=d5.S06_PQ_PHYSICAL_ATTEMPT_CEILING,
        notebook_smoke_role_call_limits=dict(d5.S06_PQ_ROLE_LIMITS),
    )


def _run_profile(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    *,
    mode: str = "pass",
    preserve_artifacts: bool = False,
) -> tuple[dict[str, Any], d5.EvidencePaths, list[dict[str, Any]], list[str]]:
    """Run the actual notebook and provider adapter with HTTP-only generation mocks."""
    profile = json.loads((REPO_ROOT / d5.S06_PQ_PROFILE_PATH).read_text(encoding="utf-8"))
    authorization = _authorization(tmp_path)
    paths = d5.EvidencePaths(Path(authorization.artifact_root), authorization.campaign_id)
    if not preserve_artifacts:
        request.addfinalizer(lambda: shutil.rmtree(paths.root.parent, ignore_errors=True))
    requests: list[dict[str, Any]] = []
    handler_errors: list[str] = []
    readiness_urls: list[str] = []
    adapter_instances: list[d5._ObservedLiveAdapter] = []
    current_case_id = "PQ-S01"
    next_planner_case = 0
    planner_call_counts: dict[str, int] = {}
    worker_call_counts: dict[tuple[str, str], int] = {}
    failed_planner_attempts = 0
    s02_seeded_document_sha256: str | None = None

    def response_for(body: dict[str, Any]) -> dict[str, Any] | httpx.Response:
        nonlocal current_case_id, failed_planner_attempts, next_planner_case
        nonlocal s02_seeded_document_sha256
        schema_name = body["response_format"]["json_schema"]["name"]
        user_content = str(body["messages"][1]["content"])

        if schema_name == "PlannerWirePlan":
            is_s02_native_correction = (
                mode == "planner_correction"
                and current_case_id == "PQ-S02"
                and planner_call_counts.get("PQ-S02") == 1
            )
            if not is_s02_native_correction:
                if next_planner_case >= len(profile["cases"]):
                    raise AssertionError("planner request exceeded frozen case inventory")
                current_case_id = str(profile["cases"][next_planner_case]["case_id"])
                next_planner_case += 1
            planner_call_counts[current_case_id] = planner_call_counts.get(current_case_id, 0) + 1
            if mode == "fail_first_case" and current_case_id == "PQ-S01":
                failed_planner_attempts += 1
                return {"not_a_plan": True}
            if mode == "captured_s01_reconstruct" and current_case_id == "PQ-S01":
                return _captured_pq_s01_planner_response()
            if mode == "captured_s01_smoke003" and current_case_id == "PQ-S01":
                return _captured_smoke003_http_response(
                    PQS01_SMOKE003_PLANNER_RESPONSE_PATH,
                    PQS01_SMOKE003_PLANNER_RESPONSE_SHA256,
                )
            if mode == "captured_s02_smoke004" and current_case_id == "PQ-S02":
                seeded_document = paths.notebook_case_dir(current_case_id) / "saved.log.yaml"
                s02_seeded_document_sha256 = hashlib.sha256(
                    seeded_document.read_bytes()
                ).hexdigest()
                return _captured_pq_s02_smoke004_plan()
            if (
                mode == "planner_correction"
                and current_case_id == "PQ-S02"
                and planner_call_counts[current_case_id] == 1
            ):
                plan = _planner_plan(current_case_id)
                plan["section_tasks"][0]["capability_ids"].remove("track.normal")
                return plan
            return _planner_plan(current_case_id)

        if schema_name != "SparseOperationBatchResponse":
            raise AssertionError(f"unexpected response schema: {schema_name}")
        try:
            context = json.loads(user_content)
        except json.JSONDecodeError as error:
            raise AssertionError("sparse worker context was not serialized JSON") from error
        descriptors = context["operation_descriptors"]
        (descriptor,) = descriptors
        family = str(descriptor["family"])
        role = "report_worker" if family == "set_report_metadata" else "section_worker"
        key = (current_case_id, role)
        worker_call_counts[key] = worker_call_counts.get(key, 0) + 1
        if mode == "captured_s01_smoke003" and current_case_id == "PQ-S01":
            assert role == "section_worker"
            return _captured_smoke003_http_response(
                PQS01_SMOKE003_SECTION_RESPONSE_PATH,
                PQS01_SMOKE003_SECTION_RESPONSE_SHA256,
            )

        arguments: dict[str, Any]
        if current_case_id == "PQ-S01":
            arguments = (
                {"minimum": 0.0}
                if mode == "localized_correction" and worker_call_counts[key] == 1
                else {}
            )
        elif current_case_id == "PQ-S02":
            arguments = {"minimum": -25.0, "maximum": 125.0}
        elif current_case_id == "PQ-S03":
            arguments = {}
        else:
            raise AssertionError(f"unexpected worker case: {current_case_id}")
        if (
            mode == "missing_s02_arguments"
            and current_case_id == "PQ-S02"
            or mode == "omit_s01_arguments"
            and current_case_id == "PQ-S01"
        ):
            invocation = {"operation_handle": descriptor["operation_handle"]}
        elif mode == "stale_s01_handle" and current_case_id == "PQ-S01":
            invocation = {"operation_handle": "not-host-issued", "arguments": arguments}
        elif mode == "null_s01_arguments" and current_case_id == "PQ-S01":
            invocation = {"operation_handle": descriptor["operation_handle"], "arguments": None}
        elif mode == "unexpected_s01_argument" and current_case_id == "PQ-S01":
            invocation = {
                "operation_handle": descriptor["operation_handle"],
                "arguments": {"unexpected": 1},
            }
        elif mode == "omit_s03_arguments" and current_case_id == "PQ-S03":
            invocation = {"operation_handle": descriptor["operation_handle"]}
        else:
            invocation = {
                "operation_handle": descriptor["operation_handle"],
                "arguments": arguments,
            }
        return {
            "outcome": "invoke",
            "invocations": [invocation],
        }

    async def respond(request: httpx.Request) -> httpx.Response:
        try:
            body = json.loads(request.content)
            requests.append(body)
            payload = response_for(body)
            if (
                mode == "captured_s02_smoke004"
                and current_case_id == "PQ-S02"
                and body["response_format"]["json_schema"]["name"] == "PlannerWirePlan"
            ):
                (tmp_path / "pq-s02-actual-planner-http-request.json").write_bytes(request.content)
            if isinstance(payload, httpx.Response):
                return payload
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": json.dumps(payload),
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

    def http_client_factory(observer: object) -> httpx.AsyncClient:
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(respond),
            event_hooks={"request": [observer.on_request], "response": [observer.on_response]},
        )
        client._platform = "Linux"
        return client

    runtime = profile["runtime"]

    def provider_factory(repo_root: Path, artifact_root: Path, token: str) -> object:
        assert token == "synthetic-provider-free-token"
        adapter = d5.create_live_adapter(
            repo_root=repo_root,
            artifact_root=artifact_root,
            api_key=token,
            project_config=PROJECT_CONFIG,
            base_url="http://mock.invalid/v1",
            model=str(runtime["model"]),
            provider_name=str(runtime["provider"]),
            request_options=dict(runtime["thinking_controls"]),
            require_thinking_control=True,
            notebook_smoke_mode=d5.S06_PQ_NOTEBOOK_SMOKE_MODE,
            max_retries_override=0,
            logical_call_ceiling=d5.S06_PQ_LOGICAL_CALL_CEILING,
            mixed_role_observation=True,
            mixed_role_max_output_tokens=d5.S06_PQ_OUTPUT_TOKENS,
            session_config=AgentSessionConfig(
                timeout_seconds=float(runtime["timeout_seconds"]),
                planner_temperature=float(runtime["temperature"]),
                temperature=float(runtime["temperature"]),
                max_output_tokens=int(runtime["max_output_tokens"]),
            ),
            http_client_factory=http_client_factory,
        )
        adapter_instances.append(adapter)
        return adapter

    def endpoint_get(url: str, token: str) -> object:
        assert token == "synthetic-provider-free-token"
        readiness_urls.append(url)
        if url.endswith("/v1/models"):
            return {"data": [{"id": runtime["model"]}]}
        if url.endswith("/props"):
            return {
                "synthetic_sanitized_props_projection": True,
                "force_runtime_mismatch": mode == "readiness_failure",
            }
        raise AssertionError(f"unexpected readiness URL: {url}")

    def sanitized_props_projection(payload: object, _contract: str) -> dict[str, Any]:
        # The accepted evidence intentionally omits the private model-path preimage.
        projection = {
            key: value
            for key, value in d5.CBL_SCIENTIFIC_ENDPOINT_IDENTITY.items()
            if key != "model_catalog"
        }
        if isinstance(payload, dict) and payload.get("force_runtime_mismatch"):
            projection["build_info"] = "synthetic runtime mismatch"
        return projection

    monkeypatch.setattr(d5, "_project_props", sanitized_props_projection)
    prepare_readiness = d5.prepare_readiness

    def prepare_then_drift(
        *,
        authorization: d5.D5Authorization,
        project_config: ProjectConfig,
        api_key_loader: Callable[[], str],
        endpoint_get: Callable[[str, str], object],
        static_preflight: Mapping[str, object],
        provider_factory: Callable[[str], object] | None = None,
        model_catalog_url: str | None = None,
        props_url: str | None = None,
    ) -> d5.D5OperationalReadiness:
        readiness = prepare_readiness(
            authorization=authorization,
            project_config=project_config,
            api_key_loader=api_key_loader,
            endpoint_get=endpoint_get,
            static_preflight=static_preflight,
            provider_factory=provider_factory,
            model_catalog_url=model_catalog_url,
            props_url=props_url,
        )
        if mode == "provider_topology_failure":
            adapter = readiness.adapter
            assert isinstance(adapter, d5._ObservedLiveAdapter)
            backend = adapter.inner.call_source.backends[0]
            adapter.inner.call_source = replace(
                adapter.inner.call_source,
                backends=(backend, backend),
            )
        elif mode == "provider_controls_failure":
            adapter = readiness.adapter
            assert isinstance(adapter, d5._ObservedLiveAdapter)
            backend = adapter.inner.call_source.backends[0]
            backend.delegate = replace(
                backend.delegate,
                request_options={"enable_thinking": True},
            )
        return readiness

    monkeypatch.setattr(d5, "prepare_readiness", prepare_then_drift)
    if mode == "incorrect_scalar_default":
        original_verifier = d5._verify_s06_pq_notebook_smoke_result

        def verify_with_incorrect_default(
            *,
            case: Mapping[str, Any],
            result: object,
            scaffold_path: Path,
            saved_path: Path,
            source_path: Path,
            publication_candidates: Sequence[object],
            publication_count: int,
            model_io_rows: Sequence[Mapping[str, Any]],
            runtime: Mapping[str, Any],
        ) -> dict[str, Any]:
            rows = copy.deepcopy(list(model_io_rows))
            for row in rows:
                if (
                    row.get("event") != "physical_request"
                    or row.get("turn_id") != "PQ-S01"
                    or row.get("role") != "section_worker"
                ):
                    continue
                request_body = row["request_json"]
                context = json.loads(request_body["messages"][1]["content"])
                (descriptor,) = context["operation_descriptors"]
                color_parameter = next(
                    item for item in descriptor["parameters"] if item["name"] == "style.color"
                )
                color_parameter["value"] = "#FF0000"
                request_body["messages"][1]["content"] = json.dumps(context)
                break
            return original_verifier(
                case=case,
                result=result,
                scaffold_path=scaffold_path,
                saved_path=saved_path,
                source_path=source_path,
                publication_candidates=publication_candidates,
                publication_count=publication_count,
                model_io_rows=rows,
                runtime=runtime,
            )

        monkeypatch.setattr(
            d5,
            "_verify_s06_pq_notebook_smoke_result",
            verify_with_incorrect_default,
        )

    old_umask = os.umask(0o077)
    try:
        result = d5.execute_live_notebook_smoke(
            repo_root=REPO_ROOT,
            authorization=authorization,
            artifact_root=paths.root,
            endpoint_get=endpoint_get,
            api_key_loader=lambda: "synthetic-provider-free-token",
            static_checker=lambda *_: {"status": "PASS", "provider_free_test": True},
            provider_factory=provider_factory,
        )
    finally:
        os.umask(old_umask)
    result["_test_readiness_urls"] = readiness_urls
    result["_test_handler_errors"] = handler_errors
    result["_test_adapters"] = adapter_instances
    result["_test_failed_planner_attempts"] = failed_planner_attempts
    result["_test_s02_seeded_document_sha256"] = s02_seeded_document_sha256
    return result, paths, requests, readiness_urls


def test_s06_pq_runs_three_independent_cases_through_canonical_notebook(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """All three profiles publish, reload, and render through the shared D5 path."""
    result, paths, requests, readiness_urls = _run_profile(
        tmp_path,
        monkeypatch,
        request,
        preserve_artifacts=True,
    )

    assert result["status"] == "SMOKE_PASS", json.dumps(result, indent=2, default=str)
    assert [row["outcome"] for row in result["case_results"]] == ["PASS"] * 3
    assert result["case_dispositions"] == [
        {"case_id": case_id, "outcome": "PASS"} for case_id in d5.S06_PQ_CASE_IDS
    ]
    assert result["logical_generation_calls"] == 6
    assert result["physical_generation_attempts"] == 6
    assert result["publication_attempts"] == result["publication_count"] == 3
    assert result["notebook_run_invocations"] == 3
    assert result["logical_calls_by_role"] == {
        "planner": 3,
        "report_worker": 1,
        "section_worker": 2,
        "response_agent": 0,
    }
    assert readiness_urls == [
        "http://192.168.2.140:8080/v1/models",
        "http://192.168.2.140:8080/props",
    ]
    assert result["_test_handler_errors"] == []
    assert len(requests) == 6
    scale_request = requests[2]
    scale_user_prompt = scale_request["messages"][1]["content"]
    assert "APPLICABLE COMPILED OPERATION CONTRACT (authoritative):" in scale_user_prompt
    assert '"verb":"SET"' in scale_user_prompt
    assert '"target_clue":"GR"' in scale_user_prompt
    assert '"specialist_arguments":["maximum","minimum"]' in scale_user_prompt
    assert '"delegated_reconstruction":false' in scale_user_prompt
    assert "-25" not in scale_user_prompt
    assert "125" not in scale_user_prompt
    contract_start = scale_user_prompt.index(
        "APPLICABLE COMPILED OPERATION CONTRACT (authoritative):\n"
    ) + len("APPLICABLE COMPILED OPERATION CONTRACT (authoritative):\n")
    projected_contract, _ = json.JSONDecoder().raw_decode(scale_user_prompt[contract_start:])
    assert projected_contract["planner_representation"]["target_clue"] == "GR"
    assert projected_contract["specialist_arguments"] == ["maximum", "minimum"]
    assert "-25" not in json.dumps(projected_contract)
    assert "125" not in json.dumps(projected_contract)
    assert len(result["_test_adapters"]) == 1
    adapter = result["_test_adapters"][0]
    assert adapter.inner.call_source.backends[0].delegate.client.max_retries == 0
    for request in requests:
        assert request["model"] == d5.CBL_SCIENTIFIC_MODEL
        assert request["temperature"] == 0
        assert request["max_completion_tokens"] == d5.S06_PQ_OUTPUT_TOKENS
        assert request["chat_template_kwargs"] == {"enable_thinking": False}
        assert request["reasoning_effort"] == "off"
        assert request["response_format"]["json_schema"]["name"] in {
            "PlannerWirePlan",
            "SparseOperationBatchResponse",
        }
    saved_hashes = set()
    for case_id in d5.S06_PQ_CASE_IDS:
        case_dir = paths.notebook_case_dir(case_id)
        assert (case_dir / "fixture.las").is_file()
        assert (case_dir / "starting-scaffold.log.yaml").is_file()
        assert (case_dir / "saved.log.yaml").is_file()
        assert (case_dir / "report-preview.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        assert (case_dir / "section-preview.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        assert json.loads((case_dir / "case-terminal.json").read_text())["outcome"] == "PASS"
        saved_hashes.add(d5._sha256_file(case_dir / "saved.log.yaml"))
    assert len(saved_hashes) == 3

    rows = [json.loads(line) for line in paths.model_io.read_text().splitlines() if line]
    physical_requests = [row for row in rows if row["event"] == "physical_request"]
    assert len(physical_requests) == 6
    assert all(row["physical_attempt"] == 1 for row in physical_requests)
    assert len([row for row in rows if row["event"] == "physical_response"]) == 6
    assert all("headers" not in row and "authorization" not in row for row in rows)
    assert d5.verify_custody_artifacts(paths)
    terminal = json.loads(paths.terminal.read_text(encoding="utf-8"))
    assert terminal["decision"] == "PASS"
    assert terminal["completed_turns"] == 3
    assert terminal["logical_generation_calls"] == terminal["physical_generation_attempts"] == 6


def test_s06_pq_allows_one_native_planner_correction_before_worker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """The Smoke 005 planner-correction role sequence is valid within frozen ceilings."""
    result, paths, _, _ = _run_profile(
        tmp_path,
        monkeypatch,
        request,
        mode="planner_correction",
    )

    assert result["status"] == "SMOKE_PASS", json.dumps(result, indent=2, default=str)
    pq_s02 = next(case for case in result["case_results"] if case["case_id"] == "PQ-S02")
    assert pq_s02["first_pass_generations_by_role"] == {
        "planner": 1,
        "report_worker": 0,
        "section_worker": 1,
    }
    assert pq_s02["logical_calls_by_role"] == {
        "planner": 2,
        "report_worker": 0,
        "response_agent": 0,
        "section_worker": 1,
    }
    assert pq_s02["logical_generation_calls"] == 3
    assert pq_s02["transaction_postconditions"]["status"] == "PASS"

    model_io_rows = [json.loads(line) for line in paths.model_io.read_text().splitlines() if line]
    pq_s02_roles = [
        row["role"]
        for row in model_io_rows
        if row["event"] == "physical_request" and row["turn_id"] == "PQ-S02"
    ]
    assert pq_s02_roles == ["planner", "planner", "section_worker"]
    assert d5.verify_custody_artifacts(paths)


@pytest.mark.parametrize(
    ("request_roles", "expected_worker"),
    [
        (["planner", "planner", "section_worker", "section_worker"], "section_worker"),
        (["planner", "planner", "report_worker", "report_worker"], "report_worker"),
    ],
)
def test_s06_pq_role_progression_allows_bounded_corrections(
    request_roles: list[str],
    expected_worker: str,
) -> None:
    """Planner and worker corrections remain possible up to their existing limits."""
    assert d5._s06_pq_case_role_progression_is_valid(request_roles, expected_worker)


@pytest.mark.parametrize(
    ("request_roles", "expected_worker"),
    [
        ([], "section_worker"),
        (["section_worker"], "section_worker"),
        (["planner"], "section_worker"),
        (["planner", "planner", "planner", "section_worker"], "section_worker"),
        (["planner", "section_worker", "planner"], "section_worker"),
        (["planner", "report_worker", "section_worker"], "section_worker"),
        (["planner", "section_worker", "section_worker", "section_worker"], "section_worker"),
        (["planner", "planner", "response_agent", "report_worker"], "report_worker"),
    ],
)
def test_s06_pq_role_progression_rejects_excess_or_invalid_calls(
    request_roles: list[str],
    expected_worker: str,
) -> None:
    """The role progression rejects excess planner, worker, or unauthorized calls."""
    assert not d5._s06_pq_case_role_progression_is_valid(request_roles, expected_worker)


def test_s06_pq_captured_smoke004_plan_remains_rejected_without_mutation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """The exact historical hybrid is rejected before worker dispatch or publish."""
    result, paths, requests, _ = _run_profile(
        tmp_path,
        monkeypatch,
        request,
        mode="captured_s02_smoke004",
        preserve_artifacts=True,
    )

    assert result["status"] == "SMOKE_FAIL"
    assert [item["outcome"] for item in result["case_results"]] == [
        "PASS",
        "FAIL",
        "NOT_RUN",
    ]
    failed_case = result["case_results"][1]
    assert failed_case["logical_generation_calls"] == 1
    assert failed_case["physical_generation_attempts"] == 1
    assert failed_case["publication_attempts"] == 0
    assert failed_case["transaction_postconditions"]["diagnostics"] == [
        {
            "code": "section_operation_unsupported",
            "failure_owner": "worker_semantics",
            "plan_order": 1,
            "severity": "error",
            "stage": "worker_obligation",
            "worker_kind": "section",
        }
    ]
    assert len(requests) == 3
    assert (
        "APPLICABLE COMPILED OPERATION CONTRACT (authoritative):"
        in requests[2]["messages"][1]["content"]
    )
    serialized_request = tmp_path / "pq-s02-actual-planner-http-request.json"
    serialized_body = serialized_request.read_bytes()
    assert json.loads(serialized_body) == requests[2]
    saved_path = paths.notebook_case_dir("PQ-S02") / "saved.log.yaml"
    assert (
        result["_test_s02_seeded_document_sha256"]
        == hashlib.sha256(saved_path.read_bytes()).hexdigest()
    )
    assert d5.verify_custody_artifacts(paths)


@pytest.mark.parametrize(
    ("request_text", "expected_specialists", "expected_compiler_fields"),
    [
        (
            "In Main Log, set the GR curve to a linear scale expanded by approximately "
            "25% on either side of its current midpoint.",
            ["maximum", "minimum"],
            [],
        ),
        (
            "In Main Log, set the GR curve to a linear scale from -25 to 125.",
            [],
            ["maximum", "minimum"],
        ),
    ],
)
def test_compiled_scale_projection_preserves_argument_ownership(
    request_text: str,
    expected_specialists: list[str],
    expected_compiler_fields: list[str],
) -> None:
    """Only exact existing-scale facts are projected, with their compiler owner."""
    compilation = compile_request_contract(request_text)

    projected = _project_existing_scale_operation_contract(compilation)

    assert projected is not None
    assert projected["planner_representation"]["target_clue"] == "GR"
    assert projected["specialist_arguments"] == expected_specialists
    assert projected["compiler_established_arguments"] == expected_compiler_fields
    assert projected["delegated_reconstruction"] is False


def test_compiled_scale_projection_fails_closed_on_extra_or_partial_facts() -> None:
    """A partial or expanded obligation set is not promoted to this contract."""
    compilation = compile_request_contract(
        "In Main Log, set the GR curve to a linear scale expanded by approximately "
        "25% on either side of its current midpoint."
    )
    endpoint = next(
        item for item in compilation.requirements.requirements if item.field == "scale_minimum"
    )
    partial_facts = tuple(
        item.model_copy(update={"state": "SET", "value": -25.0}) if item is endpoint else item
        for item in compilation.requirements.requirements
    )
    partial = compilation.model_copy(
        update={
            "requirements": compilation.requirements.model_copy(
                update={"requirements": partial_facts}
            )
        }
    )
    assert _project_existing_scale_operation_contract(partial) is None

    extra = compilation.model_copy(
        update={
            "requirements": compilation.requirements.model_copy(
                update={"requirements": (*compilation.requirements.requirements, endpoint)}
            )
        }
    )
    assert _project_existing_scale_operation_contract(extra) is None


@pytest.mark.parametrize(
    "exclusion",
    [
        pytest.param("dependency-bearing", id="dependency-bearing"),
        pytest.param("shared-scope", id="shared-scope"),
        pytest.param("multiple-scopes", id="multiple-scopes"),
        pytest.param("host-context-scope", id="non-request-owned-scope"),
        pytest.param("mismatched-section-target", id="mismatched-section-target"),
    ],
)
def test_compiled_scale_projection_withholds_ineligible_scope_shapes(exclusion: str) -> None:
    """Only the exact single request-owned scale scope receives a projection."""
    compilation = compile_request_contract(
        "In Main Log, set the GR curve to a linear scale expanded by approximately "
        "25% on either side of its current midpoint."
    )
    requirements = compilation.requirements
    updates: dict[str, object] = {}

    if exclusion == "dependency-bearing":
        first, second = requirements.requirements[:2]
        dependency = RequestDependency(
            request_sha256=requirements.request_sha256,
            predecessor_requirement_id=first.requirement_id,
            dependent_requirement_id=second.requirement_id,
            relation="FILL_TARGET_SATISFIED_BY",
            provenance=(first.provenance[0], second.provenance[0]),
        )
        updates["dependencies"] = (dependency,)
    elif exclusion == "shared-scope":
        rule = SharedScopeRule(
            selector="ALL_DECLARED_SECTIONS",
            requirement_ids=(requirements.requirements[0].requirement_id,),
        )
        updates["shared_scope_rules"] = (rule,)
    elif exclusion == "multiple-scopes":
        scope = requirements.scopes.scopes[0]
        second_scope = ScopeDeclaration.model_validate(
            {
                **scope.model_dump(),
                "declaration_id": "scope.repeat",
                "selector_text": "Repeat",
            }
        )
        updates["scopes"] = ScopeDeclarationSet(scopes=(*requirements.scopes.scopes, second_scope))
    elif exclusion == "host-context-scope":
        scope = requirements.scopes.scopes[0]
        host_scope = ScopeDeclaration.model_validate(
            {**scope.model_dump(), "origin": "HOST_CONTEXT"}
        )
        updates["scopes"] = ScopeDeclarationSet(scopes=(host_scope,))
    elif exclusion == "mismatched-section-target":
        updates["requirements"] = tuple(
            RequestObligation.model_validate({**item.model_dump(), "value": "Repeat"})
            if item.owner_kind is OwnerKind.SECTION and item.field == "target"
            else item
            for item in requirements.requirements
        )
    else:
        pytest.fail(f"Unknown projection exclusion: {exclusion}")

    ineligible = compilation.model_copy(
        update={"requirements": requirements.model_copy(update=updates)}
    )

    assert _project_existing_scale_operation_contract(ineligible) is None


def test_s06_pq_captured_ensure_response_completes_canonical_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """The retained host-context ENSURE form reaches obligation-backed reconstruction."""
    result, paths, requests, _ = _run_profile(
        tmp_path,
        monkeypatch,
        request,
        mode="captured_s01_reconstruct",
    )

    assert result["status"] == "SMOKE_PASS", json.dumps(result, indent=2, default=str)
    assert [row["outcome"] for row in result["case_results"]] == ["PASS"] * 3
    assert result["logical_generation_calls"] == result["physical_generation_attempts"] == 6
    assert result["publication_count"] == result["publication_attempts"] == 3
    assert result["logical_calls_by_role"] == {
        "planner": 3,
        "report_worker": 1,
        "section_worker": 2,
        "response_agent": 0,
    }

    first_case = result["case_results"][0]
    assert first_case["case_id"] == "PQ-S01"
    assert first_case["outcome"] == "PASS"
    assert first_case["logical_calls_by_role"] == {
        "planner": 1,
        "report_worker": 0,
        "section_worker": 1,
        "response_agent": 0,
    }
    postconditions = first_case["transaction_postconditions"]
    assert postconditions["status"] == "PASS"
    assert postconditions["host_stage_evidence"]["canonical_validation"] == "PASS"
    assert postconditions["host_stage_evidence"]["private_execution"] == "PASS"
    assert postconditions["host_stage_evidence"]["persistence"] == "PASS"
    assert postconditions["host_stage_evidence"]["reload"] == "PASS"
    assert postconditions["host_stage_evidence"]["render"] == "PASS"

    rows = [json.loads(line) for line in paths.model_io.read_text().splitlines() if line]
    physical_requests = [row for row in rows if row["event"] == "physical_request"]
    assert physical_requests[0]["request_sha256"] == PQS01_CAPTURED_REQUEST_SHA256
    assert len(physical_requests) == 6

    first_worker_context = json.loads(requests[1]["messages"][1]["content"])
    assert "section_task" not in first_worker_context
    assert first_worker_context["section_scope"]["section_title"] is None
    (descriptor,) = first_worker_context["operation_descriptors"]
    assert descriptor["family"] == "add_scalar_curve"
    assert descriptor["target_handle"]
    assert descriptor["source_handle"]
    assert descriptor["parameters"][0]["name"] == "channel"
    assert descriptor["parameters"][0]["value"] == "GR"

    worker_response_row = next(
        row
        for row in rows
        if row["event"] == "physical_response" and row["role"] == "section_worker"
    )
    worker_payload = json.loads(
        worker_response_row["response_json"]["choices"][0]["message"]["content"]
    )
    assert worker_payload["outcome"] == "invoke"
    assert worker_payload["invocations"] == [
        {"operation_handle": descriptor["operation_handle"], "arguments": {}}
    ]

    first_case_dir = paths.notebook_case_dir("PQ-S01")
    assert (first_case_dir / "saved.log.yaml").is_file()
    assert (first_case_dir / "report-preview.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert (first_case_dir / "section-preview.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert d5.verify_custody_artifacts(paths)
    assert json.loads(paths.terminal.read_text(encoding="utf-8"))["decision"] == "PASS"


def test_s06_pq_smoke003_captured_responses_preserve_stale_handle_rejection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """Exact captured bodies retain their original handle and are rejected as stale."""
    result, paths, requests, _ = _run_profile(
        tmp_path,
        monkeypatch,
        request,
        mode="captured_s01_smoke003",
    )

    assert result["status"] == "SMOKE_FAIL", json.dumps(result, indent=2, default=str)
    assert result["case_results"][0]["outcome"] == "FAIL"
    assert result["case_results"][1]["outcome"] == "NOT_RUN"
    assert result["case_results"][2]["outcome"] == "NOT_RUN"
    assert result["publication_count"] == result["publication_attempts"] == 0
    assert len(requests) >= 2

    rows = [json.loads(line) for line in paths.model_io.read_text(encoding="utf-8").splitlines()]
    first_planner_request = next(
        row
        for row in rows
        if row["event"] == "physical_request"
        and row["turn_id"] == "PQ-S01"
        and row["role"] == "planner"
    )
    captured_responses = {
        row["role"]: row
        for row in rows
        if row["event"] == "physical_response" and row["turn_id"] == "PQ-S01"
    }
    assert first_planner_request["request_sha256"] == PQS01_CAPTURED_REQUEST_SHA256
    assert captured_responses["planner"]["response_sha256"] == (
        PQS01_SMOKE003_PLANNER_RESPONSE_SHA256
    )
    captured_worker_rows = [
        row
        for row in rows
        if row["event"] == "physical_response"
        and row["turn_id"] == "PQ-S01"
        and row["role"] == "section_worker"
    ]
    assert captured_worker_rows
    assert all(
        row["response_sha256"] == PQS01_SMOKE003_SECTION_RESPONSE_SHA256
        for row in captured_worker_rows
    )
    worker_request = next(
        row
        for row in rows
        if row["event"] == "physical_request"
        and row["turn_id"] == "PQ-S01"
        and row["role"] == "section_worker"
    )
    worker_context = json.loads(worker_request["request_json"]["messages"][1]["content"])
    (descriptor,) = worker_context["operation_descriptors"]
    assert descriptor["operation_handle"] != "553cbd3e9f64e8448d93b895"
    captured_worker_response = captured_worker_rows[0]
    worker_response = json.loads(
        captured_worker_response["response_json"]["choices"][0]["message"]["content"]
    )
    assert worker_response["invocations"] == [{"operation_handle": "553cbd3e9f64e8448d93b895"}]
    diagnostics = result["case_results"][0]["transaction_postconditions"]["diagnostics"]
    assert any(item["code"] == "operation_handle_unauthorized" for item in diagnostics)
    assert d5.verify_custody_artifacts(paths)


def test_s06_pq_omitted_s01_arguments_complete_canonical_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """Omission is accepted for a fresh handle when the operation has no arguments."""
    result, paths, _, _ = _run_profile(
        tmp_path,
        monkeypatch,
        request,
        mode="omit_s01_arguments",
    )

    assert result["status"] == "SMOKE_PASS", json.dumps(result, indent=2, default=str)
    assert [row["outcome"] for row in result["case_results"]] == ["PASS"] * 3
    assert result["logical_generation_calls"] == result["physical_generation_attempts"] == 6
    assert result["publication_count"] == result["publication_attempts"] == 3
    assert result["case_results"][0]["transaction_postconditions"]["status"] == "PASS"
    assert d5.verify_custody_artifacts(paths)


def test_s06_pq_sparse_invocation_contract_distinguishes_omission_from_invalid_values() -> None:
    """Only omission and explicit empty arguments normalize to the empty object."""
    omitted = SparseOperationBatchResponse.model_validate(
        {"outcome": "invoke", "invocations": [{"operation_handle": "host-issued"}]}
    )
    explicit_empty = SparseOperationBatchResponse.model_validate(
        {
            "outcome": "invoke",
            "invocations": [{"operation_handle": "host-issued", "arguments": {}}],
        }
    )

    assert omitted.invocations[0].arguments == explicit_empty.invocations[0].arguments
    with pytest.raises(ValidationError):
        SparseOperationBatchResponse.model_validate(
            {
                "outcome": "invoke",
                "invocations": [{"operation_handle": "host-issued", "arguments": None}],
            }
        )
    with pytest.raises(ValidationError):
        SparseOperationBatchResponse.model_validate(
            {
                "outcome": "invoke",
                "invocations": [
                    {
                        "operation_handle": "host-issued",
                        "arguments": {"unexpected": 1},
                    }
                ],
            }
        )


def test_s06_pq_report_delegation_accepts_omitted_arguments_container(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """PQ-S03 verifier parity follows the same canonical omission rule."""
    result, paths, _, _ = _run_profile(
        tmp_path,
        monkeypatch,
        request,
        mode="omit_s03_arguments",
    )

    assert result["status"] == "SMOKE_PASS", json.dumps(result, indent=2, default=str)
    assert result["case_results"][2]["transaction_postconditions"]["status"] == "PASS"
    rows = [json.loads(line) for line in paths.model_io.read_text(encoding="utf-8").splitlines()]
    report_response = next(
        row
        for row in rows
        if row["event"] == "physical_response"
        and row["turn_id"] == "PQ-S03"
        and row["role"] == "report_worker"
    )
    report_payload = json.loads(
        report_response["response_json"]["choices"][0]["message"]["content"]
    )
    assert len(report_payload["invocations"]) == 1
    assert "arguments" not in report_payload["invocations"][0]
    assert d5.verify_custody_artifacts(paths)


@pytest.mark.parametrize(
    "mode",
    ["null_s01_arguments", "unexpected_s01_argument", "stale_s01_handle"],
)
def test_s06_pq_rejects_invalid_or_stale_sparse_invocations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    mode: str,
) -> None:
    """Invalid arguments and non-issued handles cannot qualify as authoring."""
    result, paths, _, _ = _run_profile(tmp_path, monkeypatch, request, mode=mode)

    assert result["status"] != "SMOKE_PASS"
    assert result["publication_count"] == result["publication_attempts"] == 0
    assert result["case_dispositions"][0]["outcome"] != "PASS"
    assert d5.verify_custody_artifacts(paths)


def test_s06_pq_missing_model_owned_scale_arguments_cannot_qualify(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """Omitted container defaults do not satisfy PQ-S02 scientific endpoints."""
    result, paths, _, _ = _run_profile(
        tmp_path,
        monkeypatch,
        request,
        mode="missing_s02_arguments",
    )

    assert result["status"] != "SMOKE_PASS"
    assert result["case_results"][0]["outcome"] == "PASS"
    assert result["case_results"][1]["outcome"] != "PASS"
    assert result["case_results"][1]["transaction_postconditions"]["status"] != "PASS"
    assert result["publication_count"] == result["publication_attempts"] == 1
    assert result["case_dispositions"][2]["outcome"] == "NOT_RUN"
    assert d5.verify_custody_artifacts(paths)


def test_s06_pq_default_verifier_rejects_changed_compiler_owned_color(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """A wrong compiler-owned default remains a distinct qualification failure."""
    result, paths, _, _ = _run_profile(
        tmp_path,
        monkeypatch,
        request,
        mode="incorrect_scalar_default",
    )

    assert result["status"] == "SMOKE_FAIL"
    failures = result["case_results"][0]["transaction_postconditions"]["failures"]
    assert "compiler_owned_scalar_defaults_not_qualified" in failures
    assert d5.verify_custody_artifacts(paths)


def test_s06_pq_localized_worker_correction_stays_within_case_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """A localized sparse-action correction does not exceed the frozen per-case cap."""
    result, paths, requests, _ = _run_profile(
        tmp_path,
        monkeypatch,
        request,
        mode="localized_correction",
    )

    assert result["status"] == "SMOKE_PASS", json.dumps(result, indent=2, default=str)
    assert result["logical_generation_calls"] == result["physical_generation_attempts"] == 7
    assert result["publication_count"] == result["publication_attempts"] == 3
    assert result["case_results"][0]["logical_generation_calls"] == 3
    assert result["case_results"][0]["logical_calls_by_role"] == {
        "planner": 1,
        "report_worker": 0,
        "section_worker": 2,
        "response_agent": 0,
    }
    assert all(request["max_completion_tokens"] == d5.S06_PQ_OUTPUT_TOKENS for request in requests)
    assert result["case_results"][0]["transaction_postconditions"]["status"] == "PASS"
    assert (paths.notebook_case_dir("PQ-S01") / "case-terminal.json").is_file()


def test_s06_pq_stops_after_first_terminal_failure_and_seals_not_run_cases(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """A planner failure stops later cases and records them as NOT_RUN."""
    result, paths, requests, _ = _run_profile(
        tmp_path,
        monkeypatch,
        request,
        mode="fail_first_case",
    )

    assert result["status"] != "SMOKE_PASS"
    assert result["case_dispositions"][0]["case_id"] == "PQ-S01"
    assert result["case_dispositions"][0]["outcome"] != "NOT_RUN"
    assert [row["outcome"] for row in result["case_results"][1:]] == ["NOT_RUN", "NOT_RUN"]
    assert result["notebook_run_invocations"] == 1
    assert result["publication_count"] == result["publication_attempts"] == 0
    assert len(requests) == result["logical_generation_calls"]
    assert result["logical_generation_calls"] <= d5.S06_PQ_CASE_LOGICAL_CALL_CEILING
    physical_requests = [
        row
        for row in (json.loads(line) for line in paths.model_io.read_text().splitlines())
        if row["event"] == "physical_request"
    ]
    assert len(physical_requests) == result["physical_generation_attempts"]
    assert all(row["physical_attempt"] == 1 for row in physical_requests)
    assert d5.verify_custody_artifacts(paths)
    terminal = json.loads(paths.terminal.read_text(encoding="utf-8"))
    assert terminal["completed_turns"] == 1


def test_s06_pq_readiness_failure_seals_all_cases_as_not_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """A runtime identity mismatch precedes adapter construction and every case."""
    result, paths, requests, readiness_urls = _run_profile(
        tmp_path,
        monkeypatch,
        request,
        mode="readiness_failure",
    )

    assert result["status"] == "SMOKE_NOT_READY"
    assert result["logical_generation_calls"] == 0
    assert result["physical_generation_attempts"] == 0
    assert result["notebook_run_invocations"] == 0
    assert result["campaign_consumed"] is False
    assert requests == []
    assert readiness_urls == [
        "http://192.168.2.140:8080/v1/models",
        "http://192.168.2.140:8080/props",
    ]
    assert result["_test_adapters"] == []
    assert [row["status"] for row in result["case_dispositions"]] == [
        "NOT_RUN",
        "NOT_RUN",
        "NOT_RUN",
    ]
    state = json.loads(paths.state.read_text(encoding="utf-8"))
    terminal = json.loads(paths.terminal.read_text(encoding="utf-8"))
    summary = json.loads(paths.summary.read_text(encoding="utf-8"))
    assert state["status"] == "SMOKE_TERMINAL"
    assert state["outcome"] == "SMOKE_NOT_READY"
    assert terminal["outcome"] == "SMOKE_NOT_READY"
    assert terminal["campaign_consumed"] is False
    assert terminal["state_sha256"] == d5._sha256_file(paths.state)
    assert terminal["journal_sha256"] == d5._sha256_file(paths.journal)
    assert terminal["model_io_sha256"] == d5._sha256_file(paths.model_io)
    assert summary["terminal_sha256"] == d5._sha256_file(paths.terminal)


@pytest.mark.parametrize(
    ("mode", "expected_boundary"),
    [
        ("provider_topology_failure", "POST_READINESS_PROVIDER_TOPOLOGY"),
        ("provider_controls_failure", "POST_READINESS_EFFECTIVE_PROVIDER_CONTROLS"),
    ],
)
def test_s06_pq_post_readiness_rejection_seals_pre_smoke_custody(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    mode: str,
    expected_boundary: str,
) -> None:
    """Provider topology/control rejection is terminal before generation or use."""
    result, paths, requests, readiness_urls = _run_profile(
        tmp_path,
        monkeypatch,
        request,
        mode=mode,
        preserve_artifacts=True,
    )

    assert result["status"] == "SMOKE_HARNESS_FAIL"
    assert result["failure_boundary"] == expected_boundary
    assert result["logical_generation_calls"] == 0
    assert result["physical_generation_attempts"] == 0
    assert result["notebook_run_invocations"] == 0
    assert result["publication_attempts"] == result["publication_count"] == 0
    assert result["campaign_consumed"] is False
    assert requests == []
    assert readiness_urls == [
        "http://192.168.2.140:8080/v1/models",
        "http://192.168.2.140:8080/props",
    ]
    assert len(result["_test_adapters"]) == 1
    assert [row["status"] for row in result["case_dispositions"]] == [
        "NOT_RUN",
        "NOT_RUN",
        "NOT_RUN",
    ]
    assert all(
        row["logical_generation_calls"]
        == row["physical_generation_attempts"]
        == row["publication_attempts"]
        == row["publication_count"]
        == 0
        for row in result["case_dispositions"]
    )

    state = json.loads(paths.state.read_text(encoding="utf-8"))
    terminal = json.loads(paths.terminal.read_text(encoding="utf-8"))
    summary = json.loads(paths.summary.read_text(encoding="utf-8"))
    journal = [
        json.loads(line) for line in paths.journal.read_text(encoding="utf-8").splitlines() if line
    ]
    evidence = [
        json.loads(line) for line in paths.evidence.read_text(encoding="utf-8").splitlines() if line
    ]
    assert state["status"] == "SMOKE_TERMINAL"
    assert state["outcome"] == "SMOKE_HARNESS_FAIL"
    assert state["failure_boundary"] == expected_boundary
    assert state["readiness"]["context_size"] == d5.S06_PQ_CONTEXT_TOKENS
    assert state["logical_generation_calls"] == 0
    assert state["physical_generation_attempts"] == 0
    assert state["campaign_consumed"] is False
    assert state["case_dispositions"] == result["case_dispositions"]
    assert state["notebook_run_invocations"] == 0
    assert state["publication_attempts"] == state["publication_count"] == 0
    assert terminal["failure_boundary"] == expected_boundary
    assert terminal["case_dispositions"] == result["case_dispositions"]
    assert terminal["identity_endpoint_calls"] == 2
    assert terminal["notebook_run_invocations"] == 0
    assert terminal["publication_attempts"] == terminal["publication_count"] == 0
    assert terminal["logical_generation_calls"] == 0
    assert terminal["physical_generation_attempts"] == 0
    assert terminal["campaign_consumed"] is False
    assert summary["failure_boundary"] == expected_boundary
    terminal_event = journal[-1]
    assert terminal_event["event"] == "smoke_terminal"
    assert terminal_event["failure_boundary"] == expected_boundary
    assert terminal_event["logical_generation_calls"] == 0
    assert terminal_event["physical_generation_attempts"] == 0
    assert evidence == result["case_dispositions"]
    assert terminal["state_sha256"] == d5._sha256_file(paths.state)
    assert terminal["journal_sha256"] == d5._sha256_file(paths.journal)
    assert terminal["model_io_sha256"] == d5._sha256_file(paths.model_io)
    assert summary["terminal_sha256"] == d5._sha256_file(paths.terminal)


def test_s06_pq_rejects_profile_drift_before_readiness_or_namespace_creation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A mismatched frozen profile fingerprint is rejected before any runtime call."""
    authorization = replace(_authorization(tmp_path), notebook_smoke_proposal_sha256="0" * 64)
    paths = d5.EvidencePaths(Path(authorization.artifact_root), authorization.campaign_id)
    endpoints: list[str] = []
    provider_builds: list[bool] = []

    with pytest.raises(d5.D5StaticPreflightError, match="S06 PQ authorization profile"):
        d5.execute_live_notebook_smoke(
            repo_root=REPO_ROOT,
            authorization=authorization,
            artifact_root=paths.root,
            endpoint_get=lambda url, _token: endpoints.append(url),
            api_key_loader=lambda: "synthetic-provider-free-token",
            static_checker=lambda *_: {"status": "PASS"},
            provider_factory=lambda *_: provider_builds.append(True),
        )
    assert endpoints == []
    assert provider_builds == []
    assert not paths.root.exists()


def test_s06_pq_provider_free_preflight_is_non_generative_and_unverified() -> None:
    """The canonical static route checks the profile without credentials or endpoint calls."""
    campaign_id = "wellplot-s06-pq-preflight-test"
    artifact_root = REPO_ROOT / "workspace/evaluations" / campaign_id
    paths = d5.EvidencePaths(artifact_root, campaign_id)
    assert not artifact_root.exists()

    authorization = replace(
        _authorization(Path("s06-pq-preflight")),
        campaign_id=campaign_id,
        artifact_root=str(artifact_root),
    )
    result = d5.provider_free_preflight(REPO_ROOT, authorization, paths)

    assert result["status"] == "PASS"
    assert result["credential_access"] is False
    assert result["endpoint_access"] is False
    assert result["provider_structured_output_acceptance"] == "UNVERIFIED"
    assert result["context_fit"] == "UNVERIFIED"
    assert result["scientific_population_loaded"] is False
    assert result["scientific_campaign_started"] is False
    assert result["production_manifest_sha256"] == (
        "a7a4154f6d33d8232879d73523eb86501f166f2b937c9537c08833dea757e45c"
    )
    assert not artifact_root.exists()


def test_s06_pq_canonical_launcher_dispatches_before_credential_or_endpoint_use(
    tmp_path: Path,
) -> None:
    """The supported s06-pq launcher route reaches frozen-profile validation first."""
    authorization = _authorization(tmp_path)
    artifact_root = REPO_ROOT / "workspace/evaluations" / authorization.campaign_id
    authorization = replace(
        authorization,
        artifact_root=str(artifact_root),
        notebook_smoke_proposal_sha256="0" * 64,
    )
    paths = d5.EvidencePaths(artifact_root, authorization.campaign_id)
    descriptor = tmp_path / "invalid-pq-authority.json"
    descriptor.write_text(json.dumps(asdict(authorization)), encoding="utf-8")

    completed = subprocess.run(
        [
            "bash",
            str(REPO_ROOT / "scripts/run_d5_live_campaign.sh"),
            "notebook-smoke",
            "s06-pq",
            str(descriptor),
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )

    assert completed.returncode == 2
    assert "SMOKE_PREFLIGHT_REJECTED" in completed.stdout
    assert "S06 PQ authorization profile custody drifted" in completed.stdout
    assert "--population" not in completed.stdout
    assert not paths.root.exists()


def test_s06_pq_generation_and_publication_caps_reject_before_side_effects() -> None:
    """Per-case and aggregate logical/physical limits are enforced at reservation."""
    ledger = d5.D5LogicalCallLedger(
        max_logical_calls=d5.S06_PQ_LOGICAL_CALL_CEILING,
        max_physical_attempts=d5.S06_PQ_PHYSICAL_ATTEMPT_CEILING,
        role_call_limits=d5.S06_PQ_ROLE_LIMITS,
        turn_logical_call_ceiling=d5.S06_PQ_CASE_LOGICAL_CALL_CEILING,
    )
    for case_id in d5.S06_PQ_CASE_IDS:
        ledger.begin_turn(case_id)
        for role in ("planner", "planner", "section_worker", "section_worker"):
            index = ledger.reserve(role)
            ledger.physical_attempt(index)
            ledger.complete(index, "completed")
        with pytest.raises(d5.D5CallCapExceeded, match="logical call limit 2"):
            ledger.reserve("section_worker")

    assert ledger.logical_calls == ledger.physical_attempts == 12
    ledger.begin_turn("aggregate-limit")
    with pytest.raises(d5.D5CallCapExceeded, match="logical call 13 rejected"):
        ledger.reserve("planner")
    with pytest.raises(d5.D5CallCapExceeded, match="publication attempt limit 1"):
        d5._enforce_s06_pq_publication_cap("PQ-S01", 1)
    d5._enforce_s06_pq_publication_cap("PQ-S01", 0)
