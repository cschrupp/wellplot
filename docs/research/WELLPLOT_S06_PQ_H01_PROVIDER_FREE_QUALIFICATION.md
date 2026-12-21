# S06-PQ-H01 Provider-Free Notebook-Smoke Qualification

**Disposition:** `S06_PQ_H01_ACCEPTED_PROVIDER_FREE`. H01-F02 and H01-F03 are
closed; H01-F01 remains a mandatory live-readiness prerequisite. Smoke 005's
directly affected compatibility regression passed, while the earlier
interrupted combined selection remains historically incomplete. This
acceptance establishes no provider-side schema compatibility or live runtime
readiness. No live authority was allocated or consumed.

**Accepted base checkpoint:** `fe6c755d858eaf401fde7bba29681d8143efd9a8`

**Production manifest SHA-256:**
`e60a6b55205cb49c445610b1e5bf5cc0536f87160ae16ba38387412a6d9add27`

**DRIFT_CHECK: PASS.** Active objective: extend the existing D5 notebook-smoke
runner and custody path for three bounded provider-compatibility cases. This
candidate does not change the production semantic implementation, provider
runtime, accepted schemas/prompts, or scientific campaign path.

## H01 Review-Closure Addendum (2026-12-20)

This addendum records the independently accepted provider-free H01 review
findings. SOL disposition is `S06_PQ_H01_ACCEPTED_PROVIDER_FREE`. No endpoint,
credential, or live generation was used. Campaign 006 remains terminal
`INCONCLUSIVE / HARNESS`.

Accepted review bindings:

- Original H01 review ZIP SHA-256:
  `ad3dad9c5dc2c72ae1a0937696f204e0f7167e8dbfb9059c47d116d43273cec3`
- H01 closure ZIP SHA-256:
  `46e76d0987636f9bc07ddabd373e8a142575dac605e9c37499fec084fa245342`
- Unchanged production manifest SHA-256:
  `e60a6b55205cb49c445610b1e5bf5cc0536f87160ae16ba38387412a6d9add27`

Both ZIP fingerprints match the accepted values, and each package's internal
SHA256SUMS verifies. The incremental closure diff applies to the exact
predecessor source and records from the original review package. The
reconstructed successor runner, test, qualification record, and active
baseline are byte-identical to the closure package; unchanged launcher,
fixture, and Smoke 005 compatibility files match the original package. The
scoped local commit and verification are recorded in the existing Beads task.

### H01-F02: Historical and Smoke 005 Compatibility

The historical Smoke 004 replay regression was introduced in commit
`dd4185bbeab8d2c094fd10ca6cca8732567f9b27` as
`test_smoke_004_captured_responses_replay_through_canonical_notebook`. Its two
branches replayed captured `PlannerWirePlan`, `ReportSemanticResponse`, and
legacy `AddBindingAction` responses, with one branch replacing a captured
`source-1.CBL` semantic ID by a host-issued binding handle. The live Smoke 004
response contract is superseded: current section workers use
`SparseOperationBatchResponse` and host-issued operation handles, not
`AddBindingAction` or the historical semantic-ID repair. Replaying the old
responses as current-schema success would test the wrong wire contract.

Historical evidence is preserved. `_smoke_004_responses()` still verifies the
stored SHA-256 of every captured assistant string, and
`test_smoke_004_fixture_retains_exact_captured_assistant_content` retains an
additional exact section-response digest assertion. The current
`test_sparse_worker_operation_handle_is_host_bound` remains the regression for
the successor contract: issued handles are accepted, substituted handles fail
closed, and publication is atomic. Neither test changes Smoke 004's historical
terminal disposition.

The retained historical fixture and both current operation-handle cases pass:

```text
PYTHONPATH=.:src .venv/bin/pytest -vv -s -o faulthandler_timeout=60 \
  tests/test_cbl_engineering_rehearsal.py::test_smoke_004_fixture_retains_exact_captured_assistant_content \
  tests/test_cbl_engineering_rehearsal.py::test_sparse_worker_operation_handle_is_host_bound
======================== 3 passed in 156.41s (0:02:36) =========================
```

The exact terminal output, including a stack sample during the successful
canonical preview render, is retained at
`workspace/evaluations/.archive-staging/s06-pq-h01-closure-20261220/pytest-smoke004-fixture-and-sparse-handle.log`.

The directly affected current Smoke 005 compatibility node completed:

```text
PYTHONPATH=.:src .venv/bin/pytest -vv -s -o faulthandler_timeout=60 \
  tests/test_cbl_engineering_rehearsal.py::test_cbl_engineering_notebook_smoke_uses_canonical_runner_and_custody
======================== 1 passed in 127.09s (0:02:07) =========================
```

Full terminal output is retained at
`workspace/evaluations/.archive-staging/s06-pq-h01-closure-20261220/pytest-smoke005-compatibility-final.log`.
The 60-second faulthandler notice in that log is a stack dump, not a test
timeout or failure. It sampled the test in DLIS logical-file parsing during
canonical preview rendering. A prior isolated run sampled physical digest
verification in the same render path. The test then completed successfully;
these observations do not establish an unbounded loop or a production
performance defect. No performance assertion, timeout, source verification,
rendering, or test coverage was changed. The previously interrupted combined
selection remains recorded as an incomplete historical run; this single-node
pass is the completed Smoke 005 compatibility result. The full CBL suite was
not run.

### H01-F03: Rejection After Readiness

The accepted readiness path can finish both identity observations and construct
the adapter before the notebook runner validates provider topology, physical
HTTP observation, `DirectNotebookSession` identity, and effective controls.
Topology and control mismatches previously raised directly, before ordinary
campaign custody existed. They now use the existing
`D5SmokeCustody.pre_smoke_failure()` path and close as `SMOKE_HARNESS_FAIL`
before `DirectNotebookSession.run()`.

Terminal custody now names the exact failure boundary. For the S06-PQ profile,
state, evidence, terminal, and summary identify all three cases as `NOT_RUN`,
with zero logical generations, zero physical generation attempts, zero
publication attempts/count, and `campaign_consumed=false`. The successful
sanitized readiness projection and the two identity-call count are retained;
no generation HTTP request is made. The new provider-free cases exercise
post-readiness topology rejection and effective-control drift separately:

```text
PYTHONPATH=.:src .venv/bin/pytest -vv -s \
  tests/test_s06_pq_notebook_smoke.py::test_s06_pq_post_readiness_rejection_seals_pre_smoke_custody
============================== 2 passed in 9.10s ==============================
```

The terminal digest links and case records are asserted. Raw output is retained
at `workspace/evaluations/.archive-staging/s06-pq-h01-closure-20261220/pytest-post-readiness-custody.log`.
The two synthetic, non-authority test terminals are retained separately:

- Topology rejection: `wellplot-s06-pq-test-aca702f7a4`; terminal SHA-256
  `aad64638ecc25690f5f925f1f4f068c3a5b01cc2d78e4f5b1dc7c82a646f9b99`.
- Effective-control rejection: `wellplot-s06-pq-test-8f11f5439f`; terminal
  SHA-256 `de6b860320a48be687c7e68ef838f0ad9fe5713896e3e077a12d294ae2524aee`.

Both records report zero logical generations, zero physical attempts, zero
publications, three `NOT_RUN` cases, and no campaign consumption. Their complete
state, journal, evidence, terminal, summary, and empty model-I/O artifacts are
included in the closure review ZIP.

### H01-F01: Context-Fit Carry-Forward

Actual provider context fit remains `UNVERIFIED`; the fixed 16,384 output
ceiling and 65,536 context identity do not prove fit. Before any live execution,
the existing static/readiness gate must be supplemented by exact context-fit
verification using the tokenizer matching the frozen Qwen4 model and serving
runtime. The verification must use the exact serialized provider-boundary
messages and structured-output schema for every planned generation, including
each possible localized correction request and its diagnostic context. For
each request, count the complete prompt after serving chat-template/schema
processing and establish that prompt tokens plus the full 16,384-token output
allowance fit within the verified 65,536-token context. No content may be
silently truncated. Qwen3 proxy estimates, character/byte sizes, or a first-pass
request measurement alone are insufficient. If exact matching-tokenizer
context-fit evidence is unavailable, live execution remains blocked pending
resolution through the existing qualification gate; this corrective adds no
tokenizer service or context-management infrastructure.

### Focused H01-Corrective Results

The new F03 regression selection passed 2/2, and the direct Smoke 005
compatibility node passed 1/1 with full terminal output retained. The existing
eight-test S06-PQ provider-free result, three-case trace, localized correction,
stop behavior, and prior readiness-failure evidence remain historical
qualification evidence; they are not represented as rerun by this addendum.
The historical fixture/current sparse-handle selection passed 3/3, and the
existing pre-readiness mismatch selection passed 1/1; both outputs are retained
in the same staging directory.
The production manifest remains unchanged at SHA-256
`e60a6b55205cb49c445610b1e5bf5cc0536f87160ae16ba38387412a6d9add27`.
DRIFT_CHECK: PASS — H01 provider-free acceptance and scoped closeout; no
endpoint or live execution.

## Scope and Reused Path

The new `s06-pq` launch mode is dispatched through the version-controlled D5
launcher and runner. It reuses D5 authorization validation, static preflight,
readiness projection, provider adapter, mixed-role logical ledger, physical
HTTP observer, `DirectNotebookSession.run()`, canonical postconditions and D5
custody. The profile is isolated from the frozen scientific population. Each
case gets an independently seeded document; the runner stops on the first
terminal failure and records later cases as `NOT_RUN`.

The adapter rehearsal mocked HTTP responses and non-generative readiness only.
The captured readiness URLs were passed to the local mock; there was no network
request, credential read, or live generation. The transport observer records
serialized request and response bodies without authorization headers.

## Frozen Profile

Profile: `tests/fixtures/s06_pq/profile.json`, SHA-256
`7ea8142631731ebe521ed91d73d23a0e2962dca6e071d69aaf23180dbba4892b`.

Source fixture `tests/fixtures/s06_pq/fixture.las`, SHA-256
`564f89caa6a35742cfb91feba6511ab8eb0b7036a98af1541e2b6786bc7eca25`.
Starting template `tests/fixtures/s06_pq/starting_template.log.yaml`, SHA-256
`e47692c85b23d8c1923447a4398b07425b6fb11614819fc8ca5135f81e0e2447`.

The profile fixes Qwen4 through the existing OpenAI-compatible adapter,
temperature 0, disabled thinking (`enable_thinking=false` and
`reasoning_effort=off`), output ceiling 16,384, context identity 65,536,
900-second timeout, zero SDK/transport retries, no response agent, one
publication maximum per case, and aggregate ceilings of 12 logical and 12
physical attempts. The output/context settings are exercised as serialized
controls in mocks; they are not verified against a live server or tokenizer.

Cases and frozen outcomes:

| Case | Request and ownership | Required outcome |
| --- | --- | --- |
| PQ-S01 | “Add GR to Main.” Compiler-owned operation and presentation defaults | `add_scalar_curve`; exact LAS curve index 3; Main track; green `#008000`; linear 0–150 scale |
| PQ-S02 | Existing GR scale with an explicitly model-owned midpoint-relative transformation | `update_curve_scale`; existing binding `pq-gr-existing`; exact physical curve index 3; linear −25 to 125; absolute tolerance 1e-9 and relative tolerance 0 |
| PQ-S03 | Company metadata update | Planner delegates to `set_report_metadata`; worker invocation arguments are empty; host materializes Company = `Compiler Lab`; unrelated metadata is preserved |

## Qualification Results

The exact focused profile command was:

```bash
PYTHONPATH=.:src .venv/bin/pytest -q tests/test_s06_pq_notebook_smoke.py
```

Result: **8 passed in 108.94s**. Raw output is retained at
`workspace/evaluations/.archive-staging/s06-pq-h01-review-20261219/pytest-s06-pq.log`.

The tests exercise the actual canonical notebook runner and provider adapter
with mocked HTTP, including: all three independent cases; first-pass request
control and role accounting; successful persistence/readback/render/custody;
bounded localized correction; terminal-failure stop with later cases marked
`NOT_RUN`; readiness failure before adapter or notebook execution; invalid
profile rejection before readiness/namespace creation; non-generative static
preflight; actual launcher dispatch before credential/endpoint use; and
generation/publication ceiling checks.

The retained trace capture is:

`wellplot-s06-pq-test-abee6399ec`, located at
`workspace/evaluations/.archive-staging/s06-pq-provider-free-wellplot-s06-pq-test-abee6399ec/wellplot-s06-pq-test-abee6399ec`.

It records `SMOKE_PASS` for all three mock cases, six logical generations,
six physical HTTP attempts, three publications, role counts planner 3,
section worker 2, report worker 1, response agent 0, and complete verified
custody. Request/response usage fields are synthetic test values (100 prompt
and 20 completion tokens per call), not provider usage. No network activity
occurred. The retained custody hashes are:

- State: `fc62236f31f6beb22fbea9cb217a3284f4a9f5541fe3dfe20f538ccc2775f355`
- Journal: `c3c0e23209428d7b99ec10803dc0345eedc0e7908b281a31151963fc864e8fa8`
- Evidence: `eedd6e92ff1ccf190bb60ff8c78b88cbea6f63e7f3a9c4a97e19cdf194a4c663`
- Terminal: `4a759eafe4b742a3719c4c848b6abd43b254e11af1dbff2d35212ec0e353a8ee`
- Model I/O: `1023ba87b1394e94360c0b4847eea71e1888061fb82273f145b8d48a913a210a`

Additional retained branch captures exercise the correction and failure
boundaries:

| Branch | Mock outcome | Accounting and custody |
| --- | --- | --- |
| `wellplot-s06-pq-test-f36734b0f9` | Localized worker correction, then all three cases PASS | 7 logical/physical calls, 3 publications; `verify_custody_artifacts()` PASS. Terminal SHA-256 `ee25fa504190d9154ded9fc4709cc18ed33a5b0959d48d5c75658cb7e04ffeac` |
| `wellplot-s06-pq-test-5ef922591b` | First case terminal FAIL; PQ-S02 and PQ-S03 NOT_RUN | 2 logical/physical calls, 0 publications, campaign consumed; `verify_custody_artifacts()` PASS. Terminal SHA-256 `35e60f2e562c533ddde12bd384df0332a189c272078e86e1307f42416618f835` |
| `wellplot-s06-pq-test-f52fc0049d` | Mock readiness mismatch before adapter/run; all cases NOT_RUN | 0 logical/physical calls, 0 publications, campaign not consumed. State/journal/model-I/O and summary-to-terminal hash links matched. Terminal SHA-256 `64270ac9996bfd4fa5c3274a0501e4ff14940d99942e844d539dbe3dcdb7a341` |

The pre-readiness `SMOKE_NOT_READY` state uses `SMOKE_TERMINAL`, so the
transaction-only `verify_custody_artifacts()` helper is not its validator. The
readiness regression checks the D5 state/journal/model-I/O/terminal/summary
hash chain and verifies no adapter, generation, publication, or campaign
consumption.

Scoped static qualification also passed: Ruff check and format for the four
affected Python files, Python compilation, `bash -n` for the launcher, D5
production-manifest attestation, single-engine reachability (98 canonical
components, no forbidden modules or source violations), and `git diff --check`
for scoped tracked files. Manifest attestation retained the accepted manifest
hash; no production manifest change was needed.

The existing CBL-engineering regression selection was attempted with:

```bash
PYTHONPATH=.:src .venv/bin/pytest -q \
  tests/test_cbl_engineering_rehearsal.py::test_cbl_engineering_notebook_smoke_uses_canonical_runner_and_custody \
  tests/test_cbl_engineering_rehearsal.py::test_sparse_worker_operation_handle_is_host_bound
```

Pytest emitted two passing progress dots but then remained CPU-bound without a
terminal summary. The process was interrupted and reaped. This selection is
**INDETERMINATE**, not a pass; the dots are not counted as completed regression
evidence. The expensive full CBL rendering suite was not run. The eight H01
profile tests above passed independently.

## Candidate and Limitations

The source candidate is uncommitted at base HEAD
`fe6c755d858eaf401fde7bba29681d8143efd9a8`. Its identity is established by the
scoped diff and per-file hashes in the review package, not by a commit SHA. The
production manifest file is unchanged and retains the accepted hash above.
No commit or push was performed.

Provider-side acceptance of the current structured-output schemas, fresh live
Qwen4 identity/readiness, LAN permission in an execution context, and exact
context-window fit remain **unverified**. The proposed output ceiling and
context size are not evidence that the request fits the serving runtime.
Smoke 005 and Campaign 006 retain their historical dispositions; no evidence
in this qualification relabels or replays them. Keep
`well_log_os-bdn.7` IN_PROGRESS and C2 inactive.

DRIFT_CHECK: PASS — provider-free runner and custody qualification only.

## S06-PQ-C01 Accepted Provider-Free Corrective (2026-12-21)

SOL disposition: `S06_PQ_C01_ACCEPTED_PROVIDER_FREE`. Accepted review ZIP
SHA-256: `6a32a604e300c80dc291af0f4162f5bc1f9f2d902ba9fa22814129d6dc2373ec`.
Accepted successor production manifest SHA-256:
`6c6b090a9c7728cd420e468fcfb90d70639da028a8fd325370c19a31d0d11546`.
The locally scoped candidate files and tracked diff were compared with the
accepted ZIP: 8/8 files and the complete scoped diff matched exactly.

The earliest inconsistency was between host-authoritative existing-section
scope attachment and delegated-reconstruction dispatch. Scope attachment
intentionally removed the model-owned existing-section hint, but the dispatch
predicate required it. The accepted correction keys eligible reconstruction
on host-attached existing scope plus the resolved section and snapshot. The
existing obligation-backed work contract owns the binding request; the
existing operation-contract builder is reused only for one unadorned section
ENSURE marker and only after exact target, binding, source, requirement and
snapshot correspondence is established. No change restores planner-hint
authority. Generic ENSURE remains unsupported and the existing CREATE path
remains qualified.

The positive regression uses the exact retained planner request/response
provenance. Request body SHA-256:
`777a880e8c0c634288060e95da352cf7f3cd7c8e6ade18e6e07f670f1d579ce6`;
response body SHA-256 (without final newline):
`1c602175ddf4017d81ced24feac1820f6c0b77a9df52debeb5e67bcedabedaa1`;
source model-I/O SHA-256:
`b7cbfa9cfd275dd560513f2fe57176bae724a929d170e242289b6bc4269d134a`.
The exact request hash matched in the canonical mocked replay. The historical
response reported 6,852 input and 96 output tokens; replay HTTP wrappers and
all other responses are synthetic mock data.

Focused qualification command (retained terminal output in the accepted
review bundle) selected the S06-PQ notebook profile, section work-contract
regressions, scalar physical-target/hint cases, host-context ambiguity cases,
canonical lowering and delegated source-hint preservation. Result:
**97 passed in 41.90s**. The exact captured planner response passed through
DirectNotebookSession, sparse section-worker invocation, canonical
materialization/admission/lowering/execution, persistence, readback and both
render previews. PQ-S01: two logical generations/two mocked physical
attempts, one publication. Full mock profile: three cases PASS, six logical
generations/six mocked physical attempts, three isolated test publications,
response agent zero. Custody verification passed. This does not alter the
original live PQ-S01 FAIL or its consumed authority; PQ-S02/S03 remain NOT_RUN
in that historical run.

Ruff check and format, compileall, `git diff --check`, production-manifest
attestation and single-engine reachability passed. Reachability found 98
canonical components and no forbidden modules, retired compiler violations or
source violations. The raw trace, saved test documents, preview renders,
qualification logs and checksums are bound in the accepted review ZIP.

### Qualification-binding reconciliation and next smoke

The profile's `accepted_checkpoint` value
`fe6c755d858eaf401fde7bba29681d8143efd9a8` is retained as a historical frozen
profile-foundation assertion. `_load_s06_pq_notebook_smoke_profile()` checks it
against that fixed profile identity; it does not use it as the executing
checkout identity. Existing authorization validation separately requires
`D5Authorization.implementation_checkpoint` to equal current Git HEAD. The
profile's `production_manifest_sha256` is independently checked against the
current D5 production manifest. No profile field or validation mechanism was
added.

The next S06-PQ execution must use the versioned canonical launcher route
`scripts/run_d5_live_campaign.sh notebook-smoke s06-pq "$AUTH_JSON"`, from the
canonical checkout. Proposed (not allocated or authorized) identities are
`HA-S06-PQ-CANONICAL-NOTEBOOK-SMOKE-002` and
`wellplot-s06-pq-canonical-notebook-smoke-20261221-002`. Its authority must
bind the committed successor via `implementation_checkpoint`, the unchanged
frozen profile via `notebook_smoke_proposal_sha256`, the exact candidate via
`notebook_smoke_harness_sha256`, the profile's successor manifest digest, and
the reviewed current worktree allowlist hash. Frozen source/template,
runtime identity and controls remain unchanged. Existing budgets remain six
first-pass generations, twelve absolute logical and physical attempts, four
per case, zero SDK retries and response-agent calls, and at most one
publication per case.

This preparation is not live readiness. H01-F01 remains open and exact
context fit remains `UNVERIFIED`; the prior context-fit exception applied to
one bounded execution only. Fresh explicit Human Authority, current runtime
readiness and an applicable context-fit disposition are required before any
new generation. No descriptor/namespace was allocated and no endpoint or
credential was accessed during this closeout.

Campaign 006 remains terminal `INCONCLUSIVE / HARNESS`; R03 remains
`NOT_EXECUTED / SCOPE_CONFLICT`; keep `well_log_os-bdn.7` IN_PROGRESS and C2
inactive. DRIFT_CHECK: PASS — accepted C01 closeout and preparation of the
existing canonical S06-PQ route only.
