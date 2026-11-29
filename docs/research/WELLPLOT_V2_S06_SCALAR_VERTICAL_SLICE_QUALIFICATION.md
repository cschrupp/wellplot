# WellPlot V2 S06 Scalar Vertical-Slice Qualification

**Status:** Provider-free implementation candidate; independent integrated review pending.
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
