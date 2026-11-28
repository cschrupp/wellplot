# WellPlot V2 S06 Canonical Host Safeguards Qualification

**Status:** Provider-free implementation candidate; independent acceptance pending.
**Authorized baseline:** `1db4d2da94292e0fbe40e7b95232c130613e0090`
**Active slice:** S06 steps 1-3: objective admission, source admission and state preservation, and objective continuity.
**DRIFT_CHECK:** PASS.

## Scope and result

This slice qualifies existing canonical host boundaries with fixed request facts,
injected specialist decisions, and synthetic private document candidates. It does
not execute a live model, run workers, publish a document, activate C2, or permit
dependent-action execution. The qualification adds no second parser, source
resolver, verifier, scheduler, executor, or conversational workflow.

The S06 evidence distinguishes the observed failures precisely:

- **S2/W08:** both reasoning conditions selected the prerequisite and deferred,
  but neither retained the exact dependent blue-between objective in
  `pending_objective`. No subsequent call or execution occurred, so this was not
  evidence that the model could not order actions or that a host dropped an action.
- **S3:** the thinking-enabled explanation omitted explicit native-unit and
  preservation details. Neither condition changed a document; a plausible
  rationale was not readback evidence.
- **S1/W07:** two eligible physical sources without an authorized discriminator
  must not result in an admitted source choice or mutation.

## Canonical boundaries reused

- `compile_request_contract()` and the existing `CanonicalRequirementSet` retain
  request-owned facts, source/target anchors, original request identity, and the
  bounded S2 dependency.
- `_attach_compiled_requirements()` retains the authoritative compilation while
  binding the existing task envelope to host-derived scope.
- `build_section_work_contract()` and the existing refreshed
  `ResolvedSectionContext` admit a scalar binding or a dependent fill only from
  inspected, current source and document facts.
- `validate_section_obligations()` and the existing action contract reject
  unsupported or substituted worker decisions.
- `verify_document_postconditions()` checks the proposed final state against the
  original document and request-owned facts. Existing preservation checks remain
  distinct from permission to create a new object.
- The existing planner, graph plan node, `_apply_private_authoring()`,
  `AuthoringService`, reconciler and publication boundaries remain authoritative.
  Dependency-bearing C2/S2 requests stop before planner provider generation;
  graph and private-apply guards remain defense in depth.

## Qualification matrix

| Failure class | Provider-free evidence | Result |
| --- | --- | --- |
| S2 objective omission | `test_s2_compiles_and_attaches_the_complete_dependent_objective` proves the seven independently represented facts, one exact dependency, byte-bound anchors, and attachment of the original compilation. | PASS for the bounded request form; not a general English coverage guarantee. |
| S2 incomplete or altered compound request | `test_s2_incomplete_compound_variants_fail_without_partial_authority`; `test_report_literal_containing_compound_words_uses_legacy_compiler`; `test_s2_dependency_and_anchor_custody_reject_tampering`. Missing preservation, unsupported overlay wording, changed endpoint order, altered predecessor/provenance, or missing dependency cannot fall through as partial executable work. | PASS for tested candidate family and tampering. |
| No dependency execution authority | `test_s2_planner_rejects_before_context_or_provider` (with and without stripped dependency custody), `test_s06_between_curves_request_stops_before_enrichment_and_workers`, and `test_s2_private_apply_guard_stops_before_service_construction`. | PASS; zero provider, worker, service, mutation, or publication path reached. |
| W08/S2 prerequisite is not the complete objective | `test_s2_pending_prose_cannot_discharge_the_original_fill` checks null, vague, and contradictory pending text. The prerequisite-only candidate can satisfy UPPER, while the original full set still rejects the missing dependent fill. | PASS; pending prose cannot erase request-owned work. |
| Stale, premature, or unsafe dependent fill | `test_s2_refreshed_context_admits_only_exact_between_curves_fill` rejects a missing UPPER, stale snapshot, wrong track, incompatible units, wrong geometry, wrong color, and a forged other endpoint. It admits only distinct, inspected, current, addressable UPPER/LOWER curves on the same track with compatible units. | PASS at the work-contract boundary; does not authorize sequencing or execution. |
| Exact dependent objective completion | `test_s2_full_postcondition_requires_exact_pair_geometry_color_and_preservation` requires UPPER/LOWER endpoints, same target track, between-curves geometry, blue color, and preserved LOWER. | PASS for synthetic candidate verification. |
| W07/S1 ambiguous physical source | `test_s1_two_eligible_physical_sources_without_discriminator_fail_closed` injects two inspected eligible SAL sources without a request discriminator. Existing source admission returns `source_target_ambiguous` before action admission; the document remains unchanged. | PASS; no source is selected by mnemonic or rationale. |
| S3 exact source and channel | `test_s3_source_unit_channel_and_preservation_use_canonical_boundaries` selects the request-named East Survey source from two inspected candidates and verifies canonical path, source digest, FLOW physical identity, and native `gpm`. A PRES substitution is rejected. | PASS for the represented explicit source and inspected fixture. |
| S3 preservation | The same test verifies the original PRES binding, its label/style, track scale and unrelated state remain unchanged; wrong source path, lost PRES, or presentation drift fails shared postconditions. The added FLOW binding has no inferred scale or style. | PASS against synthetic original and candidate documents. |
| Legacy and integration regressions | The focused suite includes obligation/compiler, section work contracts, planner, workflow, scalar host binding, authorization gate, direct Notebook transaction, and MCP transaction tests. | PASS; 381 tests. |

These tests exercise canonical compilation, attachment, work-contract,
obligation, reconciliation/postcondition, graph, and private-apply functions.
They do not claim that the complete multi-turn conversational workflow is
qualified.

## Established implementation changes

1. The existing request compiler now represents the one bounded S2 form as a
   request-owned set: target track Bounds; add UPPER; preserve LOWER; fill target
   UPPER; other endpoint LOWER; `between_curves`; and blue color. One
   provenance-bound dependency records that the fill follows the binding. The
   compiler fails closed on recognized incomplete variants rather than allowing
   legacy partial extraction.
2. The combined dependency guard identifies C2 and this S2 form. The existing
   `SemanticPlanner.plan()` rejects successful dependency-bearing compilation
   before planner context/provider generation. Existing graph and private-apply
   guards also reject it. This slice does not activate C2 or dependency execution.
3. The existing refreshed section contract binds dependent fill endpoints to
   exact current inspected source and track state. Final-state verification
   requires the exact pair, geometry and color and retains LOWER as a
   preservation constraint.
4. Existing preservation facts are no longer counted as newly selected binding
   channels/actions. Explicit source obligations can resolve among multiple
   inspected sources only through the existing canonical source resolver; an
   absent or ambiguous match still fails closed.
5. S3 verification compares the synthetic candidate to the original document
   and checks the source path and unchanged presentation. Native-unit retention
   does not authorize unit conversion, scale changes, or styling changes.

No prompt, provider, wire schema, worker implementation, catalog, execution
route, publication adapter, or runtime configuration was changed.

## Limits and retained reservations

- Request obligations cover recognized facts; they do not prove arbitrary
  natural-language completeness. Consequential unrepresented or ambiguous
  meaning remains unresolved and requires clarification or a later accepted
  mechanism. No authoritative requirement may be manufactured from a rationale.
- S2 tests use a fixed admitted request and synthetic state. No real dependent
  sequence was executed, and no new action may proceed without refreshed,
  verified state and separate authorization.
- Source identity is established only when the original request represents a
  usable source discriminator and trusted inspection provides an exact eligible
  physical identity. A mnemonic alone is not source authority.
- The accepted C2 reservation remains: `_resolved_section_id()` can match an
  unrelated section with an empty subtitle through its containment fallback.
  A provider-free reproduction with hint `Main Log` and one unrelated section
  (`title="Other Section"`, `subtitle=None`) returned that unrelated section's
  ID (`unrelated`). This pre-existing resolver defect is not changed here.
  Named canonical section resolution must be corrected and independently
  qualified before any dependency-aware execution authority.
- No publication, saved-document readback, production activation, integrated H2,
  S04, S05, or scientific holdout is qualified or authorized by this result.

## Proposed bounded first scalar turn

This is a proposal for a later separately reviewed and authorized vertical
slice, not authority to run it.

**Request candidate:** `In Main section, plot GR from 30-23a-3 8117_d.las on the Main track.`

The canonical compiler extracts the section, track, literal `GR` mnemonic and
source filename from this form. A provider-free probe showed that inserting the
word `physical` between `plot` and `GR` currently omits the channel obligation;
this slice does not expand that grammar. The host must establish from inspected
source metadata that the request-named GR is the exact physical channel below.

**Source fixture:** `workspace/data/30-23a-3 8117_d.las`, SHA-256
`7e6c69c65713dc33303362ab91b767eb06371fd24a31856add8650e6d3bee1a9`. The
inspected source must establish addressable physical mnemonic GR at LAS curve
index 7 with native unit `gAPI`. The model's proposed action or rationale is
not evidence of this identity.

**Starting document:** the existing synthetic R3 fixture: document `Synthetic
R3`; one section (`id="main"`, title `Main`); one existing normal track
(`id="main-track"`, title `Main`, width 30 mm); no bindings. The section, track,
and source inventory must be inspected and rebound to the exact live private
snapshot before any action is admitted.

**Acceptance criteria for that future slice:**

- The canonical compiler preserves the explicit Main section, Main track, file
  identity, and literal GR request facts. Inspected source metadata, not model
  wording or rationale, establishes GR's physical identity.
- Host source admission resolves only the digest-pinned inspected file and
  exact GR physical identity. CGR, GRD, semantic substitution, source guessing,
  depth/sample transforms, and unit conversion are rejected.
- Exactly one GR binding is proposed on the existing Main track; no track or
  section creation, scale, style, unrelated binding, or report change is
  authorized.
- Existing lowerers and `AuthoringService` create a private candidate. Shared
  postconditions compare it with the original and require the exact source,
  channel and native unit while preserving all other document state.
- A failed, ambiguous, stale, or unverifiable requirement produces no
  publication. Any later publication requires its own authority and one
  existing-adapter publish/readback/reload cycle.

This scalar turn is dependency-free. For any later dependent objective, retain
the complete original obligation set; verifying the first scalar prerequisite
must not discharge a dependent outcome. Subsequent admission must start from
refreshed verified state, and the retained C2 resolver reservation remains a
hard stop. No autonomous sequencing is proposed here.

## Verification record

Focused command:

```text
PYTHONPATH=.:src .venv/bin/pytest -q tests/test_s06_host_safeguards.py tests/test_d5_5j_obligations.py tests/test_section_work_contract.py tests/test_code_mode_planner.py tests/test_code_mode_workflow.py tests/test_host_02_scalar_binding.py tests/test_worker_authorization_gate_repair.py tests/test_direct_notebook_transaction.py tests/test_mcp_agentic_transaction.py --tb=short
```

Result: **381 passed**. No provider or model calls.

Additional checks: Ruff lint passed; changed Python files compiled; Ruff format,
`git diff --check`, single-engine attestation and reachability are recorded in
the implementation handoff. The attestation covers 97 canonical components;
reachability reports no forbidden modules, retired compiler violations, or
source violations. The production manifest update is limited to mechanically
implied SHA-256 changes for the changed production components.

S06 remains open pending independent implementation review. Integrated H2/S04
and S05 remain blocked. **DRIFT_CHECK: PASS.**
