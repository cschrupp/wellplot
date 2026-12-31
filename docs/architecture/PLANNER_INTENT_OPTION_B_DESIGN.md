# Planner Intent Simplification: Option B

**Status:** Design proposal for independent scientific and engineering review.
No production implementation or live qualification is authorized by this
document. The eleven case expectations below are proposed review oracles, not
independently reviewed or approved scientific ground truth.

**Decision basis:** Human Authority selected Option B for bounded design.
Keep one canonical semantic engine and authoring transaction. The active issue
`well_log_os-bdn.7.5` remains open; `.7.4` remains separate and deferred.
Historical campaigns, smokes, their dispositions and current uncommitted work
are unchanged.

**DRIFT_CHECK: PASS.** Objective: simplify the planner boundary without
weakening physical identity, request ownership, preservation or atomic
publication. This document and read-only compiler probes are within the
design scope. There is no parallel workflow, new semantic verifier, live
provider call or implementation in this increment.

**Later implementation candidate:** The subsequent user instruction authorized
a bounded provider-free single-new-section projection. That candidate is
uncommitted and pending review; it does not change this document's earlier
design-only status or turn the case worksheets into reviewed oracles. The
projection converts to the existing canonical `SectionTask`; the existing
enricher provides source metadata before representation-specific capability
additions. The old single-new-section operation form is rejected for this
vertical. Mixed report/new-section and multiple-section work are not migrated.

The candidate checks represented requirements, but it does not independently
discover an omitted curve that the request compiler also failed to extract. A
provider-free regression deliberately documents that an incomplete result can
still publish in that case. This is a substantive limitation, not `.7.5`
closure or general natural-language completeness. Scientific review of the
worksheet and the applicable assurance policy remain pending.

## Decision and evidence

**Proposal: ADAPTED.** Project a concise scientific-intent representation
from the planner into the *existing* canonical plan and obligation models.
Use the original scientist request, independently compiled request facts and
host-bound context throughout. Derive bookkeeping and eligible capabilities
on the host where they are unambiguous. Do not claim that a well-formed model
response or an empty list proves complete interpretation.

The analogous pattern is established, not the WellPlot-specific solution:
[Vega-Lite](https://vega.github.io/vega-lite/) compiles a declarative
visualization specification and supplies defaults;
[PostgreSQL](https://www.postgresql.org/docs/17/parser-stage.html) separates
syntax from semantic binding; and
[NL4DV](https://arxiv.org/abs/2008.10723) separates inferred attributes,
analytical tasks and visualization recommendations. None establishes that
arbitrary natural-language intent is complete, or solves WellPlot's physical
identity and snapshot requirements.

The prior independent-review package is
`/tmp/wellplot-ir-iztC4Y15.zip`, SHA-256
`60629d39511f13e84a39c512c8875def4b0405cf9ec046f97857b5618a1412c9`.
Its eleven illustrative requests are reproduced below for durable review;
the package's `illustration.schema.json` is *not* an accepted schema or an
equivalence claim. The reviewed `ad192` interaction establishes a mismatch
between the transmitted schema and local Pydantic validation, followed by
an unsupported raster assertion. It does not establish a provider failure
or general model incapability.

## Operational completeness

Assess these dimensions separately; none is a substitute for another:

1. **Structural validity:** the response conforms to the advertised wire
   schema and local typed structural rules. This says nothing about intent.
2. **Scientific correctness:** every admitted action, source representation,
   unit, physical reference and result satisfies applicable scientific and
   canonical constraints. A valid but wrong unit fails here.
3. **Requested-objective completeness:** every mandatory objective in the
   independently established set is satisfied in the intended scope with
   the required cardinality, relationships, values and conditions, and no
   prohibited action occurs. This is a *bounded* statement about that set,
   not an assertion that an arbitrary request has been fully understood.
4. **Acceptable interpretation:** where the request leaves a scientifically
   consequential choice open, the chosen interpretation is admissible under
   the request, inspected source and applicable policies, or clarification
   is obtained. A reasonable reversible interpretation need not match one
   arbitrary experimental numeric oracle.
5. **Delegated presentation:** unspecified presentation may be chosen by the
   specialist from scientifically admissible options after inspection. A
   channel-selection requirement is not automatically a raster, exact layout,
   or permission for unrelated content.

For a bounded case, let `M` be a scientist-reviewed set of required
objectives, `F` forbidden changes, and `C` conditional obligations, each tied
to the appropriate section, target, occurrence and source context. A candidate
is complete for that case only if the canonical transaction satisfies every
applicable `M` and `C`, violates no `F`, and passes context/freshness and
scientific validation. Different admissible presentations may satisfy the
same objective. Exact saved-byte comparison is appropriate for rejected
mutations, not a universal definition of scientific equivalence.

In production the host knows only the facts it has independently established,
plus any model-proposed interpretations whose origin must remain labeled.
An exact quote is evidence of provenance, not proof of entailment or of all
omissions. `EXTRACTION_COMPLETE` currently reports coverage of supported
anchors, not complete coverage of arbitrary scientist intent. It must not be
promoted into an independent completeness certificate. An empty objective
inventory is a model assertion, not an authorization to discard requirements.

**Unresolved assurance decision:** If independently established facts do not
cover a free-form request, neither the compiler nor the same model's list can
prove that nothing was missed. For the known `.7.5` case, silent publication
based solely on an empty list remains unacceptable. A future product decision
must determine when a scientist should inspect and confirm a proposed
interpretation, or when a bounded risk-appropriate interpretation may proceed
with an explicit limitation. The existing notebook clarification machinery
currently resumes physical selections; general intent-confirmation resumption
has not been demonstrated. Extending it would need its own scoped design and
tests, not a new conversation engine. No blanket per-edit confirmation policy
or automatic approval is decided here.

## Eleven-case review worksheet

These are the previous review's illustrative starting population, not frozen
scientific cases or an independently reviewed benchmark. Preconditions make
the oracles meaningful; they are not claims about all possible documents.
Each row needs independent scientist review before being used as a normative
acceptance oracle. `I` below means inspect and resolve the selected source and
exact physical representation; missing, unsupported, incomplete, ambiguous,
foreign or stale source evidence must not be silently replaced by a mnemonic
winner. `P` means preserve unrelated content according to the existing
canonical transaction, not private byte-equivalence rules for successful edits.

| # | Request and context assumption | Proposed mandatory objectives | Acceptable / conditional | Unacceptable omission or change |
| --- | --- | --- | --- | --- |
| 1 | `Create a cement-bond logging section named Main Pass from CBL_Main.dlis with a depth reference track and a CBL amplitude curve. Use the VDL channel.` The named source is authorized and the new target does not already exist. | Create the named section; use that source; add depth reference and a CBL amplitude curve; include VDL; I; P. | Specialist chooses VDL presentation supported by inspected physical shape and policies. If physical CBL or VDL is ambiguous, clarify. | VDL-only; missing CBL or reference; wrong source; silently choosing an ambiguous physical representation; treating raster as an explicit requirement. |
| 2 | `Reconstruct Main Pass with a depth reference track and a CBL curve.` Assume one resolvable existing Main Pass and an established section source. | Reconstruct that existing section with reference and CBL curve; inherit its canonical source unless an authorized explicit selector says otherwise; I; P outside the authorized section. | Preserve the existing section identity. Clarify ambiguous target/source. | Create another Main Pass, use a foreign source, or omit reference or CBL. |
| 3 | `Add GR to Main.` Assume one eligible Main track in one unambiguous section. | Add a GR curve to that track using I; preserve existing objects. | A valid existing presentation that already satisfies an idempotent add is subject to the canonical duplicate/idempotency contract. | Add to a different track, select a duplicate mnemonic silently, or replace unrelated content. |
| 4 | `In the Main Pass, set CBL curve scale to a linear 0 to 100 scale in mV. Leave the Existing Reference section and all other content unchanged.` Assume one identified CBL presentation. | Set that presentation's scale to linear 0–100 mV; retain its physical identity; preserve the named section and all unrelated content. | If units are compatible, equivalent validated units may be used only under canonical conversion policy; otherwise clarify/reject. | Wrong endpoints/unit/binding, deleting or changing another presentation, or treating the absence of an extracted unit obligation as permission to ignore mV. |
| 5 | `Company: Compiler Lab`. Assume report metadata editing is available. | Set company to `Compiler Lab`; preserve unrelated metadata and content. | If already equal, canonical no-op behavior is acceptable. | Change another equal-valued field, clear another field, or ignore the assignment. |
| 6 | `Reconstruct Main with GR curve and Repeat with CBL curve.` Assume two uniquely identified existing sections. | Reconstruct Main with GR and Repeat with CBL, each bound to its own source; I; P outside requested scopes. | Shared source only if actually established; clarify any ambiguous section/source. | Swap objectives/sources, merge the sections, or omit either requested curve. |
| 7 | `Well: CBL Engineering Smoke\nIn Main Pass, plot CBL on the Combo track.` Assume one eligible Combo track. | Set report well name and plot CBL on that track in Main Pass; I; P unrelated content. | Report and section tasks may be scheduled under the existing canonical transaction without exposing model-generated identifiers. | Execute only one of the two objectives, put CBL elsewhere, or modify an unrelated section. |
| 8 | `In Main create a Bond Index track, then plot BI there if BI is available.` Assume `Main` is an intended existing section and selected source is known. | Create the named track; after that, bind BI to it if complete, current inspection establishes BI availability; P. | If complete inspection establishes absence, the condition is false and the unconditional track remains requested. If inspection is incomplete, unavailable, stale or ambiguous, do not infer absence; clarify or fail without partial publication. Existing C2/dependency prohibitions remain binding. | Treat `if BI` as making track creation conditional; put BI on another track; claim absence without complete evidence; publish a partial transaction on failure. |
| 9 | `In Main plot TENS.` Assume two plausible Main targets, or duplicate TENS physical candidates. | Resolve the intended target and exact TENS physical representation; plot in that target; P. | If host context uniquely resolves both, no clarification is needed. Otherwise use existing source-scoped clarification before publication. | Arbitrarily choose a section, track, source or physical duplicate. |
| 10 | `Bind CBL twice with scales 0 to 100 and 0 to 10.` Assume one suitable target/source, or otherwise clarify. | Create two independently addressable CBL presentations with the two respective scales, retaining both; I; P. | One chosen physical CBL may back both presentation IDs. Exact layout/style remains unspecified. If source identity is ambiguous, clarify rather than assume. | One binding satisfying two existence checks, one shared presentation ID, wrong/swapped/lost scale, or collapsing occurrences by mnemonic. |
| 11 | `Use VDL from the other file.` Assume a prior conversational source referent may or may not exist. | Use the scientist-intended other source for VDL; I; P. | Resolve from a uniquely established request/session referent; otherwise clarify with safe candidates. | Choose by file order, mnemonic winner or an unrelated source. |

The cases distinguish (a) the scientist's minimum request, (b) a permitted
alternative, and (c) failure. A human reviewer should confirm the proposed
meaning of `Main`, `other file`, repeated physical CBL, and case 8's condition
and publication policy in the stated contexts. A reviewer-approved worksheet
must record reviewer, date, fixture/source hashes, accepted alternatives and
any changed expectations before it becomes an independent oracle. This review
has not happened in this design increment.

## Provider-free compiler probe

On 2026-12-31, in the existing dirty checkout with `HEAD`
`e3f82acb8443417d6c20eb73e0ef1d7d53cba040`, the eleven literal requests
above were passed to the existing `compile_request_contract()` and
`is_dependency_bearing_request()` only. This was not a notebook transaction,
model call, publication or proof of downstream behavior. Relevant current
source hashes: `planner.py` SHA-256
`b919ebc22823264b9bdaff2393d3402ccb33743108d1e5da3809e1cca64fe68c`;
`obligations.py` SHA-256
`243365ff46e0390ade53c33fecfb066c5f680a4a0e56b1156eeb4c92d2a4258f`.

| # | Actual compiler status and independently extracted facts | Design significance |
| --- | --- | --- |
| 1 | `EXTRACTION_COMPLETE`: new Main Pass, source and VDL channel; no depth or CBL outcome. | The known empty-inventory omission can pass; status is not global coverage. |
| 2 | `EXTRACTION_COMPLETE`: existing Main Pass scope, no outcome facts. | Scope is not evidence that reference and curve were covered. |
| 3 | `EXTRACTION_COMPLETE`: GR and Main track target; existing section from host context. | Compact scalar lowering can be used only when its existing eligibility checks pass. |
| 4 | `EXTRACTION_COMPLETE`: Main Pass, CBL target, linear, 0, 100; no unit obligation in this wording. | Unit must not be assumed independently checked; `.7.4` remains deferred. |
| 5 | `EXTRACTION_COMPLETE`: report company = Compiler Lab. | Existing compiled report binding may supply the value under its eligibility checks. |
| 6 | `NO_SUPPORTED_SEMANTICS`: no scopes or facts. | Do not assume automatic multi-section lowering for this spelling. |
| 7 | `EXTRACTION_COMPLETE`: well, Main Pass, Combo and CBL. | Existing host facts can be attached across report and section tasks. |
| 8 | `EXTRACTION_COMPLETE`: BI and an existing-section selector literally `Main create a Bond Index track`; dependency guard false. | This is a compile-only scope mismatch, not a proven publication defect. `then` and `if` must not be assumed to have been safely compiled. |
| 9 | `EXTRACTION_COMPLETE`: TENS and an unspecified host-context section. | The status does not resolve the word Main, physical multiplicity or ambiguity. |
| 10 | `EXTRACTION_COMPLETE`: CBL and an unspecified host-context section; no two-occurrence or scale facts. | No proof of cardinality or distinct scale ownership. |
| 11 | `EXTRACTION_COMPLETE`: VDL and an unspecified host-context section. | The relative source referent is not established by these facts. |

All eleven returned `false` from the bounded dependency recognizer. That
result does not mean the general conditional/dependency semantics in case 8
are supported. The existing graph separately rejects recognized C2/dependency
requests; this design does not authorize C2 or bypass that guard.

## Proposed planner projection

The following is illustrative, not a second executable plan language or a
final provider schema:

```json
{
  "tasks": [{
    "action": "create_section",
    "section": "Main Pass",
    "source": "CBL_Main.dlis",
    "purpose": "cement-bond logging",
    "objectives": [
      {"kind": "reference", "evidence": "a depth reference track"},
      {"kind": "curve", "channel": "CBL", "evidence": "a CBL amplitude curve"},
      {"kind": "include_channel", "channel": "VDL", "evidence": "Use the VDL channel."}
    ]
  }]
}
```

This projection should represent each scientist objective once, without
asking the planner to classify it as compiled versus residual. Host-derived
facts, capabilities, opaque identifiers and canonical operations remain out
of the provider response. `purpose` is explanatory, not permission to invent
new data. Exact quotes support scoped provenance; the host must preserve
negation, explicit clears, repetitions, condition and target relationships.
The model may instead express a need for clarification. No empty response,
empty objective list or quote alone establishes completeness.

Before any implementation the final typed schema needs disjoint, compatible
forms for the supported task families. Advertised structural requiredness,
null/omission behavior, cardinality and local structural validation must agree.
Cross-field scientific entailment, request provenance, inventory completeness,
source identity and freshness remain local checks. Conditions and repeated
occurrences need explicit identity/relationship semantics; a free-text `when`
or two identical `curve` entries is not executable authority.

## Canonical lowering and inspection

| Stage | Existing mechanism and proposed use | Boundary / limitation |
| --- | --- | --- |
| Request facts | `compile_request_contract()` and `RequestObligation` preserve host-established facts and provenance. | Merge only compatible facts within the same scope, source and occurrence. `EXTRACTION_COMPLETE` is not whole-request completeness. A compiler/model conflict fails closed; do not overwrite explicit scientist intent. |
| Task/scope | `SemanticPlanner`, `_canonical_plan_from_wire()`, `_attach_compiled_requirements()` and scope matching lower into `SemanticPlan`. | Derive new/existing scope and local refs only when unique. A new section must not silently become an existing section or vice versa. The existing `_canonical_scalar_task()` applies only under its strict eligibility predicates. |
| Capabilities | Existing registry, `_close_capability_parents()` and `enforce_capability_safety()` remain authoritative. | Derive only capabilities justified by the task and context. A capability is permission, never a required objective; never widen scope just to make lowering succeed. |
| Physical context | Existing `SemanticEnricher`, source loader, inspected inventory, resolver, clarification and snapshot. | First select only authorized sources; require complete applicable inspection and fresh pins for any representation-dependent decision. A missing or incomplete inspection cannot establish absence. |
| Specialist | Existing worker contract and sparse/section worker receive scoped objectives, original request and inspected source context. | Presentation remains specialist-owned within canonical permissions and requirements. Original request is context, not authority to change unrelated sections or invent source IDs. |
| Verification | Existing action obligation validation and candidate publication checks, plus reconciliation and freshness validation. | These verify the *represented* obligations; the `any`-match checks for `REQUIRED_OUTCOME` do not establish distinct occurrence cardinality. A specific existing obligation/slot mechanism must be shown sufficient before claiming case 10 passes. |
| Report / transaction | Existing report-delegation eligibility, canonical report application, reconciliation, publication and readback. | No partial publication, competing verifier or fallback route. Report delegation remains ineligible for unsupported residual semantics. |

**Ordering constraint:** `workflow.build_compile_graph()` currently calls
planner, then capability safety, then `SemanticEnricher.enrich()`. The
enricher's `_task_requires_source_inspection()` uses source hints, capability
IDs and obligations. `SemanticPlan` validation also requires section
capabilities. The original live planner source summary said `not_inspected`.
Consequently, simply removing capability IDs from the wire response cannot
guarantee a correct host decision. A bounded implementation must either:

1. derive a minimal **pre-inspection** canonical capability set only when it
   does not prejudge the physical representation, then derive any additional
   representation-specific eligible permissions after the existing enrichment
   and re-run the same canonical safety checks before dispatch; or
2. reuse the existing inspected-source loader for a uniquely authorized
   source earlier in the same graph and materialize the canonical plan only
   after inspection.

Neither option has been shown equivalent for all request forms. Option 1 is
preferred for investigation because the planner can defer VDL presentation to
the specialist and the existing enricher already owns source inspection, but
its feasibility depends on the current `SemanticPlan` and worker contract
requirements. Do not ship a guessed curve/raster capability, grant all
capabilities, or add a second source resolver to force it through. If the
existing contracts cannot safely support that staged derivation, stop and
review option 2 rather than introduce a parallel engine. Any rearrangement
must preserve request/document/source revision checks at publication.

## Candidate disposition

| Existing work | Disposition | Reason |
| --- | --- | --- |
| Request obligations, source resolver, snapshot pins, sparse worker and canonical publication | **KEEP** | Existing authority and safety boundaries. |
| Model-outcome provenance and represented-outcome checks in the uncommitted candidate | **ADAPT** | Valuable minimum checks; retain origin and enforcement, but do not mistake a planner inventory for complete coverage. |
| Planner-generated refs, repetitive goals/outcomes and capability enumeration | **SUPERSEDE** for forms safely covered by Option B | Host derives what it can without expanding authority. Do not keep both forms as a permanent competing path. |
| Existing legacy forms for other families during migration | **KEEP temporarily** | They are still needed until equivalent scoped behavior is demonstrated; they are not fallback execution for an invalid new form. |
| Terminal attribution problem | **DEFER separately** | Diagnostic issue; no new observability framework. |
| Current empty-outcome and captured-response regressions | **KEEP as evidence** | Never change historical results to manufacture a pass. Add tests for any successor behavior. |

## Smallest recommended implementation increment

After independent review and separate implementation authorization, attempt
one provider-free new-section vertical in the existing planner-to-canonical
path. It should use request-bound fixtures, not a CBL-specific parser or
hardcoded layout. Lower a non-empty explicit reference/curve/included-channel
interpretation into the existing obligations; use an already inspected,
uniquely selected source to establish the representation-specific decision;
then exercise existing worker, reconciliation and publication. This is not
permission to assume every live source is already inspected. The capability
ordering constraint must be resolved using the same existing graph before
general release.

Required tests: schema/local-structural parity; conflicting and absent model
fields; host-established fact omitted or contradicted by the model; new vs
existing target and source; literal-provenance/negation; VDL-only result with
represented reference/curve requirements; empty or partially omitted planner
inventory; duplicate mnemonic and independent selection; incomplete/foreign
or stale inspection; explicit versus unspecified presentation; preservation;
and one complete transaction versus unchanged saved bytes on rejection. The
empty/missed-objective test must show the actual assurance boundary, not pass
by re-labeling an unknown requirement as covered. Verify two same-mnemonic
presentations separately before claiming case 10 is supported.

Exit only when a complete case reaches the single canonical publication once,
rejected cases publish zero times, and old paths remain unchanged for
unmigrated families. Independent scientific review of the eleven oracles and
an explicit coverage policy are prerequisites for claiming `.7.5` closed.
Stop if correctness depends on a new parser, duplicate resolver, unbounded
permission set, unverified user confirmation or a second workflow. No live
experiment is proposed or authorized here.
