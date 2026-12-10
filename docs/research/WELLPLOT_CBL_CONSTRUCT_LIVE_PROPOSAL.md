# CBL-CONSTRUCT integrated live development proposal

Status: **proposed, not authorized to execute**. This is one exposed
development case, not a holdout, runtime comparison, or claim of general
scientific competence. C2 remains non-executing.

## Provider-free qualification prerequisite

Q-12 and PCA-06 closed within the saved-packet provider-free scope. The
accepted packet was rendered directly, without reconstruction, from SHA-256
`52c7177b7759b25e5e2caa8d67691b43a2c5c5dacd70e23dde9ed0ec8b861917`.
The 41-page PDF SHA-256 is
`d8b5050376780100bdab89ee327e93db976c8c79fbf1d3373cdd736cc3bb7987`;
the CBL-01–09 verification record SHA-256 is
`07e3e4c08c0e7062b1ef386dc74c473b82ceaa69e441cb85f1c204bfec1a8e15`.
PDF extraction confirmed the four authored acquisition values and Kelly
Bushing under Measured From only. Log Measured From is unassigned in this
packet; a rendered regression verifies distinct values when both are set.
Pages 2–41 (both scientific passes and tail) match the accepted PDF at 144 dpi.
This qualification does not consume live authority or close broader S06.

## Bound inputs

- Executable: `01eafbcc5f6b4ae4c044fd67db4c7057a06ead90`. Subsequent proposal
  or evidence-only commits must be verified against this executable and its
  production attestation.
- Exact request: only the `D4-C01:C01` row of
  `tests/fixtures/nlp_d4_live_cases.json`; UTF-8 request SHA-256
  `5ef3a1e528b2e539dcd895ec09767547151a7706eff911a99cc050c61d7d8f3c`.
  No other population entries are in scope.
- Fresh disposable copy of the qualified provider-free scaffold, SHA-256
  `97837ceec78f1028adb454589de9e7d6748d9d9adb32ac65aefe094122d3eeb8`.
  Place it one directory below the canonical checkout root to preserve its
  relative source paths. It has two existing empty Combo tracks, not the
  constructed reference packet. Recheck report-slot ownership before launch.
- Main DLIS SHA-256:
  `3ceb9100fd654d710155672a50a9e0f24ce9705db6ef8e424140f29bd02131f7`.
  Repeat DLIS SHA-256:
  `a4a2e91b495172079fc47bc2e9c936f0ab60c9845bbed8e65bf56555a5e82640`.
  Bind both declared inventories and physical revisions; the archived
  completed packet, expected responses and verifier are not provider inputs.
- Proposed runtime: repository-configured Qwen3.6-35B-A3B over the existing
  llama.cpp OpenAI-compatible provider (configuration SHA-256
  `f27b85c925e2edf8cf078ab7a812a94dd9e74a8bff086c40fab62830ef8e0a06`).
  Require 65,536 context, temperature
  zero, thinking disabled, 4,096 output tokens, 60,000 input ceiling plus
  1,440 margin, and zero SDK retries. These are proposed controls, not current
  readiness evidence. General notebook mode does not itself force retries
  to zero; use the existing general composition with the supported provider
  construction override. Verify serialized controls and the physical ceiling
  in the retained capture guard before execution. Do not substitute the scalar
  opt-in or use a different runtime to pass readiness.

## Sequence and limits

1. Use the canonical direct notebook workflow in general reconstruction mode.
   Run the original request once against the fresh scaffold. Require one
   grouped clarification with independent TENS choices for Main and Repeat,
   no authoring publication, unchanged draft bytes, and no exposed executable
   failure. Draft seeding is not an authoring publication.
2. Submit exactly one `continue_clarification` on the same session and
   document: **Use 60B for both passes.** Require host-issued handles resolved
   independently against their source pins. Recompile the original request;
   do not reseed the draft or append the answer to the provider prompt.
3. Expected first pass: one planner, one report worker and two section workers
   per compilation (eight generations total). Cap each compilation at two
   planner, two report and four section generations, including existing
   native corrections: **16 logical / 16 physical maximum** combined.
   No response-agent calls, SDK retries, additional clarification replies,
   manual repair or replay. Stop on unexpected scope, missing or repeated
   clarification, integrity, infrastructure, or admission failure. Require
   exactly one authoring publication after successful continuation and none
   before it.

## Acceptance and custody

Grade CBL-01 through CBL-09 using the existing verifier, then independently
inspect the saved packet and PDF. Require 20 exact presentation bindings,
separate source-scoped 60B TENS references, both CBL presentations and both
VDL rasters, expected track order and reference ownership, report metadata,
three remarks exactly once, and complete heading, Main, Repeat and tail.
Verify printed logging date, both interval bounds and fluid type. Compare
Measured From and Log Measured From against their distinct saved canonical
slots; never populate an unassigned slot by copying the other. Report
first-pass and corrected outcomes separately.

Reuse existing capture, readiness and sealing infrastructure. Retain exact
requests, advertised schemas, first responses and corrections, grouped
clarification and private selection custody, call/transmission and timing
accounting, pre/post bytes, readback, rendered artifacts, and manifest hashes.
Do not advance from this proposal until exact-checkpoint provider-free
capture qualification, execution-environment and non-generative readiness,
and a separately authorized and independently accepted engineering smoke.
The integrated run then needs its own explicit Human Authority, frozen
descriptor and fresh custody namespace. No approvals have been consumed.
