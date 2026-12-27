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

## S06-PQ-002 Adjudication and Replication Preparation (2026-12-21)

SOL disposition: `S06_PQ_002_COLLECTION_ACCEPTED`; overall terminal
`SMOKE_FAIL`. Authority `HA-S06-PQ-CANONICAL-NOTEBOOK-SMOKE-002` is consumed
and namespace `wellplot-s06-pq-canonical-notebook-smoke-20261221-002` is
closed. Preserve terminal SHA-256
`4ab2644c03eea83a6b32e4641582965f9ed3eef5f6080d11210d638ab3177a18`,
model-I/O SHA-256
`2ca6fb8ce6e4d70981ef58e0d42d22d0b42a7e27d392c89424a47497fbdc040e`,
review ZIP SHA-256
`33d18445c0cdec2e2954dde315a658e2db96ab7f4f35c4b2935c1baf2d75e205`,
and evidence SHA-256
`f4df95ae4cdb7a13ecf875e3b59b39bc22aa7a60d821bd752ddbfdb25559c386`.

| Case | SOL disposition | Evidence |
| --- | --- | --- |
| PQ-S01 | PASS | C01 disposition: `S06_PQ_C01_LIVE_BOUNDARY_QUALIFIED`. Planner request SHA-256 `777a880e8c0c634288060e95da352cf7f3cd7c8e6ade18e6e07f670f1d579ce6` matches the historical failed request. The live planner returned the ENSURE-section delegation form; the C01 host-authoritative branch supplied the sparse `add_scalar_curve` descriptor, selected by the section worker with `{}` arguments. Canonical materialization, scientific verification, preservation, publication, readback and rendering passed. Saved YAML SHA-256 `fc205edd94a7b50ed5c63601a54f62a545ff9c1adc29ccaac269b0376ce4e791`. |
| PQ-S02 | FAIL / PROVIDER | One planner request received HTTP 502 `structured_output_failed`; no usable planner response or downstream result. Request SHA-256 `839de2b6e8f1a2d3f213570dae2539ad9fc225954d166ce28e060f29cc8d01cc`; error envelope SHA-256 `dcc03a4acc9d4e9fb32c03c38cede564c3291aed1052cfd12f9f3cdb0727986f`. |
| PQ-S03 | NOT_RUN | Stop-on-first-terminal-failure. |

The PQ-S02 error text reports invalid JSON at line 1, column 659. The
provider-reported underlying malformed content is not present in the retained
response; usage and finish reason are null, and no ledger latency is
available. A bounded read-only search of the canonical checkout found the
sealed model-I/O record and its packaged copy only; no separate provider-side
trace or partial output is available. The parse location alone does not
establish truncation or a model/schema cause. No root cause is assigned.
General provider structured-output reliability remains unqualified; general
context admission remains open.

Aggregate terminal accounting is three logical generations and three
physical attempts, zero SDK/transport retries, one verified publication and
successful client cleanup. The existing custody verification passed. These
aggregate results do not change the per-case dispositions above. Smoke 002
provides direct live support for the C01 branch through PQ-S01, distinct from
the accepted provider-free qualification; it does not qualify general
structured-output reliability or context admission.

### Proposed Canonical Replication 003 (not allocated or authorized)

Proposed authority: `HA-S06-PQ-CANONICAL-NOTEBOOK-SMOKE-003`. Proposed fresh
namespace: `wellplot-s06-pq-canonical-notebook-smoke-20261221-003`. Local
checks found no existing authority record and no namespace directory. No
descriptor or namespace has been created.

The frozen profile, cases, runtime contract, generation controls and
acceptance criteria remain unchanged. Proposed exact bindings:

| Binding | Value |
| --- | --- |
| `implementation_checkpoint` | `f4f3cebea0c6fa08d4f311379e752e48c424bdb3` |
| `production_manifest_sha256` | `6c6b090a9c7728cd420e468fcfb90d70639da028a8fd325370c19a31d0d11546` |
| `notebook_smoke_proposal_sha256` | `abdf3f0b9b8325a064e076ef24628a89e9a756c54540ab79c900c5af40acc69e` |
| `notebook_smoke_harness_sha256` | `9da2da6dc0433932d6d5908b651809c30188e4aed65fd171acb37296eef3e5be` |
| `notebook_smoke_worktree_porcelain_sha256` | `e09cfe2177f5d337bfa1c1267a71286b8ad540c03b635d769c4e1f3993f0a93a` |

The worktree digest was recomputed from `git status --porcelain
--untracked-files=all` after these two documentation records were updated. It
is a current candidate binding, not a separately reviewed launch allowlist.
The profile's
historical `accepted_checkpoint` remains
`fe6c755d858eaf401fde7bba29681d8143efd9a8`; the authority separately binds
the executing checkpoint above. The frozen source fixture SHA-256 is
`564f89caa6a35742cfb91feba6511ab8eb0b7036a98af1541e2b6786bc7eca25` and the
starting-template SHA-256 is
`e47692c85b23d8c1923447a4398b07425b6fb11614819fc8ca5135f81e0e2447`.

Expected runtime identity remains the profile-pinned Qwen4 model
`qwen4-35b-a3b-ud-q4_k_xl`, PolyStrata 0.1.66, context 65,536, one slot,
chat-template SHA-256
`50383841da44f207c2963a785171af043576cd160e905140878537cf72dd4e78`, and
runtime-defaults SHA-256
`2e086e33a95c7d0b2077a1ffc7185fc47e261cec3ec4b23e637722892bc68b4e`. These are
expected pins, not fresh readiness for 003; readiness must be rechecked in
its actual launch context. Preserve temperature 0, disabled thinking,
16,384 output tokens, 900-second timeout, JSON Schema structured output and
zero SDK/transport retries. Budgets remain six expected first-pass
generations, twelve maximum logical generations and physical attempts, four
per case, per-case role ceilings of planner 2/report worker 2/section worker
2/response agent 0, and at most one publication per case. Stop at the first
terminal case failure; later cases remain NOT_RUN.

The supported command, only after fresh Human Authority and all existing
integrated static/readiness checks pass, is:

```bash
scripts/run_d5_live_campaign.sh notebook-smoke s06-pq "$AUTH_JSON"
```

The prior context-fit exception applied only to Smoke 002 and is consumed.
H01-F01 remains open; context fit is `UNVERIFIED`, not PASS. A new Human
Authority must explicitly address this unresolved context-fit condition for
the bounded run. This preparation did not access an endpoint or credential,
create a descriptor, allocate a namespace, or issue a generation. Campaign
006 remains terminal `INCONCLUSIVE / HARNESS`; R03 remains
`NOT_EXECUTED / SCOPE_CONFLICT`; keep `well_log_os-bdn.7` IN_PROGRESS and C2
inactive. DRIFT_CHECK: PASS — one unchanged canonical replication preparation;
no parallel workflow or additional implementation.

## S06-PQ-H02 Sparse Invocation Verifier Contract Parity (2026-12-21)

SOL independently accepted the Smoke 003 collection as
`S06_PQ_003_COLLECTION_ACCEPTED — HARNESS_FALSE_NEGATIVE_CONFIRMED`. Its
original collector terminal remains `SMOKE_FAIL`; authority
`HA-S06-PQ-CANONICAL-NOTEBOOK-SMOKE-003` is consumed, the namespace remains
closed, and PQ-S02/PQ-S03 remain `NOT_RUN` in that live execution. Preserve
archive SHA-256
`f2efcbc4c2d1306536819e38339b49dbdeda30fcb786ab2fa1cc29b874df61ba` and
terminal SHA-256
`578ac4f36b8ffe7e58e5517ab1bce26e628ea7d099f8ba09c28aacf0cebdbcf6`.

The exact captured PQ-S01 planner HTTP body SHA-256 is
`61e775314e18f21b8e823790a8be06cd3babadea91acb2120917d0c7bd60145b`; the
exact section-worker HTTP body SHA-256 is
`1ba7fe02902dde4d7d8921008ea93cb2baeef9257d447c2934f1b1678dfdceb7`. Source
model-I/O JSONL SHA-256 is
`b3ea18418c163f83249627965318b65c0a0efafd2e748d90ad6f1fcf460cfc08`. The
worker response omits `arguments` and carries its original host-issued
snapshot-bound operation handle. The canonical typed contract defaults an
omitted `arguments` object to the empty typed model, and the JSON Schema
requires only `operation_handle`. The qualification verifier's direct
`invocation["arguments"]` access did not honor this contract, and classified
the KeyError as
`compiler_owned_scalar_defaults_not_qualified`. SOL determined this to be a
qualification false negative; canonical authoring and all recorded post-
publication checks passed in the actual transaction.

The bounded harness corrective changes only the existing PQ-S01/PQ-S03
verifier lookup to treat an omitted argument container as `{}`. Explicit
`null`, unknown argument names and invalid values remain rejected by the
canonical strict typed model. Handle identity is unchanged. PQ-S02 still
requires the model-owned `minimum` and `maximum` values and cannot qualify by
omitting them. The exact Smoke 003 response replay in the provider-free
notebook workflow retains both HTTP body hashes; its original worker handle is
rejected against the fresh test snapshot, as required by snapshot identity.
A fresh host-issued handle with omitted arguments passes the complete S01
canonical transaction. Synthetic PQ-S03 omission also passes. Null and extra
arguments, stale handles, missing PQ-S02 scale endpoints and an altered
compiler-owned color are covered as negative cases.

Qualification command:

```bash
.venv/bin/python -m pytest -q tests/test_s06_pq_notebook_smoke.py
```

Result: `20 passed in 148.27s`. Ruff passed for the D5 runner and focused test
module. The retained raw pytest output is
`workspace/evaluations/.archive-staging/s06-pq-h02-pytest.log`. The existing
full three-case mock, prior captured ENSURE response-form regression, custody,
publication/readback/render checks all remain in this selection. Smoke 003's
immutable collector disposition remains FAIL; this provider-free result
records the independently accepted explanation and correction of its false
negative, not a replay or retrospective terminal PASS.

No production semantic component, prompt, schema, runtime, scientific input
or production manifest changed. Manifest SHA-256 remains
`6c6b090a9c7728cd420e468fcfb90d70639da028a8fd325370c19a31d0d11546`. C01
remains live-boundary qualified; PQ-S02 replication remains unobserved. H01-F01
remains open and context fit remains `UNVERIFIED`. Campaign 006 remains
`INCONCLUSIVE / HARNESS`; R03 remains `NOT_EXECUTED / SCOPE_CONFLICT`; keep
`well_log_os-bdn.7` IN_PROGRESS and C2 inactive. DRIFT_CHECK: PASS — verifier
contract-parity only.

## S06-PQ-H02 Accepted Closeout and Smoke 004 Preparation (2026-12-21)

SOL disposition: `S06_PQ_H02_ACCEPTED_PROVIDER_FREE`; architecture decision:
`KEEP`. Accepted H02 review ZIP SHA-256:
`325d8ca0cf8cb6460a22b089ce7bc0c8fe66e9088db0c7ddd014ce29bc08de0e`. Before
this closeout addition, the local runner, test module, exact captured response
fixtures, existing baseline/qualification records and production manifest
matched the accepted package byte-for-byte. No further implementation or
qualification repetition is required. The production manifest remains
`6c6b090a9c7728cd420e468fcfb90d70639da028a8fd325370c19a31d0d11546`.

Accepted knowledge is promoted in the active baseline: qualification verifiers
must honor typed omission defaults; omitted and explicit empty argument
containers are equivalent only when the operation requires no scientific
arguments; explicit null, unexpected arguments, unauthorized handles and
missing required scientific arguments remain rejected; and historical
snapshot-bound handles cannot authorize a current transaction. C01 remains
live-boundary qualified. Smoke 003's terminal collector record remains
`SMOKE_FAIL`, separately adjudicated as a harness false negative; neither its
sealed evidence nor consumed authority is changed.

The next bounded execution is prepared but not authorized. Proposed authority:
`HA-S06-PQ-CANONICAL-NOTEBOOK-SMOKE-004`. Proposed fresh namespace:
`wellplot-s06-pq-canonical-notebook-smoke-20261221-004`. Both were checked
absent from local records and the namespace path does not exist. The frozen
profile SHA-256 remains
`abdf3f0b9b8325a064e076ef24628a89e9a756c54540ab79c900c5af40acc69e`; the
historical `accepted_checkpoint` remains
`fe6c755d858eaf401fde7bba29681d8143efd9a8`. By existing semantics, this is
profile foundation only; a new authority separately binds the actual successor
commit and current notebook-smoke harness SHA-256
`5d57d9c8c346643694bff696c6724f73066bdaed3050c06bd039bf62f2cdead2`. The
manifest remains
`6c6b090a9c7728cd420e468fcfb90d70639da028a8fd325370c19a31d0d11546`.

Preserve all three cases, sources, scaffold, request text, runtime and
acceptance criteria. Existing limits remain six expected first-pass
generations, twelve maximum logical and physical attempts, four per case,
existing per-role ceilings, zero SDK/transport retries, zero response-agent
calls, at most one publication per case, and stop on the first terminal case
failure. PQ-S01 accepts whichever valid empty-argument representation is
actually returned; PQ-S02 checks actual model-owned scale endpoints; PQ-S03
checks real report-worker delegation. Use only the existing canonical command
after explicit authority and fresh readiness:

```bash
scripts/run_d5_live_campaign.sh notebook-smoke s06-pq "$AUTH_JSON"
```

No authority descriptor or namespace has been allocated. No endpoint,
credential or generation was used. H01-F01 remains open and context fit is
`UNVERIFIED`; prior exceptions are consumed. Preserve Smoke 001/002/003,
Campaign 006, R03 and their authorities/dispositions. Keep
`well_log_os-bdn.7` IN_PROGRESS and C2 inactive. DRIFT_CHECK: PASS — closeout
and preparation only; no live execution authorization.

## S06-PQ-P01 Compiler-Informed Planner Contract Projection (2026-12-21)

SOL accepted this provider-free engineering candidate; bounded closure remains
required before final closeout. **CBL-CONSTRUCT Scientific Campaign 004** remains
terminal `INCONCLUSIVE / HARNESS`; this work does not rewrite its disposition,
responses, authority, namespace, or sealed evidence. **S06-PQ Smoke 004** is a
separate execution and remains terminal `SMOKE_FAIL`, with its authority
consumed and namespace closed.
The P01 objective is narrowly to prevent the demonstrated PQ-S02 scale plan
from choosing an unsupported reconstruction/ensure hybrid when canonical
request compilation has already established the supported sparse operation
form and parameter ownership.

### Candidate behavior

`SemanticPlanner.plan()` projects a planner-facing operation contract only
when the existing request compiler produced exactly one complete,
request-owned `EXISTING_SECTION` scale obligation set. It requires the exact
section target, binding target, scale kind, both scale endpoint obligations,
one request identity, and no dependencies/shared-scope rules or extra facts.
For model-owned endpoints it requires the exact pair identified by
`model_interpreted_scale_endpoint_ids()`. For explicit endpoints it requires
both endpoint facts to be `SET`. Other shapes fail closed by omitting this
specialized projection and retaining ordinary planner validation.

The existing `_planning_request()` serializes the projection as an
authoritative compiled-operation-contract block alongside the already
existing compiled facts. It names the current operation objective, the
planner-owned `SET binding`/exact target/`scale_kind` representation,
compiler-established arguments, specialist-owned arguments, and that the
representation is not delegated reconstruction. For the frozen relative
scale request, endpoint names are specialist-owned; values `-25` and `125`
are not included in the projection. The task goal retains the original
scientific requirement. Provider-facing `PlannerWirePlan` JSON Schema and
all downstream typed validation, worker contracts, admission, materialization,
publication, verification, and rendering remain unchanged.

### Evidence

The exact captured S06-PQ Smoke 004 assistant content is retained as
`tests/fixtures/s06_pq/pq_s02_smoke004_captured_planner_response.json`.
Assistant-content SHA-256:
`ad01c526be90eb496421e9a12371a348f3080c076ebc694c18b8e39bab1d47c8`.
Its source S06-PQ Smoke 004 HTTP response-body SHA-256 is
`2125df1c187872d4d03dd85446be4c0793322acd70da902f75b538b73e0bb551`.
The response remains rejected before PQ-S02 worker generation and publication
with `section_operation_unsupported`; bytes of the seeded saved document are
unchanged. PQ-S01 passes and PQ-S03 remains `NOT_RUN` in this negative
regression. The original S06-PQ Smoke 004 live result remains unchanged.

The synthetic positive three-case profile passes through the existing
`DirectNotebookSession`/canonical compiler, sparse worker, canonical
materializer and D5 custody path with only HTTP responses mocked. The scale
planner representation is `SET binding` targeting exact `GR` with
`scale_kind=linear`; the section worker returns the genuinely
model-interpreted endpoints. Existing scientific scale, state-preservation,
publication, readback/reload, rendering, and call-accounting assertions pass.
Additional tests prove explicit compiler-set endpoints are labeled
compiler-owned, relative endpoints remain model-owned, and partial or extra
obligation sets do not receive the projection.

### Provider-Boundary Comparison

The retained predecessor request is extracted without alteration from the
S06-PQ Smoke 004 model-I/O archive (archive SHA-256
`8d8980a26220d6c0c832248af93c0059e15445fc38b243fb07d00a18c631b150`; model-I/O
SHA-256 `f0336ae8ccc18434f7928b1b16f0891259054f3846e547523ab29764017066a1`).
Its request SHA-256 is
`e7a6e03e92cb7c9569057b721dddbd635d56873983d94850de0d7384545e682b` and exact
serialized size is 31,526 bytes. The successor request was captured from the
actual mocked OpenAI-compatible HTTP transport in the canonical notebook
regression; its SHA-256 is
`0b4f1ba9a20c6a436c9457c83a6d3b7ce45fb245c5ce96be1bedc9a5831f5ca8` and size
is 32,203 bytes (+677; +2.15%). The 11,974-byte system prompt is identical.
The strict PlannerWirePlan schema is identical under canonical JSON SHA-256
`4868e08ccd43c628565651e285f11427ba60788a29b5bcc1213ba89810926232` (11,733
canonical JSON bytes). Model, temperature `0`, output ceiling `16384`,
`enable_thinking=false`, `reasoning_effort=off`, and all other non-message
request parameters are exactly equal. The user context differs by the added
projection/instruction and a fresh snapshot revision; after removing those
additions and normalizing only the revision digest, all prior context is
identical. No token counts, live inference benefit, or empirical comparison
result is claimed.

### Qualification and Bindings

Final focused command:

```bash
PYTHONPATH=.:src .venv/bin/pytest -vv --basetemp=workspace/evaluations/.archive-staging/s06-pq-p01/pytest-qualified tests/test_s06_pq_notebook_smoke.py tests/test_compiler_discovered_operations.py::test_notebook_scale_descriptor_retains_model_owned_interpretation
```

Result: `25 passed in 81.76s`. Ruff check/format, py_compile, diff check,
manifest check, and single-engine reachability also pass. The production
manifest SHA-256 is
`a7a4154f6d33d8232879d73523eb86501f166f2b937c9537c08833dea757e45c`. The
profile's only content change is administrative rebinding of its production
manifest digest to the candidate; it retains its historical
`accepted_checkpoint` foundation and every scientific/runtime input. Its new
file SHA-256 is
`9a2afb0b4f248f33067906dd67e42a9a0b0552699f7f078f548eefb22cf0bd2d`.
The initial candidate S06-PQ harness bundle SHA-256 was
`de5dcb112769ec055f8da7e2e6e80219030b6a665b4f257155b1d8f240a1e3e0`; after
P01-F03 review-only test additions, the current SHA-256 is
`3989530bdfd2dd4966f3729ef1f07f925e58fa87a1828162766938f71ffde8a9`.

### P01-F01 Empirical Qualification Preparation

The suggested fresh-holdout wording (“widen the GR curve's linear display
range by extending each endpoint outward by 15% of the current range”) is not
recognized by the current compiler: it yields only a request-owned Main Log
section target and no projection. Without changing production compilation, the
supported fresh wording is: “In Main Log, set the GR curve to a linear scale
expanded by approximately 15% on either side of its current midpoint.” A
provider-free probe confirms the complete same obligation family as PQ-S02:
one request-owned existing Main Log scope, exact GR binding target, linear
scale, and two provenance-authorized unresolved endpoint arguments. On a
0–100 starting scale its independently frozen expected endpoints are -15 and
115. Full probe output is retained in the P01 closure package.

No current supported S06-PQ route can execute this holdout. The profile loader
pins the profile digest and foundation, exact three case IDs, exact request and
starting-state shapes, and source/scaffold hashes; the runner executes the
profile case list and has no one-case/arbitrary-request selector. Replacing or
extending the frozen profile would fail static admission and would require a
harness/profile change. Therefore the requested contemporaneous predecessor /
successor matched holdout comparison is not executable under the existing
route without additional implementation authority.

The smallest currently supported empirical scope is one future, separately
authorized run of the existing unchanged three-case S06-PQ profile against the
P01 successor, evaluating PQ-S02 against the retained S06-PQ Smoke 004
predecessor as historical rather than matched evidence. Existing ceilings are
12 logical generations and 12 physical attempts total, 4 logical generations
per case, planner/report-worker/section-worker ceilings 2/2/2 per case, zero
response-agent generations and retries, and at most one publication per case;
stop at the first terminal case failure. The 15% holdout remains deferred until
a separately reviewed profile/harness adaptation is authorized. This is
preparation only; no authority or namespace is allocated.

### P01-F02 Historical Record Clarification

References added for this corrective now distinguish **CBL-CONSTRUCT
Scientific Campaign 004** (`INCONCLUSIVE / HARNESS`) from **S06-PQ Smoke 004**
(`SMOKE_FAIL`). Both historical authorities remain consumed and their
namespaces closed. Campaign 006 remains `INCONCLUSIVE / HARNESS`; R03 remains
`NOT_EXECUTED / SCOPE_CONFLICT`. No sealed historical artifact or disposition
was modified.

### P01-F03 Projection Eligibility Regression

The existing direct projection tests retain their positive model-owned and
explicit-endpoint cases and partial/extra-fact rejection, with five typed
negative cases for dependency-bearing obligations, shared-scope rules, multiple
scopes, a non-request-owned scope, and a mismatched section target. The
directly affected selection passed 8/8 in 5.30 seconds. Full captured output
and the compiler probe are retained in the P01 closure package.

### P01 Classification and Limits

The compiler-informed planner projection is an `ADAPTED CONDITIONAL_TECHNIQUE`,
not a settled architectural invariant. Existing canonical admission authority
and preservation of model-owned scientific interpretation remain requirements.
Evidence establishes provider-free contract communication and deterministic
admission behavior only; it does not establish improved live compliance,
provider acceptance, or model performance. The production planner and manifest
are unchanged by this review closure. H01-F01 remains open and context fit
remains `UNVERIFIED`. Keep `well_log_os-bdn.7` IN_PROGRESS and C2 inactive.
DRIFT_CHECK: PASS — bounded P01 review closure, no live execution, and no
change to the accepted production implementation or manifest.

## S06-PQ-P01 Final Acceptance and Smoke 005 Preparation (2026-12-22)

SOL disposition: `S06_PQ_P01_ACCEPTED_PROVIDER_FREE`. P01-F01 is CLOSED with
the reduced empirical scope accepted; P01-F02 and P01-F03 are CLOSED. The
architecture decision is KEEP and the projection remains an
`ADAPTED CONDITIONAL_TECHNIQUE`. No additional P01 implementation or corrective
qualification is required absent contradictory evidence. The accepted
engineering review ZIP SHA-256 is
`17900d9386ecc3342b580c2f6dd23fb46afcb66466643c48138ee8431dc662ef`; the
accepted closure ZIP SHA-256 is
`41c11397ade6dfc6bfd93c3eae64340aa16957fee3134268aa541a6c14ab57db`. The
working source and profile match the engineering review package, and the
final S06-PQ verifier test and governance files match the closure package.
The accepted production manifest remains
`a7a4154f6d33d8232879d73523eb86501f166f2b937c9537c08833dea757e45c`.

The scoped closeout commit is the immutable implementation checkpoint for the
proposed next smoke; its exact identity is recorded in the Bead closeout
comment and final handoff. Other candidate bindings are planner source
`952f53b82de13151b56481809fd822c371aa4f0ced0ce0c7d401b686e4d2f02d`,
PlannerWirePlan schema
`4868e08ccd43c628565651e285f11427ba60788a29b5bcc1213ba89810926232`, profile
`9a2afb0b4f248f33067906dd67e42a9a0b0552699f7f078f548eefb22cf0bd2d`, and
notebook-smoke harness
`3989530bdfd2dd4966f3729ef1f07f925e58fa87a1828162766938f71ffde8a9`. The
profile's historical `accepted_checkpoint` remains its existing foundation;
the successor authority separately binds the actual executing checkpoint.

### Proposed Smoke 005 — Not Authorized or Allocated

Proposed authority: `HA-S06-PQ-CANONICAL-NOTEBOOK-SMOKE-005`. Proposed
namespace: `wellplot-s06-pq-canonical-notebook-smoke-20261222-005`. Both were
checked unused in local records, and the namespace path does not exist. No
descriptor or namespace is allocated. Proposed execution uses the unchanged
canonical command
`scripts/run_d5_live_campaign.sh notebook-smoke s06-pq "$AUTH_JSON"`, only
after fresh Human Authority and integrated launch-context readiness.

The frozen three-case profile, source and starting-state inputs, runtime
identity, controls and criteria remain unchanged. Runtime remains
`qwen4-35b-a3b-ud-q4_k_xl` on PolyStrata 0.1.66, context 65,536, output ceiling
16,384, temperature 0, thinking disabled, and timeout 900 seconds. The
proposed execution retains six expected first-pass generations, maximum twelve
logical and physical attempts, maximum four generations per case, per-case
planner/report-worker/section-worker/response-agent ceilings 2/2/2/0, zero
retries, zero response-agent calls, and at most one publication per case.
Stop at the first terminal failure and leave later cases NOT_RUN. PQ-S01 is the
regression control for scalar addition/C01 delegation/H02 omission behavior;
the P01 scale projection must be absent. PQ-S02 verifies the accepted
compiler-informed projection, that unresolved endpoints are not planner
assignments, supported SET representation selection, and specialist-supplied
`-25`/`125` endpoints before canonical materialization and preservation checks.
PQ-S03 verifies actual report-worker delegation and compiler-owned
Company=`Compiler Lab` materialization, without the scale projection. Smoke
004 comparison is historical and non-matched; the deferred 15% holdout is
excluded.

H01-F01 remains open and context fit is `UNVERIFIED`; any future authority must
explicitly address this uncertainty for its bounded execution. The raw
worktree-status digest is not a content review of unrelated dirty or untracked
paths and is not, by itself, a reviewed launch allowlist. Those paths are
preserved outside the accepted P01 commit. No endpoint or credential access,
inference, authority allocation, descriptor creation, or namespace allocation
occurred. Historical Smoke 001–004, Campaign 006, and R03 dispositions remain
unchanged. Keep `well_log_os-bdn.7` IN_PROGRESS and C2 inactive. DRIFT_CHECK:
PASS — final P01 closure and bounded preparation through the existing route.

## S06-PQ-H03 Accepted Closeout and Smoke 006 Preparation (2026-12-22)

SOL disposition: `S06_PQ_H03_ACCEPTED_PROVIDER_FREE` and
`S06_PQ_005_COLLECTION_ACCEPTED — SCIENTIFIC_TRANSACTION_SUCCESS —
HARNESS_ADJUDICATION_PENDING`. Architecture decision: KEEP; qualification
verifier decision: ADAPT. The accepted corrective review ZIP SHA-256 is
`99e7c661f60875e6566ec886c82a774cda6e752c7692d67bde9c3587e37776f7`. The
exact local runner and test files match the accepted fingerprints:
`scripts/nlp_d5_live_semantic_qualification.py`
`e795652d46cd82f7b0769f7da76f596d1c37c207ac416e5075494637019ce8ac` and
`tests/test_s06_pq_notebook_smoke.py`
`2a35b1ecb634e83cfe095e861a1a97e89b1fd0c6ffe534b0147e38f1791673e5`. The
successor S06-PQ harness fingerprint is
`a411c2af1d8cbe5c021967092f148cfd6faa3c12f3c4ccc8ae59c9c793806d0b`; the
frozen profile remains
`9a2afb0b4f248f33067906dd67e42a9a0b0552699f7f078f548eefb22cf0bd2d`, and
the production manifest remains
`a7a4154f6d33d8232879d73523eb86501f166f2b937c9537c08833dea757e45c`.

Smoke 005 remains terminal `SMOKE_FAIL`, with consumed authority and closed
namespace. Its accepted evidence archive SHA-256 is
`46b69d15d4f418a7d2d7448668ae561ec2a9d4bea3ead3b5e9e99ea5643c4c2b`,
terminal SHA-256 is
`3948d12851754958c70772283e1bf63041142beff08b271552ffc38bee53ec2b`, and
model-I/O SHA-256 is
`068351eb982c5cfd7ec7a13f3437054feaaebff26c70cc7ddee164f2cd621b31`. The
separate SOL adjudication confirmed a qualification false negative. PQ-S01
passed; PQ-S02 completed its canonical scientific transaction and all
recorded host-stage postconditions; PQ-S03 remains `NOT_RUN`.

The predecessor verifier required all roles after the initial planner call to
be the expected worker. PQ-S02's observed order was planner, planner,
section-worker. The first planner response failed semantic plan validation;
one authorized native correction passed correction-scope and semantic
validation, followed by a successful section-worker generation. First-pass
counts were one planner and one section worker; final counts were planner 2,
section worker 1, report 0, response agent 0. Three case calls and one
publication remained within planner/worker role maxima of 2/2 and four calls
per case. Campaign totals were five logical generations and physical
attempts, one correction, two verified publications, and zero SDK/transport
retries or response-agent generations. The transaction's scientific success
and the collector's historical terminal failure remain distinct records.

The accepted qualification-only correction permits one or two planner calls
before one or two calls to the expected worker, retaining role and total case
ceilings and rejecting excess, misordered, or unauthorized calls. The
provider-free regression test drives the native planner-correction sequence
through the canonical mocked notebook transaction and verifies first-pass and
final accounting, scientific postconditions, and custody. Full
`tests/test_s06_pq_notebook_smoke.py`: 40 passed; focused correction/role
selection: 11 passed. Ruff, format, compile, and diff checks passed. No
production semantic implementation changed. The checksummed review package is
under
`workspace/evaluations/.archive-staging/s06-pq-005-accounting-corrective-review/`.

Promoted knowledge: qualification must distinguish first-pass role
progression from authorized native correction accounting; successful
scientific transaction evidence is not overwritten by a collector terminal
disposition. The P01 intended operation representation has positive live
support. Planner goal text contained the anticipated scale endpoints, so
independent specialist arithmetic and complete elimination of planner
scientific reasoning are not established; no corrective is initiated for
that limitation.

### Proposed Smoke 006 — Preparation Only

Proposed authority `HA-S06-PQ-CANONICAL-NOTEBOOK-SMOKE-006` and proposed
namespace `wellplot-s06-pq-canonical-notebook-smoke-20261222-006` were checked
absent from local repository records and Beads; the namespace path is absent.
They remain proposed and unallocated. No descriptor or execution evidence
namespace was created. After fresh Human Authority and in-launch readiness,
the only supported command remains
`scripts/run_d5_live_campaign.sh notebook-smoke s06-pq "$AUTH_JSON"`.

The accepted executable/harness, frozen three-case profile, and scientific
inputs remain bound to the fingerprints above. Preserve six expected
first-pass generations, twelve maximum logical and physical attempts, four
maximum calls per case, existing per-role maxima 2/2/2/0, zero SDK and
transport retries, zero response-agent calls, one publication maximum per
case, and stop on the first terminal failure. PQ-S01 and PQ-S02 are regression
controls; PQ-S03's live compiler-owned report-metadata materialization is the
remaining objective. Do not treat this as a new research question or reopen
isolated-case execution feasibility.

H01-F01 remains open; context fit is `UNVERIFIED`. This preparation does not
authorize live execution. Campaign 006 remains terminal `INCONCLUSIVE /
HARNESS`, R03 remains `NOT_EXECUTED / SCOPE_CONFLICT`, and
`well_log_os-bdn.7` remains IN_PROGRESS. DRIFT_CHECK: PASS — accepted H03
closeout and preparation only for the existing canonical three-case route;
no new runner, authority, namespace, or execution path.

## S06-PQ-006 Final Adjudication and Product Interpretation (2026-12-22)

SOL accepted the collected evidence as
`S06_PQ_006_COLLECTION_ACCEPTED — SCIENTIFIC_EXPECTATION_MISMATCH —
INTERPRETATION_AMBIGUITY_IDENTIFIED`. Preserve Smoke 006 as terminal
`SMOKE_FAIL`, with its consumed authority and permanently closed namespace.
The accepted review archive SHA-256 is
`45a22b386bd1b40c348552d1cda6c256b4415772cf68895666ba956e7e57238e`; terminal
SHA-256 is
`c235555420ca31c2048384926b14c95cf323c825557669736dcbebf2a642d05e`, and
model-I/O SHA-256 is
`12ddd44a131b39d1bd8a692d46f71d6901698d2ed333a7b7ea0e5ddf0d199de5`. PQ-S01
passed; PQ-S02 failed against the frozen expected result; PQ-S03 was
`NOT_RUN`. The frozen acceptance criterion and sealed artifacts are unchanged.

The actual PQ-S02 planner chose SET binding and a complete capability
hierarchy, supplied only the compiler-established `scale_kind`, and did not
place numerical endpoints in its goal. The specialist received the authorized
`update_curve_scale` descriptor, original linear scale 0–100, inspected target,
and source context. It supplied minimum -12.5 and maximum 112.5; the canonical
engine materialized those values. All 18 recorded host-stage checks passed.
This supports planner-to-specialist responsibility separation and does not
establish correctness against the frozen expected -25 to 125.

The request said “expanded by approximately 25% on either side of its current
midpoint” without specifying the reference quantity. Extending each endpoint
by 25% of the original full range gives -25 to 125; expanding each half-range
by 25% gives -12.5 to 112.5. The observed response is consistent with the
second interpretation, but the model's reasoning is unavailable. Human
Authority accepts the reversible conversational result as
`ACCEPTABLE_INTERPRETATION`, not unacceptable product behavior. The verifier
correctly detected the frozen numerical mismatch. Do not reclassify Smoke 006
as PASS, modify the criterion retroactively, or implement a corrective.

For the product, conversational scientific authoring should permit the
scientist to inspect and ask for an explanation, clarify intent, and request a
subsequent refinement. Clarification should be proportionate to consequence,
reversibility, and whether required physical information is available. This
product requirement is not independently qualified by Smoke 006. Future
experiments must distinguish deterministic requests from interpretative or
conversational requests and establish the intended interpretation before
assigning an unambiguous numerical oracle.

The cumulative posture is
`ARCHITECTURE_ACCEPTED — PARTIAL_LIVE_QUALIFICATION —
OPERATIONAL_LIMITATIONS_RETAINED`. Accepted provider-free implementation,
live scalar addition, and the accepted Smoke 005 scale transaction remain
within their demonstrated scope. Smoke 006 provides additional responsibility-
separation evidence but is terminal `SMOKE_FAIL`. Live report metadata
qualification remains outstanding because PQ-S03 was not run. Smokes 003 and
005 retain their separately accepted qualification false-negative findings.
H01-F01 remains `OPEN`; context fit is `UNVERIFIED`. Campaigns 004 and 006
remain `INCONCLUSIVE / HARNESS`; R03 remains `NOT_EXECUTED / SCOPE_CONFLICT`.

## Roadmap Recovery: Canonical Template-Fragment Increment

The next already-accepted product increment is the “Canonical Template-
Fragment Increment” in
`docs/architecture/COMPILER_DISCOVERED_OPERATION_ARCHITECTURE_DESIGN.md` §6.
Its original scope is a thin typed metadata envelope around an
`AuthoringSectionSpec`-compatible fragment, one original role-level CBL
composition example, and instantiation into existing `AuthoringDocumentIntent`
through the current canonical transaction. It is not a new executor, document
schema, template planner, comprehensive library, or extraction/migration
feature.

Reuse `AuthoringSectionSpec`, `AuthoringDocumentIntent`, capability/archetype
and policy metadata, existing physical inventory/resolution, notebook grouped
clarification, established defaults, reconciliation, canonical admission,
publication, persistence, and rendering. Source/role binding and any
template-local identity must be resolved/remapped by existing host-owned
mechanisms. Keep lower-level operations for novel requests. The existing
`src/wellplot/mcp/assets/packet_blueprints/cased_hole_cbl_vdl.yaml` is
structural precedent only, not a source of universal rules.

No live PQ-S03 report-metadata pass is a prerequisite for this provider-free
section-composition work; report metadata and section-template instantiation
are separate scopes. The Smoke 006 percentage ambiguity is unrelated and need
not be resolved first. H01-F01 exact context-fit qualification is likewise
not required for provider-free implementation, but remains mandatory before
applicable future live qualification. Relevant source entry points include
`src/wellplot/model/authoring.py:1198`,
`src/wellplot/model/intent.py:468`,
`src/wellplot/authoring_context.py:167`,
`src/wellplot/authoring_defaults.py:738`,
`src/wellplot/authoring_reconciler.py:1339`, and
`src/wellplot/agent/direct_notebook.py:785,872`. The next bounded scope should
begin with a source/owner check, then implement only the minimal envelope and
loader if no existing canonical resource owner is suitable, plus one original
CBL role composition and focused provider-free positive/fail-closed tests.

`well_log_os-bdn.7` remains IN_PROGRESS and is the governing S06 architecture
Bead. The closed child `.7.2` is the compiler-owned report delegation
corrective; no dedicated template Bead was found or created. No design or
global decision-protocol changes are needed. No section-template code was
implemented under this adjudication. DRIFT_CHECK: PASS — preserve the accepted
terminal experiment and recover the existing template roadmap only; no new
experiment, implementation, or approval mechanism was opened.

## Canonical Template-Fragment Increment — Provider-Free Candidate (2026-12-23)

The implementation authority for the already accepted architecture §6
increment was exercised provider-free. Candidate source diff base:
`cdfdb426dce9163c968a8a5201997b8ce6220d48`; accepted implementation
foundation: `d2619a0c1e8f7908ce4cf002b3a636659f162055`. The documentary
successor is not a production change. Candidate status is pending independent
SOL review; no commit or push was made for this increment.

The bounded packaged resource is `wellplot.cbl.section.v1`. Its strict typed
envelope declares supported source formats and measurement families, Main and
optional Repeat source slots, transient repeat-of metadata, reference-depth
composition, a required scalar CBL amplitude role, an optional array waveform
role, and references to existing canonical track/default policies. Its
fragment uses only template-local identities and omits source paths, physical
references, sample values and materialized presentation. A wheel build
confirmed that `section_templates/cbl_section.yaml` is packaged.

The resource is owned by `wellplot.agent.code_mode.section_templates`, while
selection uses the existing `ReconstructSectionAction`. The host verifies the
already inspected source, validates the template slot and role cardinality,
and admits an optional role only when the request compiler supplied a
corresponding channel obligation. Expansion returns the existing typed
`SectionSemanticDraft`; existing semantic validation/compiler and canonical
authoring transactions perform identity resolution, defaults, reconciliation,
admission, execution, persistence, readback and rendering. No downstream
template executor or alternate authoring workflow exists.

Two necessary in-scope boundary fixes were qualified. New-section
reconstruction no longer asks the existing-section scalar-binding resolver to
resolve the new section's channel obligations. The shared post-lowering
obligation check now recognizes `raster_binding` IDs alongside
`curve_binding` IDs. A synthetic DLIS transaction verifies the optional array
role's physical reference/freshness pin, native depth and waveform arrays,
canonical VDL profile/default policy, absent invented sample axis, saved
artifact render validation and reload. The existing scaffold remains valid
and is preserved; a follow-up ordinary scale edit keeps the exact CBL physical
reference. Invalid resource identity, missing required roles, unauthorized
optional roles, unsupported planned capabilities, stale sources and
ambiguous same-mnemonic physical roles have no publication; rejection leaves
saved bytes unchanged where applicable.

The final focused selection was:

```text
uv run python -m pytest -q tests/test_section_templates.py tests/test_code_mode_semantic_section_compiler.py tests/test_section_work_contract.py tests/test_code_mode_workflow.py tests/test_code_mode_planner.py tests/test_code_mode_capability_safety.py tests/test_code_mode_enrichment.py tests/test_direct_notebook_transaction.py
386 passed in 22.35s
```

Ruff check and format check, `compileall`, wheel build, generated D5
single-engine manifest attestation/check and
`scripts/check_d5_single_engine_reachability.py --repo-root .` passed. The
production manifest SHA-256 is
`bc2c17d7a1fa84404c742a2243c7666ce7da9acbd76d3b6d50b91c129ecf2be5`.
Provider-side structured-output compatibility for the changed reconstruction
union remains unqualified; these results establish provider-free canonical
behavior only.

Smoke 006 remains terminal `SMOKE_FAIL`, preserving its frozen acceptance
criteria and consumed authority; Human Authority separately accepted the
observed reversible interpretation as `ACCEPTABLE_INTERPRETATION`. H01-F01
remains OPEN/context fit UNVERIFIED. No new smoke or scientific execution was
performed. Keep the template Bead `well_log_os-bdn.7.3` IN_PROGRESS until
independent review. DRIFT_CHECK: PASS — provider-free implementation reuses
the accepted canonical transaction and does not create another engine,
workflow or qualification framework.

## Canonical Template-Fragment Bounded Closure (2026-12-23)

The successor closure addresses SOL findings TF-F01 through TF-F04 without
changing the accepted architecture or live execution profile.

- **TF-F01 — CLOSED.** The existing D5 production component map now hashes
  `src/wellplot/agent/code_mode/section_templates/cbl_section.yaml`. A focused
  regression builds a valid manifest, changes only the resource bytes, and
  verifies that the same attestation check rejects the drift. No second
  manifest or signature mechanism was added.
- **TF-F02 — CLOSED.** Unused track policy references and the scalar `normal`
  role reference were removed. Track widths continue to use existing generic
  form defaults. The retained VDL array-role reference resolves the existing
  `vdl_array` archetype and its profile/colormap defaults; the envelope rejects
  role-kind incompatibility, including a known `reference_depth` policy.
- **TF-F03 — DELIMITED / NOT CLAIMED.** Main/Repeat slots and the transient
  `repeat_of` relationship are exposed, and direct expansion validates each
  selected slot/source handle. A complete combined Main/Repeat canonical
  transaction is not qualified. Source inspection and the bounded attempted
  mock showed that the current deterministic request compiler does not
  materialize the separate scoped track/channel obligations for that combined
  request; capability admission consequently rejects the ungrounded
  composition. The corrective does not bypass this boundary or add request
  extraction/orchestration. No persistent relationship model was introduced.
- **TF-F04 — CLOSED.** The typed envelope now checks binding-local identity
  uniqueness before constructing its lookup, with a malformed-resource
  regression.

Final focused command:

```text
uv run python -m pytest -q tests/test_section_templates.py tests/test_code_mode_semantic_section_compiler.py tests/test_section_work_contract.py tests/test_code_mode_workflow.py tests/test_code_mode_planner.py tests/test_code_mode_capability_safety.py tests/test_code_mode_enrichment.py tests/test_direct_notebook_transaction.py tests/test_d5_single_engine_convergence.py
397 passed in 32.92s
```

Targeted policy, resource-drift, malformed-identity, scalar transaction,
optional VDL transaction, and current-manifest checks are included in that
selection. Ruff, format, compilation, wheel build/resource listing, D5
manifest attestation and single-engine reachability also pass. The refreshed
manifest SHA-256 is
`25369da83c6ab5c3755a7418ed9a78d4e4ef601da4a2fdf8f02f17e795b16de5`.

Provider-side schema acceptance remains unqualified. Smoke 006 remains
terminal `SMOKE_FAIL`; the separate `ACCEPTABLE_INTERPRETATION` product
disposition, H01-F01 OPEN/context fit UNVERIFIED, and live PQ-S03 limitation
are preserved. No endpoint access or inference occurred. Candidate remains
uncommitted for independent review. DRIFT_CHECK: PASS — only close resource
integrity, supported policy semantics and local identity validation, while
delimiting unsupported multi-section obligations rather than broadening the
canonical compiler or transaction.

## Canonical Template-Fragment Independent Acceptance (2026-12-23)

SOL independently accepted the bounded provider-free implementation as
`TEMPLATE_FRAGMENT_ACCEPTED_PROVIDER_FREE — BOUNDED_COMPOSITION_SCOPE`.
Accepted review archive SHA-256:
`4d7ac634a7022e87ebd2c2b0b546d9522a1a7e297dbf95776fd08ca9a412eb0d`.
Accepted production manifest SHA-256:
`25369da83c6ab5c3755a7418ed9a78d4e4ef601da4a2fdf8f02f17e795b16de5`.
The retained qualification remains 397 passed in 32.92 seconds; SOL inspected
the package and did not rerun it.

TF-F01, TF-F02 and TF-F04 are closed. TF-F03 remains delimited/deferred: no
combined Main/Repeat canonical transaction or live reconstruction-schema
compatibility is claimed. The settled knowledge is that templates are
declarative resources expanded through the existing reconstruction and
semantic compilation path; physical resolution, defaults, reconciliation,
validation, execution, persistence and rendering remain with canonical
owners. Packaged executable resources are part of the existing production
attestation closure. Policy references must denote supported, consumed
semantics. Template-local identities are unique and separate from canonical
presentation IDs. Instantiated sections remain editable through ordinary
authoring. User-defined template extraction is deferred.

The accepted provider-free implementation is committed as the Canonical
Template-Fragment increment; its immutable commit is reported in the handoff.
Bead `well_log_os-bdn.7.3` is closed after meeting its accepted bounded scope.
Parent `well_log_os-bdn.7` remains IN_PROGRESS for roadmap assessment, and
`.7.1` preservation-only admission remains independently open. Smoke 006
remains terminal `SMOKE_FAIL` with the separate
`ACCEPTABLE_INTERPRETATION` product disposition; H01-F01 remains OPEN/context
fit UNVERIFIED and live PQ-S03 remains unobserved. DRIFT_CHECK: PASS — record
provider-free acceptance without promoting live readiness or claiming
unsupported combined composition.

## Preservation-Only Section Scope Admission Candidate (.7.1, 2026-12-23)

The uncommitted candidate starts at accepted template checkpoint
`90dbecb44c9c197f46420fb90f17630680641a73` (parent
`cdfdb426dce9163c968a8a5201997b8ce6220d48`). It reuses existing
`RequirementProvenance` to distinguish direct scope mentions from preservation
mentions. Preservation-only named pass/section references remain compiled
host context but are removed from the planner's expected-task set. A planner
task that targets such a scope is still rejected; all directly requested
scopes retain exact task coverage. Direct modification and whole-section
preservation of the same selector produce a conflicting compilation before
provider dispatch. Existing canonical document-preservation validation remains
the postcondition authority; no action or exception is introduced for a
preservation-only reference.

Provider-free evidence uses the existing planner and notebook architecture:

```text
PYTHONPATH=.:src uv run --no-sync python -m pytest -q tests/test_code_mode_planner.py tests/test_section_templates.py
154 passed in 28.81s

PYTHONPATH=.:src uv run --no-sync python -m pytest -q tests/test_code_mode_workflow.py tests/test_code_mode_semantic_section_compiler.py tests/test_direct_notebook_transaction.py
91 passed in 4.83s
```

The planner tests cover a Main Pass objective plus preservation-only Repeat
Pass and Gamma Ray scopes, rejection of an extra preservation-scope task,
required coverage for independent Main and Repeat objectives, and pre-provider
rejection of contradictory same-section modification/preservation. The
canonical notebook regression edits Main Pass CBL scale, publishes once,
verifies unchanged Repeat Pass state and exact binding identity, then confirms
persistence, reload and rendering. These are provider-free results, not live
model evidence.

Production manifest SHA-256:
`822c331da5122f748fa2c8ac8fd5429f801f3a0685726d154b07ec63284f2d6e`.
Manifest attestation and single-engine reachability passed (99 canonical
components, no forbidden modules or retired-compiler references). This
candidate remains uncommitted and pending independent SOL review; Bead
`well_log_os-bdn.7.1` and parent `well_log_os-bdn.7` remain IN_PROGRESS.
Smoke 006 and all previously retained limitations remain unchanged. No live
endpoint, credentials, or inference were used. DRIFT_CHECK: PASS — preserve
the single canonical planning and transaction path.

## Preservation-Only Scope Bounded Closure Candidate (2026-12-23)

Independent review confirmed two defects in the preceding candidate. First,
`preserve`/`retain` could grant preservation-only status without an explicit
whole-section state, while `keep`/`leave` could borrow a later property-level
`unchanged` expression. Second, a Main/Repeat mention suppressed all generic
named-section targets, including an unrelated actionable target.

The correction requires an explicit state directly following the section
reference, with a bounded exception for the already-qualified
`Repeat Pass and all other content unchanged` form. A bounded coordinated
Main/Repeat form assigns preservation provenance to both names. Retention plus
an added VDL track and a CBL scale change with only depth left unchanged remain
direct scopes and require planner tasks. Other ambiguous phrasing does not
receive preservation-only status. Generic target matches are now retained
unless they are an exact duplicate of an overlapping Main/Repeat selector.

Compiler/admission evidence: before correction, both actionable Repeat cases
were classified preservation-only; coordinated whole-pass preservation marked
Main as preserved but Repeat as direct; and `In Main Log, ...` followed by a
Repeat preservation clause omitted Main Log from compiled scopes. Attaching a
Main Log planner task then failed with `unexpected_scope_assignment`. After
correction, the actionable cases require Main and Repeat tasks, both coordinated
passes are preservation-only, and the named Main Log objective remains direct
and passes attached-obligation extraction coverage while Repeat remains
preservation-only. The existing canonical notebook preservation transaction,
single-publication/readback/render assertions, and contradictory-request
pre-provider rejection remain passing.

Qualification commands and retained results:

```text
PYTHONPATH=src:. .venv/bin/pytest -q tests/test_code_mode_planner.py tests/test_section_templates.py
158 passed
PYTHONPATH=src:. .venv/bin/pytest -q tests/test_code_mode_workflow.py tests/test_code_mode_semantic_section_compiler.py tests/test_direct_notebook_transaction.py
91 passed
PYTHONPATH=src:. .venv/bin/pytest -q tests/test_d5_5j_obligations.py
97 passed
```

Ruff check and format, targeted compileall, D5 production attestation, and
`git diff --check` pass. The refreshed production manifest SHA-256 is
`c1b652f23b63621e7e31ec37ec9ec1151d10f4e76ba4318c8644f7ec1f07c65c`.
Candidate remains uncommitted pending independent SOL review. Bead
`well_log_os-bdn.7.1` and parent `.7` remain IN_PROGRESS. No endpoint,
credential, or live inference access. DRIFT_CHECK: PASS — close only the two
demonstrated request-admission regressions within the existing canonical
compiler/planner boundary.

## Preservation-Only Scope Admission — Independent Acceptance (2026-12-26)

SOL accepted this bounded provider-free corrective as
`S06_PRESERVATION_SCOPE_ACCEPTED_PROVIDER_FREE`; PS-F01 and PS-F02 are closed,
and the architecture decision remains KEEP. The accepted review archive
SHA-256 is
`8ff80a5bcbf6f22259bf43b5e282597f4e9a052dddd50da46c8bdf277637c029`, bound to
base `90dbecb44c9c197f46420fb90f17630680641a73`. The production manifest
SHA-256 remains
`c1b652f23b63621e7e31ec37ec9ec1151d10f4e76ba4318c8644f7ec1f07c65c`.

The retained qualification is 158 planner/template tests, 91 adjacent
workflow/compiler/transaction tests, and 97 request-obligation tests (346
passing executions). The accepted archive's seven candidate files were
verified byte-identical to the local candidate, so the already retained tests
and static-check output were reused rather than rerun.

Preservation-only references are host provenance, not execution requests or
mutation authority. Genuine objectives keep mandatory planner coverage. The
recognized preservation form requires affirmative supported evidence;
ambiguous retention and property-only preservation remain actionable; unrelated
named-section targets remain discoverable; and contradictory same-section
modification plus whole-section preservation fails closed. The canonical
preservation verifier remains authoritative. This closes scope admission only;
it does not qualify complete multi-section scientific obligation compilation
or generalized natural-language understanding.

Bead `well_log_os-bdn.7.1` is closed; accepted template-fragment Bead
`well_log_os-bdn.7.3` remains closed. Parent `well_log_os-bdn.7` remains
IN_PROGRESS because the existing parent note keeps S03 and S05 as hard
prerequisites: `.4` remains IN_PROGRESS and `.6` remains open. No new exit
criteria are added. Preserve Smoke 006 as terminal `SMOKE_FAIL` and its
separate `ACCEPTABLE_INTERPRETATION` product disposition. The cumulative
posture remains `ARCHITECTURE_ACCEPTED — PARTIAL_LIVE_QUALIFICATION —
OPERATIONAL_LIMITATIONS_RETAINED`; H01-F01 is OPEN, context fit is UNVERIFIED,
and live PQ-S03 remains unobserved. Provider-side template reconstruction
schema compatibility remains unqualified; combined Main/Repeat composition
and user-defined template extraction remain deferred. Conversational
explanation and subsequent refinement remain product requirements, not
capabilities qualified by this provider-free increment. No endpoint,
credential, or live inference access occurred. DRIFT_CHECK: PASS — close only
the accepted preservation admission increment and preserve the remaining
roadmap and operational gates.

## PD-F01 Integrated Authoring Closeout

Independent SOL acceptance: `PD_F01_ACCEPTED_PROVIDER_FREE`, PD-F01 closed,
architecture KEEP. Base: `2f80754cdf8b3b930999a9ff92621a94a9637f80`.
Accepted review ZIP SHA-256:
`966822d634fc7216e70cd401861179a6e5ff0812428a84102fbfbe82cc3e86a3`.
Production manifest SHA-256:
`1618e382b6ef603c15371700914fbc856fe5d98fa791a28b231678f8bac20e84`.
Archive inventory, candidate files and scoped diff matched at closeout.
Retained results: 48 operation/template tests, 11 scope/preservation tests,
one existing track-ambiguity regression, static checks, manifest attestation
and single-engine reachability. Qualification was not repeated.

The original failed demonstration remains unchanged. The provider-free
continuation resumed from its retained scale-revision YAML. The independently
inspected persisted delta is one ECGR_STGC physical binding on Main Pass / CBL;
existing CBL/VDL state was preserved, reload and rendering succeeded, and the
full PDF contains 76 pages. The one-off persistence observer count was not
retained; exact single publication is independently covered by the focused
regression, not established for the real-source continuation. Preserve the
report and previews for scientific presentation review without treating the
observations as established renderer defects.

This does not qualify live model competence, generalized hierarchical language
interpretation, or complete conversational explanation. Preserve Smoke 006
`SMOKE_FAIL` and separate `ACCEPTABLE_INTERPRETATION`, partial live qualification,
H01-F01 OPEN/context fit UNVERIFIED, unobserved live PQ-S03, unqualified live
reconstruction-schema compatibility, deferred combined Main/Repeat composition,
and all historical S03–S06 progression criteria and dependency edges.
DRIFT_CHECK: PASS.
