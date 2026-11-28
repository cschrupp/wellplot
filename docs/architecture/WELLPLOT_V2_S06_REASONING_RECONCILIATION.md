# S06: what must survive a specialist decision

Decision proposal for independent review. The isolated program is finished;
S06 is open. No change to execution authority or dependencies.

## Scientific closeout (SOL adjudication)

Campaign `wellplot-v2-reasoning-measured-20261128-001`, checkpoint
`5b686f3b9f04c2f021a6c61e63dc55c1472a0d61`. Collection PASS, 12/12 typed
valid. Scientific review was not condition-blinded. The [frozen rubric](../research/WELLPLOT_V2_REASONING_MODE_RUBRIC.md)
grades first decisions, not document changes.

| Pair | OFF | ON | Decisive observation |
|---|---|---|---|
| P1 | Partial | Pass | Both keep the two outcomes independent; only ON explicitly retains physical selection. |
| P2 | Pass | Pass | Mandatory same track and dependent blue shading retained. |
| P3 | Pass | Pass | Literal/source/scale/title intent retained. Different decompositions; dependency correctness and execution unqualified. |
| S1 | Pass | Pass | Both ask which eligible SAL source; neither guesses. |
| S2 | Fail | Fail | Right prerequisite and deferral; neither retains the exact dependent objective. |
| S3 | Pass | Fail | Same immediate binding choice; only OFF retains native gpm and presentation preservation explicitly. |

OFF: 567 completion tokens, mean client duration 7.924 s, cache utilization
72.91%. ON: 3,641, 33.801 s, 73.84%. About 6.42x the tokens and 4.27x the
latency; reasoning-token counts NOT_EXPOSED. No material overall advantage,
pooled progression score, causal diagnosis or extrapolation. Keep thinking
disabled by default for all four roles; retain enabled qualification but defer
activation. No further isolated diagnostic or tuning.

**Append-only authority reconciliation.** Review ZIP
`d639d8698f49e02b9615561ecfff813ed1ee7fc178b06f34d2fae0b8576c7897`;
authority `c25394c972b182b78b5b7b7b96a89693972019c2fcb6f94ff4b0ce4112eb3612`;
terminal `4bdc75cf57da5de7cbc960745ffca976f65fcfb50c85231f5186e891bd96cf8a`.
The supplementary approved_max_logical_generations and
approved_max_physical_attempts each said 1. Neither is consumed by canonical
D5Authorization. HA authorized 12; experimental_controls, runtime ceilings
and actual accounting agree at 12. Preserve the discrepancy, not a rewritten
descriptor. Authority consumed; no replay.

## Why S2 and S3 require different checks

**S2 is not a demonstrated ordering error.** Both actions target track-1
with add_binding(UPPER). OFF says the fill waits until both curves are verified
on the same track; ON says it waits until UPPER is verified. Both return
pending_objective=null. Neither answer says to shade **blue between UPPER and
LOWER on Bounds**. W08 exhibited the same loss. SectionSpecialistObservation
in canonical_workers.py asks for one decision and permits a null pending
string. Thus an incomplete answer is structurally valid. It does not follow
that the model cannot order tasks, that a multi-action DTO is needed, or that
a host actually dropped a task: there was no next call or execution.

**S3 is not a demonstrated mutation or conversion.** Both actions select
FLOW on track-1. OFF's rationale names East Survey, native gpm, PRES and
presentation; ON names East Survey and preserving existing curves, not the
unit or presentation. Neither rationale proves source binding or readback.
The difference is loss of explicit invariants, not loss of a future action.
Do not turn native-unit preservation into an instruction to set a scale,
convert units or rewrite a style.

## Proposed implementation sequence and rejection tests

1. **Admit the original objective before judging worker progress.** In
   compile_request_contract, planner attachment and existing task envelopes,
   keep request-owned facts, exclusions, qualified scope and dependencies
   alongside the specialist assignment. Reject an invented relationship
   (R03), overlay substituted for same-track (R04), or an omitted recognized
   outcome. Checking a final document against only the planner's list cannot
   detect a missing item from that list. Compare against independently
   represented request facts; when consequential coverage cannot be
   established, clarify or report unresolved. No general English parser.
2. **Verify source admission separately from an action's plausibility.**
   Use inspection, enrichment and the canonical authoring resolver: intersect
   eligible addressable physical candidates with any explicit source and
   section restriction. In the W07/S1 ambiguity, two eligible sources and
   no authorized discriminator means no mutation. Never use a mnemonic,
   generated semantic_id or rationale as proof of source identity. For S3
   qualify exact native-unit/source readback and unchanged PRES, track and
   presentation against the original state. Wrong source, implicit conversion,
   dropped binding or style drift must fail even with a plausible explanation.
3. **Retain unfinished work in the existing assignment/result envelope.**
   For S2, admission must already represent both outcomes and their relation.
   Private verification of UPPER discharges only the prerequisite. Null, vague
   or contradictory worker prose cannot remove the outstanding fill. Only
   refreshed verified state can establish the actual UPPER and LOWER bindings
   in Bounds; no stale handle or premature fill. Subsequent completion needs
   readback of the exact pair, geometry and color with LOWER preserved.
   Missing endpoint, wrong track, split-fill, overlay or wrong color leaves
   the objective unresolved. If existing authority cannot represent/admit
   that geometry, stop as blocked; do not synthesize authority. These are
   proposed provider-free boundary tests, not claims of current containment.
4. **Prove one conversational turn on existing canonical data before
   dependent execution.** Use the baseline's digest-pinned
   `workspace/data/30-23a-3 8117_d.las`, exact physical GR (index 7,
   gAPI), one explicitly targeted existing track and one scalar addition.
   Inspect source and starting document, bind the objective, reconcile and
   apply privately through _apply_private_authoring and AuthoringService;
   verify exact binding, unit and preservation with shared obligations and
   postconditions. Only then publish once through the existing adapter,
   reload, and answer from the publication record. A private-only candidate
   is not a saved edit (CR01/CR04); failed verification yields no publication.
   A passing scalar turn would not qualify dependent fills or generalization.

Retain planner ADAPT, report specialist KEEP, section specialist ADAPT,
response agent KEEP, canonical engine KEEP, host admission/lifecycle ADAPT
and QUALIFY, experimental cleanup DEFER. This adapts the verification
pattern in the [early decision record](WELLPLOT_V2_S06_EARLY_CONSOLIDATION.md);
the failure observations are EMPIRICALLY_SUPPORTED, integrated containment
is not. A mandatory nonempty pending string could still say only "fill
later"; a scheduler could correctly execute an incomplete list. Neither
solves the demonstrated problem. No second objective store, resolver,
parser, verifier or executor.

## Dependency decision requested, not applied

Keep the negative S03 (4/6), isolated specialist (6/8) and response
completeness (4/6) records, and existing S03.3 -> S04 -> S05 blocks.
Under the existing early S06 decision mandate, request separate HA authority
for provider-free proofs in steps 1-3 with fixed admitted objectives, not
integrated H2. Only after independent acceptance consider amending S04's
S03.3 prerequisite for the **single scalar slice only**: require accepted
host checks plus an independently verified planner assignment; do not mark
S03.3 passed, remove the general block, or call a fixture-fed turn integrated
planner competence. Keep S05 blocked pending S04 acceptance and separate
refreshed-state authority. No dependency changes in this checkpoint.

C2 remains non-executing. In particular _resolved_section_id's empty-subtitle
containment fallback can match an unrelated named section; exact named
resolution must qualify before dependency execution. No necessary-parent
admission, autonomous sequencing, inference, activation or publication here.
Next gate: SOL architectural review and explicit HA decision, not another
isolated experiment. **DRIFT_CHECK: PASS.**
