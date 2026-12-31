# Planner and Worker Responsibility Realignment

**Status:** Revised design candidate for independent review (R1/R2). No
implementation or live authority. **Base:** `c6a183f918003261bae4e7f4858acc7cf90a419b`.

**Decision (ADAPTED):** Change what crosses the planner boundary, not who
owns authoring. The planner proposes ordered outcomes; existing workers are
responsible for accomplishing each outcome against current state. The
deterministic host still owns authority, identifiers, resolution, lowering,
mutation, verification and publication. Use one existing graph and publish
once per successful turn. Do not change the R4 prompts, R5 schema, campaign
machinery or active baseline in this design slice.

## A. Current responsibilities and evidence

| Owner | Verified on the base checkpoint |
|---|---|
| Composition | [`create_canonical_dependencies`](../../src/wellplot/agent/composition.py#L91) builds the shared planner, enricher and canonical report/section workers; do not add another composition root. |
| Planner and host request binding | [`SemanticPlanner.plan`](../../src/wellplot/agent/code_mode/planner.py), [`_attach_compiled_requirements`](../../src/wellplot/agent/code_mode/planner.py#L1203), and [`compile_request_contract`](../../src/wellplot/agent/code_mode/obligations.py#L1831) already separate model proposals from independently grounded request facts. The wire still has compact and operation forms. In particular, a compact proposal is converted into a canonical operation inventory, not sent straight to mutation. |
| Observe and ground | [`SemanticEnricher`, `_resolved_section_id`, `validate_enriched_snapshot`](../../src/wellplot/agent/code_mode/enrichment.py) ground section/source context and protect snapshot and source revisions. [`AuthoringInspectionFacade`](../../src/wellplot/agent/inspection.py#L103) projects sections, tracks, bindings, headers and known channels. `worker_contracts.py` owns eligible tracks, binding slots, opaque handles and the expected semantic-publication contract. A missing inspection is not proof of absence. |
| Workers | [`CanonicalSectionWorker.compile`](../../src/wellplot/agent/code_mode/typed_section_worker.py#L406) consumes bounded context and validates a typed action, with scoped repair. [`CanonicalReportWorker.compile`](../../src/wellplot/agent/code_mode/canonical_workers.py#L160) produces report intent with bounded alias correction. These are compile workers today, not file-mutating agents. Keep their typed contracts and existing lowerers. |
| Scheduling | [`build_compile_graph`](../../src/wellplot/agent/code_mode/workflow.py#L102) runs plan and safety gates, enrichment and semantic-publication preparation; `dispatch_workers` sends all workers the same base document with isolated context. `merge_node` checks cardinality, failures and identity boundaries, then sorts successful fragments. Sorting at merge is not sequential execution; task two cannot see task one's edits. |
| Execution/publication | Notebook [`_apply_result`](../../src/wellplot/agent/direct_notebook.py#L235) and MCP [`_apply_session_result`](../../src/wellplot/mcp/agentic.py#L150) each orchestrate private apply using the same `reconcile_authoring`, executor, canonical service and [`verify_document_postconditions`](../../src/wellplot/agent/code_mode/obligations.py#L2906), followed by [`persist_authoring_document`](../../src/wellplot/mcp/service.py#L1692). The executor checks operation dependencies and reads back each applied operation but can return a partially changed private service after a failure. |
| Defaults and reporting | [`semantic_actions.py`](../../src/wellplot/agent/code_mode/semantic_actions.py#L338) already uses generic track width. [`generic_authoring_defaults`](../../src/wellplot/authoring_defaults.py#L628) produces defaults and provenance; its broader family selection is tested but not wired into the shared production graph at this checkpoint. [`AgentRunTrace`](../../src/wellplot/agent/execution_trace.py#L142), facade worker outcomes and public session diagnostics already provide evidence; there is no shared task-level chat progress contract. |

**Why change.** R1 and R2's paired evidence shows that first-pass validity is
possible but still leaves contract complexity, invented bookkeeping and intent
errors; the narrow SET-schema R2 change did not recover F04. R3 proved compact
intent can reach the real read-only reconciliation boundary with synthetic
responses, not live host execution; live R3 used operations in all ten cases
and 0/10 passed typed validation. R4 moved nine of ten responses to compact
form but still yielded 0/10 typed. R5 F04 supplied the missing section keys and
passed the advertised schema, then failed the unchanged local validator on
operation bookkeeping inside compact intent. These observations support a
smaller boundary; they neither prove decoder enforcement nor prove that a
worker loop will improve live quality. Preserve the consolidated R1/R2/R3
export and sealed R4/R5 observations; no experiment replay or regrading.

**Precedent and limits.** LangGraph documents [separate sequential
supersteps and Send fan-out](https://docs.langchain.com/oss/python/langgraph/graph-api);
the installed and locked version is 1.2.11. Anthropic's [tool-feedback
pattern](https://www.anthropic.com/research/building-effective-agents) supports
observing actual results and bounding recovery. Neither pattern requires
giving workers unrestricted tools. [SQLite's atomic commit
documentation](https://www.sqlite.org/atomiccommit.html) illustrates why
private staging and replacement do not, by themselves, establish crash
recovery comparable to a database. These are precedents, not claims of
WellPlot parity with their guarantees.

## B. Planner task semantics

Amend the existing `SemanticPlanner` in place in a later slice. The response
is a bounded ordered list of outcomes with a short goal and user-expressed
selectors/settings only, or a typed non-executing abstention with unresolved
requirements. Keep literal physical mnemonics distinct from semantic
measurement clues. Omit unspecified settings, carry explicit clears, and
preserve units, bounds, exclusions, conditional requirements and user-stated
ordering. Do not output operations, capability IDs, generated references,
dependency IDs, source IDs, inferred current object names, or proposed defaults.
Supply the original request and only the bounded context demonstrably needed
to interpret it; detailed mutable inventory belongs to worker observation.

Illustrative semantics below, not a proposed JSON schema or prompt:

| User request | Ordered planner outcomes |
|---|---|
| Create a GR curve. | Ensure a curve for literal physical `GR`. No chosen section, track, color or scale. `GR` remains physical, not a semantic alias. |
| In Survey, add Gamma Ray, then change its scale to linear 0-100 gAPI. Do not use CGR. | 1. Add semantic `Gamma Ray` in the user-named Survey section, excluding `CGR`. 2. Set the same requested curve's scale to linear 0-100 gAPI. The host validates the textual dependency, channel/scale applicability and final obligation; a task number is not authority. |
| Add a CBL track scaled linear 0-1 mV, then clear the report subtitle. | 1. Add physical `CBL` on a new track with explicit bounds and unit; no depth work. 2. Clear the report subtitle. No inferred report work or presentation order beyond the request. |
| Move the GR curve to the first track. | Move the identified physical `GR` binding to the actual first track in the resolved section. If that track cannot accept it, do not silently choose the first *compatible* track. |

Task list position is not an authorization to infer a dependency or to
silently change presentation order. The host binds tasks to the original
request and its independently compiled obligations using existing request-byte
and scope mechanisms. It rejects omitted or unauthorized work, conflicting
assignments, and ungrounded scope. In particular, anonymous HOST_CONTEXT
assignments still ignore model section hints. If the existing compiler cannot
bind a task or later-task reference safely, fail closed; do not manufacture
host authority from a paraphrase or introduce another compiler. Explicit
supersession within a turn needs deterministic grounding; until proved, stop
on conflicting obligations rather than letting the last task win.

## C. Worker observe, act, verify

1. **Observe** the current private candidate and only the applicable source
   snapshots through existing enrichment and inspection. Expose task-local
   approved options and opaque handles through existing work contracts. Avoid
   loading numeric samples merely to choose a track or resolve a mnemonic.
2. **Decide** among authorized actions: satisfy an existing equivalent
   binding as a no-op, patch only explicitly requested fields on a unique
   existing binding, or create an authorized prerequisite and binding.
   Reconcile exact physical identity within the source and binding scope; the
   same mnemonic on another source is not the same binding. An explicit
   request for another instance is distinct from an ensure/no-op.
3. **Default** only omitted presentation fields on the relevant new object.
   Priority: explicit settings or clear; preserve existing values on reuse;
   approved applicable presentation defaults; generic deterministic fallback
   or omission. Record default provenance and keep patch omission distinct
   from clear. An eligible normal track can be chosen by a reviewed
   deterministic policy when alternatives are presentationally equivalent;
   initial policy should be conservative: reuse a unique eligible compatible
   track or create an authorized normal track with host identity/width. Do not
   invent a source or section when no lawful scope exists. Do not ask for a
   color, width, or scale merely because the user omitted it.
4. **Choose and act.** Treat `SectionWorkContract.required_action` as a
   **per-step lock**, not a prescription for the whole task. Today
   [`CanonicalSectionWorker.compile`](../../src/wellplot/agent/code_mode/typed_section_worker.py#L406)
   selects its response model from that value, and
   [`validate_section_action_contract`](../../src/wellplot/agent/code_mode/worker_contracts.py#L1821)
   rejects a different action. The host derives viable next choices from
   unmet obligations, verified state and the prerequisite rule below. If
   exactly one is safe, bind its contract directly. If several are safe and
   equivalent with respect to scientific meaning and user constraints, the
   worker may select one by a snapshot-local option handle and nothing else.
   This is a bounded selection field on the existing worker boundary, not
   another operation DTO, action-schema union or tool API. Revalidate the
   selection, bind `required_action` and exact targets, then reuse the
   existing typed response and lowerer. Reject out-of-menu or stale handles;
   clarify consequential ambiguity instead of letting the model break ties.

   The worker receives authoritative host results, not filesystem write
   tools, a generic Python executor, or public MCP authoring endpoints that
   can persist per call. The [stable MCP tool contract](../../src/wellplot/mcp/assets/defaults/stable_tool_contract.yaml)
   documents the existing track and curve edit capabilities; use it to avoid
   rediscovery, not as a worker write interface. Reuse typed in-memory service
   contracts; inspect, lower, reconcile, apply and verify through the host.
5. **Verify and continue.** Canonical execution, readback and validation
   must prove the authorized step effect. Refresh the snapshot and check
   whether the full task outcome is satisfied. If not, recompute choices
   for the remaining obligations and take the next step. A successful action
   is not a correction. A repeated action with no verified progress is
   blocked, unless the host verifies the objective is already satisfied and
   records a no-op. The worker cannot declare completion.
6. **Clarify** a material source, channel or target ambiguity with a precise
   question and only safe, inspected options. Distinguish no inspected
   evidence, unsupported capability, missing channel and multiple eligible
   channels. A new user answer starts a new turn against freshly inspected
   persisted state; the failed draft is not conversational authority.

**Proposed provider-free ceilings:** Four action steps per task and sixteen
per turn. A step starts with one bounded typed proposal. Each attempt,
including any permitted correction, may execute at most one reconciled plan
on a private copy. Compound actions still obey existing operation limits.
At most one optional selection call per step, only for multiple safe
options, with no selection retry. Keep at most one corrective proposal per
task via the existing worker repair path, not a fresh repair budget per step.
Charge each step before attempting it; only an authorized correction can
reuse that step slot. Inspect at step entry and after verified change; reuse
the refreshed view at the next step only if still current. No budget reset,
unbounded polling, whole-turn retry or resume. Existing limits and deadlines
still apply; stop at the first bound. Prove these proposed ceilings do not
truncate protected behavior before production adoption.

On a recognized recoverable error, discard the tentative step copy (not
prior verified private steps), refresh and rebind the same frozen target,
source and allowed delta, then use the one repair allowance. Do not retry
after ambiguous or unknown effects, external drift, trust or semantic
rejection, cancellation or unexpected failure. Exhaustion stops the turn
without publication.

### Host authority for implied prerequisites

Authorize only the smallest necessary parent creation for a grounded,
unsatisfied user outcome. Before any mutation the host must establish:

1. A byte-bound task obligation authorizes the intended effect, such as
   ensuring a binding for exact physical `GR`. The section and unique
   inspected, addressable scalar channel are grounded under existing rules.
2. The verified snapshot shows no admissible reusable parent under the
   user's constraints. Missing inspection, competing sources or ambiguous
   scope do not prove a parent is needed. A user-requested new track is
   ordinary explicit authority, not implied authority.
3. The existing typed capability can create the smallest prerequisite
   with a fixed parent, kind, cardinality and permitted fields. No new
   section/source by default, no unrelated depth track, no substituted
   measurement or unrelated existing-object changes. An orphan track is
   not a successful end state.

Carry the derivation in the existing host-side work/operation contract and
reconciliation evidence: original obligation ID and scope, verified
snapshot/source identity, reason no parent qualified, exact authorized
operation kind/target/limited payload, and the child effect it serves. This
is bounded authorization of canonical operations, not a fabricated user
obligation or a model-supplied permit. Final proof is in F.

**GR example:** A bound section has one exact scalar `GR` and no eligible
normal track. Admit one normal track with one GR binding, not a depth track
or arbitrary scaffold. Existing
[`AddTrackAction` and `_lower_added_track`](../../src/wellplot/agent/code_mode/semantic_actions.py)
require a binding. Use that compound action rather than inventing an
empty-track action or bypassing its validator. Canonical execution verifies
track creation and binding creation as separate operations. The worker then
re-observes the result. If the same outcome explicitly requests fill to a
baseline on that curve, a second successful worker action can bind the
newly observed curve and use existing `AddFillAction`, subject to the same
authorization and verification. Defaults belong in the authorized creation
payload, not a separate unsolicited patch.

### No document is open

This is a bootstrap case, not evidence that a section lacks a track.
[`create_logfile_draft`](../../src/wellplot/mcp/service.py#L4773) can seed from
one shipped example or explicitly selected existing logfile, with allowed-root
and path checks. [`DirectNotebookSession.run`](../../src/wellplot/agent/direct_notebook.py#L434)
uses that service with an explicit output and seed, and writes the seed
before compilation (currently `overwrite=True`). The graph-backed MCP
transaction [loads a supplied logfile first](../../src/wellplot/mcp/agentic.py#L411).
Neither path proves safe implicit bootstrap inside a one-publication turn.
Do not call a public bootstrap mutator from the worker.

First implementation requires an open or explicitly supplied document.
Otherwise ask which plot to open or point to the existing explicit draft
workflow. A later gate may reuse canonical seed loading/normalization
privately, but requires host-confirmed create authority, an allowed
destination, an explicit or policy-approved seed, and source selection and
inspection independent of seed metadata. Prove no-clobber publication (an
absent revision hash is not a no-clobber condition), no seed write before
final commit, preservation against the approved seed, and no unrelated
seed content or invented sources. Do not change existing bootstrap behavior
in this revision.

**Trust is separate from defaults.** Use only the host-selected trusted
deployment and its approved catalog applicability, including the CAT-03
fixture path/content and physical channel checks. Related mnemonics and
compatible units do not imply equivalence. The asset-backed defaults helper
is not a scientific catalog or new authority; audit its allowed presentation
fields and provenance before wiring it more broadly. The dirty, untracked
`examples/families/` are not reviewed runtime inputs. No global CBL scale,
calibration, unit conversion or sentinel handling is implied.

## D. One ordered graph and one private draft

Replace fan-out in the existing graph at cutover. Do not merely serialize old
`Send` payloads: they already contain stale enriched context. Use one cursor
and a bounded queue in existing graph state. Bind one task, refresh context
against the latest verified draft, then run the action cycle for that task
inside the existing graph. Use a conditional edge back to the worker
observation step while the objective remains unmet and the budget permits.
The same task cursor owns the loop; a step counter is accounting, not a
second scheduler. Advance the cursor only after the host verifies the full
task objective.
Report and section tasks share the cursor; report-first must not override
explicit user ordering. Initially use serial execution for independent tasks
too; no DAG inference, dual scheduler or parallel optimization.

```text
one plan + authoritative request / source gates
  -> select next grounded task -> inspect latest verified private candidate
  -> derive next choices -> existing worker / bound typed action
  -> existing lowerer -> reconcile -> private apply -> verify step effect
  -> refresh -> same task if incomplete; next task only if objective verified
  -> blocked, exhausted or clarification: stop without publication
  -> verify final candidate against original turn -> canonical publication once
```

Split two kinds of custody: immutable original turn authority (original
document, byte obligations, external file/dependency revisions and release),
and per-step private snapshot (draft revision, source-bound handles and task
evidence). Rebuild document-derived projections and handles after each
verified state-changing step; reuse inspected source metadata only if
existing freshness and content checks allow. Never rebase external authority
onto a changed file.
Do not retain handles across snapshots. Retain one canonical graph entry per
turn; no graph re-entry per task, no durable graph checkpoint or graph
interrupt-based resume in the first implementation.

## E. Progress and final reports

Reuse the existing trace/callback and result projection; add a bounded
task-indexed status projection only where existing fields cannot distinguish
private verification from publication. Derive safe natural-language text
from typed outcomes, not raw tool exception text or another model call.
Notebook can display events as they arrive; MCP should expose progress when
the transport supports it and return the same ordered result otherwise. No
second progress service. Distinguish: `planned` (intent), `inspecting`,
`retrying` (bounded), `verified_in_draft`, `blocked`/ `needs_clarification`,
`not_attempted`, `not_published`, `no_change`, and `published`. A verified
step is progress within a task, not task completion. Only the
adapter can emit `published` after canonical persistence and reload checks.

Example private progress: "Found one GR curve and verified the revised scale
in the draft." Example final on success: "Saved the GR curve using the
default track width." Example when task two blocks: "The GR change was
verified in the draft but not saved. Which of the two resistivity curves
should I use? No changes were published." When post-replacement recovery
fails, report that the file state must be checked; do not say it is unchanged.
Render/preview is a separate outcome, not inferred from successful authoring.

## F. Transaction and publication contract

- **One turn, one private candidate.** Start from the authorized canonical
  document. The existing service performs one copy-and-validate mutation at a
  time; the executor does not undo an already applied prefix. Make each
  step's tentative in-memory service discardable and advance only verified
  copies. Keep earlier verified steps private until the whole turn succeeds.
  A later-task failure discards the whole private turn. Do not publish a
  partial success by default or implement interactive undo.
- **Final verification is mandatory.** Preserve one shared
  `verify_document_postconditions` authority. Final input is the original
  document, final candidate, independently bound whole-turn obligations,
  grounded cumulative change authority and host-derived expected semantic
  set. Do not blindly concatenate operation lists or trust intermediate
  success as final evidence: later effects may undo earlier work, collide in
  identity or change a binding's scope. Prove cumulative preservation and
  obligation composition mechanically before enabling dependent tasks. Refresh
  semantic evidence only through trusted resolver/reconciler checks; never
  edit it to fit the candidate. If exact final expected/observed evidence
  cannot be validated using the shared authority, stop the slice.
- **Account for implied operations explicitly.** Before executing, check the
  reconciler's action, parent, identity, fields and cardinality against the
  grounded per-step authorization, not just whether the plan is ready.
  Verify the step effects and retain their provenance for final
  `verify_document_postconditions`. The final candidate must contain the
  requested child in the authorized scope and no extra parent, orphan or
  unrelated change. Do not infer necessity retroactively, mint a fake
  request span, or treat the whole modified collection as a grant.
  [`verify_document_preservation`](../../src/wellplot/agent/code_mode/obligations.py#L2156)
  currently allows collection prefixes for creates/removes/moves. Its
  success alone is therefore not proof of narrow authorization. Require
  before/after tests for sibling mutations, duplicate or orphan parents and
  unrelated depth work, including injection into an otherwise valid private
  candidate. If the existing shared authorization/verification boundary
  cannot reject them, stop for review; do not add a parallel verifier.
- **Snapshot and publication.** Recheck original external revision tokens,
  content SHA constraints, release trust and existing dependency revisions at
  established gates, including immediately before publication. Optimistic
  revision checks are not file locks, a cryptographic content identity, or a
  general compare-and-swap. `_persist_validated_logfile_mapping` stages a
  same-directory file, flushes it, validates it, checks revisions, replaces
  the destination, reloads/validates, and attempts to restore original bytes
  if post-replace verification fails. Preserve recovery-failed distinction.
  No claim of ACID, crash-safe rollback, cross-file atomicity, concurrent
  writer isolation, or durable resumability.
- **Replay.** Exact same-source ensure/update can be a host-confirmed no-op
  when resulting state already matches; preserve deliberate repeat creates.
  There is no general exactly-once tool execution. On unknown publication
  outcome, reload and classify the actual file state before further work.
  Repeated moves/setters may only be no-ops if verified at the new revision.

## G. In-place changes and capability gap

| Existing files / functions | Proposed change and boundary |
|---|---|
| `planner.py: SemanticPlanner.plan, _attach_compiled_requirements`; `obligations.py: compile_request_contract` | Replace the provider-facing task inventory at cutover. Reuse canonical request facts and derive scoped contracts before dispatch; retain typed abstention and rejection distinctions. Extend compiler coverage only with reviewed causal fixtures. No translation to a second semantic engine. |
| `workflow.py: build_compile_graph, dispatch_workers, compile_worker_node, merge_node`; `state.py`; `facade.py` | Rework dispatch and final projection in place. Keep existing safety and semantic-publication preparation attached to refreshed step context. Use one task cursor, step/repair accounting, original/current snapshot and typed outcome evidence. No second graph or batch-vs-sequential runtime switch. |
| `enrichment.py`, `agent/inspection.py`, `worker_contracts.py`; `typed_section_worker.py: CanonicalSectionWorker.compile` and `canonical_workers.py: CanonicalReportWorker.compile` | Reuse inspection, contract builders, action verification and repair per step. Ground implied prerequisites in existing host contracts; build a refreshed next-choice projection only where needed. Lock the chosen action with the existing contract validation. No arbitrary worker tool harness. |
| `semantic_actions.py`, `semantic_section_compiler.py`, `authoring_defaults.py` | Reuse intent lowering and generic width; wire only approved omitted-field presentation defaults at one canonical merge/creation point if tests demonstrate the gap. Do not change numerical loaders, source-resolution or renderer logic. |
| `direct_notebook.py: _apply_result`; `mcp/agentic.py: _apply_session_result`; `session.py: _project_result` | Extract existing reconcile/private apply/verify orchestration into one shared internal boundary callable by the existing graph. This extraction replaces duplicated private apply ownership; it is not a service or new executor. Pass a host-produced verified candidate/authority result through existing facade/session contracts; adapters must not reapply it or accept arbitrary candidate documents. Publication stays behind final shared verification and the existing persistence service. Preserve compile-only consumers' no-publication contract; inventory all consumers before changing result types. |
| `authoring_reconciler.py`, `authoring_executor.py`, `authoring_service.py`, `model/intent.py`, `obligations.py` | No routine mechanics rewrite. Only if a scoped capability or cumulative authority cannot be expressed, return for review before expanding these contracts. Attestation hash/reachability updates follow approved production changes only. |

**Move GR to the first track is not track reorder.** The canonical
[`MoveRequest`](../../src/wellplot/authoring_service.py#L504) accepts section,
track or remark; `AuthoringService.move` does not reparent a binding. Do not
reuse the public MCP mutation endpoints or silently perform delete/recreate:
binding identity, source assignment, position, fill references and other
dependents can be lost. First inspect whether current intent and canonical
operations can demonstrate a same-section transfer preserving all of those
invariants. If not, the narrow proposal is one typed canonical binding
relocation capability end-to-end, in a separate approved slice, with strict
destination-kind/identity/ownership checks, explicit treatment of dependent
references and readback verification. Until that proof or approval, report
unsupported/incompatible and publish nothing; do not reinterpret the request.

## H. Preservation matrix

Historical acceptance is regression evidence, not scope to run those campaigns.
These are proposed provider-free gates; none were rerun for this design.

| Preserve | Baseline and required regression |
|---|---|
| Single canonical roles and reachability | D5 [single-engine inventory](D5_SINGLE_ENGINE_INVENTORY.md); run single-engine manifest and reachability gates, verify no duplicate scheduler/provider/lowerer or persistence path, preserve entry-point signatures or explicitly review contract changes. |
| Report, revision, CBL/raster, fill and declared order | D5 [provider-free parity result](D5_PROVIDER_FREE_PARITY_ACCEPTANCE_RESULT.md); protect title, GR-scale, ILD binding, GR fill, unrelated-state preservation, cross-track negative and all existing raster/sample-axis/annotation/ordering semantics using workflow, section-contract, canonical-authoring and executor regressions. Replace fan-out assertions with observed dependency order, not weaker result-count assertions. |
| Exact source/channel, ambiguity and requested values | A09 accepted attempt 007 and A10 [R3 provider-free qualification](../evaluations/agent-code-mode/A10-SEM-R3-qualification.md); retain `test_a09_source_inspection.py`, `test_authoring_context.py`, `test_a10_r3_scalar_intents.py`, `test_host_02_scalar_binding.py` and `test_section_work_contract.py`. Cover scalar/raster, duplicate identities in different sources, unavailable/uninspected sources, explicit scale/units, multi-section/multi-source and anonymous scope ambiguity. |
| Trusted catalog and strict publication | A09 CAT-02I/CAT-03 and parity/REPORT-01 in the [active baseline](../agent-code-mode-current-baseline.md); retain `test_semantic_catalog.py`, `test_direct_notebook_transaction.py`, `test_mcp_agentic_transaction.py`: exact GR/gAPI fixture scope, path/content drift, expected/evidence completeness, verifier-before-persistence, malformed contracts and unchanged bytes on rejection. |
| Defaults, omitted/clear, retries and status | Retain `test_authoring_defaults.py`, `test_authoring_intent.py`, `test_code_mode_planner.py`, `test_code_mode_semantic_section_compiler.py`, `test_agent_execution_trace.py`; test explicit-over-default and sparse preservation, only grounded repairs, cancellation, sanitized diagnostics and no false success. |
| Render, custody and stage distinctions | A09 attempt 007 proved real CBL and VDL rendering after YAML reload; preserve existing integration/regression coverage without rerunning the sealed attempt. Preserve R1-R5 artifacts and separation of advertised vs typed vs host outcomes; decoder enforcement remains unverified. |

## I. Provider-free acceptance

Inject synthetic planner and worker replies only at existing provider
boundaries. Inspect real private canonical effects and, for adapter scenarios,
temporary YAML bytes/reload and ordered trace events. No mocked successes for
reconciliation, verification or publication.

| Scenario | Required observation |
|---|---|
| Create GR, presentation unspecified | Unique inspected exact GR is bound; existing compatible placement or approved defaults selected and reported. No request for cosmetic details. |
| No suitable track | One authorized normal-track prerequisite and exact GR binding via the existing compound action. Verify separate canonical operation outcomes and one final publication. Reject injected sibling changes, orphan or duplicate prerequisites, a depth track and substituted channels before publication; with no lawful scope/source, no mutation. |
| One task, multiple successful actions | In one outcome, request GR with a fill to a specified baseline. After the canonical track+binding step, observe a new snapshot and ground the fill against the newly visible binding. Reject a stale or fabricated choice handle. Verify two successful worker actions, zero repairs, one task completion, one publication and exact final binding/fill. A failed second action discards both changes. |
| No open document | First cut: request an existing plot or explicit draft workflow; no filesystem creation. Later bootstrap gate: an approved seed and exact inspected source in private state, one no-clobber publication, zero writes on ambiguity, failure or competing destination creation. |
| Reuse/update existing GR | Equivalent ensure is a no-op and does not rewrite YAML; explicit patch updates the exact binding only; explicit duplicate request is not silently coalesced. |
| Later turn moves GR to first track | Reload the saved revision, resolve exact binding and actual first target; preserve identity, source, style and unrelated contents. Incompatible target or unresolved dependent references fail closed. Positive case is gated on the relocation proof in G. |
| Explicit settings vs defaults | User scale, units and color override defaults; explicit clear remains clear; updates to unrelated defaults are rejected. |
| Multiple ordered tasks | Task two observes task one's verified object under a new snapshot. Cover mixed report/section order, external source change between tasks, and a later operation that breaks an earlier obligation. |
| Recoverable failure | One recognized repair from a clean step checkpoint; prior verified draft steps remain private. A successful next action does not spend a correction. Enforce action, selection and repair ceilings separately; a second invalid proposal after the repair allowance, no progress, unknown failure and cancellation stop without publication. |
| Scientific ambiguity | Two compatible-looking sources/measurements and no selector produce a precise clarification with safe options; no guess, substitution or execution. |
| Partial task failure | Show an earlier task verified privately, later task blocked, subsequent task not attempted, original YAML unchanged; no claim of successful publication. |
| Notebook/MCP parity | Both use one graph, compare canonical final document/bytes and task status, verifier before persistence, same no-publication on trust/staleness/preservation failure, and honest publication-recovery failure. |

## J. Implementation sequence, gates and rollback

1. **Mechanical extraction first.** With the graph and wire unchanged, share
   the existing private apply orchestration under the two adapters. Gate on
   byte/stage parity, revision/source/trust and verifier-order regressions,
   no new public apply path and attestation. Rollback: revert this isolated
   extraction; no persisted schema change.
2. **Provider-free sequential boundary proof.** In the same graph use a
   bounded ordered cursor and inner action cycle; inject synthetic replies
   at the existing provider boundary. Show two successful actions in one
   task, stale handles rejected, separate action/repair accounting, task two
   observing a verified effect, and complete final whole-turn obligations
   and semantic evidence. Prove implicit prerequisite authorization rejects
   extraneous deltas. Inventory compile-only callers before
   moving apply ownership. This proof and the wire cutover are one activation
   gate; no alternate production entry point or settings toggle for the proof.
   If custody composition fails, revert the scheduler/ownership change
   together, retaining only an independently accepted extraction.
3. **Planner cutover and worker behavior.** Replace the old model-facing
   inventory in place, not alongside a fallback. Qualify defaults,
   clarification, bounded action selection and repair, and progress projection
   incrementally in the same path. Run H/I and provider-free prompt/schema/typed/host contract
   checks. Rollback: revert the coupled planner/contract changes to the last
   accepted checkpoint; no live prompt trial or corpus consumption.
4. **Relocation if needed, then adoption review.** Land the positive later-turn
   relocation test only after capability proof or separate narrow approval.
   No-document bootstrap remains a further gate, not part of initial
   adoption. Recheck full preservation, attestation/reachability and no automatic publication from
   trace status. Record a Knowledge Delta only after acceptance. Any live
   qualification needs separate authority and the existing safety gate.

**Alternatives rejected:** Prompt/schema tuning alone leaves fixed
snapshot fan-out and forces implementation bookkeeping back into the
planner. A free-form worker with public file-mutating tools creates a
competing authorization/publication path. Per-task publication offers earlier
visibility but changes rollback behavior and user-visible failure semantics.

**Review decisions and stop conditions:** The single-publish policy stands.
Qualify the proposed budgets against protected behavior and confirm the
approved presentation choices. Prove the existing shared boundary can
enforce exact prerequisite deltas, explicit in-turn supersession, and final
source/binding evidence across dependent tasks. Determine whether canonical
relocation needs a new capability; keep no-document bootstrap deferred
until its authority and no-clobber conditions are proved. Stop rather than
adding a second authority, duplicating a lowerer, weakening preservation, claiming unsupported
atomicity or scheduling work against a stale snapshot. Reverse the proposed
change if provider-free gates cannot hold; R1-R5 offer no reason to waive them.

**DRIFT_CHECK: PASS.** Design only. No changes to production, tests, prompts,
benchmark, baseline, catalogs, notebooks or family assets. No inference,
source inspection runtime, document mutation or campaign execution.

## PCA - Physical channel addressability and conflict resolution

**Status: proposed for one consolidated design review; no implementation or
inference authorized.** Objective: carry a scientist-selected physical sample
representation from inventory to both renderers using one canonical dataset,
binding and transaction. Keep Slice 4 accepted at `5958a49395b8`, retain
Slice 5 candidate `798238dd8e79` and its addressable-subset evidence, and keep
full CBL-CONSTRUCT unaccepted. C2 stays non-executing. Exit: Q-01 through Q-12
below, plus the independently tracked rendered-report metadata discrepancy.

### Evidence and current boundaries

- **ESTABLISHED:** installed and locked dlisio 1.0.4 separates logical files
  and can read a frame's structured array by CHANNEL fingerprint; names
  decorated for array field uniqueness are not stable application IDs.
  Use the pinned [frame implementation](https://github.com/equinor/dlisio/blob/v1.0.4/python/dlisio/dlis/frame.py#L1517)
  and [logical-file implementation](https://github.com/equinor/dlisio/blob/v1.0.4/python/dlisio/dlis/file.py).
  [xarray's indexing model](https://docs.xarray.dev/en/stable/user-guide/indexing.html)
  is a useful analogy for label selection and coordinate-aware arrays, not
  a reason to replace WellDataset or infer that labels identify DLIS objects.
- **EMPIRICALLY_SUPPORTED:** Main has TENS at origin 62, copies 0/1 in
  10B/60B (100815/16882 samples); Repeat has origin 61, copies 1/0 in
  10B/60B (2661/523 samples). Depth increments are 1/6 in, decreasing in
  Main and increasing in Repeat. Both frames are physically real. Smoothing
  explains most aligned differences, not exact equivalence or processing
  provenance. Neither frame is automatically preferred.
- **KEEP:** `logfile.load_datasets_for_logfile` keeps resolved source paths
  separate and assigns datasets by section. `io.dlis.load_dlis` reads logical
  file 0 and collapses same-mnemonic samples across frames; longest wins.
  The metadata child inspects all logical files and retains CHANNEL identity
  and frame ordinals, but flags duplicates as unaddressable by the reader.
  Its inventory is neither a frame graph nor proof that samples are available.
- **KEEP:** `ChannelContext`, `SnapshotSource`, `SemanticSourceBinding` and
  publication evidence already carry physical identity, digest/revision and
  snapshot custody. `agent/identity.py` allocates presentation IDs, not
  physical identities. Catalog recognition supplies suggestions, not authority.
- **ADAPT:** `WellDataset.channels/get_channel` are mnemonic-keyed;
  persisted curve/raster bindings have a channel string, and logfile
  assembly and both renderers look it up. Binding IDs scope presentations
  and fills/overlays; they cannot distinguish sample arrays. Stable MCP
  availability, aliases and dataset summaries also consume these names.
- **ADAPT:** the notebook projects clarification text and has a reusable
  session, but the direct path has no pending-construction owner that can
  restore request and source/document custody. Reuse result projection and
  the same canonical compile/apply transaction; do not treat conversation
  text or a retained prior plan as permission to publish.

### Decision: ADAPT the existing identity, inventory and lookup

Proposed schema (logical names, not a new endpoint or file format):

```text
PhysicalChannelRef = {source_id, address}
address =
  {format: las, curve_index}
  | {format: dlis, logical_file: {ordinal, header_id?},
     channel: {object_type, name, origin, copy_number},
     frame: {object_type, name, origin, copy_number}}
SourceRevision = {content_sha256, live_revision_token?}
ChannelSelector = {mnemonic}
                | {mnemonic, logical_file?, frame?}
                | {physical_ref, expected_source_revision?}
Resolution = {status, resolved_ref?, candidates[], reason?}
```

Use existing declared-source ownership to bind `source_id` to the section's
source; retain path/format in the source declaration, not the fingerprint.
An existing section-source link can carry the locator where there is no
declared durable source ID; no new global ID registry. Strict tagged
addresses reject incompatible qualifiers. A logical-file ordinal locates a
partition within qualified source bytes; a unique available file-header ID
corroborates it, not a substitute for source scope. Separate frame address
from CHANNEL object address, even when only one frame currently refers to
that CHANNEL. Treat index channel identity, direction, units and shape as
validated representation metadata. Do not interpret a display label,
sample count, or frame ordinal alone as physical identity.

Persist content digest as a freshness pin alongside, not inside, the
logical reference. Source-stat revision accelerates invalidation but does
not replace a digest pin. Byte-identical relocation requires authorized
source rebinding; changed bytes block exact materialization until explicit
revalidation. Never rely on equivalent-looking fingerprints after a change.
An LAS curve index is likewise meaningful only in its source and revision.

Inventory projects physical source -> logical file -> FRAME, CHANNEL and
membership edges. Key objects by physical object tuples within logical
scope, not Python object addresses. CHANNELs may have zero or multiple
memberships. Inventory remains bounded metadata only. Use declared frame
metadata when available; derive coverage or count lazily if the scientist
needs it, label provenance, and never present a declaration as sampled
fact. Unsupported but inspectable objects remain visible. Exact retrieval
opens the selected logical file and FRAME, validates its CHANNEL and
index membership, reads the frame array in strict mode, and selects exact
fingerprint fields. Use the same conversion, mask, index and raster
functions as the current reader. Do not invent a depth coordinate for
FRAMENO, unsupported time frames, malformed identities or absent samples.
Decode one selected frame on demand; dlisio can still decode all columns
of that frame, not every frame in the file.

One `WellDataset` owns the physical inventory and canonical sample getter.
Keep the existing mnemonic dictionary/view for compatible callers;
it is not the identity authority. Extend `get_channel` to take a resolved
reference and route both legacy and strict access through a shared
resolution contract. Keep synthetic/computed channels on their unique
dataset-local names. Cache normalized samples by qualified source,
revision and physical representation (and transform identity if applicable);
cache decoded frames per load/snapshot when useful and bounded. Reject
collisions and invalidate on revision changes; do not hold unmanaged open
DLIS handles. Matplotlib and Plotly consume the same resolved reference
from the render element; neither has independent selection rules.

### Resolution, persistence and compatibility

Within an authorized source and required representation kind, precedence is
exact reference -> explicit logical-file/frame qualifiers -> applicable
scientist-approved scoped criterion -> unique eligible representation ->
structured ambiguity. Exact/qualified selection never falls through to a
mnemonic or preference. Invalid shape/contradictory constraints yields
`INVALID_SELECTOR`, absent well-formed target `NOT_FOUND`, changed bytes
or snapshot `STALE`, unsupported selected representation `UNSUPPORTED`,
multiple eligible representations `AMBIGUOUS`, one selected `RESOLVED`.
Expose excluded candidates and reasons. A less suitable resolution or
coverage is not unavailability. Order candidates for display only; do not
use ordering, sample count, copy number, aliases or inferred equivalence
to select. Preference that leaves several eligible candidates does not
break a tie; absent preferred candidates require fallback only if the
scientist explicitly authorized fallback or independent uniqueness.

Extend existing scalar/raster spec and intent with optional exact
`physical_ref` and freshness pin. Keep `channel` mnemonic, binding ID,
section/track ownership and presentation unchanged. Lowering accepts only
inspected exact refs or host-resolved selectors; reconciliation and shared
postconditions compare the retained ref as well as destination. Use the
existing publication contract for source-byte recheck and reload proof.
An exact binding bypasses no validation and never reads the legacy winner.

- Existing unversioned/legacy saved documents and current string-based
  consumer API retain old read semantics, including old first-logical-file
  and longest-match behavior where historically applied. Expose
  `LEGACY_MNEMONIC_COLLISION` plus selected and candidate identities via
  inspection/render diagnostics. No automatic YAML rewrites. An explicit
  migration previews the legacy physical winner and alternatives, then
  writes the chosen ref through the same authoring service. If the legacy
  winner is not reconstructible, report it rather than guess.
- New authoring/admission, including additions to legacy documents, always
  uses strict resolution, never the compatibility view. New exact refs
  persist even for uniquely resolved source-backed bindings. For newly
  authored documents lacking refs, use a versioned strict document marker
  in the existing version/metadata mechanism so missing refs cannot
  accidentally inherit the old heuristic; settle the marker and parser
  compatibility before PCA-03. Existing unrelated legacy bindings remain
  unchanged. Direct new API selection uses the selector form; document
  versions cannot grant untrusted inputs authority to downgrade strict
  authoring. No widening of legacy matching to new logical files.

Examples: unique LAS GR -> inspected curve index 7; unique DLIS CBL ->
its one scoped CHANNEL/FRAME pair. The same fingerprint in logical files
0 and 1 remains two candidates; explicit logical file 1 narrows the search.
Unqualified TENS in Main is ambiguous; Main/60B resolves origin 62 copy 1,
while Repeat/60B resolves origin 61 copy 0. Two CBL bindings share one exact
ref but distinct presentation IDs; Main/10B and Main/60B TENS bindings can
share the literal mnemonic and track while carrying distinct refs. Reload
uses the persisted address and source pin, not the display label or frame
with the most samples. A missing or changed pinned source makes reload
verification fail closed.

### Clarification and manual selection

Use the current safe inspection/availability surface (MCP service and stable
projection, notebook, Python API and CLI). Return a grouped selection
result with opaque snapshot-bound candidate handles and exact refs for
precise API/CLI use. Display file > logical file > frame > channel with
searchable mnemonic, long name, units, direction, increment, count and
coverage when established. Shared memberships may appear in multiple
frame lists but retain the same CHANNEL object identity. Reuse the existing
notebook/MCP outputs; no stand-alone explorer. Do not treat a vendor long
name as instructions.

State transition: **compile/inspect -> needs selection (no publication) ->
validate selection and freshness -> canonical recompile/admit -> private
execute/verify -> publish once**. If stale, expire candidate handles, retain
the request text and re-inspect; require new confirmation if the choice is
no longer bound to identical source/document revisions. Existing session
owns a bounded pending turn: original request and digest, established
requirements, resolved and outstanding slots, candidate identities,
source/document pins, and scientist-approved decisions. An opaque request
token can reference that session-owned record for interfaces that span calls;
disconnection/expiry is non-executing. The record is not a runnable plan,
credential, or independent conversation store. Deduplicate submissions,
consume the successful request once, and clear it on cancel. No automatic
restart of a changed document or partial publish to save work.

For ambiguous CBL ask once about both scoped TENS targets. "Use 60B for
both passes" is resolved against each inspected inventory, not against
copy number. "Higher resolution" requires uniquely verified increments,
and "plot both" must authorize two distinct binding targets before mutation.
Interpret free-form language into selectors or issued handles only; host
matches them to the pending slots. Typed manual/API selection is sufficient
for first qualification and needs no model. Reuse for one binding or this
request first; document-scoped preferences require explicit authority and
an existing config owner, with precedence below explicit choices and every
rule re-evaluated per source. Defer global preferences; no new preference
service. Resume with original request plus selection decisions, not a
concatenated prompt or a reused stale worker result.

### Bounded slices and proposed file boundaries

All paths below refer to existing modules under `src/wellplot/` unless
noted. No new production engine, authoring graph or renderer subsystem.

| Slice and dependency | Proposed production changes | Provider-free gate and test reuse |
|---|---|---|
| PCA-01 inventory/identity, first | `model/channels.py`, `io/dlis.py`, `agent/code_mode/source_inspection_child.py`, `source_loader.py`, `enrichment.py`: typed address and bounded inventory; share adapter projection and keep existing custody. | Q-01/Q-11: existing multi-logical-file fixture in `tests/fixtures/a09_d2_metadata`, DLIS reader tests, and a fixture proving shared membership. Compare metadata against direct dlisio; prove inspection does not call sample decoding. |
| PCA-02 resolution/retrieval, after 01 | `model/dataset.py`, `io/dlis.py`, `api/dataset.py`: one resolver/lookup and lazy frame retrieval; strengthen relevant source/cache binding in `logfile.py`. | Q-02/Q-03/Q-04: `test_io_dlis.py`, A09 inspection regressions, all four real TENS arrays with index/value digests, masks, direction and coverage, wrong frame/fingerprint, foreign source, unsupported representation and stale revision. |
| PCA-03 persistence/render, after 02 | `model/authoring.py`, `model/intent.py`, `model/document.py`, `authoring.py`, `logfile_schema.py`, `logfile.py`, `capabilities/bindings.py`, `authoring_reconciler.py` and existing shared publication verification in `semantic_catalog.py`: carry/select/check ref. `renderers/{matplotlib,plotly}.py`: forward shared resolved lookup, including secondary curves in fills. Touch `authoring_executor.py` only if its existing projection drops the ref. | Q-05/Q-06/Q-07/Q-10: template/serialization, authoring and renderer tests; compare actual plotted arrays, not screenshots only. Both TENS refs in one track, two CBL presentations of one ref, reload, legacy winner/diagnostic and explicit migration. Preserve LAS and raster regressions. |
| PCA-04 manual/conversational, after 02/03 | `mcp/{service,stable}.py`, `cli.py`, `agent/{results,session,notebook,direct_notebook}.py`, `agent/code_mode/{enrichment,workflow,worker_contracts,section_semantics}.py`: expose existing selection, report ambiguity, re-admit with approved selections. Adapt planner wire only if unresolved intent cannot otherwise carry a selector; no grammar expansion. | Q-04/Q-08/Q-09: notebook transaction and MCP wire regressions, grouped picks and resume, source/doc changes, bad handles, cancel/duplicate submit, zero partial publication. |
| PCA-05 scoped reuse, after 04 | Existing request/session owner first; reuse `project_config.py` or existing document configuration only if review confirms an appropriate document preference owner. | Re-evaluate rules per source; test ties, absent preferred representation, explicit override and no carryover outside scope. Global preference deferred. |
| PCA-06 CBL acceptance, after 04 and Q-10; 05 not required | Existing `scripts/verify_cbl_packet.py` and `tests/test_cbl_notebook_construction.py`; no benchmark-specific production changes. Update production manifest as canonical components change. | Q-12: explicit fixture-approved 60B for both passes; original request waits then resumes; overlay both refs separately. Complete 20 bindings and CBL-01-09; separately verify report metadata in the rendered artifact, not only saved slots. |

**Risks and rejected alternatives:** mnemonic suffixes are not identities;
reader-only change would silently redirect old documents; renderer-specific
filters would split behavior; eager materialization risks time/memory;
frame-level caches without revision keys risk stale arrays. No replacement
dataset package, duplicate resolver, new workflow, benchmark logic,
speculative preference subsystem, DLIS preprocessing or new live replay.
The proposed transition is reversible because old documents are not
rewritten. Stop and reopen the design if exact references cannot be carried
through the existing publication check, original reader behavior cannot
be pinned for legacy documents, or either renderer would require a private
resolver. Review identity/schema, ambiguity/compatibility and session
resumption together before PCA-01 implementation. No changes to accepted
LAS evidence, historical CBL negatives, dependency edges or C2.

**DRIFT_CHECK: PASS.** Design-only extension of the existing architecture.
