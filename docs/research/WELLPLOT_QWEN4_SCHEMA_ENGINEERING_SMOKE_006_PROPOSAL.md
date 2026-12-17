# Qwen4 Planner-Schema Engineering Smoke 006 Proposal

Status: **PROPOSED_NOT_AUTHORIZED; NOT LAUNCHABLE.** This proposal is a
non-scientific compatibility check for the exact conditional
`PlannerWirePlan` schema. It is not a scientific population or model
competence evaluation.

## Proposed Identity

- Proposed authority: `HA-WELLPLOT-QWEN4-SCHEMA-SMOKE-006`.
- Proposed namespace: `wellplot-qwen4-schema-engineering-smoke-006`.
- Repository and Beads searches found neither identifier in existing records;
  the namespace directory is absent. Both remain proposed, unallocated, and
  unauthorized. No authorization descriptor has been created.
- Profile implementation base: `7a85ba35df9e7f14f6b7d63f8f49eb645886de6b`.
- Future external authority binding must pin the exact published successor
  HEAD, profile/harness fingerprints, production manifest, reviewed worktree,
  runtime identity, and this proposal fingerprint. The executing checkpoint
  is intentionally not self-referenced in this proposal.

## Objective and Stimulus

Establish that the accepted Qwen4 serving runtime accepts the exact current
planner JSON Schema and returns a response that passes local `_PlannerWirePlan`
typed validation. The smoke ends at the existing planner trace stop, before
post-processing, worker dispatch, reconciliation, publication, or rendering.

Exact source-free request:

```text
Set the report metadata to:
Well: CBL Engineering Smoke
```

Request SHA-256:
`4a664d05a840afd04e1d3442039af63d50af69bbd1560c045ef6baecb7518cfc`.

Provider-free compilation records `EXTRACTION_COMPLETE`, one explicit
`report_metadata` anchor (`Well: CBL Engineering Smoke`, byte span 28–55), and
one report-owned `metadata` SET obligation with value `CBL Engineering Smoke`.
There are no source, section, scope, dependency, or sparse-projection
obligations. The profile fails closed if this exact compilation shape changes.

## Existing Route and Invocation

Reuse the canonical D5 planner-only executor, `SemanticPlanner.plan`,
`create_live_adapter`, non-generative readiness, `PLANNER_GENERATION_PASS`
trace stop, logical/physical ledger, and `D5SmokeCustody`. No second executor
or provider abstraction is introduced.

After a future explicit authority and launch readiness, the canonical
invocations are:

```bash
scripts/run_d5_live_campaign.sh preflight qwen4-schema "$AUTH_JSON"
scripts/run_d5_live_campaign.sh planner-smoke qwen4-schema "$AUTH_JSON"
```

The preflight must pass on the exact canonical checkout and reviewed worktree
before credentials or endpoint access. The authorization descriptor is a
future external artifact; this proposal does not create it. The profile is
rejected on scientific, notebook-smoke, or any non-`qwen4-schema` route.

## Runtime and Controls

- Provider: `openai_compat`.
- OpenAI-compatible base URL: `http://192.168.2.140:8080/v1`.
- Model: `qwen4-35b-a3b-ud-q4_k_xl`.
- Serving build: `PolyStrata 0.1.66`; active context: 65,536; slots: 1.
- Model-path fingerprint:
  `d1e1fcee8e4ed5e52f4cd8958e5440c95cf1a9079d8090736156b61e63ad08c5`.
- Chat-template SHA-256:
  `50383841da44f207c2963a785171af043576cd160e905140878537cf72dd4e78`.
- Normalized runtime-defaults SHA-256:
  `2e086e33a95c7d0b2077a1ffc7185fc47e261cec3ec4b23e637722892bc68b4e`.
- Project configuration SHA-256:
  `14357a627f060572e73a822ab9efe9ed3a6cca6727b7247361a2a5adfa5bd498`.
- GGUF byte identity remains unavailable and must not be inferred.
- OpenAI SDK version: `2.34.0`; structured output: `json_schema`.
- Temperature: 0; thinking disabled with
  `chat_template_kwargs.enable_thinking=false` and `reasoning_effort=off`.
- Output control: `max_completion_tokens=16384`; timeout: 900 seconds.
- SDK retries: 0.

The exact current schema SHA-256 is
`0dd988c658139321e3862dd526210a560adf71b2631eaf95863831eecb35b773`.
The provider-free adapter test observed one POST to
`/v1/chat/completions` with the model, temperature, output ceiling, thinking
controls, and schema above; it asserts that `max_tokens` is absent. No
serialized request body is retained by the test artifacts; the captured
model-I/O ledger retains the request digest.

### Successor Adapter Compatibility Binding

The bounded IR-02 corrective at source checkpoint
`9b39aef090598cdd5940261881c9c34265deba5a` restores selection of the exact
existing CBL scientific thinking-control mapping when the scientific factory
supplies it without a smoke-profile marker. Exact option validation remains
in force; this does not permit arbitrary controls. The Qwen4 schema profile
continues to require its explicit profile marker and its pinned one-call
limit. The current successor D5 runner SHA-256 is
`a7e21bbb1e9d0480da084eee0ae94b2fb52bcf657bf985e00c1928ad3be2a5b3`; the
complete scientific harness bundle SHA-256 is
`bdebf4aad581fd39cebfd9c2a9a9abafd40ef3c9e1653eaacb287a6d90e8692f`. Any
future execution descriptor must bind the published successor HEAD and these
fingerprints. Smoke 006 remains proposed, unallocated, and unauthorized.

## Authorization Profile Pins

The existing D5 authorization parser and fixed Qwen4 profile validate:

- `planner_smoke_profile=qwen4_schema_qualification`.
- `planner_smoke_mode=planner_only` and case ID
  `K06-PLANNER-SCHEMA-COMPAT`.
- Exact stimulus digest, empty source inventory, and source-free summary.
- Exact provider/model/runtime identity, project configuration, output schema,
  thinking controls, zero SDK retries, and frozen production component map.
- Exact runner SHA-256 and current `PlannerWirePlan` schema SHA-256.
- Exact source-free profile fingerprint
  `ee3fa7e35ad2eeb6750d8d8e9cdb6dee76bfd4d47f365ab5a09e843f48382f04` and
  empty source-inventory digest
  `f208e527b165a7c0b54e7e806f80d183012cffd4588a24d2e90c8b03a248eb30`.
- Exact reviewed worktree state, executable checkpoint, and a fresh absent
  evidence namespace.

Production manifest SHA-256 remains
`7466b373385a62a7db1a5187bf0fb92aa3299e5aaefa6e0a48af2186cfea8008`.
Planner SHA-256 remains
`947886665b87d5582796f2ee458347b5c5ba13fc36cf5e4119717c60b23db383`.
No production file, prompt, or schema is modified by this profile.

## Limits and Stop Rules

- One planner logical generation and one physical HTTP attempt maximum.
- Zero correction requests may reach the provider; the call cap is enforced
  before a second provider dispatch.
- Zero report-worker, section-worker, or response-agent calls.
- Zero publication attempts.
- A valid `compiled_obligations` response or valid explicit-operation response
  satisfies this narrow transport/local-validation objective; record which
  representation was returned.
- Invalid first output remains the primary failure. If normal planner control
  attempts correction, the protective cap blocks it before transport and
  records that block separately.
- Stop for readiness/identity mismatch, any unexpected generation, invalid
  typed response, custody/cleanup failure, or budget breach. No retry, replay,
  prompt modification, model change, or scientific case use.

The existing `PLANNER_GENERATION_PASS` trace callback stops the planner before
canonical post-processing. `D5SmokeCustody` seals the terminal, state, journal,
logical/physical accounting, and model-I/O evidence. Client cleanup is checked
before terminal completion. Passing this smoke would establish provider
acceptance of this submitted schema instance and local response validation; it
would not prove the provider enforces every `if`/`then`/`else` condition.

## Existing Provider-Free Qualification

No additional test run was performed for this publication. Existing results:

- Qwen4 profile plus frozen binding-smoke regression: 9 passed.
- Existing planner-smoke/control selection: 25 passed.
- Single-engine convergence: 11 passed.
- Ruff, Python compilation, shell syntax, manifest attestation, and
  single-engine reachability: passed.

The mocked provider-free responses covered both `compiled_obligations` and
explicit operations. The retained invalid response failed local typed
validation; the terminal preserved `INITIAL_PLANNER_RESPONSE/invalid_response`
as primary and separately recorded the correction block before provider
dispatch. The mocked client closed, each case recorded one logical planner
call/one physical attempt and zero retries, and no scientific population or
publication was used.

Available pytest temporary custody artifacts (not a durable sealed archive):

- Delegated response model-I/O SHA-256
  `bcef0748d0631d9180bafe03d8a9f60c9f4a075a24c013e6c64d16918227f588`;
  terminal SHA-256
  `d1e96c521d2d3a4af90cfc7b7cc82c450dc9fb104f121583a0f9b565021ebcdb`.
- Explicit-operation response model-I/O SHA-256
  `2d5609c2debd443e73a86329514fd0807a4a29ab243c4aa7ce9e7ebf9ad83785`;
  terminal SHA-256
  `c5857cb4fd85fb14138c97ddb3d06177a23b4af0e7be9b6e27255b587b0abdda`.
- Invalid first response model-I/O SHA-256
  `88f8950adebba75071b4cfc3067eac580ba42872b2157dad3560367b6e494b70`;
  terminal SHA-256
  `71c0e1863f4bba40c0034e375d891a9525699ceb96f36459f0d81c2fcc641480`.
- All three mock request ledgers bind request SHA-256
  `23ca342f6043c44c8c1c8a521b844ca8c74e00ad4bbc65b5c2bcf18275c73fe5`.

These temporary pytest artifacts are located under
`/tmp/pytest-of-user/pytest-382/test_qwen4_planner_schema_prof{2,3,4}/`.
They retain model-I/O request/response hashes and terminal custody, not the
raw serialized request body. Exact control assertions are retained in
`tests/test_nlp_d5_live_semantic_qualification.py`; the source file and these
artifacts are provider-free evidence, not live provider evidence.

## Historical Isolation and Status

The existing A10, H1, reasoning-mode, notebook-smoke, and scientific routes
retain their prior modes and guards. The Qwen4 profile is statically limited
to the planner-only route and excludes cases, gold, source assets, workers,
publication, and scientific population loading. Campaigns 001–004 and their
terminal outcomes remain unchanged. Scientific Campaign 005 remains proposed,
unallocated, and unauthorized; its scientific inputs and criteria are not
changed by this smoke proposal.

No credentials, endpoint, readiness request, live generation, smoke authority,
authorization descriptor, scientific authority, or C2 activation is included
in this proposal. Keep `well_log_os-bdn.7` IN_PROGRESS.

DRIFT_CHECK: PASS — prepare the isolated schema-compatibility smoke only;
execution requires a distinct future Human Authority authorization and fresh
launch-context readiness.
