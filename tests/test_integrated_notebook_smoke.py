"""Provider-free qualification of the dependent notebook turns."""

import asyncio
import json
import os
import sys
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from scripts import nlp_d5_live_semantic_qualification as d5
from tests.test_nlp_d5_live_semantic_qualification import PROJECT_CONFIG, REPO_ROOT
from tests.test_s06_pq_notebook_smoke import _authorization
from tests.test_section_templates import _creation_plan, _scale_plan, _selection

from wellplot.agent.session import AgentSessionConfig


def test_shared_transport_rejects_closed_stale_and_excess_attempts() -> None:
    """Exercise the actual request hook before mocked transport delivery."""

    async def probe() -> None:
        ledger = d5.D5LogicalCallLedger(
            max_logical_calls=2,
            max_physical_attempts=2,
            role_call_limits=d5.INTEGRATED_ROLE_LIMITS,
        )
        observer = d5._PhysicalAttemptObserver()
        observer.callback = ledger.physical_attempt
        deliveries = []
        evidence = []
        observer.bind_model_io(evidence.append)

        def respond(request: httpx.Request) -> httpx.Response:
            deliveries.append(request.content)
            return httpx.Response(200, json={"synthetic": True})

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(respond),
            event_hooks={"request": [observer.on_request], "response": [observer.on_response]},
        ) as client:
            url = "http://mock.invalid/v1/chat/completions"
            with pytest.raises(d5.D5HarnessError, match="no active logical call"):
                await client.post(url, json={})
            ledger.begin_turn("composition")
            observer.set_active_turn("composition")
            index = ledger.reserve("planner")
            observer.logical_call_started({"index": index, "generation_role": "planner"})
            await client.post(url, json={"attempt": 1})
            ledger.complete(index, "completed")
            observer.logical_call_completed({"index": index})
            with pytest.raises(d5.D5CallCapExceeded, match="closed logical call"):
                await client.post(url, json={"attempt": "closed"})
            index = ledger.reserve("planner")
            observer.logical_call_started({"index": index, "generation_role": "planner"})
            await client.post(url, json={"attempt": 2})
            with pytest.raises(d5.D5CallCapExceeded, match="physical attempt 3"):
                await client.post(url, json={"attempt": "excess"})
            ledger.begin_turn("scale")
            with pytest.raises(d5.D5CallCapExceeded, match="different turn"):
                await client.post(url, json={"attempt": "wrong turn"})
            with pytest.raises(d5.D5CallCapExceeded, match="logical call 3"):
                ledger.reserve("planner")
        assert len(deliveries) == ledger.physical_attempts == 2
        assert [row["event"] for row in evidence].count("physical_response") == 2

    asyncio.run(probe())


def test_integrated_amended_stimulus() -> None:
    """Keep the rejected wording distinct from the approved amendment."""
    from wellplot.agent.code_mode.obligations import compile_request_contract

    profile = json.loads((REPO_ROOT / d5.INTEGRATED_PROFILE_PATH).read_bytes())
    request = profile["cases"][1]["request"]
    rejected = request.replace("100 scale in mV", "100 mV scale")
    assert compile_request_contract(rejected).diagnostic_codes == (
        "scale_interpretation_requires_clarification",
    )
    result = compile_request_contract(request)
    assert result.status.value == "EXTRACTION_COMPLETE"
    facts = {item.field: item.value for item in result.requirements.requirements}
    assert (facts["scale_kind"], facts["scale_minimum"], facts["scale_maximum"]) == (
        "linear",
        0.0,
        100.0,
    )


def test_routine_integrated_smoke_is_bound_to_frozen_profile() -> None:
    """Build a local run identity without weakening frozen runtime pins."""
    auth = d5._routine_integrated_smoke_authorization(REPO_ROOT)
    assert auth.authorization_id == d5.ROUTINE_INTEGRATED_SMOKE_ID
    assert auth.notebook_smoke_mode == d5.INTEGRATED_NOTEBOOK_SMOKE_MODE
    assert auth.implementation_checkpoint == d5._git(REPO_ROOT, "rev-parse", "HEAD")
    assert auth.notebook_smoke_proposal_sha256 == d5.INTEGRATED_PROFILE_SHA256
    assert auth.endpoint_identity["model_path_fingerprint_sha256"] == (
        d5.INTEGRATED_ROUTINE_MODEL_PATH_SHA256
    )
    assert d5.CBL_SCIENTIFIC_MODEL_PATH_SHA256 == (
        "d1e1fcee8e4ed5e52f4cd8958e5440c95cf1a9079d8090736156b61e63ad08c5"
    )
    assert auth.notebook_smoke_role_call_limits == d5.INTEGRATED_ROLE_LIMITS
    assert auth.artifact_root.endswith(auth.campaign_id)
    frozen = json.loads((REPO_ROOT / d5.INTEGRATED_PROFILE_PATH).read_text())
    local_manifest = d5._sha256_file(REPO_ROOT / d5.d4.D5_PRODUCTION_MANIFEST_PATH)
    assert (
        d5._load_integrated_profile(REPO_ROOT, auth, allow_routine_engineering_smoke=True)[
            "profile_id"
        ]
        == "PD-F01-INTEGRATED"
    )
    rejection = (
        "integrated profile authority mismatch"
        if local_manifest == frozen["production_manifest_sha256"]
        else "production manifest"
    )
    with pytest.raises(d5.D5StaticPreflightError, match=rejection):
        d5._load_integrated_profile(REPO_ROOT, auth)


def test_notebook_smoke_custody_records_current_manifest_and_worktree() -> None:
    """Future smoke custody records the admitted candidate, not a profile's old pin."""
    auth = d5._routine_integrated_smoke_authorization(REPO_ROOT)
    proposal = json.loads((REPO_ROOT / d5.INTEGRATED_PROFILE_PATH).read_text())
    static = {"status": "PASS"}

    provenance = d5._notebook_smoke_custody_provenance(
        REPO_ROOT,
        auth,
        proposal,
        static,
        is_s06_pq=True,
    )

    assert provenance["implementation_checkpoint"] == auth.implementation_checkpoint
    assert provenance["production_manifest_sha256"] == d5._sha256_file(
        REPO_ROOT / d5.d4.D5_PRODUCTION_MANIFEST_PATH
    )
    assert provenance["production_manifest_sha256"] != proposal["production_manifest_sha256"]
    assert provenance["worktree_porcelain_sha256"] == (
        auth.notebook_smoke_worktree_porcelain_sha256
    )


def test_main_dispatches_descriptor_free_integrated_smoke(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Keep routine smoke on the existing canonical notebook execution call."""
    auth = d5._routine_integrated_smoke_authorization(REPO_ROOT)
    calls = []

    def execute(**kwargs: object) -> dict[str, object]:
        calls.append(kwargs)
        return {"status": "SMOKE_NOT_READY", "reason": "mocked"}

    monkeypatch.setattr(d5, "_routine_integrated_smoke_authorization", lambda _: auth)
    monkeypatch.setattr(d5, "execute_live_notebook_smoke", execute)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "nlp_d5_live_semantic_qualification",
            "--execute-notebook-smoke",
            "--integrated-notebook-profile",
            "--routine-integrated-smoke",
        ],
    )

    assert d5.main() == 0
    assert len(calls) == 1
    assert calls[0]["authorization"] is auth
    assert calls[0]["routine_integrated_smoke"] is True
    output = json.loads(capsys.readouterr().out)
    assert output == {"status": "SMOKE_NOT_READY", "reason": "mocked"}


def test_descriptor_free_routine_route_is_integrated_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Other execution modes still require their explicit descriptor."""
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "nlp_d5_live_semantic_qualification",
            "--execute-notebook-smoke",
            "--integrated-notebook-profile",
        ],
    )
    with pytest.raises(SystemExit) as error:
        d5.main()
    assert error.value.code == 2


@pytest.mark.parametrize("provider_failure", [True, False], ids=["provider-failure", "success"])
def test_integrated_notebook_smoke(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, provider_failure: bool
) -> None:
    """Exercise all three dependent turns across the observed HTTP adapter."""
    auth = _authorization(tmp_path)
    namespace = auth.campaign_id.replace("wellplot-s06-pq", "wellplot-integrated-product")
    root = Path(auth.artifact_root).with_name(namespace)
    auth = replace(
        auth,
        campaign_id=namespace,
        authorization_id=d5.ROUTINE_INTEGRATED_SMOKE_ID,
        artifact_root=str(root),
        notebook_smoke_mode=d5.INTEGRATED_NOTEBOOK_SMOKE_MODE,
        notebook_smoke_proposal_sha256=d5.INTEGRATED_PROFILE_SHA256,
        notebook_smoke_harness_sha256=d5._notebook_smoke_harness_sha256(REPO_ROOT),
        notebook_smoke_role_call_limits=d5.INTEGRATED_ROLE_LIMITS,
        endpoint_identity={
            **auth.endpoint_identity,
            "model_path_fingerprint_sha256": d5.INTEGRATED_ROUTINE_MODEL_PATH_SHA256,
        },
    )
    profile = d5._load_integrated_profile(REPO_ROOT, auth, allow_routine_engineering_smoke=True)
    with pytest.raises(d5.D5StaticPreflightError):
        d5._load_integrated_profile(
            REPO_ROOT, replace(auth, notebook_smoke_proposal_sha256="0" * 64)
        )
    addition = _scale_plan()
    addition["section_tasks"][0]["operations"] = [
        {
            "local_ref": "add_ecgr",
            "scope_ref": "main_pass",
            "verb": "CREATE",
            "object_kind": "binding",
            "semantic_ref": "new_ecgr",
            "target_clue": "CBL",
            "field_values": [],
        }
    ]
    plans = iter([_creation_plan("CBL_Main.dlis", include_vdl=True), _scale_plan(), addition])

    async def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["max_completion_tokens"] == 16384
        if provider_failure:
            return httpx.Response(502, json={"error": {"message": "synthetic terminal failure"}})
        schema = body["response_format"]["json_schema"]["name"]
        if schema == "PlannerWirePlan":
            payload = next(plans)
        elif schema == "ReconstructSectionAction":
            payload = _selection(role_channels={"cbl_amplitude": "CBL", "vdl_waveform": "VDL"})
        else:
            assert schema == "SparseOperationBatchResponse"
            context = json.loads(body["messages"][-1]["content"])
            (descriptor,) = context["operation_descriptors"]
            payload = {
                "outcome": "invoke",
                "invocations": [
                    {"operation_handle": descriptor["operation_handle"], "arguments": {}}
                ],
            }
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"role": "assistant", "content": json.dumps(payload)},
                        "finish_reason": "stop",
                    }
                ]
            },
        )

    def make_http(observer: d5._PhysicalAttemptObserver) -> httpx.AsyncClient:
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(respond),
            event_hooks={"request": [observer.on_request], "response": [observer.on_response]},
        )
        client._platform = "Linux"
        return client

    def provider(repo: Path, artifacts: Path, token: str) -> object:
        return d5.create_live_adapter(
            repo_root=repo,
            artifact_root=artifacts,
            api_key=token,
            project_config=PROJECT_CONFIG,
            base_url="http://mock.invalid/v1",
            model=auth.model,
            provider_name=auth.provider,
            request_options=dict(auth.thinking_control_options),
            require_thinking_control=True,
            notebook_smoke_mode=auth.notebook_smoke_mode,
            max_retries_override=0,
            logical_call_ceiling=12,
            mixed_role_observation=True,
            mixed_role_max_output_tokens=16384,
            session_config=AgentSessionConfig(
                timeout_seconds=900,
                planner_temperature=0,
                temperature=0,
                max_output_tokens=16384,
            ),
            http_client_factory=make_http,
        )

    monkeypatch.setattr(
        d5,
        "_project_props",
        lambda *_: {
            key: value for key, value in auth.endpoint_identity.items() if key != "model_catalog"
        },
    )
    previous_umask = os.umask(0o077)
    try:
        result = d5.execute_live_notebook_smoke(
            repo_root=REPO_ROOT,
            authorization=auth,
            artifact_root=root,
            static_checker=lambda *_: {"status": "PASS"},
            provider_factory=provider,
            api_key_loader=lambda: "synthetic-provider-free-token",
            endpoint_get=lambda *_: {"data": [{"id": profile["runtime"]["model"]}]},
            routine_integrated_smoke=True,
        )
    finally:
        os.umask(previous_umask)
    paths = d5.EvidencePaths(root, namespace)
    if provider_failure:
        assert result["status"] != "SMOKE_PASS"
        assert result["publication_attempts"] == 0
        assert result["physical_generation_attempts"] == 1
        assert [row["outcome"] for row in result["case_dispositions"]][1:] == ["NOT_RUN", "NOT_RUN"]
        assert "synthetic terminal failure" in paths.model_io.read_text()
        return
    assert result["status"] == "SMOKE_PASS", (root, result)
    assert result["notebook_run_invocations"] == 1
    assert result["publication_attempts"] == 3
    assert result["logical_generation_calls"] == result["physical_generation_attempts"] == 6
    for preceding, following in (("composition", "scale"), ("scale", "addition")):
        assert (paths.notebook_case_dir(preceding) / "saved.log.yaml").read_bytes() == (
            paths.notebook_case_dir(following) / "starting.log.yaml"
        ).read_bytes()
    assert (paths.notebook_case_dir("addition") / "final.pdf").read_bytes().startswith(b"%PDF")
