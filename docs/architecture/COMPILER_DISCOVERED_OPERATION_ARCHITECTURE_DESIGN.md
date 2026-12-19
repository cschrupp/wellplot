# Compiler-Discovered Operations and Canonical Section Templates

**Status:** SOL architecture review ACCEPTED with binding clarifications
C01–C04. Human Authority authorized provider-free implementation of 1A–1D for
the three initial operation families through the existing canonical worker
path. That bounded implementation and focused qualification are complete in
an uncommitted candidate pending independent review. Section-template
instantiation remains deferred. No live inference, endpoint/credential access,
catalog import, commit, or push is authorized/performed by this candidate.

**Design basis:** accepted production checkpoint
`6700340637f89114a810e53f64aa6087d78b6de6`. Campaign 006 remains terminal
`INCONCLUSIVE / HARNESS`; its consumed authority and closed namespace remain
historical and are not reopened by this design.

**DRIFT_CHECK: PASS.** Active objective: qualify the smallest evidence-
supported evolution of the canonical authoring interface. The accepted design
is implemented and provider-free-qualified for 1A–1D only; independent review
is the next gate. Live/model work and section-template instantiation remain
outside this candidate.

## Decision Record

**DECISION:** Adapt the existing canonical authoring path to expose
request-scoped, compiler-generated operation descriptors and accept sparse
scientific invocations. The compiler materializes a complete existing typed
action and then uses the existing validation, reconciliation, lowering,
admission, execution, persistence, and rendering path. In a later, separately
qualified increment, reusable section templates may be represented as thin
metadata envelopes around fragments compatible with `AuthoringSectionSpec`.

SOL's binding refinements are C01: permit model-owned scientific
interpretation beyond deterministic extraction within the authorized operation
scope; C02: accept a bounded batch of invocations in one worker generation;
C03: classify errors by value provenance and never correct an invalid explicit
scientific request silently; C04: measure responsibility reduction against
equivalent existing cases.

**PROJECT SCOPE:** Reduce duplicated model-facing syntax and re-emission of
facts already established by WellPlot without weakening scientific obligation
coverage, physical identity, source/document freshness, or atomic publication.
Retain one semantic engine and one canonical authoring workflow.

**FACTS FROM WELLPLOT EVIDENCE:** Active Pydantic action and authoring models,
capability descriptors, request-bound work contracts, compiled obligations,
inspected source inventories, provenance-aware defaults, and report metadata
bindings already supply most descriptor structure and authority. Campaign 006
showed that a missing explicit scale can be rejected before the current host
materialization stage. It did not qualify the proposed sparse invocation
interface. The accepted section-default corrective demonstrates host-only
binding-to-obligation mapping under exact task, request, snapshot, and binding
identity. The report-delegation corrective establishes a bounded compiler-
owned representation for the frozen report inventory, while its broader
residual-intent completeness limitation remains deferred.

**FACTS FROM EXTERNAL SOURCES:** Pydantic generates JSON Schema from typed
models and field metadata; OpenAI structured-output and function-calling
interfaces use constrained, typed payloads; MCP tool descriptions and input
schemas provide a comparable discovery surface. These systems support the
general pattern of typed declarations projected into a model-facing contract,
but do not establish that a generated WellPlot schema will be accepted by the
qualified Qwen4 provider. CBL is an acoustic amplitude measurement and VDL is
an acoustic waveform-amplitude display commonly used as a CBL adjunct; these
domain references do not establish WellPlot presentation values or universal
template cardinalities. See the linked sources under [Evidence and
classification](#evidence-and-classification).

**ESTABLISHED PRACTICE:** Derive structural schemas from typed definitions;
keep dynamic authorization and validation on the host; validate a completed
typed representation before execution; and scope opaque references to the
current request. Structured-output compatibility must be tested against the
actual provider boundary.

**WELLPLOT DIFFERENCE:** WellPlot must preserve exact source/frame/column
identity, request ownership, explicit-versus-default provenance, and
document/source freshness. Pydantic JSON Schema alone cannot express all
dynamic source restrictions, ownership rules, provenance, or Python
cross-field validators. The host therefore composes generated structural
schemas with existing request contracts and applies the existing validators
after deterministic completion.

**OPTIONS CONSIDERED:** (A) Continue asking workers to reproduce complete
canonical actions and internal bookkeeping. (B) Add a second operation
engine/schema and translate it to canonical actions. (C) Project contextual
descriptors from existing definitions, accept sparse invocations, materialize
the existing action, and defer reusable templates to a later increment.

**SELECTED APPROACH:** C. A is the demonstrated source of redundant facts and
contract drift; B duplicates semantics and creates a second authority; C
reuses the canonical models and transaction boundaries while changing only
the model/compiler interface.

**EVIDENCE CLASS:** Reuse of typed-schema generation, opaque request handles,
host validation, and atomic canonical authoring is `ADAPTED` established
practice. A compiler-owned sparse materialization boundary and the template
metadata mapping are WellPlot-specific design choices, partly `NOVEL`. The
accepted source-ownership and section-default findings are
`EMPIRICALLY_SUPPORTED` only within their qualified scopes. Token, latency,
correction, and smaller-model benefits are estimates, not demonstrated
results.

**RISKS:** Provider rejection of changed structured schemas; descriptor
requiredness drifting from obligation ownership; omission being mistaken for
clear; template metadata duplicating canonical structure; policy defaults
exceeding scientific evidence; stale or cross-request handles; and correction
loops consuming the aggregate call budget.

**REVERSIBLE:** Yes. Introduce the first vertical in the existing worker
boundary, preserve current canonical action models as the execution target,
and defer templates. If provider schema compatibility fails, retain the
current wire boundary and reconsider only the encoding, not the canonical
authoring architecture.

**VALIDATION:** Focused provider-free tests through the existing canonical
notebook composition, mocking only provider responses; then provider-schema
compatibility qualification before any live scientific campaign. Full criteria
are in [Qualification](#qualification).

**STOP / REVISIT CONDITION:** Stop on any loss of obligation coverage,
scientific identity, provenance, freshness, fail-closed admission, or atomic
publication; on a need for a parallel engine; or if the actual provider cannot
accept the changed structured contract within the bounded interface. Revisit
the template increment if a canonical fragment cannot be safely parameterized
without duplicating the authoring representation.

## 1. Canonical Reuse Map

The first increment changes the representation exchanged with the existing
workers; it does not replace their canonical output or transaction path.

| Concern | Existing owner to reuse | Design consequence |
| --- | --- | --- |
| Action types and structural fields | `agent/code_mode/semantic_actions.py`; typed authoring models in `model/authoring.py` and `model/intent.py` | Generate the structural invocation schema from active Pydantic definitions. Existing action models remain the completed action and lowering input. |
| Capability identity and descriptions | `CapabilitySpec` and `CapabilityRegistry` in `capabilities/` | Reuse existing descriptions, categories, typed artifact models, and descriptor projection patterns where applicable. Do not activate the separate optional v2 handler path as another worker. |
| Per-request action ownership | `SectionWorkContract`, `SectionOperationContract`, `ReportOperationContract` in `agent/code_mode/worker_contracts.py` | Determine scope, permitted operation, target, exact obligation, requiredness, and freshness from the current contract. |
| Explicit requirements and coverage | Existing request compiler, `RequestObligation`, extraction coverage, and requirement attachment | A missing explicit requirement remains a missing obligation; it cannot be demoted to a default. |
| Candidate/source custody | Existing inspected source inventory, physical resolver, and grouped notebook clarification | Resolve exact physical identity on the host. The model never chooses from mnemonic equality or sees raw physical references or paths. |
| Defaults and presentation | `AuthoringDefaultsResolution`, `authoring_defaults`, and the reviewed semantic catalog | Use only policy-backed, eligible defaults with existing provenance. Family classification never establishes physical identity. |
| Report completion | `ReportOperationContract`, report metadata bindings, and `canonical_workers.py::_apply_compiled_report_requirements()` | Delegate or complete only exact compiler-established report obligations; retain the report worker for residual interpretation. |
| Canonical construction and transaction | Existing action lowering, `AuthoringDocumentIntent`, reconciler, admission, publication, freshness checks, and postconditions | Validate a fully materialized existing canonical action and continue through the same transaction. No partial operation is published. |

`CapabilitySpec` already exposes artifact models, optional typed argument
models, descriptions, category/parent/source information, and descriptor
methods. It is useful metadata infrastructure, but the active section worker
uses semantic actions and request-bound work contracts, not the registry's
optional handler route. The initial work must not conflate those paths.

Pydantic JSON Schema covers model field types, declared constraints, and
enumerations. It does not automatically encode all model-validator
cross-field rules or request-specific source/target authorization. For rules
that need to be described, the same declarative constraint metadata must feed
both the existing validator and the descriptor projection; do not reverse-
engineer Python validators or maintain an independent, drifting schema.

## 2. Operation Descriptor Contract

Descriptors are generated per request, worker task, and immutable context.
They contain only operations allowed by that task's compiled requirements
and existing capability declarations. Relevant descriptors are delivered
proactively in the existing worker request. Context binds them to request
digest, document snapshot, source revision pins, and an opaque operation
handle. Any change to those bindings invalidates the handle and requires
recompilation.

Each descriptor provides:

- An opaque host-issued operation handle and a plain-language semantic name.
- Operation purpose, applicable section/track/binding scope, and allowed
request-local target handles.
- Parameter names and descriptions projected from canonical fields;
  primitive/structured types, enumerations, units when established, numeric
  bounds, and declared cross-parameter constraints.
- For each parameter, model requiredness and owner: explicit scientific
  argument, compiler-established fact, default-eligible, preserve-existing,
  host identity, or unresolved scientific/physical choice.
- Conditional requirements, source/target restrictions, and the policy
  available for omission, explicit null, clear, or preservation.
- No internal canonical object IDs, absolute paths, physical references,
  source credentials, or unrelated inventory.

Schema structure comes from the existing Pydantic action/canonical model and
capability metadata. Contextual requiredness and restrictions come from the
current work contract and exact compiled obligations. Existing validators
remain authoritative. This is not a second operation registry or a second
validation engine.

### Illustrative descriptor

The following is a logical example, not an additional independently
maintained schema. Actual field names and constraints must be projected from
the active canonical model and contextual contract:

```json
{
  "operation_handle": "op_opaque_request_local",
  "semantic_name": "Update an existing scalar curve scale",
  "scope": "Main section, one existing curve",
  "target_handles": ["curve_opaque_request_local"],
  "arguments_schema": {
    "type": "object",
    "properties": {
      "scale": {
        "type": "object",
        "description": "Scientifically requested scale, in the curve's native display coordinates"
      }
    },
    "additionalProperties": false
  },
  "parameter_contract": {
    "scale": {
      "owner": "model_scientific_argument",
      "required": true,
      "constraints": ["distinct endpoints", "positive endpoints when logarithmic"]
    }
  }
}
```

The scale wording and constraints are illustrative only; the runtime
descriptor must use exact canonical metadata and established units. Where the
compiler has already resolved a requested scale, the same parameter is
host-owned for this task and is not required in the model invocation.

## 3. Sparse Invocation and Discovery

The model response is a small transport envelope around existing operation
contracts, not a new document or semantic language. One worker generation may
return a bounded batch of sparse invocations. Each item has an opaque
operation handle and only the scientifically meaningful arguments it owns.
The handle, batch bounds, ordering rules, and duplicate policy derive from the
active typed contracts. Conceptually:

```json
{
  "outcome": "invoke",
  "invocations": [
    {
      "operation_handle": "op_opaque_request_local",
      "arguments": {
        "scale": {
          "lower": 8,
          "upper": 122,
          "mode": "linear"
        }
      }
    }
  ]
}
```

The `invocations` array permits multiple operations in one generation. For
example, a task authorizing three requested scalar additions can return three
distinct operation handles in one response, with only unresolved scientific
arguments in each `arguments` object. The actual parameter keys, types, batch
size, duplicate policy, and permitted ordering come from the operation
contracts and existing `MAX_SEMANTIC_OPERATIONS` bound; there is no
one-generation-per-curve requirement. This example does not authorize three
operations unless the current task contract independently does so. Repeating one
operation handle is a duplicate and is rejected. Different handles that
target the same canonical object are admitted only when the request contract
explicitly permits the distinct presentation operations.

Those values are model-owned only if interpretation remains unresolved in the
compiled contract. For example, when an existing curve-scale task authorizes
scale revision but deterministic compilation has not interpreted “expand the
horizontal scale by approximately 25% on either side of its current
midpoint,” the worker can interpret that request using the supplied current
scale and descriptor constraints. No dedicated natural-language extraction
rule is required for that expression. If the compiler has already established
an exact explicit value, the host attaches it and rejects a conflicting model
value. The compiler must reject omission of a model-owned required argument.

The initial operation families are deliberately bounded:

1. **Add scalar curve**, mapped to the existing binding action and constrained
to its authorized track/source/channel obligations.
2. **Update existing curve scale**, mapped to the existing grounded scale
action and existing binding identity.
3. **Set report metadata**, mapped to existing report metadata obligations
and report workers. Compiler-owned report values may be delegated as an
explicit, request-scoped operation; an incomplete or absent operation is not
silently repaired. Residual report interpretation remains model work.

This initial operation scope does not add new track creation, fill semantics,
raster authoring, new families, or a CBL template library. Existing operations
remain available for requests requiring genuine interpretation, subject to
their current admission contracts.

### Bounded discovery fallback

Deterministic extraction is not the only source of operation availability.
When an applicable descriptor was not included initially, the worker may
return a bounded discovery request using a semantic operation label, not an
internal syntax or canonical ID. The host maps that label only against the
installed capability/action registry and this request's allowlist. Unknown,
disallowed, ambiguous, or out-of-scope requests fail closed or use the
existing user-clarification result; they do not dispatch arbitrary code.

If the descriptor is already present, no discovery generation is spent. A
discovery response does not authorize an action; the worker must subsequently
return an invocation, which is validated exactly like a proactive invocation.
Property-level discovery is part of the same descriptor: constraints for a
field or nested property are projected with its operation, rather than
requiring a new server, tool, or separate authoring path.

### Generation bounds

For each worker task, count all calls against the existing aggregate
campaign/turn budget, without resetting counters. A single generation may
contain multiple invocations; this does not increase the generation count:

- One ordinary invocation generation.
- At most one discovery request and its one subsequent batched invocation
  generation when the needed descriptor was absent initially.
- At most one localized correction generation for one repairable invocation.

The absolute design ceiling is three generations for one task (discovery plus
invocation plus one correction). If the active campaign's existing ceiling is
lower, the lower ceiling governs. There is no repeated discovery, correction
chain, or automatic retry. If the ceiling is exhausted, stop with the
existing failure/clarification result and do not publish.

## 4. Ownership, Completion, and Precedence

Presence and value ownership are recorded separately. Omission is not null,
and null is not clear. Every field used in a completed action has one
request-scoped owner:

| Ownership | Host/model behavior |
| --- | --- |
| Explicit scientist requirement | Compiler binds exact value/provenance. Host materializes it if omitted from the sparse response. A conflicting supplied value is not silently overwritten: diagnose its origin and either correct a model representation error to the exact request fact or clarify an invalid/ambiguous scientist request. |
| Compiler-established fact | Host supplies exact fact from current compiled obligations. It is not a default. |
| Model-owned scientific argument | Worker must provide a value permitted by the descriptor or explicitly ask for clarification. Host does not guess it. |
| Unspecified, default-eligible property | Host may apply only an existing selected/approved policy with evidence and provenance. If policy evidence conflicts or is insufficient, omit or clarify; do not guess. |
| Preserve-existing property | Omission means retain current persisted property on the exact grounded object. It does not trigger defaults or physical re-resolution. |
| Host-owned identity/source | Host resolves opaque handles to canonical IDs, physical references, and freshness pins. These values never become model authority. |
| Unresolved physical/scientific choice | Existing grouped clarification or existing model interpretation applies. No fallback to a mnemonic winner or a default. |

Precedence for an update is: explicit request; exact compiler-established
obligation; otherwise preserve the existing value when preservation is
required; otherwise an explicitly selected compatible template policy; then
an eligible reviewed family policy; then an existing generic structural
default or omission. A policy conflict is not resolved by precedence alone:
the host rejects or asks for clarification. Model-supplied values are
accepted only where the descriptor marks them model-owned and the existing
validators and obligations agree.

For new objects, preservation does not apply. A selected template policy
precedes a reviewed family default only when that policy is explicitly
selected, compatible, and permitted by the request. Generic form defaults
may fill presentation structure only under their current policy. No family
population is expanded here: the reviewed exact GR policy retains its current
source/unit/inventory eligibility; ILM and NPHI remain non-automatic unless an
already authorized explicit preset is selected. Neither mnemonic, track title,
family label, nor template role establishes physical identity.

Explicit null, clear, and conflicting values are governed by the existing
action/model semantics. If a property cannot be cleared by the canonical
operation, the descriptor does not make clear valid. Unsupported properties,
unauthorized color/scale/style, invalid units, or stale identifiers are
rejected; the host does not silently strip them. A scientist-explicit value
that violates a scientific constraint is never treated as a model-repair
opportunity even if the invalid value appears in a diagnostic.

## 5. Validation, Diagnostics, and Correction

The processing sequence remains inside the current worker/session:

1. Build the descriptor set from the current task contract, canonical typed
   definitions, compiled obligations, inspected context, and eligible policy
   resolutions.
2. Receive an invocation/discovery/clarification envelope using the existing
   structured-output provider boundary.
3. Validate operation handle, request digest, snapshot, target/source scope,
   parameter presence/ownership, and obligation coverage.
4. Materialize compiler facts, exact identities, permitted defaults, and
   preserved state into the corresponding existing typed canonical action.
5. Run the existing Pydantic/model validators, semantic/action admission,
   request-obligation validation, lowering, reconciliation, postconditions,
   freshness validation, and publication checks.
6. Stage all sibling operations under the same request and snapshot. Publish
   once only after the complete set passes, through the existing transaction.

Errors use a compiler-owned diagnostic shape containing:

- Opaque operation handle and parameter path.
- Safe received value (bounded and redacted; never raw provider material,
  credentials, host paths, or private canonical IDs).
- Stable error code and violated constraint.
- Admissible value/range where useful.
- Parameter owner and the origin/provenance of the offending value as
  separate fields. Include a safe authoritative expected value and its
  provenance/opaque obligation handle when needed to correct model output.
- One disposition: `CORRECT_INVOCATION`, `REDISCOVER`, `CLARIFY_USER`, or
  `HOST_FAILURE`.

Example: the scientist explicitly requested a valid 0.2 lower logarithmic
endpoint, but the model returned 0. The compiler must identify that the
received zero came from model output and the authoritative 0.2 came from the
scientist; it can localize correction. If the scientist explicitly requested
zero, the received value's origin is the scientist and the disposition is
`CLARIFY_USER`; do not send a model correction that changes the request.

```json
{
  "operation_handle": "op_opaque_request_local",
  "parameter_path": "scale.lower",
  "received": 0,
  "received_origin": "MODEL_OUTPUT",
  "code": "scale_log_endpoint_not_positive",
  "constraint": "Both logarithmic endpoints must be positive.",
  "admissible": {"exclusive_minimum": 0},
  "authoritative_requirement": {
    "value": 0.2,
    "provenance": "SCIENTIST_EXPLICIT",
    "handle": "req_opaque_request_local"
  },
  "parameter_owner": "COMPILER_ESTABLISHED_FACT",
  "disposition": "CORRECT_INVOCATION"
}
```

Correction is limited to the affected invocation and exact diagnostic. The
compiler resends only that invocation's descriptor, relevant constraints,
and error; the model does not regenerate an unrelated report or section plan.
For a batch, valid sibling invocations remain host-side while the rejected
invocation is corrected, provided request/source/snapshot pins remain
unchanged. The host rejects duplicate invocation handles, undeclared
invocations, missing required operations, invalid dependency order, and
cross-scope references. All staged items and dependencies are revalidated
before the one atomic publication. Invalidated snapshots discard staged work
and re-enter the existing compilation/clarification path. Correction cannot
change an explicit user requirement, choose an unresolved physical candidate,
or authorize extra operations.

Disposition is determined by both the violation and value origin:

- If the scientist explicitly requests a scientifically invalid value (for
  example zero as an endpoint on a logarithmic scale), do not rewrite it; use
  the existing user clarification path.
- If the scientist requested a valid value but the model supplied a different
  invalid value, correct only that model-owned invocation within the bounded
  correction allowance.
- An unsupported model-supplied parameter name is a representation error and
  may receive a localized correction. A host-issued internally inconsistent
  descriptor is `HOST_FAILURE`.
- Ambiguous physical selection is `CLARIFY_USER`; stale request/source/
  snapshot context is host-owned invalidation and re-enters existing
  compilation, subject to remaining budget.
- Missing required user intent is not repaired by choosing a default or
  silently modifying the scientist's instruction.

Rediscovery is permitted only when an authorized descriptor is absent. No
disposition can authorize extra operations or bypass complete-batch
validation.

## 6. Canonical Template-Fragment Increment

This is a later increment, not part of the first operation vertical. A
template is a declarative composition macro that expands to the existing
`AuthoringDocumentIntent`; it is not an executor, new document schema, or
second authoring engine.

### Representation

Store an `AuthoringSectionSpec`-compatible fragment with a thin metadata
envelope. The fragment owns the ordered track, binding, fill, and raster
presentation structure. The metadata envelope owns only information that is
not in that canonical fragment:

- Stable template ID, version, and content digest.
- Scientific purpose and source-format/measurement compatibility.
- Required and optional measurement roles with cardinality and scalar/array
  kind.
- Section slots and Main/Repeat/correlation relationships.
- Source-slot declarations and bindings from semantic roles to template-local
  object identities/paths.
- Parameterized properties and an explicit allowlist of scientific
  overrides.
- References to existing archetypes or selected policy IDs, never copied
  universal family constants.

Template-local IDs are non-executable. Instantiation allocates new host IDs
and remaps all internal track/binding/fill/overlay references. The template
contains no well data, absolute path, source digest, physical reference,
document object ID, sample vector, or transient run state. Role slots do not
pretend to be physical references. An unresolved or partially instantiated
fragment cannot be passed to an execution/publication API or rendered as an
admitted source-backed document.

Instantiation uses the existing complete inspected inventory and physical
resolver to bind each role to a source-scoped physical representation. Missing
required roles fail or use existing clarification; ambiguous candidates are
grouped and selected through the existing notebook clarification mechanism.
The compiler then expands the fragment into existing section/document
intents, runs current validators/reconciliation/defaults, and proceeds through
the canonical authoring transaction. Unknown roles, unsupported source
formats, policy conflicts, or overrides outside the envelope are rejected.
Novel requests that do not fit a template continue through lower-level
operations.

The existing `cased_hole_cbl_vdl.yaml` packet blueprint is structural
precedent only. Its packet-specific mnemonics, binding values, and workflow
phases are not universal template rules. Its discovery/loading pattern may be
reused only if the resulting template data has a canonical domain owner; the
MCP package is not to become a second execution owner. If no existing domain
resource owner fits, the smallest later change is one typed metadata model and
resource loader, with no template planner or executor.

### Original CBL illustration

An original WellPlot-level cement-evaluation template may compose one Main
section and, when requested, one Repeat section. Each section can contain an
ordered reference-depth track, a scalar CBL amplitude measurement role, and
an optional or explicitly required VDL waveform-array role. The same physical
curve may occupy two distinct presentation slots only when the request and
template authorize both; those slots receive different presentation IDs but
may bind to one exact host-resolved channel. Main/Repeat source slots are
independent and source-bound. A CBL/VDL style preset can be referenced as an
explicitly selected policy, but this illustration assigns no scale, color,
line width, unit conversion, universal role cardinality, or waveform sample
axis. The relationship between Main/Repeat sections remains transient because
the current canonical document does not persist a cross-section relation.

This illustration does not add CBL/VDL to automatic family defaults or to the
first operation increment's family population. SLB's CBL/VDL material
supports only the broad pairing of cement-bond amplitude and adjunct acoustic
waveform display; all WellPlot layout and presentation choices require
independent authorization and evidence.

### User-defined templates

Transforming a persisted section/document into a reusable template is
deferred. Persisted presentation generally does not prove whether a value was
explicit, defaulted, migrated, or manually edited. A future extraction must
remove source/document/physical identities and well-specific report values,
ask the user to map measurement roles, and require confirmation of defaults
and overrides. A document must not self-certify those facts.

## 7. Staged Implementation and Migration

If explicitly authorized by Human Authority, execute one bounded provider-free
engineering vertical with internal milestones 1A–1D. These are progress
markers, not separate approval or review gates:

**1A — Descriptor projection:** generate context-specific descriptors from
the existing active action models, capability metadata, work contracts,
obligations, inspected context, and eligible policy resolutions.

**1B — Batched sparse invocation and materialization:** accept multiple
authorized invocation handles in one worker generation and materialize them
into existing complete typed actions. Preserve operation identity, exact
obligation ownership, target binding, ordering, dependencies, and batch
limits.

**1C — Diagnostics, bounded discovery, and localized correction:** attach
error disposition to the value's origin and explicit/default provenance.
Rediscover only an authorized missing descriptor; correct only an eligible
model-owned representation/value error; clarify invalid explicit scientific
requirements; invalidate stale context; classify inconsistent host contracts
as host failures. Retain valid staged siblings only under unchanged pins.
Use existing generation accounting and transaction lifecycle, with at most
three generations per worker task and any lower campaign limit controlling.

**1D — End-to-end provider-free qualification:** use the existing canonical
notebook composition and mock provider responses only. Measure
responsibility-reduction evidence on matched cases and verify publication,
persistence, readback, rendering, preservation, and fail-closed outcomes.
Do not add a new harness or a live provider experiment.

The existing complete action remains the materialization target throughout.
Do not migrate templates or expand the family catalog in this vertical.

**Next separate increment — Template fragment:** only after the operation
vertical is qualified, add the minimal typed metadata envelope, one original
role-level CBL example, and instantiation into existing intents. Do not
implement template extraction or a comprehensive template library.

Existing static prompt/manual syntax descriptions and duplicate parameter
requirements may be retired only after exact parity proves that descriptors
cover those facts. Redundant worker re-emission of compiler-owned report
values, internal IDs, binding bookkeeping, and compiled scale facts may then
be removed. Do not retire explicit-obligation coverage, source inspection,
physical resolution, grouped ambiguity, request/snapshot freshness,
preservation, canonical validators, admission, postconditions, or
publication safeguards. Packet-blueprint duplication can be considered only
after canonical template instantiation parity; retain CBL gold/acceptance
fixtures as independent expected outcomes.

## 8. Proposed Affected Modules

The first three-operation increment is limited to existing owners:

- `src/wellplot/agent/code_mode/semantic_actions.py` — authoritative typed
  action fields and any missing field descriptions/constraint metadata.
- `src/wellplot/agent/code_mode/worker_contracts.py` — request-scoped
  parameter ownership, descriptor context, target/snapshot/source pins.
- `src/wellplot/agent/code_mode/typed_section_worker.py` — descriptor
  projection, sparse envelope handling, host materialization, diagnostics,
  and invocation-local correction within the existing worker lifecycle.
- `src/wellplot/agent/code_mode/canonical_workers.py` — reuse compiled report
  requirement materialization and preserve residual report-worker semantics;
  change only if provider-free tests demonstrate a missing delegation link.
- Existing request compiler/obligation attachment and `authoring_defaults.py`
  — consume their established facts/policies; modify only for an identified
  ownership field absent from the current contract.
- Existing focused typed-worker, report-contract, direct-notebook, provider
  schema, and custody tests — extend in place; no separate evaluation harness.

`model/intent.py`, `model/authoring.py`, reconciler/lowering, registry
handlers, MCP tools, persisted document schemas, and renderers are not planned
for change unless a concrete missing canonical capability is demonstrated.
The active `CapabilityRegistry` remains metadata and an allowlist source, not
a parallel execution route.

The later template increment may require one small typed metadata envelope and
resource loader under an existing canonical domain owner. Reuse
`AuthoringSectionSpec`, `AuthoringDocumentIntent`, existing archetypes,
physical resolution, and canonical admission; do not duplicate canonical
track/binding/fill/presentation structures. Exact file ownership is to be
confirmed in that increment's bounded source check. No code is authorized by
this design.

## 9. Provider-Free Qualification

Run through the existing canonical notebook composition, mocking provider
responses only. Use existing fixture and custody mechanisms. Acceptance must
cover both positive and negative boundaries:

- Descriptors are generated from the exact active canonical Pydantic models
  and capability metadata; types, units where known, enums, bounds,
  conditional requirements, null/clear semantics, target restrictions, and
  provenance agree with actual host validation.
- The same operation receives different required fields when exact compiled
  obligations differ; canonical models are not made globally optional.
- At least one scale-revision case leaves a scientifically meaningful
  argument unresolved by deterministic extraction while the task-level
  operation scope is authorized. For example, a bounded fixture may present
  the current scale and the request “expand the horizontal scale by
  approximately 25% on either side of its current midpoint”; the model-owned
  result and expected interval must be fixed in the test fixture by an
  independently reviewed interpretation. The test establishes that the
  descriptor permits and validates model-owned arguments, not that a mocked
  provider demonstrates model competence. Do not add a request-specific
  extraction pattern to make this case pass.
- Sparse add-binding, scale-update, and report invocations materialize to the
  expected existing typed actions and attached obligations.
- Omitted explicit facts are attached as explicit requirements, not default
  provenance. Unspecified new-object presentation can use only eligible
  reviewed policy. Updates preserve existing properties when the request
  requires preservation.
- Exact GR automatic-default eligibility remains unchanged. ILM/NPHI do not
  gain automatic defaults. Test explicit/selected policy behavior separately
  from automatic family behavior. Family matching cannot select a physical
  channel.
- A single worker generation can return a batch containing multiple distinct
  authorized operations. Verify stable handle-to-obligation mapping,
  duplicate-handle and duplicate-target policy, declared ordering and
  dependencies, and complete-batch validation. In a mixed-validity batch,
  retain valid siblings while returning only the rejected invocation for
  correction; then revalidate the full batch and publish once.
- Error-origin tests distinguish a scientist requesting an invalid log
  endpoint (clarification) from a model changing a valid requested endpoint
  into an invalid one (localized correction). Also cover unsupported
  model-supplied parameter names (representation correction), inconsistent
  host descriptors (host failure), physical ambiguity (clarification), and
  stale context (host invalidation/recompilation within remaining budget).
- Explicit user override wins; conflicting values, unsupported fields,
  explicit null/clear, invalid range/log scale, incompatible units, stale
  request/snapshot/source, wrong operation/target, duplicate or missing
  obligations, and ambiguous physical candidates fail closed or use the
  existing clarification path as appropriate.
- A single invalid operation prevents all staged siblings and report changes
  from publication. Corrections address only the offending operation; no
  valid sibling is lost while pinned inputs remain fresh. Exactly one
  publication follows complete validation.
- Discovery is skipped when a descriptor is already present. One authorized
  discovery request maps only to the current allowlist; unknown/disallowed
  labels fail closed. One correction maximum; counters do not reset.
- Canonical saved-state readback, exact physical identity, preservation,
  rendering, and response projection remain correct after execution.
- Existing scalar, report, ambiguity, stale-source, admission, and
  correction-ceiling regressions remain intact.

For each equivalent existing-versus-sparse provider-free case, retain a
responsibility-reduction comparison containing serialized request and
response byte sizes, parameters required from the model, compiler-owned values
no longer re-emitted, operations per generation, correction payload size and
scope, and canonical output equivalence. Establish a matched baseline using
the same request, fixture, source/snapshot context, and expected canonical
state. These measurements can demonstrate a narrower interface and removed
redundancy; they cannot establish live model competence, token savings, lower
latency, or improved smaller-model performance.

For the later template increment, test template envelope/fragment consistency,
role cardinality, independent source binding, identity remapping, fill/overlay
reference remapping, ordering, allowed overrides, missing/ambiguous roles,
incompatible source/unit policy, non-executable uninstantiated fragments,
publication freshness, and canonical readback/rendering. The CBL example is a
test of role composition, not a new universal presentation policy.

Any changed provider-facing schema requires qualification against the actual
provider adapter/runtime contract before live scientific use. Prior provider
acceptance does not automatically extend to a materially changed schema. The
existing CBL campaign authority is consumed and cannot be reused; any future
live qualification requires separately reviewed and authorized fresh
authority under the standing project gate.

## 10. Architecture Tradeoff Evaluation

| Criterion | Expected effect | Evidence status / limitation |
| --- | --- | --- |
| Scientific interpretation flexibility | Retains model interpretation for unresolved meaning, target choice, and genuine report residuals; compiler facts constrain rather than replace that reasoning. | Architectural consequence; must be tested against current mixed and ambiguous requests. |
| Semantic completeness | Exact request obligations and extraction coverage remain host-enforced. A model may not omit an explicit objective or use an operation outside the task contract. | Existing safeguards are qualified in their current scope; sparse-interface parity remains to be qualified. |
| Model-facing token consumption | Relevant descriptors can replace broad syntax instructions and repeated compiled facts. Contextual filtering should avoid irrelevant operations. | Reduction is an estimate; measure serialized prompt sizes in provider-free rehearsal. |
| Generation count | One generation may carry a bounded batch of operations. Missing descriptor may add one discovery call; one repairable error may add one correction. | Bounded design maximum is three per worker task regardless of batch size; whether total calls decrease is unmeasured. Existing aggregate campaign limits remain controlling. |
| Correction cost | Diagnostic identifies one parameter and operation, allowing a local correction while valid siblings stay staged. | Expected to avoid whole-plan regeneration; provider behavior and actual correction savings are unmeasured. |
| Hallucinated identifiers/defaults | Opaque handles, host-only physical references, provenance-bound defaults, and full canonical validation reduce the model's authority over identity and defaults. | Identity/freshness safeguards are established in existing paths; their complete sparse-contract integration needs qualification. |
| Extensibility | New operation descriptions derive from canonical types and capability declarations; new semantics still require an authorized canonical action and validator. Templates compose known operations without excluding lower-level novel work. | Reuse is adapted practice; descriptor evolution and template-role mapping are WellPlot-specific. |
| Maintainability | One typed source for structure/constraints avoids duplicated wire schemas. Constraint metadata must be colocated with validators when Python rules are not introspectable. | Expected reduction in drift; requires tests comparing projected descriptors with actual validation. Avoid a second registry or an independent template DSL. |
| Smaller local LLMs | Less memorized syntax and fewer settled facts could reduce burden and identifier mistakes. | Hypothesis only. No model capability or quality claim is established; provider-free tests cannot demonstrate model competence. |
| Eventual MCP exposure | The same context-bound descriptors could later be rendered through existing MCP tool schemas, with the same host admission and canonical transaction. | Deferred. Do not build a new MCP server or transport-specific policy now; MCP must remain an adapter, not an authoring owner. |
| Canonical section templates | Reusing an `AuthoringSectionSpec` fragment should lower composition burden for repeated layouts while keeping presentation explicit and canonical. | Structural opportunity, not measured. Template expansion is a later increment and may be abandoned if role mapping or provenance cannot be validated safely. |

The likely benefit is narrower model responsibility, not elimination of semantic
interpretation. This design deliberately accepts a possible extra discovery or
correction generation in exchange for a bounded interface; the observed call
count and token budget must determine whether that trade is worthwhile. If
qualification shows more calls, no smaller request, or no safer ownership,
retain only the descriptors that demonstrably clarify the current contract and
do not generalize the mechanism.

## 11. Redundant Logic and Explicit Non-Goals

After provider-free parity and provider-boundary compatibility are accepted,
retire only logic made demonstrably redundant:

- Static prompt/manual parameter inventories now generated from the canonical
  definitions.
- Repetition of exact compiled report metadata, scale, source, binding, and
  target bookkeeping in model responses.
- Duplicated schema fragments or operation syntax that drift from active
  Pydantic models.
- Packet-blueprint copies of canonical composition, only after separately
  qualified template-fragment parity.

Keep semantic interpretation, requirement coverage, target/source grounding,
physical selection and ambiguity resolution, explicit/default provenance,
validators, snapshot/source freshness, reconciliation, atomic publication,
and postconditions. Do not automatically remove a worker or operation merely
because a compiled fact exists; residual interpretation may still be
necessary.

Out of scope: a second authoring engine; new planner/compiler/orchestrator;
generic adaptive token budgets; catalog ingestion from unapproved family
resources; expansion of automatic family eligibility; a new MCP server or
MCP operation-discovery implementation; arbitrary styling; document-to-
template extraction; comprehensive template library; provider/model
comparison; live inference; C2/S04/S05 activation; or Campaign 006 replay.

## 12. Evidence and Classification

### External references already consulted

- [Pydantic models and generated schemas](https://pydantic.dev/docs/validation/latest/concepts/models/)
- [Pydantic field metadata](https://pydantic.dev/docs/validation/2.12/concepts/fields/)
- [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
- [OpenAI function calling](https://developers.openai.com/api/docs/guides/function-calling)
- [MCP 2025-11-25 server tools specification](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)
- [SLB: Cement Bond Log](https://glossary.slb.com/en/terms/c/cement_bond_log)
- [SLB: Variable Density Log](https://glossary.slb.com/en/terms/v/variable-density_log)
- [SLB cement-evaluation logging tools](https://www.slb.com/products-and-services/innovating-in-oil-and-gas/well-construction/well-cementing/cement-evaluation/cement-bond-logging-tools)

The Pydantic and provider references establish schema-generation and
constrained-output patterns, not exact compatibility with WellPlot's active
Qwen4 server build. The MCP analogy stops at the discovery surface: MCP
exposure is deferred and does not own canonical authoring. SLB references
support only the broad CBL/VDL scientific role relationship, not any WellPlot
presentation defaults.

### Evidence status

- Existing model/contract/default reuse: `ADAPTED`.
- Exact source/task/snapshot ownership safeguards: `EMPIRICALLY_SUPPORTED`
  within the current accepted tests and scope.
- Contextual sparse operation envelope and generated default/ownership
  contract: WellPlot-specific `NOVEL` elements requiring bounded
  qualification.
- Canonical section-fragment template: `ADAPTED` representation with a
  `NOVEL` metadata-to-role mapping; later increment only.
- Reduced model tokens, correction count, latency, and improved smaller-model
  performance: unmeasured hypotheses. Capture exact request/response sizes
  and call counts in qualification; do not claim benefit beforehand.

## 13. Implementation and Authorization Status

Human Authority explicitly authorized provider-free 1A–1D for the three
operation families (sparse scalar add, existing curve-scale update, and
compiler-owned report metadata) using the existing canonical worker path. The
working-tree candidate is provider-free-qualified and is returned for
independent review; the qualification evidence and measured payload byte
sizes are recorded in the active baseline. This design does not authorize
section-template instantiation, provider/endpoint/credential access, live
inference, catalog import, commit, or push. Provider-side schema compatibility
remains a separate unqualified gate. No template implementation is included.

Campaign 006 remains terminal `INCONCLUSIVE / HARNESS`; preserve its evidence
and consumed authority. Keep `well_log_os-bdn.7` IN_PROGRESS and C2 inactive.
