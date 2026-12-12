# CBL Qwen4 Smoke 001 Planner Corrective

## Preserved failure

Engineering smoke 001 remains an independently accepted terminal substantive
failure. Its authority is consumed; the original archive is preserved at
`workspace/evaluations/wellplot-cbl-construct-qwen4-engineering-smoke-20261210-001-review.zip`
(SHA-256
`f2ac8c2ec58b92f57cfa1f7ccc44eb4e50616fb5b2602701078ac7d4b28836a8`), with
terminal SHA-256
`051375f6fe53dd4b3792f3fa421286a5c70964bbed6203bae480a6cd95dd7afa`.
No replay or scientific campaign execution is authorized here.

The compiler had extracted four facts before generation: report-owned well
metadata `CBL Engineering Smoke`, Main Pass section ownership, Combo track
ownership, and physical CBL channel intent. The planner context sent the raw
request, document/source summaries, and capabilities, but not those compiled
facts. The first valid compact plan omitted `report_task`; extraction coverage
then allowed repair only at `/report_task/requirements`, even though the
missing object was the whole task. The captured correction added report work
but also changed section capability, operation identities, and source hints.

The existing planner contract and schema already describe mixed work through
`report_task` plus `section_tasks`, and the static prompt includes a mixed
report/section example. The failure therefore did not establish a missing plan
representation or a need for new parsing. The demonstrated information gap
was that the planner could not see the compiler's established requirements
and ownership.

## Bounded corrective

Implementation checkpoint: `9873c0aa950fa4c8399034b6ce3f4ca8724d0fbe`.
Parent: `ffe98596de1b6d4ac7b6fac1e593a0590273c8c3`.

- Complete compiler results are projected into the existing planner context as
  safe semantic facts with `planner_task`, owner kind/reference, field, state,
  value, and scope. Compiler IDs, request hashes, byte spans, provenance, and
  physical host identities are not projected.
- The initial planner request and schema-correction context explain that these
  facts are authoritative, must be represented under their existing ownership,
  and do not authorize extra work. Uncompiled request details remain the
  planner's responsibility.
- If extraction coverage finds report facts missing because `report_task` is
  absent, the correction scope is state-dependent and permits only
  `/report_task` creation. Its diagnostic includes the exact missing compiled
  report facts. The correction instruction requires summary, section tasks,
  and unresolved semantics to remain unchanged.
- The existing JSON path-diff guard remains active. The captured smoke-001
  correction is still rejected because it modifies section paths. A valid
  correction that adds the report task while preserving the original section
  plan passes the same canonical planner validation and receives the compiled
  report obligation.

## Qualification

Captured first and correction response contents are retained as regression
fixtures in
`tests/fixtures/cbl_engineering_smoke_001_planner_responses.json`, linked to
their recorded HTTP request/response hashes.

Validation passed:

- `PYTHONPATH=.:src uv run --no-sync pytest -q tests/test_code_mode_planner.py tests/test_cbl_engineering_rehearsal.py` — 126 passed.
- `uv run --no-sync ruff check` on the changed planner and test modules — passed.
- `uv run --no-sync ruff format --check` on the changed planner and test modules — passed.
- Python compilation, D5 production manifest attestation, 98-component
  single-engine reachability, and `git diff --check` — passed.

The mocked canonical rehearsal still performs the full notebook transaction,
workers, publication, readback, and renders. It additionally verifies the
actual serialized planner request contains report, section, track, and binding
facts with their ownership. It does not establish remote Qwen4 behavior.

## Smoke 002 proposal

The non-authorizing proposal is
`docs/research/WELLPLOT_CBL_CONSTRUCT_ENGINEERING_SMOKE_002_PROPOSAL.json`.
It reuses the exact smoke-001 stimulus, seed, source, Qwen4 runtime, 65,536
context, inference controls, and six-generation/six-attempt budget, but has a
fresh namespace and proposed authority. It is **not authorized or launch-ready**:
fresh non-generative runtime and execution-context checks and a new explicit
Human Authority are required. The remote server and WellPlot configuration
were not changed, and no live generation was made for this corrective.

The implementation and qualification record were pushed on
`design/planner-worker-responsibility-realignment`. Beads task
`well_log_os-bdn.7.2` tracks this bounded correction. DRIFT_CHECK: PASS.
