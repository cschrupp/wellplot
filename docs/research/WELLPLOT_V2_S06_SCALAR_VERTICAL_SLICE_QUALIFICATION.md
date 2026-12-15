# WellPlot V2 S06 Scalar Vertical-Slice Qualification

**Status:** Provider-free scalar implementation accepted; first add-track live smoke inconclusive.
**Baseline:** `28c2e8b80a2453282cd7c9f45838964cd9257ea7`
**Active slice:** One bounded scalar conversational transaction through canonical planner, section specialist, authoring, verification, and response-agent boundaries.
**DRIFT_CHECK:** PASS.

## Scope and result

This qualification exercises the exact request:

> In Main section, plot GR from 30-23a-3 8117_d.las on the Main track.

The production path remains the existing planner, `CanonicalSectionWorker`,
admission and lowering functions, reconciler, private authoring transaction,
shared postconditions, and optional response-agent integration. The section
specialist now makes a generic model-facing decision before deterministic
admission. The default worker behavior remains unchanged; the independent
decision mode is opt-in for this bounded scalar slice. No alternate compiler,
resolver, executor, workflow, or publication path was added.

Provider-free qualification uses injected responses at the structured-provider
boundary. It does not call a model or provider. The successful transaction uses
disposable private state and an isolated persistence/readback adapter to qualify
the existing transaction boundary. It is synthetic publication qualification,
not production publication, deployment, or live scientific evidence.

## Frozen fixture and source evidence

- LAS: `workspace/data/30-23a-3 8117_d.las`
- LAS SHA-256: `7e6c69c65713dc33303362ab91b767eb06371fd24a31856add8650e6d3bee1a9`
- Starting document: `Synthetic R3`, one `Main` section, one existing normal
  `Main` track of width 30 mm, and no bindings.
- Expected source fact, independently inspected from the pinned LAS: physical
  mnemonic `GR`, curve index 7, native unit `gAPI`.
- Expected result: one GR binding on the existing Main track, no track or
  section creation, no scale/style change, and no unrelated report or document
  change.

The provider-free test invokes the canonical inspection and resolution path,
then verifies source identity and unit against the privately modified candidate.
The model response and its rationale are not treated as source or readback
authority.

## Decision and authority boundaries

1. `AgentSession.revise()` compiles the original request and returns the
   canonical requirement compilation and scope binding through the existing
   result callback. The test verifies the exact normalized request digest,
   four compiled requirements, zero dependencies, and completed binding.
2. The planner assignment is checked before worker dispatch. Missing or extra
   request work, wrong section/track/source, or a substituted mnemonic cannot
   proceed to apply.
3. In the opt-in independent scalar mode, the section specialist receives the
   accepted generic `SectionSpecialistObservation` schema and role manual. Its
   input includes the request, assigned objective, current document facts,
   inspected source inventory, capabilities, constraints, and legitimate
   request-local handles. It does not include `required_action`, an
   action-specific response schema, a prescribed operation type, or an
   action-specific example.
4. The specialist's proposed action proceeds only through existing typed
   admission, identity checks, normalization, lowering, reconciliation,
   private application, and shared verification. An incorrect or non-executable
   decision is rejected; the host does not replace it with the expected action.
5. The optional response agent receives the actual transaction result,
   authoritative verified outcome records, saved-document identity, relevant
   inspected facts, and unresolved work. It does not receive a success outcome
   synthesized from model rationale. Private verification and successful
   publication remain distinct.

`DirectNotebookSession.revise(..., response_agent=True)` is the opt-in existing
entrypoint for this integration; the default remains `False`. If response
generation fails after the authoring transaction has completed, the response
failure is reported without replaying or retroactively invalidating that
transaction. A stale source or document state fails closed and cannot be
reported as a current verified outcome.

## Provider-free evidence

The complete synthetic model-facing requests, advertised schemas, injected
first responses, contract identities, and transaction evidence are retained in
[S06 scalar vertical-slice mock exchanges](../evaluations/agent-code-mode/S06-scalar-vertical-slice-mock-exchanges.json).

Artifact SHA-256: `b50a8e0f7cc590f476f6dc88dbf511033f879c9143e7609d3df9d18bb080c04d`.
The artifact labels all responses and telemetry as injected/synthetic; it
contains no actual provider traffic or credential material.

| Boundary | Identity / evidence |
| --- | --- |
| Planner prompt | system `db179e931d02b63550649d4e4f0cfa6d0b2318714b6c18550a5a3827395acf58`; user `5a9a16e07562dff1d7030033e27e00ab11c9b80733f3368ccca954c467d78630`; schema `04c2111a29acd3914a47ce809e738798ca9fe0e7f473a0bc5447ba2e9d3e35b4` |
| Section specialist | accepted manual/system `f2522ae3d1191eb6db265af04c230e93d7f71a03b3194027e334d69a724088e0`; user `5b233187e4338cc12b9623ca1200381a90e0ad9b7437b715e60f169c5a7a5d48`; generic schema `ac2928f97643f08becb002a5229a950ecbfa6adae62140bb40d39c5ae1e401a1` |
| Response agent | accepted instructions/system `782a1cf6b463b57211d3231aeb62214b50a681d5e4e69b68e6781c2555d33bcd`; user `2d22980a32fbfff435d6a6c51995c549f267a09b3eaf1501d47f9155b97f3c59`; schema `7cfe35615916d50c78f293870b72d72538b8e71b91d54c6ada4dc14a469f74ea` |
| Canonical request | SHA-256 `99ee26a214b3f31059df991b08bb6f2fcf9e1a2d5efab3b2aa7b860a020b4d16` |
| Requirement compilation | SHA-256 `5e48882cdb3e96a99cc2bea55c1109f86573771363b425f4406331c29229e7cd`; 4 requirements, 0 dependencies |
| Scope binding | SHA-256 `6448ba9de4ab351a4dcd8cf4b4b3e59ce4cd1d361f648824dcb7b229c8b5e23d`; `BINDING_COMPLETE` |
| Section work contract | v1 SHA-256 `75f341ec6f8099508750cf0f245ca55a848649b25441465569d3ed92d93cc266`; scalar `add_binding` to `track-1`, `source-1`, request binding `GR` |
| Lowered operation | v1 SHA-256 `f809c8e4c8697fba2b99dcc51c16902a2c181e3faa467a89af060d98ec5c6ca1`; one `ADD_BINDING` for `GR` on `track-1` |

The positive test connects all three injected role responses in one canonical
transaction. Its isolated readback confirms one GR binding on the original
track with no inferred scale, and preservation of unrelated document state.
The response-agent test receives the resulting actual execution evidence and
verified outcome record. The saved bytes and semantic document identity are
compared through the disposable adapter. Nothing is written to a production
document.

## Negative and preservation qualification

| Failure class | Provider-free result |
| --- | --- |
| Missing scalar assignment, wrong section/track/source, substituted `CGR`, or additional report/section work | Rejected before private apply; no persistence or response-agent success claim. |
| Specialist selects track creation, reconstruction, a fabricated request binding, wrong mnemonic/track, or an extra scale/style | Rejected at the existing admission/authorization boundary; no mutation. |
| Specialist returns clarification or unavailable finding | Cannot reach lowering or mutate the document. |
| Source basename collides or labels are ambiguous | Rejected; a unique inspected canonical identity is required. The request filename can match the inspected canonical basename without exposing a filesystem path to the model. |
| Source digest changes before persistence | Persistence is blocked. |
| Document changes after the transaction | Response agent cannot claim that the stale result is current. |
| Source changes after persistence | Response generation is skipped; the saved candidate is not claimed as current-source verified. |
| Response-agent first response is invalid/fails | Transaction is not replayed; no fabricated conversational success is returned. |
| Correct scalar action | One private GR binding is read back against the digest-pinned LAS; original unrelated state is preserved. |

The bounded action admits only the existing `AddBindingAction` form. It does
not authorize unit conversion, scale/style edits, track or section creation,
other channels, or additional work. This does not establish generalized
natural-language coverage or competence for other action families.

## Regression and static qualification

The final focused provider-free run was:

```text
PYTHONPATH=.:src .venv/bin/pytest -q \
  tests/test_s06_scalar_vertical_slice.py \
  tests/test_s06_host_safeguards.py \
  tests/test_d5_5j_obligations.py \
  tests/test_section_work_contract.py \
  tests/test_code_mode_planner.py \
  tests/test_code_mode_workflow.py \
  tests/test_code_mode_enrichment.py \
  tests/test_a10_r3_scalar_intents.py \
  tests/test_host_02_scalar_binding.py \
  tests/test_worker_authorization_gate_repair.py \
  tests/test_direct_notebook_transaction.py \
  tests/test_mcp_agentic_transaction.py \
  tests/test_agent_reachability.py \
  tests/test_d5_single_engine_convergence.py --tb=short
```

Result: **470 passed, 2 failed** in 96.78 seconds. Both failures are the known
`tests/test_agent_reachability.py` checks requiring the legacy module
`wellplot.agent.core`, absent from the accepted baseline inventory. They were
reproduced against the accepted baseline and are not caused by this slice. They
are not repaired here.

The focused report-boundary regression run was **61 passed, 3 failed**. The
three failures are:

- `test_graph_section_only_cleanup_skips_report_worker`
- `test_graph_mixed_repair_keeps_both_work_units`
- `test_composed_safety_layers_preserve_order_and_emit_both_warnings`

Each fails on the same pre-existing downstream `section_work_action_ambiguous`
diagnostic after its existing report-boundary warning. An equivalent
non-destructive run against the exact accepted parent produced the same test
failures and diagnostics. No report-boundary or section action-selection
behavior was changed in this slice; these failures are not repaired here.

Final static checks:

- `ruff check` on the 14 changed Python files: PASS.
- `ruff format --check` on the 14 changed Python files: PASS.
- `python -m compileall -q` on the changed Python files: PASS.
- `python scripts/d5_single_engine_attestation.py --check`: PASS; production
  manifest matches current source digests.
- `.venv/bin/python scripts/check_d5_single_engine_reachability.py`: PASS;
  98 canonical components, no forbidden modules, retired compiler violations,
  or source violations.
- `git diff --check`: recorded in the final handoff.

Repository-wide `ruff check .` reports 22 existing notebook-cell findings under
`examples/notebooks/` (developer examples and unrelated user notebooks). They
are outside this source/test/doc slice and were left untouched. The two
reachability pytest failures above are distinct from the passing single-engine
attestation and structural reachability audit. A first reachability invocation
under system Python failed because that interpreter lacks the project
dependency `jsonschema`; rerunning with `.venv/bin/python` passed.

## Limits and next authority boundary

- The result establishes one exact, provider-free scalar fixture, not arbitrary
  request completeness, general source resolution, or all specialist action
  families.
- No live inference, production publication, deployment, holdout use, dependent
  operation execution, C2 activation, or production routing change occurred.
- The accepted C2 reservation remains: `_resolved_section_id()` has a
  pre-existing empty-subtitle fallback that can match an unrelated section.
  This remains a mandatory blocker before dependency-aware execution. This
  scalar request is dependency-free and does not qualify or use that behavior.
- The negative S03, isolated-specialist, and response-agent progression results
  remain preserved. This provider-free slice does not mark S03 passed, unblock
  integrated H2/S04, or unblock S05.
- Any subsequent live transaction requires separate Human Authority, a fresh
  private document/evidence namespace, exact checkpoint and input binding,
  non-generative runtime/readiness checks, and an approved execution route
  whose call, retry, correction, mutation, and persistence limits are explicit.
  The provider-free injected-response test is not a live smoke, and the D5
  observation-only launcher must not be represented as exercising authoring or
  publication. No live invocation is authorized by this record.

The proposed Beads dependency decision is limited to review: after independent
acceptance of this exact slice, SOL/Human Authority may consider a single
dependency-free scalar-turn authorization under S06. That would not waive the
negative S03 result or remove the broader integrated H2/S04 and S05
dependencies. No Beads dependency or status change is made here.

S06 remains open pending independent integrated scalar qualification review.
**DRIFT_CHECK: PASS.**

## Slice 1 implementation candidate — provider-free review

**Status:** Implementation candidate; not independently accepted. **Active
objective:** correct the demonstrated planner/specialist authority mismatch
without changing the canonical workflow or using live inference.

The bounded compiler now distinguishes a structural normal-track default from
an explicitly requested title. A mnemonic in `Add a GR track` or
`Add an exact physical GR track` is no longer represented as an explicit track
title. The bounded supported forms also include an explicitly named new track
with one physical channel, a channel added to a named existing track, and a
single-channel plot whose destination is uniquely selected by existing host
context. Incomplete candidates in the two added compound forms fail closed;
unrelated requests continue through the existing compiler. The resulting
requirements retain original request spans and provenance, and the existing
scope binding and worker-contract builders remain the only authority for
resolved document identities and actions.

Where the compiled requirements and inspected state determine one worker
action, the existing independent specialist payload now labels that action as
fixed authority and includes the existing compiled facts and ownership. It
does not include an operation contract, required-action field, or action
example. The section manual clarifies that explicit object creation cannot be
substituted with modification of an existing object merely because that is
technically feasible. Manual SHA-256:
`fb2af294537d5b64a918749e56d642160816ff4e2997b4e7c756d19a11c5f044`.

Provider-free coverage includes canonical compile facts and spans for the
five bounded forms; full canonical mock transactions for `Add GR to Main.`,
`Create a new track named Lithology and plot GR.`, and `Plot GR.`; the existing
`Add an exact physical GR track.` transaction; and existing ambiguity,
wrong-source, wrong-channel, wrong-owner, unauthorized-work, display-change,
and preservation regressions. The new `Plot GR.` case leaves source and
section selectors absent, then exercises unique host-context resolution against
the existing single Main section/track. Existing two-source ambiguity tests
continue to reject implicit resolution. No action is selected from a model
hint where host context is ambiguous.

The serial focused selection
`tests/test_d5_5j_obligations.py tests/test_a10_r3_scalar_intents.py tests/test_section_work_contract.py tests/test_s06_scalar_vertical_slice.py`
reported **214 passed**. The subsequently added `plot_context` transaction
and the `track_named` and `binding_main` transactions passed in a separate
targeted run (**3 passed**). These are provider-free synthetic transactions,
not evidence of live model competence. The initial broad run exposed an
over-restrictive planner ownership comparison and a stale assertion that
forbade communicating a host-fixed action; both were corrected, and the full
serial selection then passed. The production single-engine manifest was
regenerated from the existing attestation tool and `--check` passed.

Historical live evidence, including track smoke 003, and the existing mock
exchange JSON are unchanged. The new test-generated request payloads are
checked in-process and are not represented as captured provider traffic.
There were no live calls, production document writes, dependency changes,
routing changes, or holdout access. Slice 1 remains open pending independent
review; Slice 2 and Slice 3 have not started. **DRIFT_CHECK: PASS.**

## IR01-IR04 corrective qualification

**Reviewed parent:** `8e9ec19c8c60a398815950308b0499517bb2c075`.
The results above describe that parent; the following records the corrective.
The fixture, request, physical GR at index 7, native gAPI, LAS digest, manuals,
and response schemas are unchanged.

- **IR01:** The existing canonical publisher records the validated staged
  logfile identity before replacement, independently of any read of the
  destination. The response path compares the observed canonical document with
  that expected identity, and records the byte hashes separately. A valid
  concurrent name edit after persistence and before initial projection
  produces a mismatch and no response-agent call. Adding only a YAML comment
  changes the byte hash but preserves canonical equivalence and admits the
  response. The concurrent edit is not undone.
- **IR02:** After a valid response returns, the adapter rechecks saved bytes,
  canonical identity and the original inspected source snapshot. Both the
  mid-generation document edit and source edit suppress generated text,
  retain the historical transaction outcome, and leave the concurrent state
  untouched. These are freshness checks, not an atomic lock against future
  edits.
- **IR03:** The planner has one initial request and at most one of the
  invalid-response, scope, or semantic corrections; those correction branches
  do not stack. The admitted section worker has one generic decision and at
  most one existing action-specific correction after the deterministic
  completeness check. The response agent makes one request. Thus the composed
  ceiling is **5 logical generations and 5 generation HTTP attempts** against
  the bound non-redirecting endpoint with zero SDK retries. Mock HTTP exercised
  five requests by injecting a transient worker completeness issue to reach
  the existing repair branch after a planner wire correction. This is
  control-flow qualification, not evidence that the unmodified fixture
  normally needs worker correction. A mocked 503 resulted in one HTTP
  attempt and no downstream dispatch. The opt-in factory passes zero through
  the existing provider/SDK constructor; callers without the flag retain
  the default policy.
- **IR04:** The exact opt-in is
  `create_direct_notebook_session(..., independent_scalar_section_decision=True)`
  followed by `await session.revise(..., response_agent=True)`. Mock HTTP
  verifies the first worker schema is `SectionSpecialistObservation` for both
  compact and operation-form planner responses. The common conversion gate
  rejects report work, a second section, additional operations and non-scalar
  fields before downstream dispatch. It also runs on corrected plans;
  tests exercise unauthorized additions after both wire and semantic
  correction. No default routing changes.

| Synthetic readback | Expected staged SHA-256 | Observed saved SHA-256 |
| --- | --- | --- |
| Unchanged, canonical | `52cdf62d5ce3a741da61db7299fabda5a66745ff6f16a6ebad97ec5df55f1f73` | Same |
| Unchanged, content | `ba703f8f09bc5d1d6195e0d883cbb1ebc3437d1c289e4d089c24b6b9b6a4c398` | Same |
| Concurrent name edit, canonical | `52cdf62d5ce3a741da61db7299fabda5a66745ff6f16a6ebad97ec5df55f1f73` | `073288751cca61b09867f9731eb05fe62d3336f3e095801dc81c66fd44ff7321` |
| Concurrent name edit, content | `ba703f8f09bc5d1d6195e0d883cbb1ebc3437d1c289e4d089c24b6b9b6a4c398` | `821c5b8011f05ae8820c4f4fe6f8d51c0f95d1695ef804af7edec7408c1b8c12` |

All three positive-path structured requests reproduced the archived mock
exchange inputs byte-for-byte. The archival JSON is unchanged and is not
relabeled as corrective evidence. The table above records the new independent
hash derivation and the adverse readback.

The final serial run used the same focused pytest selection above plus
`tests/test_code_mode_report_boundary_safety.py`: **545 passed, 5 failed**
in 120.39 seconds. All 35 scalar tests passed. The failures are the same
two legacy reachability inventory and three report-boundary tests documented
above. Two source-inspection failures seen during an earlier overlapping run
did not recur in the serial run. Scoped Ruff lint and format, compilation,
`git diff --check`, manifest attestation and the 98-component single-engine
reachability audit passed. Manifest SHA-256:
`a20249f683ea1d269255caa2f5268a3968fd3af9bbe2c096732ebeae6b6d8778`.

The bounded correction uses the existing canonical staging, source snapshot,
planner and SDK mechanisms (ADAPTED); no extra execution or serialization
path is introduced. No live provider, production publication, holdout, C2,
or S04/S05 activity occurred. This is not a live authority or a dependency
change. S06 remains open.

**DRIFT_CHECK: PASS.** Stop at independent corrective review.

## Direct-session generation configuration corrective

**Starting implementation baseline:** `1639afbd38f17b1ab99088da9f6b9fab52ac6566`.
This provider-free corrective adds optional generation settings to the
existing `create_direct_notebook_session()` path and propagates them through
`_build_agent_session()` and `_provider_backend()` into the existing session
configuration and `create_provider_backend()` request options. Omitted
settings retain the previous defaults.

The scalar mock composition explicitly binds planner temperature `0.0`, role
temperature `0.0`, `max_output_tokens=4096`, and the already-established D5
option `{"chat_template_kwargs": {"enable_thinking": false}}`. The existing
independent-scalar opt-in continues to bind SDK `max_retries=0`.

The actual mock HTTP handler parses and checks every serialized request body.
All generation roles, including native correction requests, carry temperature
zero, `max_completion_tokens=4096`, and the thinking-disabled option. The
fault-injected correction chain reaches five HTTP requests: planner initial,
planner correction, specialist initial, specialist correction, and response
agent. Each request uses the existing expected response model; the first
specialist request is `SectionSpecialistObservation`. All existing
unauthorized-work rejection checks remain in that path. A separate default
factory regression confirms omitted settings remain unset, `request_options`
remain absent, and the ordinary SDK retry default remains unchanged.

Qualification:

- All **35 pre-existing scalar tests** and the new default-compatibility test
  pass (36 total in `tests/test_s06_scalar_vertical_slice.py`).
- The full scoped selection, including scalar, host safeguards, planner,
  worker, direct-session, provider, notebook/MCP, manifest, and reachability
  regressions, reports **581 passed, 5 failed**. The five failures are the
  documented pre-existing two reachability-inventory failures requiring the
  absent legacy `wellplot.agent.core` module and three report-boundary failures
  with the established `section_work_action_ambiguous` diagnostics. The
  production-manifest test passes after refresh.
- Ruff lint, Ruff formatting, compilation, production-manifest attestation,
  `git diff --check`, and the 98-component single-engine reachability audit
  pass.

Updated manifest SHA-256: `9823d31440ba72ee675c2c583f80ff325e858a83f5fe93e0ca2ae776cac78a66`.
No live provider calls or model generations occurred. The separately
authorized scalar smoke remains unconsumed pending review of this corrective
and rebinding its authority to the successor checkpoint.

**DRIFT_CHECK: PASS.** Stop at independent corrective review.

### Post-smoke forensic addendum (provider-free)

Baseline 914674dd; original 002 review ZIP SHA-256
`ff927ba2a528829b521c61d13baeb3010522ff963c1d07f9da221535a02c4efa`.
Retain INCONCLUSIVE / MODEL_STRUCTURAL_FAILURE and the original archive.
Both transmitted source summaries were uninspected, labeled only "main",
with no channels. Independent preflight inspection was not planner evidence.
The model was right not to certify GR availability, but the request did not
ask it to certify availability. Both replies put the filename in target_clue
and invented ordering before a depth track.

Replayed each archived message.content verbatim through the mock OpenAI-compatible
adapter with the production planner response model. Both failed the section
validator at section_tasks[*]: scalar_intent plus scope_ref and nonempty
presentation_constraints. Both are syntactically valid JSON. Against the actual
advertised schemas the initial reply failed (work plus abstention), while the
corrected reply passed. Neither was a usable typed plan. The nested error is
the first surfaced locally; do not attribute the second failure to abstention.

The planner now sees the declared basename as another label, not an inspected
inventory or source discriminator. Its compact example separates the requested
file from the existing destination track. The native replacement request can
now carry the fixed validator reason naming all four incompatible fields;
it does not receive the invalid payload. Schema, validator predicates,
admission, inspection order, downstream verification and budgets are unchanged.

**Decision: ADAPTED.** Data Formulator separates visual intent from lower-level
transformation ([authors' paper](https://arxiv.org/abs/2309.10094)); NL4DV
separates attributes and analytic tasks in a structured interpretation
([authors' paper](https://arxiv.org/abs/2008.10723)). Cortex Analyst distinguishes
suggestions for ambiguity from SQL answers ([product API](https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-analyst/rest-api)).
CRITIC provides empirical support for external feedback rather than unaided
self-correction ([paper](https://arxiv.org/abs/2305.11738)); here the feedback
source is the existing typed validator, not a new critic. PICARD demonstrated
benefits from constrained decoding in text-to-SQL, not semantic correctness
from syntactic validity ([paper](https://aclanthology.org/2021.emnlp-main.779/)).
None establishes an effect size for this model or a reason to reinstall the
schema overlay. After independent review, a separately authorized first-pass
transaction should distinguish faithful slot binding, typed validity, native
correction use and verified saved state. No model improvement is claimed here.

Qualification: the scoped scalar/host/planner/workflow/enrichment/adapter/
obligation/convergence selection above plus test_openai_v2: 500 passed,
2 documented legacy inventory failures. Separate overlapping planner/session/
CM-59A diagnostic/report-boundary selection: 234 passed, 5 failed (two
historical protected-file pins and three documented report-boundary failures).
Do not add these counts. The scalar positive test with the new exact
planner-context assertion failed once during overlapping tests at transaction
success, then passed independently (1 passed in 6.78s); cause not established.
Scoped Ruff lint/format, compilation, diff check, manifest attestation and
single-engine reachability passed. Manifest SHA-256:
`d49ecc570eeb8dfb5a747c0acb3f4b49cccff8a15dd4a92650952e9a3617c4b2`.
No live generation, schema change, dependency change or publication to
production. DRIFT_CHECK: PASS.

### Smoke 004 specialist identity corrective

SOL verified the original smoke 004 archive (SHA-256
`e78c5ded654b130b9c28deb5d929de6842633b4ca0a0dac9186c93123d8a9a49`).
Retain its terminal unchanged: the planner passed on the first response and
reached specialist dispatch without correction. The specialist chose the
requested track and channel, but returned `gr` instead of `request.binding.1`.
The host rejected it before lowering or publication. The previous manual
encouraged a proposal-local identity and demonstrated an invented binding ID.

The existing generic manual now requires verbatim reuse of assigned handles.
Its add-track and fill examples identify when proposal-local naming applies.
The original manual is retained at `fd063db04ffcf2186aacc4a2f9d9c49af60680c8`
(SHA-256 `f2522ae3d1191eb6db265af04c230e93d7f71a03b3194027e334d69a724088e0`).
The new manual SHA-256 is
`ca335fe07467b16ddb4bb0ed73d033970cc4140064bf275cedaa0eaafecf3f1a`;
the production manifest SHA-256 is
`9c47db92f66db63cd5c2b320231a803eb5c15610145118ef1053ff5b2bd59f2b`.
The scalar mock HTTP regression replays the captured JSON and a copy differing
only in the binding ID. It checks the transmitted manual and binding-handle
context, fail-closed rejection of the captured decision, and completion with the
authorized handle. No admission predicate, schema, execution path or budget
changed. No live generation is authorized or performed. DRIFT_CHECK: PASS.

Serial qualification: 252 passed across scalar, isolated specialist, section
work contract, S06 host safeguards, single-engine convergence, Code Mode
workflow, and canonical delivery regression suites. Scoped Ruff lint and
format, compilation, diff checks, manifest attestation and single-engine
reachability passed.

### Smoke 005 independent acceptance

SOL independently accepted `S06_LIVE_SCALAR_TRANSACTION_PASS` at
`da2c001fe70c390564f59bec8b57b2d5cc39e0e7`. The immutable evidence is
`workspace/evaluations/wellplot-s06-scalar-smoke-20261129-005-review.zip`
(SHA-256 `a312b615c56d3f93bb4399f8072f914a30bab04fb5a4fddcbd7cb50a57330462`).

The planner preserved the named LAS, physical GR, and Main section and track
on its first response. The independent specialist chose `add_binding` and
reused `request.binding.1` on its first response. Canonical admission,
lowering, private execution, preservation, disposable persistence, canonical
readback, and report and section rendering passed. The saved document gained
exactly one GR binding; unrelated state and the source LAS were unchanged.
The response agent accurately reported the verified outcome on its first
response. No production document was published.

| Role | HTTP latency | Input tokens | Cached input | Output tokens |
| --- | ---: | ---: | ---: | ---: |
| Planner | 8.91 s | 2,301 | 2,297 | 184 |
| Section specialist | 13.34 s | 2,252 | 0 | 62 |
| Response agent | 11.18 s | 2,248 | 336 | 51 |
| Total | 33.43 s | 6,801 | 2,633 | 297 |

One revise invocation used three generations and three HTTP attempts with
zero native corrections and zero SDK retries. The planner cache hit covered
2,297 of 2,301 input tokens; latency savings were not isolated by a matched
cold run. Combined HTTP latency is not end-to-end transaction latency.

**Frozen reference for the next generalization experiment:** accepted commit
and captured HTTP payloads; canonical direct-session factory with independent
scalar specialist enabled and response agent requested; `qwen3.6-35b-a3b`,
llama.cpp `b12340-b8645ddda`, context 65,536; temperature zero for every role,
4,096 output tokens per generation, thinking disabled, zero SDK retries.
The prompts and advertised schemas are identified by the sealed HTTP bodies.
The revised specialist manual SHA-256 remains
`ca335fe07467b16ddb4bb0ed73d033970cc4140064bf275cedaa0eaafecf3f1a`.

Smoke 005 qualifies only the exposed fixture. Earlier harness, planner
structural and specialist admission failures remain intact. S06 stays open,
C2 stays inactive, and production routing and dependency edges are unchanged.
This recording does not authorize another live invocation. DRIFT_CHECK: PASS.

### G01-G03 independent acceptance

SOL accepted `S06_SCALAR_GENERALIZATION_PASS` at
`da2c001fe70c390564f59bec8b57b2d5cc39e0e7`, sealed review ZIP SHA-256
`d23fd758c8714596f54f815f7a2720d1b26606e593ab010727f669e0e283762f`.
All three transactions verified. First-pass planner success was 2/3;
first-pass independent specialist and response-agent success were 3/3 each.
G02 initially mixed abstention with work and invented ordering; the existing
native correction removed both and retained TT, its source and destination.
The initial response and correction are preserved. Ten generations and HTTP
attempts used zero SDK retries, unchanged prompts, schemas and inference
controls. G03 preserved the existing ILD binding. This is development-case
evidence within the bounded scalar contract, not generalized competence.

### Independent scalar add-track extension (provider-free)

The opt-in planner admits the existing full-input scalar-track shorthand
without a scale clause: for example, `Add an exact physical GR track.` in a
document with one eligible existing section. This does not add grammar or
authorize named-source/section syntax that the compiler does not already
represent. The canonical compact conversion emits one unconditional CREATE
track with its one owned scalar binding, not a second scheduled operation or
a scientific dependency. Ordinary track-form proposals do not open this gate.

The worker requires one normal track and one scalar binding, the contract's
assigned track and binding slots, and one inspected LAS source matching the
existing section's source and the exact addressable physical channel. The
generic observation schema and action selection are unchanged. Only this
request context adds `new_tracks` to the handle inventory; the manual clarifies
that the assigned handle belongs in `track.semantic_id`. Canonical admission
checks exact handle, track kind, title, ownership and channel. An additional
opt-in guard rejects unrequested width, grid, labels, scale and style on
initial and corrected proposals. Lowering, reconciliation, execution and
publication are unchanged.

The mock HTTP transaction uses the real fixture LAS, physical GR at curve
index 7 and native gAPI, while preserving an existing CALI binding and all
other canonical fields. A second transaction forces both existing correction
branches and verifies the five-call ceiling: two planner generations, two
specialist generations (initial generic observation and existing
`AddTrackAction` repair), one response generation; zero SDK retries. Initial
admission failures stop before lowering and do not trigger a correction.
The regular three-call path and the fault-injected five-call path both verify
canonical readback, rendering and the response agent's verified-outcome input.
No new live inference, production activation or dependency changes.

Serial qualification covered scalar, isolated specialist, section work
contract, S06 host safeguards, single-engine convergence, Code Mode workflow
and planner, canonical delivery, R3 scalar intents and HOST-02. The serial
run reported 421 passed and one test-fixture failure: the original scale
wording halted in request compilation before exercising the intended gate.
Only the test input was corrected to recognized scale syntax; its serial
rerun passed and confirmed rejection before specialist dispatch. Scoped
Ruff lint/format, compilation, diff checks, manifest attestation and
single-engine reachability passed. Manifest SHA-256:
`7f61cec59819e1eb0c9848ac82134e742fca943cf278f2d39d73ed677c29d64b`.
DRIFT_CHECK: PASS. Stop for independent review.

### Independent scalar add-track acceptance and live smoke

SOL accepted the bounded provider-free add-track implementation at
`882a0b5906a78c6f03b214e419e549a2ead805b8`. The authorized live add-track
transaction was attempted once in a fresh disposable namespace. Preserve the
sealed evidence at
`workspace/evaluations/wellplot-s06-scalar-track-smoke-20261130-001-review.zip`
(SHA-256
`25381460940860dfe8423a4c42093cd9eba9bb75b8c1836e10791e9c63aecc39`).

Disposition: `INCONCLUSIVE / PLANNER_ADMISSION_FAILURE`. One `revise()` call
produced two planner generations and two physical HTTP attempts, with zero SDK
retries. The initial reply represented physical GR and `add_track` in Main but
combined compact scalar intent with `scope_ref`: advertised JSON Schema
validation passed, while the local `_PlannerWirePlan` cross-field validator
rejected it. The existing native correction was used once. Its response passed
both advertised-schema and local typed validation, but canonical planner
admission rejected the proposal with
`planner.scalar_intent_not_authorized`. The specialist was not reached; there
was no lowering, mutation, publication, response-agent call or rendering. The
saved document is byte-identical to the bound starting document, including
the original Main track and CALI binding. Source SHA-256 remained
`7e6c69c65713dc33303362ab91b767eb06371fd24a31856add8650e6d3bee1a9`.

The two responses reported 4,805 input tokens (3,064 cached), 264 output
tokens, and 20.10 seconds combined HTTP latency. The first-pass planner did not
pass the local typed contract; corrected planner output did not pass
deterministic host admission. No response was manually repaired and the
transaction was not replayed. This is one exposed live failure, not evidence
against or a generalization of the provider-free implementation acceptance.
S06 remains open; no production routing, dependency or C2 status changed.
DRIFT_CHECK: PASS.

### Compact selector ownership corrective

SOL verified the sealed track smoke. Preserve its original terminal and ZIP.
The exact two assistant messages are replayed in the scalar mock HTTP test:
the first triggers the compact bookkeeping validation diagnostic, and the
second fails host admission because its two contextual source labels do not
match the empty set of explicit source selectors compiled from the request.

The existing compact instructions now reserve source and section selectors
for choices expressed by the user. Without a section selector the planner
returns null; without a source selector it omits the hints or returns an empty
list. Existing host-context resolution is unchanged. The positive track
fixture exercises specialist dispatch with absent selectors, and the ambiguity
regression covers omitted section hints as well as contextual section names.
No admission, schema, worker, correction budget or authoring change; no live
generation. DRIFT_CHECK: PASS.

### Specialist compiled-objective fidelity corrective

The accepted archive for live add-track transaction 002 remains unchanged
(`291c3536209bc0ed9f8f58f34bc919c0961597d2acdc026577c8d7dcacef7e08`).
Its structurally valid specialist response chose `add_binding` on the existing
Main track although the request-owned objective required a new GR track; the
existing admission rejected it with `worker_contract_action_mismatch` before
mutation.

The independent-decision context now projects the existing task obligations
with kind, owner kind/reference, field, state, value, slot and provenance
derivation. Source-valued requirements are basename-only. Request-owned
compiled facts are labeled separately from inspected document state and host
defaults. Existing request-local track and binding handles remain in their
existing context fields. No operation answer, required action, or replacement
response is supplied. The manual states that an explicitly requested object
creation cannot be replaced by modification of an existing object merely
because the latter is feasible.

Provider-free mock replay uses the captured specialist answer unchanged and
retains `worker_contract_action_mismatch`; the valid add-track observation
continues through canonical admission, disposable authoring, readback and
rendering. Existing add-binding, implicit context, ambiguity, wrong ownership,
presentation and additional-work cases remain in the serial selection.
This qualifies objective visibility and deterministic rejection only; it is
not evidence of improved live model competence. No live generation,
production activation or dependency change. DRIFT_CHECK: PASS.

Serial regression selection for this corrective: 258 passed across the complete
S06 scalar integration, R3 scalar intents, section work contract, planner and
workflow tests. Scoped Ruff, format, compilation, production-manifest
attestation, single-engine reachability and diff checks passed.

### Post-objective-corrective live track smoke 003

SOL accepted implementation `a638117d39af50d8fcdd6f3d2130a7ee5afb5f36`.
The fresh authorized transaction used one revise call, three generations and
three physical attempts, zero SDK retries. The planner required one native
correction; corrected output reached the independent specialist. The specialist
context carried compiled objective requirements, ownership and request-local
handles, but the response chose `add_binding` on the existing Main track rather
than the explicitly requested new GR track. Canonical admission rejected this
with `worker_contract_action_mismatch` before lowering or mutation. No
publication, response-agent call or rendering occurred; saved YAML remained
byte-identical to the bound starting document. Preserve the live failure and
do not replay. Evidence ZIP:
`workspace/evaluations/wellplot-s06-scalar-track-smoke-20261130-003-review.zip`,
SHA-256
`90cd59e2cbb7ef225d4669ed2a022bf2f9a229a20816f776fa8c0743c035d947`.
This is one bounded negative observation, not a reason to relax admission or
claim improved live competence. S06 remains open. DRIFT_CHECK: PASS.

Serial qualification: 200 passed across the scalar integration, R3 scalar
intent, planner and provider suites. The final expanded ambiguity selection
passed all four cases separately (overlapping selection). Scoped Ruff lint
and format, compilation, diff check, manifest attestation and canonical
reachability passed.

### Slice 1 independent-review corrective

SOL review of candidate `14edec4d9256aa426d135b47d65f538b55796d9b`
identified two bounded gaps. The shared verifier compared a structural
track-kind default against persisted titles/semantic IDs, although the host
had issued the actual track ID through canonical lowering. It now grounds that
default through the exact canonical track-create operation and its dependent
curve-binding create operation, then checks the persisted track by canonical
ID. An unrelated existing GR track cannot satisfy a new-track obligation;
an explicit title remains independently checked against the requested title.

The `Add GR to Main` extraction is now limited to the bounded single-token
target form. Trailing unsupported clauses such as `in red` and
`and preserve CALI` fail closed as coverage failures rather than being
absorbed into the target identity. No presentation authoring or general
language parser was added. The specialist manual now explains that compiled
requirements may include both scientist-explicit facts and host-owned
structural defaults, distinguished by provenance. Its current SHA-256 is
`d971d6a8fcfdbfe891b9c0073da95ba0709a6ef9aa390cd3c22209575e5c585c`;
the prior manual digest remains recorded above as historical evidence.

Provider-free regressions include a full mock transaction for
`Add an exact physical GR track.` where the specialist independently chooses
the neutral title `Gamma Ray` while preserving the issued track and binding
handles, followed by canonical execution, postconditions, publication
readback and rendering. Negative coverage includes an explicit `Lithology`
title answered as `Gamma Ray`, an unrelated pre-existing track attempting to
satisfy the new-track default, and both trailing-clause extraction examples.
No live inference or production publication was performed. The serial focused
selection across obligations, R3 scalar intents, section work contracts and
the S06 scalar integration passed (**221 passed**). Ruff lint/format, targeted
compilation, production-manifest attestation, single-engine reachability and
`git diff --check` passed. DRIFT_CHECK: PASS.

### Slice 1 independent acceptance

SOL independently accepted the Slice 1 provider-free candidate at
`92574d1bd3704551aa9ba4b71090041e859b2ee7`. The bounded compiler and host
defaults now distinguish explicitly requested titles from structural
track-creation facts, while the host retains fixed action authority where
compiled requirements determine one action and delegates selection otherwise.
Trailing unsupported clauses remain fail-closed. Acceptance does not close
S06, authorize live inference, activate C2, or alter S03-S05 dependencies.

### Slice 2 — deterministic family defaults and inspection

**Status:** Provider-free qualification complete; S06 remains open.
**Objective:** Resolve omitted conventional curve presentation properties in
the existing canonical desired-state reconciliation path, using the same
family/default resolver for read-only inspection.

The existing `generic_authoring_defaults()` matcher is reused for both nested
bindings on newly created tracks and sparse root-level bindings targeting
existing tracks. Family-derived track title, width, grid/layout and composition
patches are no longer emitted by this automatic family path; generic track-form
construction remains separate. Canonical `reconcile_authoring()` now computes
the binding defaults from the same inspected channel inventory used by its
context resolver, applies caller-supplied configured defaults last, and then
uses the existing explicit > preserved > default > scaffold precedence. The
private-apply/admission equality check therefore compares the same resolved
properties before execution.

The packaged `gamma_ray` archetype declares native unit `gAPI`. For a unique,
complete inspected GR candidate with that unit, the resolved binding defaults
are linear scale 0-150 and color `#008000`, with provenance
`family_archetype:gamma_ray`. The non-conflicting clean-print line width may
also apply; the archetype color overrides the older conflicting preset green
`#166534`. A missing, incompatible, duplicate, or incomplete GR inventory
withholds the scale while preserving any independent color default. No
measurement conversion or physical-channel substitution is performed. Unknown
and ambiguous family classifications retain the exact-channel authoring path
without family presentation defaults. Existing properties and explicit
values/clear markers retain the established resolution precedence.

The existing read-only `inspect_vocab` tool accepts optional curve-family
filters by mnemonic/unit or family name and calls the same defaults resolver.
It returns normalized defaults, family identity, provenance, unit requirement,
ambiguity and warnings; no new tool or model-mandatory call round was added.
The updated client-visible MCP contract is retained as S12
`tests/fixtures/mcp_contract_baseline_v21.json`; earlier snapshots are
unchanged.

Provider-free tests cover nested and sparse root-level GR bindings, exact
default values and provenance, explicit overrides, existing CALI and track
presentation preservation, missing/incompatible/duplicate/incomplete unit
inventories, unknown physical channels, ambiguous CBL family resolution, and
read-only lookup parity by mnemonic/unit and family name. Explicit scale and
style clear markers are preserved instead of being filled. The existing S06
canonical transaction now verifies the omitted GR presentation defaults on a
uniquely inspected `gAPI` source. No live inference, document publication,
routing change, broad family catalog migration, or dependency change occurred.

Final scoped selection passed **310 tests** across defaults, reconciliation,
Slice 1 obligation/scalar safeguards, section work contracts, complete S06
scalar transactions, and MCP stable/wire contracts. Ruff lint and formatting,
targeted compilation, `git diff --check`, production-manifest write/check, and
single-engine reachability passed. The broader MCP/provider selection also
passed its MCP service cases. Its sole excluded profile-budget assertion is a
known baseline failure: the measured profile was 45,646 characters, and an
in-memory comparison with the Slice 2 fields removed remained 45,297, both
above its existing 40,000-character threshold. No scope expansion was made to
refactor that unrelated contract budget. DRIFT_CHECK: PASS.

### Slice 2 targeted independent-review corrective

The corrective to candidate `e0957dd2b339b8e16eabdc391300ed8e0985e469`
keeps family classification for curve defaults independent of track and
binding identities: the existing matcher receives a neutral synthetic track
containing only the inspected binding. Automatic curve presentation is gated
by the asset-backed `automatic_binding_defaults` catalog marker; only the
reviewed `gamma_ray` archetype currently opts in. Family scales additionally
require a complete, unique inspected channel match and exact normalized
native-unit compatibility. Missing family-unit metadata cannot authorize an
automatic scale. Explicit configured preset values retain their existing
canonical precedence and capability.

Nested and sparse root-level GR bindings retain the qualified defaults. Merge
provenance remains field-specific: the GR color is attributed to
`family_archetype:gamma_ray`, while line width is attributed to
`style_preset:gamma_ray_clean_print`. Tests reject family inheritance for
unknown channels on resistivity- and gamma-ray-named tracks or binding IDs,
and preserve exact NPHI authoring without activating unreviewed or
unit-incompatible NPHI defaults.

The affected provider-free selection passed **446 tests and 11 subtests**:
`PYTHONPATH=.:src .venv/bin/pytest -q tests/test_authoring_defaults.py tests/test_authoring_reconciler.py tests/test_d5_5j_obligations.py tests/test_a10_r3_scalar_intents.py tests/test_section_work_contract.py tests/test_s06_scalar_vertical_slice.py tests/test_mcp_stable.py tests/test_mcp_service.py tests/test_mcp_wire_contract.py`.
The focused defaults/reconciliation selection passed **35 tests**. No live
inference, publication, routing, dependency or Slice 3 changes were made. The
pre-existing profile-size failure recorded above remains separate and was not
part of this corrective selection. DRIFT_CHECK: PASS.

### Slice 2 acceptance and Slice 3 canonical-model blocker

SOL accepted the targeted Slice 2 corrective at
`d591d0ddb4a5f2ef4f8e7bfc3c0d7307db403e0c`. The correction independently
classifies binding families from measurement evidence, restricts automatic
binding defaults to the reviewed GR catalog convention with compatible
inspected units, and preserves field-level provenance. Provider-free
qualification passed 446 tests and 11 subtests; focused defaults and
reconciliation passed 35 tests. The pre-existing profile-size failure remains
unchanged. This acceptance does not close S06.

Slice 3 preflight found that its requested source-bound section with no tracks
is not a valid input to the existing canonical workflow. The authoritative
`AuthoringSectionSpec` declares `tracks: list[TrackSpec] = Field(min_length=1)`
in `src/wellplot/model/authoring.py`; its actual error is Pydantic `too_short`
("List should have at least 1 item after validation, not 0"). Independently,
the canonical logfile validator in `src/wellplot/logfile.py` rejects this
shape with `TemplateValidationError: document.layout.log_sections[0].tracks
cannot be empty.` The rendering `LogDocument` also rejects a globally
trackless document. Therefore the mandated empty-track case cannot be executed
or accepted without changing a protected canonical invariant. No validation,
schema, workflow, or routing change was made; no live inference was performed.
Slice 3 implementation is stopped at this contract boundary pending a
separately authorized resolution. S06 remains open. DRIFT_CHECK: PASS.

### Slice 3 revised valid-state implementation

Human Authority accepted replacing the invalid zero-track case while preserving
the canonical non-empty-section invariant. The bounded ordinal grammar now
covers only `On the first|second track add the GR curve in standard green|red.`
Unsupported trailing instructions fail closed. Valid fixtures retain at least
one canonical track: add GR to an empty or CALI-containing first normal track;
bind to the second of two existing tracks; or, when exactly one normal track
exists, create only the immediately subsequent second normal track containing
the requested GR binding through the existing AddTrack action.

Ordinal target selection is checked against the inspected original track order
during specialist admission and final postcondition verification. The
state-dependent second-track case additionally requires the grounded AddTrack
operation to be the dependency of the binding operation. Explicit color facts
are carried through the existing canonical operation and verified after
lowering; omitted `standard green` uses the existing GR defaults. Repeated
identical requests accept only an already-satisfied exact binding and do not
duplicate it. Incompatible targets, ambiguous implicit placement, wrong
ordinal selection and unauthorized style work remain rejected. The invalid
zero-track acceptance case is superseded; no document invariant, loader,
renderer, persisted schema, or live path changed.

The final provider-free selection passed **653 tests and 11 subtests**:
`PYTHONPATH=.:src .venv/bin/pytest -q tests/test_authoring_defaults.py tests/test_authoring_reconciler.py tests/test_d5_5j_obligations.py tests/test_a10_r3_scalar_intents.py tests/test_section_work_contract.py tests/test_s06_host_safeguards.py tests/test_s06_scalar_vertical_slice.py tests/test_code_mode_planner.py tests/test_code_mode_enrichment.py tests/test_code_mode_semantic_section_compiler.py tests/test_mcp_stable.py tests/test_mcp_service.py tests/test_mcp_wire_contract.py`.
This includes all revised ordinal-state, explicit-color, named-track,
preservation, rejection, repetition, source-grounding, canonical readback and
rendering cases. The focused Slice 3 selection passed 16 tests; the complete
S06 scalar transaction file passed as part of the broader selection. Ruff lint
and formatting, targeted compilation, production-manifest attestation,
single-engine reachability and `git diff --check` passed. No live inference or
publication occurred. S06 remains open. DRIFT_CHECK: PASS.

### Slice 3 targeted review corrective

Corrected case-insensitive ordinal color extraction so capitalization variants
retain explicit red and standard-green requirements. Standard green is resolved
through the existing inspected physical-channel and GR catalog convention in
admission, work-contract construction, and persisted-state verification; an
unavailable convention fails closed.

Ordinal postconditions now also accept an already-satisfied binding only when
the inspected original ordinal track contains exactly one unchanged matching
binding and no grounded operation mutates it. The independent specialist's
`already_satisfied` finding is admitted only after the existing scalar-slot
resolver confirms the exact inspected source, physical channel, host binding
identity, and track, and the complete compiled request obligations pass. The
result is an empty section-local intent through the canonical merge/apply path,
not a second execution route. A false already-satisfied finding remains
rejected before private execution. Repeated first-track green, second-track
green, and first-track red requests complete without duplicate bindings or
document changes.

Corrected the negative fixtures so `ordinal_incompatible_first` starts with an
annotation track and `plot_ambiguous` starts with two eligible tracks. Both
now reach their expected host diagnostics before specialist generation and
leave the original document unchanged. The wrong-destination case now actually
requests the second track while proposing the first.

The scoped selection was:
`PYTHONPATH=.:src .venv/bin/pytest -q tests/test_s06_scalar_vertical_slice.py tests/test_d5_5j_obligations.py tests/test_host_02_scalar_binding.py tests/test_s06_host_safeguards.py tests/test_a10_r3_scalar_intents.py tests/test_authoring_defaults.py tests/test_authoring_reconciler.py`.
It produced 267 passes and four transient `enrichment.source_inspection_busy`
failures; each of those four exact cases passed on immediate serial rerun. The
focused ordinal/repetition/negative selection passed 23 tests, and the exact
binding replay case passed separately after its fixture was aligned with its
physical GR objective. Ruff lint/format, Python compilation, manifest
attestation, 98-component single-engine reachability, and `git diff --check`
passed. Manifest SHA-256:
`0f4ad265f159be7bc6fd3ed1fe0e1a2499de481609721a757167318a754288dc`.
No live inference, C2 activation, routing, dependency, or production-promotion
change occurred. S06 remains open. DRIFT_CHECK: PASS.

### Integrated ordinal presentation preflight

SOL's bounded provider-free acceptance of Slice 3 is recorded at
`d95e3585f0e1c9bb73ced9f995f598645ef0b1ee`; its three review findings are
closed within the qualified scope. The independent specialist payload now
projects the existing `SectionWorkContract`'s resolved binding presentation
constraints and inspected existing-curve presentation, source, physical
identity, and owning-track facts. No defaults resolver or model round was
added.

The four-turn canonical mock-HTTP sequence passed in order: add first-track GR
in standard green; repeat unchanged; add second-track GR in red; repeat
unchanged. The final state has exactly two normal tracks, retains the original
CALI binding, and contains one green GR on the first track and one red GR on
the second, both tied to LAS curve index 7. The second and fourth turns are
verified no-ops with byte-identical saved state. The fourth specialist input
distinguishes both same-channel bindings by track and carries their inspected
physical identity. Candidate/readback, rendering, and response-agent stages
pass for all four turns.

Provider-free qualification: the ordinal integration selection passed 23
tests; obligation and host-safeguard suites passed 107 tests. Scoped Ruff,
formatting, compile, manifest attestation, single-engine reachability, and
`git diff --check` passed. The first reachability invocation used system Python
and failed because that interpreter lacks `jsonschema`; the canonical `.venv`
rerun passed. No live inference or campaign authority was consumed. This is
integration preflight evidence only, not live scientific acceptance. S06
remains open. DRIFT_CHECK: PASS.

### Integrated preflight independent acceptance

SOL independently accepted provider-free integrated preflight candidate
`346054d4500338482f6890b5f644bcd25175226c`. This accepts the four-turn mock
qualification and the scoped presentation/ordinal context corrections; it does
not constitute live execution evidence. Human Authority has made live
execution conditional on explicit authorization. The model being available is
runtime status, not campaign authorization. No readiness request or generation
has been made under this disposition. The four-turn disposable live campaign
remains pending explicit authority and the applicable live-safety gate. S06
remains open. DRIFT_CHECK: PASS.

### Integrated live ordinal qualification 001

Human Authority subsequently authorized the four-turn sequence on the accepted
provider-free candidate. The executing checkout was
`cbe8acd47858532b8d6459ce3d15591d8e8e6d08`, a documentation-only successor of
accepted implementation `346054d4500338482f6890b5f644bcd25175226c`; the
relevant implementation files match that candidate. Runtime identity was
`qwen3.6-35b-a3b`, llama.cpp `b12340-b8645ddda`, context 65,536, with the
accepted configuration fingerprint, temperature 0, thinking disabled, 4,096
output tokens, and zero SDK retries.

The first evidence namespace completed provider construction and non-generative
readiness, then ended before `revise()` because local capture setup attempted
direct assignment to a frozen graph dependency. It is retained as
`HARNESS_FAILURE_BEFORE_PROVIDER_GENERATION` with zero generation requests,
logical generations, revise calls, or mutations; its
review ZIP SHA-256 is
`eefed1ec53b84f2184b0f597b064e00af173c27954a80fa37bbd4f613ac5cd17`.

The replacement bounded sequence stopped at L1 as required. Its first planner
response failed the advertised `PlannerWirePlan` JSON Schema and local typed
validation: it combined work with abstention and included compact-incompatible
`scope_ref` and `presentation_constraints`. The single native planner
correction was JSON-Schema-valid and locally typed-valid, but canonical host
admission rejected it as `planner.scalar_intent_not_authorized` before worker
dispatch. It classified literal `GR` as semantic rather than physical and
added `30-23a-3 8117_d.las` to `source_hints` although the request did not name a
source. The host's authoritative request facts require the literal physical
channel and no explicit source selector. The goal retained the standard-green
wording, but downstream interpretation was not reached.

L1 used two logical generations and two HTTP attempts, zero SDK retries, and
no redirects. Raw usage was 4,892 input tokens, 483 output tokens, and 3,142
cached input tokens. The saved document remained byte-identical to its
starting SHA-256
`4d2081c4bd933ea87d7d42ccc66d7b4ad221fbf42fe4a5fce9d4e99982ac17e1`;
the existing CALI binding and source SHA-256
`7e6c69c65713dc33303362ab91b767eb06371fd24a31856add8650e6d3bee1a9` were
preserved. No specialist, authoring, publication, readback, rendering, or
response-agent stage ran. L2-L4 were not invoked. The sequence is a live
planner failure, not an infrastructure failure or successful transaction.
Evidence ZIP:
`workspace/evaluations/wellplot-s06-integrated-ordinal-20261203-002-review.zip`,
SHA-256 `56b5341ce4d4e58fbbd6750c9ed5b544a893febd1c1f93b48c16483fa5cdb6bb`.
The archive manifest verified. S06 remains open; no prompt, code, or acceptance
criteria were changed. DRIFT_CHECK: PASS.

### Planner responsibility corrective (provider-free)

The failed live ordinal campaign remains sealed (review ZIP SHA-256
`56b5341ce4d4e58fbbd6750c9ed5b544a893febd1c1f93b48c16483fa5cdb6bb`).
Its first request was fully compiled before both model planner attempts.

Only the existing full-input ordinal scalar production, with complete coverage
and the exact bounded obligation shape, enters direct projection in the
independent scalar revise composition. It constructs the canonical plan from
request facts without a provider DTO, then runs shared scalar admission,
requirement attachment, coverage and semantic validation. Projection failures
are terminal; explicit model observations and other planner requests retain the
previous path. Enrichment, source admission, worker decisions, catalog defaults
and mutation checks are unchanged.

The four-turn mock HTTP transaction uses eight generations: zero planner,
four section-specialist and four response-agent calls; zero corrections or SDK
retries. Both repeats save byte-identical state without operations. CALI is
preserved and each GR retains its requested track, physical LAS curve index 7,
applicable scale and requested color. The trace records host projection rather
than provider or wire validation. No live inference was run. S06 stays open.
DRIFT_CHECK: PASS.

Regression qualification: 548 passed in the broader selection; the nine
failures all reproduced with the parent compiler and planner loaded from
`cbe8acd47858532b8d6459ce3d15591d8e8e6d08` (historical specialist correction
and frozen request-body tests). The final serial selection passed all six
cases, including both persistence-race variants, the four-turn trace and
no-inference failure checks. Ruff, compilation, manifest attestation,
98-component single-engine reachability and diff checks passed.

### Final planner projection parity corrective (provider-free)

Restored projection of compiled binding color into model-driven scalar
operations without changing the unsupported-field guard. The parity regression
compares complete canonical operations and attached obligations and references
for both red and standard green. The four-turn mock sequence still uses eight
HTTP attempts (four specialist, four response agent), with zero planner
generations. The nine documented baseline failures and sealed live evidence
remain unchanged. No live inference. DRIFT_CHECK: PASS.

### Independent acceptance of final planner projection corrective

IR01 is closed at `85f13d0c27c8d77c8298c5efcc213c37d8d3342d`. No further
provider-free implementation is required. This acceptance does not authorize
live execution. The next gate is explicit Human Authority authorization for
the four-turn disposable qualification at this exact implementation, followed
by the existing non-generative readiness checks. The prior failed campaign
remains sealed and is not to be replayed. S06 remains open. DRIFT_CHECK: PASS.

### Independent engineering smoke acceptance

SOL accepted `wellplot-s06-host-projection-engineering-live-001` (PASS),
authority `HA-S06-HOST-PROJECTION-ENGINEERING-001`, at executable
`85f13d0c27c8d77c8298c5efcc213c37d8d3342d`. The sealed ZIP SHA-256 is
`765b16a02ae071f92ef2cffdcaf8d37c8bc497597bc362906074018ffe2af541`.
Independent review verified custody, both HTTP exchanges and schemas,
host projection, call accounting, saved identity, and presentation.
The separate L1-L4 authorization binds this smoke and the unchanged runtime,
subject to fresh readiness. S06 remains open. DRIFT_CHECK: PASS.

### Deterministic sparse scalar presentation corrective

The scientific campaign `wellplot-s06-integrated-ordinal-20261205-001`
remains failed and sealed at SHA-256
`e31b9537257e187f162b844301594b0b40aa32973a10a0708819d5257aa83f96`.
Host projection passed. The first specialist response omitted the resolved
color; its native correction used the unresolved phrase and was rejected.

In the existing independent scalar path, admission still rejects explicit
conflicts and unauthorized presentation. After admission, the existing
requirement application fills only an omitted color from the resolved work
contract for a single binding or its compound track creation. Worker
verification compares the resolved value, without changing original request
provenance. A failure to verify that host-completed color fails closed rather
than requesting a model correction. The opt-in direct action observer keeps
the original validated proposal separate from the host-completed action.

Provider-free: the four-turn test replays the first captured L1 answer
verbatim, omits color for the compound second-track creation, and verifies
green, red, CALI preservation, two byte-identical no-ops, and eight mock
generations (zero planner, four specialist, four response agent). The broader
targeted run passed 31 tests; the final replay and related negative selection
passed five, plus one explicit extra-scale case. Scoped lint, formatting,
compilation, manifest attestation, 98-component reachability and diff checks
passed. Known baseline failures were not modified or rerun. No live inference.
S06 remains open. DRIFT_CHECK: PASS.

### Red engineering smoke acceptance and scientific authority

SOL accepted `wellplot-s06-red-engineering-live-001` (PASS), authority
`HA-S06-RED-ENGINEERING-001`, at
`29a4343af407773e276e17173ee35af59fa54819` on llama.cpp
`b12966-8c5da94e7` (Qwen3.6-35B-A3B, context 65,536). Sealed ZIP SHA-256:
`8f2c604617cd4e45873944586e3bbf37037ea92ceef1033d87152d218baa58a1`.
Explicit red passed live; omitted-color completion remains qualified
provider-free. Human Authority separately authorized the unchanged L1-L4
sequence bound to this smoke, checkpoint and runtime after fresh readiness.
S06 remains open. DRIFT_CHECK: PASS.

### Independent canonical live acceptance and response-fidelity finding

SOL accepted the canonical authoring results of
`wellplot-s06-integrated-ordinal-20261205-002` at
`29a4343af407773e276e17173ee35af59fa54819`. Sealed ZIP SHA-256:
`2bae3f0bb526282c2312b48de263602a022e473fed9bb6c58c33a6ce6b7521fe`.
Canonical transactions and host projection passed 4/4, deterministic
presentation completion passed, and idempotency passed 2/2. Response
fidelity passed only 2/4: L2 and L4 implied a fresh addition despite
verified byte-identical no-ops. Both repeat specialist decisions were
`add_binding`, not `already_satisfied`. The original sealed harness PASS
is unchanged. No replay of the live campaign is authorized.

Provider-free corrective: direct notebook response projection now produces
a host acknowledgment only for a verified, unchanged saved state with
zero operations and a complete, resolved obligation set. The existing
readback and final document/source freshness checks gate the acknowledgment.
Its response-agent status is `not_run` with reason `verified_no_op`;
mutating transactions retain model-generated responses.

The sealed L2 and L4 specialist decisions were replayed in the canonical
mock integration. Both repeats remained byte-identical and emitted no
response generation; the sequence used four specialist and two response
generations. The final focused selection passed 13 tests, including a
concurrent saved-file edit during no-op response verification and the
existing failure and freshness cases. Scoped Ruff, compilation, manifest
attestation, 98-component reachability and diff checks passed. No live
inference or production activation. S06 remains open. DRIFT_CHECK: PASS.

### Bounded scalar milestone closure and Slice 4 handoff

SOL accepted the response-only corrective at
`ce62be8a1f508e224300aec74c3b1603dbf5fe33` provider-free. Close only the
bounded scalar milestone. Live campaign `wellplot-s06-integrated-ordinal-20261205-002`
retains canonical authoring 4/4, host projection 4/4, presentation completion
PASS, idempotency 2/2 and response fidelity 2/4. Its original harness PASS
and sealed digest are unchanged.

**Knowledge Delta.** Promoted: verified, fully resolved saved-state no-ops
have a deterministic acknowledgment with zero response generations.
Changed: response projection uses canonical readback and existing freshness
checks before acknowledging a no-op. Superseded: regenerating an already
verified no-op outcome in the response agent. Open: LAS successive revision
coverage and dependent execution qualification. Unchanged: scalar authoring,
scientific admission, model responses where needed, live fidelity finding,
dependency restrictions and single-engine ownership. Regression requirement:
replay the captured L2/L4 decisions provider-free; preserve the no-mutation,
readback and stale-response protections. No scalar replay needed.

### Slice 4 LAS-REVISE provider-free execution sequence

Use the existing [LAS delivery checklist](../nlp-completion-plan.md) and
canonical direct notebook composition. Existing unit or boundary evidence
does not by itself close the integrated LAS rows.

1. **LAS-01/08, grounding prerequisite.** In the existing
   `enrichment._resolved_section_id()`, exclude empty normalized labels
   from exact and containment candidates, and reject a normalized-empty
   explicit hint. Keep exact title/subtitle precedence and fail-closed
   uniqueness. Extend `test_code_mode_enrichment.py` with unknown hint
   plus blank subtitle, genuine unique containment plus unrelated blank
   subtitles, and genuinely ambiguous nonempty matches. Retain all C2
   execution guards; this fix alone is not activation authority.
2. **LAS-02/05, independent sparse edits.** Reuse the report metadata
   admission/postcondition cases and existing grounded scale worker cases
   in `test_nlp_canonical_delivery_regression.py`. Exercise them through
   the direct notebook path: change only the requested report/header field,
   then change one existing curve scale with sibling scales and styles
   untouched. `UpdateCurveScaleAction` covers scale, not arbitrary
   existing-curve styling. Qualify any already-supported presentation
   patch through existing types; if a required field lacks an end-to-end
   representation, isolate that exact field and do not simulate it through
   reconstruction. No report or scale runtime change is presumed.
3. **LAS-03/04/06, prerequisite and fill.** Reuse accepted track/binding
   addition; use refreshed verified state from the saved prior turn for a
   separately requested fill through existing `AddFillAction`. Require
   exact physical endpoints, same track, requested geometry and color.
   Reuse grounded fill delivery and S2 refreshed-state/postcondition tests
   in `test_s06_host_safeguards.py`. Test missing, stale, wrong-source or
   wrong-track endpoints before mutation. Do not substitute baseline split
   for fixed-baseline or between-curve geometry. The existing two-turn
   proof does not qualify dependent execution in one request. Defer that
   activation to separate authority after resolver and custody qualification.
4. **LAS-02/05/07/08/09, integrated closeout.** Extend the existing canonical
   notebook transaction fixture, borrowing the real graph's mixed report/
   section merge regression in `test_code_mode_workflow.py` and publication
   and stale-source checks in `test_mcp_agentic_transaction.py`. Combine one
   report edit with one independently grounded section edit, then verify
   one publication, both objectives, unchanged unrelated state, canonical
   readback and section/report PNGs. Across the successive turns compare
   each saved canonical state against its predecessor. Ambiguous or missing
   selections must leave bytes unchanged and produce an actionable result.

The gap is primarily integrated qualification, not a second workflow.
Make only the resolver repair and any narrow contract correction shown
necessary by a failing bounded test. No implementation, dependency-edge
change, C2 activation or live inference in this handoff. Broader S06 and
CBL-CONSTRUCT remain open. DRIFT_CHECK: PASS.

### Slice 4 provider-free candidate

Baseline: `ce62be8a1f508e224300aec74c3b1603dbf5fe33`. The existing section
resolver now ignores empty labels during exact and containment matching.
Exact title/subtitle precedence and fail-closed uniqueness remain intact.
Mixed notebook qualification exposed one additional gap: the lexical report
boundary dropped a report task for an independently compiled `Well:`
metadata assignment when the same request also contained section work.
The existing boundary now treats that authoritative compiled metadata as
report intent; no grammar, worker, verifier or routing changes.

| ID | Provider-free delivery evidence |
|---|---|
| LAS-01 | Existing section grounding, exact and unique containment, and refreshed scope from the saved LAS document. |
| LAS-02 | Sparse well header update, independently and alongside a scale edit; unrelated canonical fields unchanged. |
| LAS-03 | Accepted scalar track-creation regression reused; not restaged as part of the new sequence. |
| LAS-04 | Accepted scalar physical GR binding regression reused; not restaged as part of the new sequence. |
| LAS-05 | Grounded GR linear scale revision and a later mixed re-revision; sibling curves and presentation preserved. |
| LAS-06 | Standalone baseline split at zero on the same persisted GR binding after the scale revision; no same-request dependent execution. |
| LAS-07 | Canonical per-turn comparisons after masking only the expected delta and generated legacy compatibility mirrors. |
| LAS-08 | Bad or ambiguous hints fail closed; existing source/snapshot and fill rejection tests retained. Rejected mixed scale prevents the header half from publishing. |
| LAS-09 | Four successful notebook revisions on the same saved fixture; one publication, matching readback and section/report previews per turn. |

Limitations: the sequence qualifies sparse metadata, scalar scale and one
standalone split geometry, not arbitrary existing-curve style, general
two-endpoint fill authoring or combined prerequisite/fill execution. Fixture
bindings use explicit existing labels so unrelated label preservation is
asserted without relying on legacy serialization defaults. All C2 guards
remain active. No live inference, dependency changes or production promotion.

Qualification: 161 passes in the enrichment, notebook/MCP transaction,
report-boundary, worker-authorization and S06 host-safeguard selection. Three
existing report-boundary graph failures reproduced with the two changed
runtime modules loaded from the accepted parent: section-only cleanup,
mixed repair and composed safety-layer warnings. No baseline test was
changed to suppress them. Five focused ordinal/response regressions passed.
Scoped lint, formatting, compilation, manifest attestation, 98-component
single-engine reachability and diff checks passed. DRIFT_CHECK: PASS.

### Slice 4 engineering smoke 001: forensic adjudication and corrective

SOL independently verified `wellplot-s4-las-revise-engineering-live-001`
at `08e86f4bac1d292c6287c3226802f54d0795fc64` (sealed ZIP SHA-256
`f425716456ce5355f90751f4ad2fe6cc9bb3ab0e8e284c974c5531fdd8cb9e48`).
Preserve its original FAILED terminal and archive. Readiness passed and
compilation was EXTRACTION_COMPLETE. First output failed advertised schema and
local typing; the native correction passed typing but failed canonical
admission (`scalar_intent_not_authorized`). Both omitted the report objective.
No worker ran, no publication occurred, and the saved YAML was byte-identical.
The collector's UnboundLocalError left the terminal at zero physical attempts;
its raw HTTP and call ledger independently establish 2 logical / 2 physical,
one native correction, zero SDK retries. Authority was consumed.

**Planner responsibility.** The compiler owns the report assignment, section
and binding targets, and scale kind and bounds. It does not independently
compile the explicit `fixture.las` selector. Neither the model's selector nor
a declared source basename establishes request provenance. Do not use
deterministic projection for this production. Pass the established facts
(without host IDs or provenance bookkeeping) through the existing planner
context for fully extracted revise requests targeting an existing binding's
scale. Use operation form, preserve the independent report task where present,
and retain model interpretation for the unresolved selector. Original scope
attachment, coverage, worker contracts, physical grounding and postconditions
still govern admission. No new grammar, flag, route or worker behavior.

**Retained inline collector correction.** In the recovered direct-session
invocation, move `turn_roles` above construction of the result payload, and
populate it from the turn's `logical_call_started` entries, not from worker
outputs. Capture reject diagnostics from
`(facts.get("compilation") or {}).get("diagnostics", [])` and retain
`PLANNER_GENERATION_FAIL` / `WIRE_TO_CANONICAL_FAIL` trace rows in the terminal.
Set terminal logical total from `ledger.started_calls`; calculate the
physical total independently of projected result records:

```python
physical_attempts_total = sum(
    json.loads(row).get("event") == "physical_request"
    for row in model_path.read_text().splitlines()
)
```

For this single-turn smoke use the existing active turn counters for per-turn
maxima, even if no record was projected. For the existing HTTP schema guard,
read the role from `d4.current_logical_call_context()` to keep concurrent report
and section requests role-bound. Do not edit the original terminal or introduce
another launcher.

**Provider-free evidence.** The corrected invocation used the existing
D4 counting backend, D5 HTTP observer and general direct-session factory
against mock HTTP. Replaying both original response bodies preserved the
planner schema failure and canonical rejection, closed the client, sealed an
accurate 2/2 terminal with the diagnostic, and left saved bytes unchanged
(mock rejected ZIP SHA-256
`4f125811d7540f5e353762f0077960cb42c84cceae6a6fd29816d1fc37e78106`).
The positive replay used 4/4: one planner, report, section, and response call.
It updated the well header and the existing physical GR binding
(`main.gr.GR.3`, LAS index 3, gAPI) to linear 8–122, with exact unrelated-state
preservation, matching canonical readback, both renders, and a truthful
injected response (mock accepted ZIP SHA-256
`5e00d398a2d27cac47cf05ffcfbb4a5200dd58141655c656d0257ce1407a58b5`).
The repository integration verifies one publication on success, none for an
invalid mixed scale, missing report task, unavailable source or unauthorized
creation. The existing enrichment ambiguity guard remains in force.

The composition still permits two planner attempts, two per participating
worker, and one response generation. Mixed first-pass is 4; ceiling is 7,
with zero SDK retries in the bound engineering invocation. The separate
scientific sequence remains frozen at 13 first-pass and 22 maximum calls
with per-turn ceilings 5/5/5/7. No live calls, smoke replay or C2 activation.
A future live smoke requires separate fresh authority.

Scoped qualification: 179 passed (notebook/MCP transactions, planner,
enrichment and single-engine convergence). Ruff lint and format,
compilation, D5 production-manifest attestation, 98-component reachability,
and diff checks passed. DRIFT_CHECK: PASS.

### Independent Slice 4 provider-free acceptance

SOL accepted `08e86f4bac1d292c6287c3226802f54d0795fc64`: existing-section
grounding, preservation of authoritative mixed report metadata, and the
integrated sparse revision sequence. Retain the invalid mixed transaction
and scalar regressions. No runtime change follows. Qualify the general
notebook composition without the independent-scalar flag before any
scientific generation. C2 remains non-executing. DRIFT_CHECK: PASS.

The frozen scientific proposal is
`workspace/evaluations/wellplot-s4-las-revise-proposal-001/scientific-proposal.json`
(SHA-256 `c4dbb8b3d31b5b79642b1ce6b9b222fbddfd67dbdde833ff2124b3a2677b4692`).
It binds the qualified LAS integration fixture, exact four requests,
expected deltas, inspected source/channel identities and call ceilings.
It is not executable authority. The authorized non-panel mixed smoke
stopped at authenticated `/v1/models` readiness with
`endpoint_unreachable`; no generation or publication occurred.

### Independent Slice 4 corrective acceptance and smoke 002 proposal

On 2026-12-07 SOL independently accepted the bounded planner and collector
corrective at `fb8fa080258f18585ed249bfb4e867a664b9e8dd`. Verified SHA-256:

- Rejected mock: `4f125811d7540f5e353762f0077960cb42c84cceae6a6fd29816d1fc37e78106`.
- Successful mock: `5e00d398a2d27cac47cf05ffcfbb4a5200dd58141655c656d0257ce1407a58b5`.
- Retained collector invocation: `82eb3cf1058970f4e20bcc28e118159c7719e8fad7486797230447f3b0c1aa5a`.

Retain the provider-free regressions for operation-form scale planning with
both mixed objectives, source-selector interpretation and fail-closed
admission, and collector accounting even without worker dispatch. This
acceptance does not change smoke 001's failed disposition or consumed
authority. No scientific result or runtime activation follows.

The non-executable proposal at `workspace/evaluations/wellplot-s4-las-revise-engineering-002-proposal/proposal.json` binds
`HA-S4-LAS-REVISE-ENGINEERING-002` and the fresh namespace
`wellplot-s4-las-revise-engineering-live-002` to the accepted executable, the
unchanged mixed stimulus, a canonically verified seed, and the expected
runtime. Use the general direct notebook composition and the accepted
collector sections only, with one revise, four first-pass generations
expected, seven logical and physical attempts maximum, zero SDK retries,
and no more than one publication. Stop at the first unsuccessful transaction
without replay. Fresh Human Authority confirmation and matching readiness
are pending. The frozen scientific T1-T4 proposal is unchanged. DRIFT_CHECK: PASS.

### Qwen4 alternate-runtime diagnostic closeout

SOL independently verified `wellplot-s4-las-revise-qwen4-engineering-live-001`
at `fb8fa080258f18585ed249bfb4e867a664b9e8dd`, archive SHA-256
`5aef9b0d2194fe51863b91235c8f8c7235e17d5e3bb3df503ad526389a8c3b0e`.
Preserve FAILED and consumed authority
`HA-S4-LAS-REVISE-QWEN4-ENGINEERING-001`. Both replies used operation form,
selected the correct existing section and source, and passed advertised
JSON Schema but failed local typing. The first omitted report work and
section capabilities. The native correction supplied all three scale facts
but omitted required section bookkeeping, substituted report title for well
metadata, and omitted the report SET target clue. The captured replies are
retained unchanged as negative planner regressions.

Two logical generations and two HTTP attempts, one native correction, zero
SDK retries; 5,717 input and 422 output tokens, 75.05 s combined HTTP time.
No conversion, specialist execution, response generation or publication;
saved bytes unchanged. Ollama 0.40.21 and Qwen4 are candidates for bounded
engineering diagnostics only. Transport success is not general runtime
qualification or a controlled model-only comparison. Smoke 002 and all
historical dispositions remain unchanged.

### Bounded sparse revision projection corrective (provider-free candidate)

**ADAPT.** Recognize only a full `Well: <literal>` line, an existing-curve
scale revision with one named section and explicit LAS basename, or their
exact two-line combination. The existing compiler records the source clause
with original byte provenance and an independent source anchor. Additional
instructions, missing selectors and other request forms do not qualify for
projection. A selected projection with incomplete facts fails closed, not
through a provider fallback.

In general revise mode the planner constructs canonical report metadata SET
and existing-binding scale SET tasks before inference. Existing capability
closure, scope attachment and coverage run unchanged. The scale operation
keeps the one-field SET shape; the existing work contract binds all three
scale facts. The notebook/MCP adapters carry their existing resolved
section-to-source associations for relative logfile declarations without
rewriting persisted paths. Scale admission checks the exact selected
basename against the inspected source of the grounded binding, with matching
source handle and revision. Worker action, lowering, verification,
publication, readback and rendering remain canonical.

The integrated provider-free sequence uses zero planner calls for header,
scale and mixed turns; standalone fill retains its model path. A successful
projected mixed turn has three first-pass generations (report, section and
response), at most five with existing worker corrections, and one
publication. This is qualification evidence, not a change to the frozen
scientific campaign or authority. The restricted independent-scalar flag,
observation modes and C2 execution guard are unchanged. DRIFT_CHECK: PASS.

Scoped qualification: 365 passed; one pre-existing two-operation sparse
addition test failed with `worker_correction_scope_violation` and reproduced
with source loaded from the exact accepted parent. Scoped Ruff, formatting,
compilation, manifest attestation, 98-component reachability and diff
checks passed. No live calls or replay.

Review packaging compared the projected plan to the retained successful
mock's actual model-driven planner reply for the same header and 8-122
scale request. After canonical conversion, attachment, coverage and
validation, the two plans had equal bound scopes, source hints, capability
closures, operation verbs/kinds/targets/values, and complete attached
obligations (including source and scale provenance). Raw task and operation
bookkeeping references are not required to match. This was a read-only
comparison of the existing paths and evidence, not another test run.

Derived first-pass / maximum generations for the unchanged LAS-REVISE
stimuli: T1 header 2/3, T2 scale 2/3, T3 standalone fill 3/5, T4 mixed 3/5,
total 10/16. At zero SDK retries these are also the HTTP attempt budgets.
These budgets describe the candidate, not new authority or a change to the
historical frozen proposal. The parent-reproduced failure is
`test_section_work_contract.py::test_canonical_worker_accepts_two_operation_bound_sparse_additions`
(`worker_correction_scope_violation`).

### Independent Slice 4 projection acceptance and Qwen4 smoke 002 preparation

SOL accepted `2ef22b1758efd4a4bfdd2902bd1e5b487fef3cac` provider-free,
parent `fb8fa080258f18585ed249bfb4e867a664b9e8dd`. Preserve all previous
negative results and consumed authorities. No production change follows.

The proposed `HA-S4-LAS-REVISE-QWEN4-ENGINEERING-002` descriptor and the
retained existing collector adaptation are under `workspace/evaluations/wellplot-s4-las-revise-qwen4-engineering-002-proposal/`.
The guard requires HOST_SPARSE_REVISION_PROJECTION_PASS before specialist
generation and permits either specialist first. It admits zero planner
calls, at most two calls per specialist and one response call: three
expected first-pass and five maximum logical and physical attempts.

Mock HTTP success sealed three calls and one verified publication with
both edits, unchanged physical GR identity, canonical readback, both
renders and a truthful injected response (ZIP SHA-256
`6647afa2af4c2e512011fa74c9b6a47bfb26d2ba5a350f585179794df9e39ea9`).
An invalid section handle sealed two attempts with no response call,
publication or saved-state change (ZIP SHA-256
`68b49d2879b7254eee0977eb4819fe9ed1406d97f925fdaa9a9a396a1ce12c2e`).
Both had zero planner calls, verified projection and zero SDK retries.

Ollama metadata confirms the previous model digest, version 0.40.21, and
thinking-off support. The current /api/ps list is empty: active context
is unverified and must be checked again in the execution context. The
historical 8,192 active context is not a current readiness result.
No live invocation or authority consumption occurred. The frozen T1-T4
proposal remains unchanged; its eventual successor requires separately
accepted engineering evidence and a 10/16 budget. DRIFT_CHECK: PASS.

### Qwen4 engineering smoke 002 adjudication and response corrective

SOL independently accepted the canonical transaction at
`2ef22b1758efd4a4bfdd2902bd1e5b487fef3cac`. Preserve the sealed collector
PASS, consumed `HA-S4-LAS-REVISE-QWEN4-ENGINEERING-002`, and archive SHA-256
`dd60a6cb7c6517e42bb2b504869ba5af937a28ea8f867b0a5b3d891c483b39b8`.
Independent grades: host projection PASS; report and section specialists
PASS on first attempt; scientific objectives 2/2; publication and canonical
readback PASS. Response truthfulness PASS, completeness 1/2 NOT MET. Three
logical generations and three physical attempts, zero planner calls,
corrections or SDK retries; 30.678 seconds end-to-end.

The captured response request did not expose the saved general header or
the completed header field's value. The scale-only response is retained
verbatim in the provider-free regression. The existing saved-document view
now exposes general header key, label and actual saved literal value, not
internal slot IDs. Before using the deterministic acknowledgement, reuse
full-input sparse recognition, attached compiled obligations, inspected slot
and physical binding identities, and verified executor update outcomes.
Require one completed verified update per requested object and exact values
in the canonical saved document. The acknowledgement is built from that
readback, not request text. Preserve both freshness checks, the verified
no-op response, and the model path for other eligible responses.

The canonical notebook integration covers the frozen turns and exact
engineering stimulus. Header, scale and mixed cases acknowledge without
response generation; standalone fill remains model-driven. In the replay
of incomplete outcome evidence and unresolved work, the captured reply
is routed through the existing model path, not treated as a deterministic
completion. Invalid mixed admission, stale inspection and unverified
readback remain blocked from deterministic completion. This is
provider-free evidence, not a live repeat.

For fully resolved frozen turns, derived first-pass/max logical budgets
(also physical at zero SDK retries): T1 header 1/2, T2 scale 1/2, T3 fill
3/5, T4 mixed 2/4; total 7/13. Where deterministic evidence is insufficient
and the existing model response remains eligible, up to one additional
response generation is reachable on that turn. This does not amend the
historical scientific proposal or authorize a campaign. DRIFT_CHECK: PASS.

Scoped provider-free regression: 368 passed (notebook/MCP, planner,
obligations, direct notebook transactions, scalar vertical slice and
single-engine convergence). Ruff, format, compilation, manifest attestation,
98-component reachability and diff checks passed.

### Independent response corrective acceptance and Qwen4 smoke 003 preparation

SOL accepted `7556d53b97d7a7649536111864f4c081d9a55de6` provider-free,
parent `2ef22b1758efd4a4bfdd2902bd1e5b487fef3cac`. Preserve the live
canonical authoring acceptance, sealed collector PASS, and independent
response completeness 1/2 for smoke 002. No runtime change follows.

The unapproved proposal for `HA-S4-LAS-REVISE-QWEN4-ENGINEERING-003`,
`wellplot-s4-las-revise-qwen4-engineering-live-003`, is under
`workspace/evaluations/wellplot-s4-las-revise-qwen4-engineering-003-proposal/`. The existing collector requires projection before specialist
dispatch, exactly zero planner calls, and a complete acknowledgement with
`verified_sparse_revision` and no response-agent call for engineering PASS.
Two first-pass and four deterministic-path attempts remain bounded by an
absolute ceiling of five with at most one eligible fallback call.

The accepted mock sealed two specialist attempts, one publication, both
renders and complete deterministic delivery (SHA-256
`4cdcc6b9ee474e30302878731ffb6ced16a767b32506432df68b4f9b2ede5330`).
A mock-only ineligible acknowledgement allowed one model fallback:
canonical authoring still passed, but the collector correctly failed the
deterministic objective at three attempts (SHA-256
`1d7dde1ba63016082b99d535a1538028d4224773913ccb6a04350bb7c27ccbf0`).
No unrelated application tests were repeated.

Non-generative metadata matched Qwen4 tag, digest, Ollama version and
thinking-off support. /api/ps was empty; active context and live readiness
remain pending. Await fresh Human Authority confirmation and matching
readiness. The historic scientific proposal is unchanged; after separate
engineering acceptance its successor must use 7/13/16 first-pass,
deterministic-path maximum and absolute maximum respectively. No live
generation, replay, scientific execution or C2 activation. DRIFT_CHECK: PASS.

### Independent engineering smoke 003 acceptance and scientific successor proposal

SOL accepted `wellplot-s4-las-revise-qwen4-engineering-live-003` at
`7556d53b97d7a7649536111864f4c081d9a55de6`, sealed ZIP SHA-256
`6c0054a347e3800eee02b26e1fd50a46d172a05b80c5104d4034c262b06737d3`.
Preserve PASS and consumed `HA-S4-LAS-REVISE-QWEN4-ENGINEERING-003`.
Canonical authoring 2/2; response truthfulness and completeness PASS 2/2;
`verified_sparse_revision`; one verified publication. Two generations
and two physical attempts, zero planner calls, response-agent calls,
corrections or SDK retries; 82.853 seconds end-to-end. Fresh readiness
verified 8,192 active context tokens for the qualified Qwen4 runtime.
Historical smoke 002 response completeness remains 1/2.

Per-role HTTP latency for smoke 002 versus 003 was 11.566 s versus
68.879 s for report and 7.508 s versus 80.286 s for section, with identical
per-role input and output token counts. This is an observed runtime
variation, not a causal result or an investigation or tuning authorization.

K-06 engineering qualification is satisfied for the accepted executable
and runtime. The non-executable successor is
`workspace/evaluations/wellplot-s4-las-revise-qwen4-scientific-001-proposal/proposal.json`, SHA-256
`75e90d57d618a8e16eacd220ec9b26a5aae3f3ffd7cb1c3059e577e723fb3203`.
It binds the original T1-T4 text and expected deltas, a fresh canonically
equivalent seed and byte-identical LAS, one shared disposable document,
and the existing collector and verification boundaries. Per-turn
first-pass / deterministic-path maximum / absolute maximum:
T1 1/2/3, T2 1/2/3, T3 3/5/5, T4 2/4/5; total 7/13/16. The historical
proposal remains sealed and unchanged. Await explicit Human Authority
confirmation and fresh matching readiness. No campaign invocation,
additional smoke, performance investigation, or C2 activation. DRIFT_CHECK: PASS.

### Independent scientific campaign 001 adjudication and bounded fill corrective

SOL verified `wellplot-s4-las-revise-qwen4-scientific-live-001` at
`7556d53b97d7a7649536111864f4c081d9a55de6`, archive SHA-256
`76a69ede42e323ba6e0d3ed92d8142a37699eafd7a7b7c2b99ed0a28a626a233`.
Preserve FAILED and consumed `HA-S4-LAS-REVISE-QWEN4-SCIENTIFIC-001`.
T1 and T2 independently PASS, including deterministic acknowledgements.
T3 failed local planner validation; T4 was not run. Four logical and
physical attempts, one native correction, zero SDK retries, two verified
publications. Both T3 replies passed advertised JSON Schema. The first
used scale terminology for fill geometry and omitted the SET target
clue; the correction omitted task scope. The model never reached fill
admission, execution, response generation or publication.

The archived T2 saved document is the candidate input for a separately
authorized T3 engineering smoke. T3's saved bytes are identical. Both
have SHA-256
`d65c62ccdedfbc858666b129694e3bd9940e331e652894b3a1049a9077a624c0`.
Do not modify those artifacts or replay accepted T1/T2. The original
terminal's top-level publication counter is last-turn-only (T3: zero);
the individual records show the two actual campaign publications.
In any successor execution, distinguish the last-turn counter from
monotonic campaign attempt/completion totals captured at publication,
including when final result projection fails. Do not edit the old seal.

**ADAPT.** The existing standalone split recognizer and compiler establish
one mnemonic, split geometry, exact numeric baseline and one implicit
existing-section scope. Before inference, check exact compiled ownership
and original spans, then project one canonical CREATE fill operation.
Do not infer source, section, or binding from prior model text. The
existing scope attachment, capability closure, inspected physical
binding resolution, AddFillAction admission and canonical postconditions
still apply. Ambiguous, missing, stale or unsupported targets fail closed;
projection failure cannot fall back to inference. C2 remains denied.

The response view adds saved fill geometry, channel labels and baseline.
For a successful standalone split, deterministic acknowledgement requires
one completed, postcondition-verified fill creation whose ID maps to the
exact saved fill and its inspected binding. Saved geometry and baseline
must agree with the compiled facts, and publication identity, source and
document freshness must still pass. No-op and eligible model response
behavior remain intact. The recorded replies remain negative evidence.
Both provider-free T1-T4 variants completed with five specialist calls
total and no planner or response calls, including T4 preserving the T3
fill. The scoped regression run reported 405 passes and one failure:
`test_canonical_worker_accepts_two_operation_bound_sparse_additions`
failed with `worker_correction_scope_violation`, independently reproduced
using the exact accepted parent source at `7556d53b97d7`.

Derived first-pass / deterministic-path maximum / absolute maximum:
T1 1/2/3, T2 1/2/3, T3 1/2/3, T4 2/4/5; total 5/10/14 at zero SDK
retries. These are candidate budgets, not changed historical criteria
or executable authority. No live calls or scientific replay. DRIFT_CHECK: PASS.

### Independent fill corrective acceptance and T3 engineering preparation

SOL accepted `dd63d9da06edfe0f913a4c1d77ad2b09500d0a94` provider-free,
parent `7556d53b97d7a7649536111864f4c081d9a55de6`. Promote the bounded host
projection and verified saved-fill acknowledgement to the active baseline.
No application change follows from acceptance. Campaign 001 still FAILED,
its authority remains consumed, T1 and T2 remain accepted, and T4 was not
run. The sealed archive and exact T2 bytes remain unchanged.

The standalone proposal for `HA-S4-LAS-REVISE-QWEN4-FILL-ENGINEERING-001`
is under `workspace/evaluations/wellplot-s4-las-revise-qwen4-fill-engineering-001-proposal/`.
Proposal SHA-256: `fd0c0b0f2183325af0e64f84bbe4c49070bf77631e61d02239a243ca900301ae`.
The retained collector adapts engineering smoke 003 to one canonical revise,
zero planner and report calls, at most two section calls, and at most one
eligible response fallback (1/2/3 first-pass/deterministic/absolute). It
requires projection before dispatch, disables SDK retries, and records
campaign-total and last-turn publication counters separately.

Provider-free mock qualification on a byte-exact copy of the accepted T2
saved document verified:

- Accepted: 1 logical/physical call, one verified publication, exact split
  on `main.gr.GR.3`, both renders, and `verified_sparse_revision` without
  response inference. `LAS Review`, linear GR 5-125, and all unrelated
  canonical state were preserved. ZIP SHA-256:
  `b46e90d624d94645860320d44e1b8539fa01528ddf68118c55dbfdbed7b8da34`.
- Fallback: 2 logical/physical calls and one verified publication, but the
  collector failed the deterministic acknowledgement objective. ZIP SHA-256:
  `df7d1b88e9bd9b4bad38cfd46b0ef11e6dcf0f492af42d4f8d83ea8335141aa3`.
- Wrong baseline: `worker_contract_fill_mismatch`, 1 logical/physical call,
  no publication, and exact T2 bytes preserved. ZIP SHA-256:
  `9544452a611bd6b3f27b205fce8865ccb07a4ef8141adde98e58bf28f417fe5b`.

All three evidence manifests and archives verified; production manifest
attestation, single-engine reachability and diff checks passed. Non-generative
LAN metadata matched the qualified Ollama version, tag, digest, architecture,
quantization, chat template and thinking-disabled support. No active instance
was present in `/api/ps`; fresh launch readiness must verify the exact runtime
and 8,192 active context tokens after operator load. This is not an
application failure. No generation or live namespace creation occurred.

The proposal is non-executable pending explicit Human Authority confirmation.
Only after independent T3 engineering acceptance may a fresh integrated
scientific proposal be prepared, with the original stimuli and 5/10/14 total
budget. Do not substitute historical turn results for an integrated run.
C2 remains non-executing. DRIFT_CHECK: PASS.

### Independent T3 engineering smoke 003 acceptance and scientific successor

SOL accepted `wellplot-s4-las-revise-qwen4-fill-engineering-live-003` at
`5958a49395b869a94095306d900eebdd35908a45`. Archive SHA-256:
`566aae0cb108ba0941703ad106b3cf998f665b6696ec48f6afd6035d8e86c2d0`.
PASS: one specialist generation, one HTTP attempt, one verified publication,
and complete deterministic acknowledgement. SOL verified the saved YAML
diff contains only the seven fill-definition lines; the T2 header, scale,
binding identity and unrelated state were preserved. End-to-end 14.351 s,
HTTP 11.331 s, 1,613 input and 43 output tokens. Preserve consumed authority
`HA-S4-LAS-REVISE-QWEN4-FILL-ENGINEERING-003`, the 001 timeout, the 002
contract rejection and the original failed scientific campaign.

The successor proposal for `HA-S4-LAS-REVISE-QWEN4-SCIENTIFIC-002` is at
`workspace/evaluations/wellplot-s4-las-revise-qwen4-scientific-002-proposal/proposal.json`,
SHA-256 `ed586013527f17268ec592e2a21830cfa1dff93209af39a0b5d642eaf58eb3f6`.
It binds the accepted checkpoint and smoke, exact frozen stimuli and deltas,
and a fresh byte-identical copy of the original starting seed, not the T2
engineering seed. The collector requires host projection and deterministic
acknowledgements on all four turns, verifies T3 fill preservation on T4,
and stops on the first failure without replay. Per-turn limits: 1/2/3,
1/2/3, 1/2/3, 2/4/5; total 5/10/14, with zero SDK retries.

The advisory readiness probe matched the Ollama version and model digest
but observed 65,536 active context tokens. Fresh launch readiness must
match the accepted 8,192-token identity before STARTED. No runtime settings
were changed. No scientific invocation or C2 activation. DRIFT_CHECK: PASS.

### Final independent Slice 4 scientific acceptance

SOL independently accepted campaign `wellplot-s4-las-revise-qwen4-scientific-live-002`
and the bounded baseline-split worker example corrective at
`5958a49395b869a94095306d900eebdd35908a45`. Disposition: **PASS, 4/4;
Slice 4 LAS-REVISE closed.** Authority
`HA-S4-LAS-REVISE-QWEN4-SCIENTIFIC-002` is consumed.

- Frozen proposal SHA-256: `ed586013527f17268ec592e2a21830cfa1dff93209af39a0b5d642eaf58eb3f6`.
- Sealed archive SHA-256: `a312eecc67f902877d13ef7eb4e3374f68b3166608b78aec116a2b84e4fe5943`.
- Final saved YAML SHA-256: `7c4cd7e7f957cce0d59b635d892a68fb67cac85e37b0251ec96572a83b61a53e`.

Five logical generations and five physical attempts: two report and three
section calls; zero planner calls, response-agent calls, corrections or SDK
retries. Four verified publications and four complete, truthful deterministic
acknowledgements. Total turn execution time 52.509 s; 7,005 input and 145 output
tokens. The independent T3/T4 saved-state comparison found only the authorized
well-header value and two GR scale bounds changed; the exact T3 fill survived.

No further LAS-REVISE experiment, engineering smoke or correction. Prior
failures, frozen proposals, archives and consumed authorities are preserved.
Slice 5 CBL-CONSTRUCT review reuses the qualified components but does not
inherit LAS scientific acceptance. Broader S06 remains open. DRIFT_CHECK: PASS.

### Slice 5 CBL-CONSTRUCT provider-free candidate

The frozen D4-C01:C01 request remains blocked. The qualified Main and Repeat
DLIS files each contain two distinct `TENS` objects (copy numbers 0 and 1),
both unaddressable by the canonical renderer's mnemonic path. Main origin 62
has frames 0 and 1; Repeat origin 61 has frames 0 and 3. A mnemonic-only
request cannot identify the intended physical instance. The older D3 result
used the previous SDK worker path and did not independently establish this
identity; A09 qualified the CBL/VDL pair, not TENS. Do not choose a copy,
silently omit the requested curve, or claim the full packet passed.

The current public notebook transaction can use the existing reconstruction
action for a bare, scoped section declaration in construction mode. Sparse
revision operation admission is unchanged. The sole inspected source keeps
its actual handle (including Repeat's non-first handle), and unnamed report
detail continuation cells no longer duplicate an owned slot. The test uses
the existing scaffold with explicitly provisioned State, combined datum and
Maximum Temperature slots; the older scaffold's ambiguous or missing slots
do not receive a silent Country or Bottom Temperature substitution.

The addressable-subset diagnostic removes only the TENS declaration and
does not replace the frozen acceptance request. Both cases use the real
notebook transaction with only provider outputs supplied by fixtures. A
separate wrong-source Repeat reply must block publication of otherwise-valid
report and Main work. The packet verifier checks exact report ownership,
remark cardinality, depth ownership, DLIS content hashes and unique
physical channel identities; aliases for styles and equivalent scale
directions remain supported.

Subset evidence is retained under
`workspace/evaluations/cbl-construct-provider-free-001/`. The saved subset
passed CBL-01 through CBL-04, CBL-06, CBL-07, and CBL-09; CBL-05 and
CBL-08 failed only for the missing TENS binding on both passes. The verifier
resolved nine physical bindings per pass, including two distinct CBL
presentation bindings. Canonical persistence, reload and both notebook
previews passed. The separately exported PDF used byte-identical saved YAML.
The full request and the wrong-source Repeat response both leave the output
at the original canonical scaffold without publishing the other workers' changes.

This is not a Slice 5
PASS or authority for live qualification. Full construction requires an
explicitly approved TENS identity and a canonical addressable binding for it,
or a separately authorized change to the scientific scope. Slice 4 stays
closed; no provider, live smoke, campaign or C2 activation. DRIFT_CHECK: PASS.

### PCA source inventory and exact retrieval checkpoint

SOL accepted the design at `623eebb3c5883a3ea7915e17d07e0703a958c24c`.
Conventional LAS 1.2/2.0 use one native index, with exact selectors only by
original curve column within the source. No synthetic frame or logical file
is emitted, and LAS 3.0 exact access is out of scope. The legacy LASIO
dataset view and loader behavior remain unchanged.

DLIS metadata now retains logical files, FRAME and index fingerprints, and
membership edges without decoding samples. The existing physical resolver
can distinguish strict sample addresses from mnemonic-only candidates.
The dataset getter checks the source identity and digest before and after
exact retrieval. Four TENS value and index arrays matched direct dlisio
extraction, including their native ordering and units. A separate fixture
proves identical fingerprints in two logical files do not alias. Repeated
DLIS frame access can reuse one cached, revision-keyed decoded frame up to
32 MiB; callers cannot mutate the cached values through returned arrays.
The legacy reader continues selecting the previous TENS winner and exposes
collisions and chosen identities in dataset provenance.

One Main-file probe measured metadata inspection at 0.908 s. The 10B first
and repeated reads took 1.367 and 1.064 s with about 2 MB cached; the larger
60B frame exceeded the cache cap and was decoded for each read. These are
local observations, not latency guarantees.

Do not claim complete PCA or CBL qualification from this checkpoint.
PCA-03 must carry exact references through authoring and persistence with
a strict marker across both canonical and compatibility envelopes; a
legacy reader must not silently ignore an exact reference. Both renderer
paths, new-binding strict admission, clarification/resume, preferences,
full CBL and rendered-report metadata remain to be qualified. Slice 4
stays closed. No live inference or C2 execution. DRIFT_CHECK: PASS.

### PCA binding custody checkpoint

`ea94e6d90b3bcb474d5229f57ad5251dc7b00746` is the provider-free
PCA-01/02 implementation checkpoint, pushed unchanged for source custody.
This is not independent acceptance.

Exact binding envelopes use version 2. Each binding declares either its
physical reference with source digest or an explicit legacy mnemonic mode.
Reference-free legacy files retain version 1. The canonical capability,
context resolver, reconciler, executor, logfile adapter and renderers carry
the same reference. Publication verifies the pinned source, and exact
bindings do not fall back to the legacy winner. A scoped migration can add
a pinned identity to a legacy binding without rewriting the other bindings.

| Qualification | Evidence at this checkpoint |
| --- | --- |
| Q-01 | PCA-01 checkpoint: bounded logical-file and frame inventory, verified against dlisio. |
| Q-02 | Exact logical-file, CHANNEL and FRAME access; LAS 1.2/2.0 use original column and shared native index. |
| Q-03 | All four Main/Repeat TENS value and depth arrays matched direct source extraction. |
| Q-04 | Strict resolver rejected ambiguity and invalid selectors. Public grouped selection is outstanding. |
| Q-05 | Two TENS bindings in one track, retained across YAML and canonical publication readback. |
| Q-06 | Native arrays checked in Matplotlib and Plotly; repeated CBL presentations, a binding-ID fill and pinned VDL checked on Repeat. |
| Q-07 | Stale LAS pin blocks publication; scoped verifier rejects a different physical address with unchanged mnemonic and binding ID. |
| Q-08 | Notebook clarification and confirmed resume not qualified. |
| Q-09 | Stale/duplicate clarification token and cancellation not qualified. |
| Q-10 | Legacy winner retained; explicit migration, sparse presentation edit and missing-version/marker rejection exercised. |
| Q-11 | PCA-01/02 bounded metadata-only inspection and revision-keyed frame cache. |
| Q-12 | Complete CBL transaction and rendered report metadata fidelity not qualified. |

Provider-free results: 164 persistence, context, reconciliation and render
tests passed; 96 semantic catalog tests passed; two targeted scalar notebook
regressions passed, including the four-turn ordinal sequence. Scoped Ruff,
compilation, production attestation and single-engine reachability passed.
No live inference, C2 activation or dependency change. DRIFT_CHECK: PASS.

### PCA registered MCP lifecycle acceptance

SOL independently accepted the bounded registered MCP curve and raster
qualification at `a91988449b71ab727223ae9dc318370ffb88af5c`. The two
stdio tests use a duplicate-column LAS fixture and a synthetic DLIS source
with two same-mnemonic raster representations. They exercise ambiguity,
exact selection, replacement, presentation preservation, identity-targeted
mutation, stale and conflicting selection rejection, and native-array reload.
This acceptance does not establish notebook, CLI, Python builder, or direct
authoring-service parity. PCA-03 remains open pending that qualification.
No C2 activation or live inference. DRIFT_CHECK: PASS.

### PCA-03 final provider-free parity qualification

At `8db7fb241dc539250fb41fd1fd85c9bb92dd3737`, the qualified shared
physical resolver is reached by MCP creation and replacement, by the notebook
reconciler with inspected source context, and by source-backed `LogBuilder`
build and serialization. Direct `AuthoringService` remains a structural,
source-independent constructor; executable publication checks bindings against
the trusted prior snapshot. The CLI has no binding-creation operation.

The synthetic DLIS builder regression establishes duplicate-mnemonic
ambiguity, explicit sample selection and native-array readback, serialization,
an authorized source outside the working directory, a mismatched declared
source and an unauthorized root. Publication rejects invalid addresses,
foreign sources, stale pins and forged legacy bindings without changing saved
bytes; historical presentation changes remain valid. A synthetic DLIS raster
replaces the formerly unadmitted scalar-LAS raster test seed, preserving its
update, removal and clear assertions. The combined focused selection passed
53 tests; separate notebook scalar regressions passed 2 tests. The expensive
CBL rendering regression remains deferred and indeterminate.

Q-01–Q-07, Q-10 and Q-11 retain their previously recorded physical-identity
and custody evidence, supplemented by the above public-path checks. Q-08 and
Q-09 (grouped clarification and resumption) and Q-12 (complete CBL packet and
rendered report metadata) remain open for PCA-04/06; PCA-03 qualification is
closed within the focused provider-free scope. No live inference or C2
activation. DRIFT_CHECK: PASS.

### PCA-03 independent acceptance

SOL independently accepted and closed focused provider-free PCA-03 at
`39605580fdad2d12970357b319de5a7f78892796`. Preserve its admission,
serialization, source identity, rendering and compatibility evidence.
Q-08/Q-09 remain open for grouped clarification and transaction resumption;
Q-12 remains open for complete CBL qualification. No live inference or C2
activation. DRIFT_CHECK: PASS.

### CBL-CONSTRUCT Engineering Smoke 005 independent acceptance

SOL independently accepted the single bounded notebook transaction as
`SMOKE_PASS` (`EMPIRICALLY_SUPPORTED`) at executing checkpoint
`ac2d62c3e1e8a4304669f428bf60dbb15b99c79b`. Authority
`HA-CBL-CONSTRUCT-QWEN4-ENGINEERING-SMOKE-005` is consumed; preserve terminal
namespace `wellplot-cbl-construct-qwen4-engineering-smoke-20261213-005`.
Terminal SHA-256:
`e5b8848cc8e647c32a5e3eb61ca2ba46c8a35d032e681ce7502c24d898c60702`.
Saved document SHA-256:
`241e9db4d77087ee81ebe5f3caa10ef49d615cb8a51b41bf4c6f1afa06023a0b`.

The live planner, report worker, and section worker each succeeded first-pass.
Accounting: three logical generations, three physical HTTP attempts, zero
corrections, zero SDK retries, zero response-agent calls, one verified
publication, and successful provider-client cleanup. Usage: 16,027 input
tokens (5,539 cached), 356 output tokens, and 23.592 seconds cumulative
call-ledger latency. The host-issued binding handle was preserved; the saved
document contains the exact inspected Main Pass CBL physical binding on Combo
with native `mV` units. Preservation, canonical readback/reload, rendering,
and the accepted notebook postconditions passed.

Archive custody: the 16-file sealed archive is at
`.wellplot/governed-evidence/wellplot-cbl-construct-qwen4-engineering-smoke-20261213-005-review.tar.gz`,
SHA-256 `76f7e022b63db80ae1931664a76cf6144b5a0fe9afddd875a6e350da352d42f2`.
The restoration manifest is at
`workspace/evaluations/.archive-staging/wellplot-cbl-construct-qwen4-engineering-smoke-20261213-005-review-manifest.json`,
SHA-256 `42fe9e4715cc42d60ad1c296a0499aaf315692afa6bd02def13fc73f48d55350`,
with `RESTORATION_CHECK_PASS`. The accepted live result validates the
specialist identity correction in the general notebook composition. It does
not establish general CBL competence or live clarification resumption.

Preserve Smoke 001, 002, and 004 as terminal failures with consumed
authorities. Smoke 003 remains terminal `SMOKE_NOT_READY`: its generation
authority was unconsumed, but its namespace is terminal and not reusable. The
parent-reproduced
`test_source_changed_after_persistence_prevents_response_generation` remains
inherited regression debt; it is not changed by this acceptance. No additional
model inference is authorized by this record. Broader S06 remains open, C2
inactive, and `well_log_os-bdn.7` remains in progress.

SOL subsequently independently verified the complete 16-file Smoke 005
archive, SHA-256
`76f7e022b63db80ae1931664a76cf6144b5a0fe9afddd875a6e350da352d42f2`, and its
restoration manifest, SHA-256
`42fe9e4715cc42d60ad1c296a0499aaf315692afa6bd02def13fc73f48d55350`.
The manifest records `RESTORATION_CHECK_PASS` with 16 entries; local hashes
match and both artifacts remain unchanged. The earlier archive-level custody
handoff gap is closed. Preserve the original STOP preflight and its evidence;
the later Human Authority permission clarification changed only the
capability-based method for establishing execution permission. The resumed
live smoke used the existing canonical launcher once; no additional live
operation is authorized by this record.

### CBL-CONSTRUCT single-case D4/D5 provider-free continuation qualification

The bounded candidate extends only the existing D4 campaign adapter and D5
authorization/runner path for `D4-C01:C01`. Through actual D5 CLI dispatch,
the canonical `DirectNotebookSession.run()` returns one grouped ambiguity with
independently selectable TENS candidates for Main Pass and Repeat Pass. The
candidate verifies that the initial output is the unchanged canonical seeded
document and prevents publication before continuation. It then submits the
frozen answer `Use 60B for both passes.` once through
`continue_clarification()` on the same session and document. Existing host
continuation resolves each issued candidate against its pinned source
inventory; canonical compilation, specialists, reconciliation, publication,
reload and rendering remain authoritative.

The successful HTTP-mocked transaction completed with exactly eight logical
generations and eight physical attempts: planner 2, report worker 2, section
worker 4 and response agent 0. SDK retries were zero, with one notebook run,
one continuation and one authoring publication. All CBL-01 through CBL-09
verifier requirements passed; the saved packet retained both exact
source-scoped 60B TENS physical references and native samples, and report and
section renders were produced. D5 terminal custody and client cleanup
verified. The focused continuation-negative selection passed three tests
covering invalid/ambiguous, stale, cancelled, duplicate and concurrent
submissions without extra publication. A first full rehearsal passed
authoring, rendering and all nine verifier checks but exposed omission of the
configured zero-count response-agent role in the per-turn row. The existing
row projection was corrected to use the turn ledger, and the repeated full
rehearsal passed. This is provider-free integration qualification only, not
live model evidence.

Candidate remains uncommitted on base HEAD
`ac2d62c3e1e8a4304669f428bf60dbb15b99c79b` and is pending independent source
review. Harness/test SHA-256 values: D4 adapter
`302c18e2095774646e94f8b5299d13cf7c9c7e190cda015f3c8a50dec229c764`, D5
runner `2e0a2d8447a63dc521b29372300e542b419a313947ba85e74b08cdebfa4682c6`,
and regression `d382eea5e3b4dab072a10364a21bfd4c62d875156b2534b9bfb731b451d9c96e`.
The production manifest remains
`74078e39fe015ae41aef033a0003bae56d18f6620a5cb3f47e0e2f52f1c0eaee` and
attests successfully; single-engine reachability passes with 98 canonical
components and no violations. The candidate is not a commit, executable
checkpoint, live authorization or launchable proposal. Smoke 005 and all
historical negative outcomes remain unchanged. No live endpoint, credential
or model generation was used; C2 remains inactive and `well_log_os-bdn.7`
remains in progress. Updated proposal SHA-256:
`2bf3e78cc7df5da0763639dd83399b177a1ba4a40739e84e72ecfb4e05cea236`.

### SOL Campaign 001 archive acceptance and output-budget corrective

SOL independently accepted the complete immutable 13-file Campaign 001
archive, SHA-256
`bd562d415c7fde634dd006d208b771c29a15e26a7ee76cebbd13c271641dabef`, terminal
SHA-256 `d5939c39ac9b2645dfe29d4185760d51ef21bad96012a801ed71f4de7f99eab6`,
and model-I/O SHA-256
`aa76646d73587bbf32a94591a65e02bb2db10234ac9b5f4476095edccb455acf`. Its
restoration manifest records all 13 entries verified. Preserve the terminal
`INCONCLUSIVE / PROVIDER`, consumed authority and permanently closed namespace.
The provider returned HTTP 502 `structured_output_failed`, citing incomplete
structured output and `finish_reason=length` at the 4096 output ceiling. No
usable assistant content or token usage was returned; actual generated-token
count and discarded semantic response remain unknown.

The bounded candidate sets `CBL_SCIENTIFIC_OUTPUT_TOKENS=16384` and uses the
existing descriptor validation, `AgentSessionConfig`, OpenAI-compatible
provider serialization and shared role accounting. `CountingBackend` now
accepts an explicit mixed-role output ceiling while retaining 4096 as its
default for all existing profiles. The canonical CBL proposal path is rebound
to a separate successor document; Campaign 001's original proposal remains
unchanged at SHA-256
`d115f445eb00a6a035edbedeb2efe854411b4990cd168cc123ebc1ba34a43409`.
No prompt, schema, runtime, model, role, retry, timeout, source, request,
clarification, call budget or scientific acceptance change was made.

The existing canonical CLI/campaign rehearsal passed after rendering and
verification: `1 passed in 978.32s`. It completed one `DirectNotebookSession`
run and one continuation; planner 2, report worker 2, section worker 4,
response agent 0; eight logical generations and physical HTTP attempts, zero
SDK retries, and one publication. Both compilations matched the per-phase
limits (planner 1, report 1, section 2, response 0). CBL-01–09, grouped
ambiguity, exact 60B physical references, canonical persistence/reload,
rendering and terminal custody passed. Ten supporting tests passed in 5.95s
(the full transaction node was separately run and is the one deselected node).
The existing mixed-role default-control test also passed at 4096. Static
preflight passed against the final successor proposal with zero provider and
endpoint calls.

All eight actual mocked HTTP request bodies serialized
`max_completion_tokens=16384`, temperature 0, the frozen Qwen4 model,
`reasoning_effort="off"`, `chat_template_kwargs.enable_thinking=false`, and
the applicable original JSON Schema. Each phase used PlannerWirePlan,
ReportSemanticResponse, and two ReconstructSectionAction calls. The captured
phase/role sizes (same in initial and continuation) were:

| Role / task | Request body bytes | Message-content bytes | Schema bytes | Qwen3 proxy message / schema / combined tokens |
| --- | ---: | ---: | ---: | ---: |
| Planner | 51,215 | 34,777 | 11,318 | 8,805 / 2,715 / 11,519 |
| Report worker | 59,175 | 49,525 | 3,443 | 20,318 / 810 / 21,127 |
| Main section worker | 36,057 | 23,604 | 8,904 | 6,694 / 2,112 / 8,805 |
| Repeat section worker | 36,581 | 24,052 | 8,904 | 6,823 / 2,112 / 8,934 |

The original Campaign 001 planner request body was 51,214 bytes; its messages
and schema structures match the rehearsal's, and the only provider request
control changed is `max_completion_tokens` (4096 to 16384). The byte increase
is one byte from the additional digit; byte counts are not token counts.
Existing valid synthetic response payloads were Planner 4,782 bytes / 1,485
Qwen3 proxy tokens, Report 2,406 / 777, Main Pass section 3,188 / 1,185 and
Repeat Pass section 3,190 / 1,184. The same synthetic role payloads were used
in each phase. No native correction occurred; no correction request size is
available.

No exact Qwen4 tokenizer was available locally. Proxy values use the
Qwen3-0.6B embedding tokenizer JSON (SHA-256
`def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a`,
tokenizers 0.22.2), not Qwen4. Maximum proxy prompt was 21,127 tokens; adding
16,384 output gives 37,511 proxy tokens, nominally 28,025 below the accepted
65,536-token context. No obvious proxy capacity conflict is indicated, but
this is not a Qwen4 context guarantee and includes no exact chat-template or
grammar accounting. Requests were not truncated.

Source review finds a planner guidance/wire-contract tension: guidance asks
for compiled-fact reproduction, but PlannerWirePlan carries task-level
requirements and does not expose all `owner_kind`/`owner_ref` fields; host
attachment and extraction coverage validate ownership. The valid synthetic
plan passes without listing all 140 facts. Exhaustive serialization is not
demonstrated necessary. That tension's causal role in Campaign 001 remains an
unconfirmed hypothesis. Prompts and semantic architecture remain frozen.

Static checks passed: Ruff lint, Ruff format check, Python compilation, D5
production manifest attestation and single-engine reachability (98 canonical
components, no violations). Production manifest SHA-256 remains
`74078e39fe015ae41aef033a0003bae56d18f6620a5cb3f47e0e2f52f1c0eaee`. Candidate
harness bundle SHA-256 is
`064c2b893343c65f00a79e4b8c62875e34e1c3ab137f5e6f71400544dd614bb8`; D4
adapter `958b49b48feae789039287a01cc191ff7f9900ebbfae7c2f75c4deae4c496d43`,
D5 runner `a2e550c51a125afab16a7a8f36e4d29fd49e295479c922e92513681617d1a978`,
launcher `198acdf78f213fb67ea1693120a2b55bc0935981ec0b404b5b256d8136a2f206`,
and rehearsal test
`b4c4b7047e1d9eaa2aec09273dc5e5560742590b181b24b16039ab19292b8743`.
Successor proposal
`docs/research/WELLPLOT_CBL_CONSTRUCT_QWEN4_SCIENTIFIC_PROPOSAL_002.md`,
SHA-256 `db77ac73e5f7f10a240515dcd39e9d104d4d200e560ccafc6fefd5b09928bfd3`.

Proposed authority `HA-CBL-CONSTRUCT-QWEN4-SCIENTIFIC-002` and namespace
`wellplot-cbl-construct-qwen4-scientific-live-002` remain unallocated and
unauthorized. Smoke 005 remains evidence for the provider/runtime/harness
mechanism at the prior cap; it does not live-qualify 16,384-token output
acceptance. No additional engineering smoke is proposed at this stage. This
candidate changes no execution mechanism, but independent review must confirm
the serialization-only output parameter and the successor bindings before any
fresh Human Authority. No endpoint or credential access occurred. Keep
`well_log_os-bdn.7` in progress and C2 inactive. DRIFT_CHECK: PASS.

### SOL Step 3 planner-guidance corrective acceptance and Campaign 003 preparation

SOL accepted the provider-free planner-guidance corrective at candidate base
`81f2ce87b55cf0bf860b830df6b6b33bcf219b84`, with reviewed six-file patch
SHA-256
`0ec3db3e7ee7b0ad8f7d932b5ad63b2d159e7198edd2a566f60062cd9526da9e`.
Mechanically verified candidate fingerprints:

| File | SHA-256 |
| --- | --- |
| `src/wellplot/agent/code_mode/planner.py` | `98235ada769e67e0ce7f4f40ead75671d4417030fb6de77fc2cb761c8951766d` |
| `docs/architecture/D5_SINGLE_ENGINE_PRODUCTION_MANIFEST.json` | `2ee27c08ce7e5956c39b9960003156a708aceac1889d381bb1f53aabf2284fb8` |
| `tests/test_code_mode_planner.py` | `a8ed89116f93b5209b277aaa0c2cd97893e0dbbeb12a8c5ec9683dc696e93c93` |
| `tests/test_code_mode_report_operation_contract.py` | `d7e962795ca4a0befac98320fe6cb4ff4f2047e57d7c7abc4537eef2bc6d3dd1` |
| `tests/test_code_mode_workflow.py` | `44c6db9d9559ac6d78df4495d576b8007c6f3fe577775378c741936e8e8a0cfb` |
| `tests/test_cm59a_r2c_a_schema_validation_shape_diagnostic.py` | `7e0d2a0f1d1c3776a88603989e012465f159f0152c81320d4b25752ccef6badb` |

The accepted focused qualification (214 passed) and canonical mocked
scientific rehearsal (10 passed in 888.15 seconds) are preserved; neither was
rerun for this documentation/path-binding preparation. The differential
delivery selection had 65 failures and 52 passes on both the candidate and
parent baseline with identical failure node IDs and messages. All 65 are
classified inherited for this corrective, not passing results: 61 raised
`ValueError: Requested color requires inspected source context.` and four
raised `IndexError: pop from empty list` in existing fake-backend tests. Exact
affected node IDs and the preserved CM-59A guards are recorded in
`docs/backlog.md`. No unrelated delivery test or guard was changed.

The Knowledge Delta is bounded: compiled facts can be attached and
coverage-checked without requiring provenance or shared section facts to be
reproduced as planner operations; report operations remain necessary and must
cover each obligation exactly once, including equal values owned by distinct
fields; and the existing section worker supports multiple task instances.
Existing task-local syntax and the generic example suffice for the qualified
mocked transaction; no capability-discovery mechanism was added. Cardinality
feedback distinguishes a minimum of valid entries from raw list length.
These provider-free findings do not establish live model understanding.

SOL explicitly accepts K-06 applicability. Live Smoke 005 qualifies the
unchanged provider/runtime/structured-output and canonical execution boundary;
the accepted provider-free full-campaign rehearsal qualifies same-session
continuation, per-phase accounting and publication enforcement. Reconstructed
mock responses are not an archived raw campaign result and remain distinct
from actual captured request contexts and live Campaign 001 evidence. The
remaining question is Qwen4's scientific use of the consolidated guidance.

Successor proposal 003 is prepared, not authorized:
`docs/research/WELLPLOT_CBL_CONSTRUCT_QWEN4_SCIENTIFIC_PROPOSAL_003.md`,
SHA-256
`293d7a9351e5106fb6e0e7adf2dbd3c5ab853d5f17fe985518cb8a5bd306d691`. It
retains the exposed `D4-C01:C01`, frozen request,
sources, scaffold, gold, exact clarification, runtime, 16,384-token output
limit, existing call/publication ceilings, and acceptance criteria. The only
execution-harness change is the existing fixed proposal path, now rebound to
proposal 003. Harness bundle SHA-256
`093e49917c9c0edddab3383dff84c7cfbe408b1434bacb2cc460251b41725e9c`; D4
adapter `958b49b48feae789039287a01cc191ff7f9900ebbfae7c2f75c4deae4c496d43`,
D5 runner `0637f30af6614415d4b428e5e473b7715f5280e372ea4ea078d8dd34abbbaca5`,
launcher `198acdf78f213fb67ea1693120a2b55bc0935981ec0b404b5b256d8136a2f206`,
and rehearsal test
`b4c4b7047e1d9eaa2aec09273dc5e5560742590b181b24b16039ab19292b8743`.
Production manifest remains SHA-256
`2ee27c08ce7e5956c39b9960003156a708aceac1889d381bb1f53aabf2284fb8`.
Campaigns 001 and 002 proposal/evidence identities remain unchanged. Proposed
authority `HA-CBL-CONSTRUCT-QWEN4-SCIENTIFIC-003` and namespace
`wellplot-cbl-construct-qwen4-scientific-live-003` remain unallocated; no
descriptor, credentials, endpoint access, inference, replay, commit, or push
was performed. Keep `well_log_os-bdn.7` IN_PROGRESS and C2 inactive.
DRIFT_CHECK: PASS.

### Campaign 003 bounded corrective acceptance and Campaign 004 proposal

SOL accepted the bounded planner/continuation corrective and its provider-free
qualification on base `121dfc06f91a50841a0fb5490f0f3c8a0241d2a5`. The original
Campaign 003 remains terminal `INCONCLUSIVE / HARNESS`, with consumed authority
and closed namespace. Its archive, terminal, and model-I/O identities above
remain unchanged. The separate provider-free replay of the seven captured
response bodies yields campaign decision `INCONCLUSIVE`, scientific terminal
`INCONCLUSIVE / PROVIDER`, attribution `PROVIDER_BOUNDARY / STRUCTURED_OUTPUT`,
first divergence `PROVIDER_OR_STRUCTURED`, row `INCONCLUSIVE`, failure
category `invalid_response`; the final planner call failed at
`schema_validation`. Its safe reason is
`A section task requires a complete operation inventory.` The bounded
diagnostic requests task-level `scope_ref`, nonempty `capability_ids`, and a
nonempty operation inventory for operation-form section tasks, while keeping
nested operation scope and semantic references on their operations. These
fields do not apply to compact `scalar_intent` tasks. The replay records seven
logical generations and seven mocked physical attempts (planner 4, report 1,
section 2, response agent 0), zero SDK retries and publications, unchanged
canonical draft, cleanup, and terminal custody. This classification does not
replace the historical Campaign 003 terminal.

The accepted planner change corrects task-versus-operation field placement,
preserves required task inventory during native correction, and provides
bounded actionable feedback. The compact representation and its restrictions
are unchanged. The host reliability correction routes a failed continuation
recompile through the existing `compile_failed` result before success-only
obligation and confirmed-target equality checks; successful continuation
retains both equality guards. No plan, worker response, or executable intent
is cached; cross-round reuse remains a deferred conditional technique. The
three initial specialist responses in Campaign 003 passed response
validation. These results support the existing compact planner-delegation
boundary but do not establish Qwen4 scientific completion.

The exact response fixture
`tests/fixtures/cbl_campaign_003_captured_http_responses.json` is SHA-256
`e26d8ddadc441ce7c6421e58c57b2afd9340a96c5917ad0b63e73772aa716b9a`. It
contains seven response bodies and source digests, no request headers or
credentials, and is test-only. During assertion debugging the captured mock
ran three times: the first reached the corrected failure projection and
stopped at an invalid scaffold-versus-normalized-draft hash assertion; the
next two passed. This overrun is explicitly retained; no further replay is
authorized. The successful full canonical rehearsal passed once in 927.96
seconds with eight generations, one verified publication, CBL-01–09, physical
sample retrieval, readback, rendering, and custody. Its synthetic mocked
provider responses are distinct from the seven historical captured Campaign
003 response bodies and do not replace or alter them. The focused selection had
131 passes; a broader related selection had 146 passes and one parent-reproduced
inherited `test_source_changed_after_persistence_prevents_response_generation`
failure. These overlapping counts are not added together, and the inherited
failure remains open and unmodified.

Proposal 004 is prepared at
`docs/research/WELLPLOT_CBL_CONSTRUCT_QWEN4_SCIENTIFIC_PROPOSAL_004.md`,
SHA-256 `d432818b57009b72b6183a4285c55c73fa11c4c1066a65c163acda89dac9bf15`.
It retains the same exposed `D4-C01:C01`, frozen request, sources, scaffold,
gold, clarification, accepted Qwen4 runtime, 16,384-token ceiling, generation
and publication budgets, and scientific criteria. The bounded planner-guidance
bundle is the only scientific intervention; failed-continuation projection is
separately identified as a host-reliability correction. No per-guidance causal
claim or unseen-case competence claim is made. Proposed authority
`HA-CBL-CONSTRUCT-QWEN4-SCIENTIFIC-004` and namespace
`wellplot-cbl-construct-qwen4-scientific-live-004` remain unallocated and
unauthorized. The existing fixed D5 proposal path is rebound to Proposal 004;
rebound harness SHA-256 is
`86dabc4d720a465397821577afc9df1f0350a16775508fd02ce22b64038079e7`. Its
components are D4 script
`958b49b48feae789039287a01cc191ff7f9900ebbfae7c2f75c4deae4c496d43`, D5
runner `baff7041acb0750e645d54f9a3fdf54ade91617aab7de9161dbd4a5b1422e388`,
launcher `198acdf78f213fb67ea1693120a2b55bc0935981ec0b404b5b256d8136a2f206`,
and rehearsal test
`9637620fee4bce4244793bacd72fff12f010e87c217313f83e9b95326174b358`. The
production manifest remains SHA-256
`01326c714374f7ddb3ee561627f457ddefe10bf3763029d9ef911bef8aadda5f`; 98-
component single-engine reachability passes. Campaigns 001–003 remain
historical and unchanged. No descriptor, authority allocation, namespace
creation, endpoint access, credentials, live inference, or additional replay
occurred. `well_log_os-bdn.7` remains IN_PROGRESS and C2 inactive.
DRIFT_CHECK: PASS.
