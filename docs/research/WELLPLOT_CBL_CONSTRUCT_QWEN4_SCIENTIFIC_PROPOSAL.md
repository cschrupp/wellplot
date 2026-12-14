# CBL-CONSTRUCT Qwen4 Scientific Qualification Proposal

Status: **PROVIDER_FREE_CANDIDATE_QUALIFIED; PENDING INDEPENDENT SOURCE REVIEW;
NOT LAUNCHABLE; NO LIVE AUTHORITY.** This proposal does not consume an authority
or authorize model generation. The exact frozen D4 CBL development case is in
scope; no holdout or additional population is included. C2 remains inactive.

## Objective and smallest unresolved question

Determine whether the accepted canonical WellPlot notebook workflow can
complete the one frozen, substantial CBL-CONSTRUCT request after the host
returns grouped ambiguity for duplicate TENS channels and the scientist
answers **"Use 60B for both passes."** Acceptance is the final canonical,
persisted, reloaded and rendered 20-binding packet, not planner or worker
intermediate output. This is one exposed development case and does not support
a claim of general model competence.

## Frozen population and inputs

- Population: exactly `D4-C01:C01` from
  `tests/fixtures/nlp_d4_live_cases.json`, fixture SHA-256
  `f710581831b29dcd7ab321dd91afc5dd2b4e40b729161f969f8802f3f7a84298`.
- Request UTF-8 SHA-256:
  `5ef3a1e528b2e539dcd895ec09767547151a7706eff911a99cc050c61d7d8f3c`.
  Use the fixture request verbatim. Do not select other D4 rows.
- Clarification response, verbatim: `Use 60B for both passes.` Resolve the
  two issued candidate handles independently against their pinned inspected
  source inventories; do not ask the model to infer the selection from the
  clarification text.
- Starting scaffold:
  `tests/fixtures/cbl_engineering_smoke_003_starting_scaffold.log.yaml`,
  SHA-256 `97837ceec78f1028adb454589de9e7d6748d9d9adb32ac65aefe094122d3eeb8`.
  Use a fresh disposable copy, retaining its existing `main_pass` and
  `repeat_pass` section identities and empty Combo tracks.
- Main source `CBL_Main.dlis`, SHA-256
  `3ceb9100fd654d710155672a50a9e0f24ce9705db6ef8e424140f29bd02131f7`;
  Repeat source `CBL_Repeat.dlis`, SHA-256
  `a4a2e91b495172079fc47bc2e9c936f0ab60c9845bbed8e65bf56555a5e82640`.
  Preserve source revision pins and exact channel/frame identities.
- Expected outcome and packet contract: the existing
  `tests/fixtures/nlp_d4_live_gold.json` CBL case and CBL-01 through CBL-09
  requirements in `docs/nlp-completion-plan.md`. Expected values remain
  exclusively in verifier/gold inputs, never model-facing context.

## Accepted executable and runtime reference

- Accepted engineering executable: `ac2d62c3e1e8a4304669f428bf60dbb15b99c79b`.
- Engineering prerequisite: accepted Smoke 005, terminal SHA-256
  `e5b8848cc8e647c32a5e3eb61ca2ba46c8a35d032e681ce7502c24d898c60702`,
  archive SHA-256
  `76f7e022b63db80ae1931664a76cf6144b5a0fe9afddd875a6e350da352d42f2`.
  It qualifies one direct notebook `run()` transaction and its provider,
  serialization, custody and cleanup boundary; it does not qualify
  clarification continuation or full CBL construction.
- Runtime reference: remote OpenAI-compatible Qwen4 at
  `http://192.168.2.140:8080/v1`, model
  `qwen4-35b-a3b-ud-q4_k_xl`, serving build `PolyStrata 0.1.66`, context
  65,536, one slot, JSON Schema structured output. The accepted model-path
  fingerprint is
  `d1e1fcee8e4ed5e52f4cd8958e5440c95cf1a9079d8090736156b61e63ad08c5`; the
  GGUF byte identity was unavailable and must not be inferred.
- Per-generation controls: temperature `0`,
  `chat_template_kwargs.enable_thinking=false`, `reasoning_effort="off"`,
  maximum 4096 output tokens, and zero SDK retries. Retain the accepted
  project-configuration fingerprint
  `14357a627f060572e73a822ab9efe9ed3a6cca6727b7247361a2a5adfa5bd498` and
  normalized runtime-default fingerprint
  `2e086e33a95c7d0b2077a1ffc7185fc47e261cec3ec4b23e637722892bc68b4e`. Recheck
  live identity and effective serialized controls before any separately
  authorized execution; this proposal is not evidence of current readiness.

## Canonical composition and provider-free qualification

Keep the canonical D5 launcher, D5 custody/observation, `D4CampaignAdapter`,
`DirectNotebookSession`, compiler, source inspection, report and section
workers, reconciliation, publication, reload and rendering. The provider-free
candidate exercises this existing route only for the frozen `D4-C01:C01`
authority mode. It binds the exact case, gold/scaffold/source identities,
runtime controls and per-role/aggregate budgets before credential or endpoint
access; other populations and turn selections are rejected. It invokes
`DirectNotebookSession.run()` once, validates the grouped ambiguity and
unchanged seed/no-publication condition, then calls
`continue_clarification()` once on the same session and document with the
frozen answer. Existing host continuation resolves each issued candidate
independently; no gold selection, model-side reselection, packet
reconstruction or draft reseeding is used.

The mocked canonical CLI/campaign transaction passed with eight logical and
physical calls (planner 2, report worker 2, section worker 4, response agent
0), zero SDK retries, one publication, reload, report/section rendering and
all CBL-01 through CBL-09 verifier requirements. The per-turn accounting row
uses the existing turn ledger and retains configured zero-count roles.
Focused continuation negatives passed for invalid/ambiguous, stale,
cancelled, duplicate and concurrent selections. This qualifies only the
provider-free route and custody, not Qwen4 behavior or scientific competence.

The source candidate is an uncommitted working tree based on
`ac2d62c3e1e8a4304669f428bf60dbb15b99c79b`, not a commit or executable
checkpoint. Current source hashes are: D4 adapter
`302c18e2095774646e94f8b5299d13cf7c9c7e190cda015f3c8a50dec229c764`, D5
campaign runner
`2e0a2d8447a63dc521b29372300e542b419a313947ba85e74b08cdebfa4682c6`, and
rehearsal regression
`d382eea5e3b4dab072a10364a21bfd4c62d875156b2534b9bfb731b451d9c96e`.
Independent review and a committed successor are required before a future
live descriptor can bind this candidate. Smoke 005 qualifies the one-shot
notebook provider/custody path but not the added same-session clarification
continuation. No live endpoint, credential or model generation was used.

## Execution sequence and ceilings

After independent acceptance of the provider-free candidate, a committed
successor and a newly bound descriptor, obtain fresh explicit Human Authority
and runtime readiness in the actual canonical launch context. The proposed
identifier and namespace below remain unallocated and must not be reused
without a fresh accepted descriptor and authority binding. Proposed authority
identifier:
`HA-CBL-CONSTRUCT-QWEN4-SCIENTIFIC-001`. Proposed namespace:
`wellplot-cbl-construct-qwen4-scientific-live-001` (confirmed absent when this
proposal was prepared; recheck freshness before execution). These identifiers
are proposed only and are not allocated or authorized.

1. Invoke the version-controlled canonical launcher in the authorized
   scientific mode for only `D4-C01:C01`.
2. Call `DirectNotebookSession.run()` once with the frozen request and fresh
   scaffold. Require grouped source-scoped TENS ambiguity for Main and Repeat,
   no publication, unchanged saved document, no executable failed intent.
3. Submit exactly one `continue_clarification("Use 60B for both passes.")`
   on that same session and document. Revalidate document and both source
   revisions. Host-resolve each candidate independently, then resume the
   original request through canonical compilation and execution.
4. Permit exactly one authoring publication after successful continuation;
   none before. Do not reseed, rerun, manually repair, or replay.

Generation budget, combined across initial request and continuation:

| Role | First-pass expectation | Maximum |
| --- | ---: | ---: |
| Planner | 2 | 4 |
| Report worker | 2 | 4 |
| Section worker | 4 | 8 |
| Response agent | 0 | 0 |
| **Total logical generations** | **8** | **16** |
| **Physical HTTP attempts** | **8** | **16** |

The maxima allow planner 2, report-worker 2 and section-worker 4 generations
per compilation, across two compilations. SDK retries are zero; no retry
budget is added. Enforce role and total ceilings in the runner and physical
observer, not only in this document.

## Scientific acceptance and stop conditions

Require the existing verifier's CBL-01–09 assertions and independent saved
artifact/render inspection. Specifically require the requested report fields
and remarks exactly once; ordered Main/Repeat sections; the four requested
tracks and widths per pass; all 20 correctly labelled and styled presentation
bindings; two distinct CBL presentations and one correctly configured VDL
raster per pass; correct overlays; exact inspected source/channel identity;
and exact source-scoped 60B TENS selections in both passes. Verify canonical
publication, reload, physical sample retrieval, rendered report and sections,
and preservation of unrelated state. The final artifact alone does not prove
correct interpretation if identity or objective fidelity fails.

Stop at the first unresolved ambiguity, invalid/stale selection, unexpected
scope, missing requirement, role or call-budget excess, admission/execution
failure, source/document freshness failure, publication/readback/render
failure, or evidence-custody failure. Preserve the original response and
failure evidence. No automatic retry, second clarification, manual repair,
authority reuse, additional population, production publication, holdout
access, C2 activation, or S04/S05 execution.

DRIFT_CHECK: PASS. Active objective: provider-free qualification of one
authority-bound canonical D4 clarification/resumption case. Live execution
remains prohibited pending independent source review, a committed successor,
fresh Human Authority and actual launch-context readiness.
