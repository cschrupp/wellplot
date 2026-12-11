# CBL-CONSTRUCT Qwen4 Successor Proposal

Status: **proposed; no smoke or scientific generation authorized**. PCA-06 and
Q-12 are accepted and closed at the qualified saved-packet scope. Broader S06
remains open; C2 remains non-executing.

## Frozen executable and inputs

- Executable source checkpoint: `01eafbcc5f6b4ae4c044fd67db4c7057a06ead90`.
  Preparation commits after it are documentation-only; production attestation
  and source-tree comparison are recorded in
  [Qwen4 readiness](WELLPLOT_CBL_CONSTRUCT_QWEN4_READINESS.json).
- Preserve the prior Qwen3 proposal unchanged. This successor changes only the
  proposed serving runtime and binds a separate engineering smoke prerequisite.
- Scientific request: only `D4-C01:C01`, SHA-256
  `5ef3a1e528b2e539dcd895ec09767547151a7706eff911a99cc050c61d7d8f3c`.
- Starting scaffold SHA-256:
  `97837ceec78f1028adb454589de9e7d6748d9d9adb32ac65aefe094122d3eeb8`.
- Main and Repeat DLIS SHA-256 values remain
  `3ceb9100fd654d710155672a50a9e0f24ce9705db6ef8e424140f29bd02131f7` and
  `a4a2e91b495172079fc47bc2e9c936f0ab60c9845bbed8e65bf56555a5e82640`.
- Retain the exact clarification response: **Use 60B for both passes.**
- Preserve all accepted CBL-01–09 criteria and the 16-generation/16-physical-
  attempt ceiling. The first request must return grouped Main/Repeat TENS
  ambiguity without publication; continuation resolves both independent
  handles against their source pins and publishes once. Stop on first
  unsuccessful transaction.

## Proposed runtime

Use the existing remote Qwen4-35B-A3B serving instance at
`http://192.168.2.140:8080/v1`; do not change server settings, download weights,
or load the model/tokenizer on the development workstation. Fresh non-generative
identity observed the model alias `qwen4-35b-a3b-ud-q4_k_xl`, serving build
`PolyStrata 0.1.66`, one slot and 65,536 context. The server did not expose a
weight digest or architecture field. Keep these as identity limitations, not
inferred facts.

The template advertises `enable_thinking` and `reasoning_effort` controls. Use
`chat_template_kwargs.enable_thinking=false` and `reasoning_effort="off"`;
the template does not support the value `none`. Override runtime defaults on
every generation: temperature `0.0`, `max_completion_tokens=4096`, and SDK
`max_retries=0`. Do not modify `config/wellplot.yaml`; pass these values through
the existing canonical provider construction and notebook composition.

Provider-free qualification proves that the local SDK emits a strict
`response_format.type=json_schema` body with these controls and can parse the
mock typed response. It does **not** prove that the remote service accepts or
enforces JSON Schema, the output cap, or reasoning controls. Those remain
explicit engineering-smoke acceptance criteria. The server exposes no
non-generative tokenization/template endpoint; prompt token counts are not
estimated or used to optimize context. Capture actual per-call usage from
authorized generation responses when available, otherwise mark it
`NOT_EXPOSED`. Preserve the 60,000 input + 4,096 output + 1,440 margin
allocation within 65,536 context.

## Engineering smoke gate

The separate, unapproved descriptor is
[WELLPLOT_CBL_CONSTRUCT_ENGINEERING_SMOKE_PROPOSAL.json](WELLPLOT_CBL_CONSTRUCT_ENGINEERING_SMOKE_PROPOSAL.json).
It uses a fresh disposable copy of the accepted scaffold and one development
request that combines a report well-name assignment with the uniquely
inspected Main-pass CBL curve. It exercises the canonical general planner,
report worker, section worker, publication, readback and render path without
loading the full scientific population. Its ceiling is six logical and six
physical attempts, one publication, and no response-agent call. It is not the
scientific request and grants no permission to generate.

The local environment and non-generative runtime identity checks passed. The
17 selected provider-free tests passed, and an isolated SDK mock captured the
requested controls. However, the full mixed planner/report/section capture and
custody path is **not qualified**: the existing D4 `CountingBackend` stopped
the provider-free canonical sequence at its specialist observation boundary
before any HTTP request. The readiness record preserves this failure and
distinguishes the isolated serialization evidence from end-to-end capture
qualification. The engineering smoke descriptor remains blocked and must not
be launched until the existing canonical mixed-role capture path passes
provider-free qualification. No remote generation has occurred. The runtime
does not expose a verified prompt-tokenization endpoint, so prompt token
counts remain unavailable; they are not estimated from character counts.

## Scientific progression after smoke acceptance

Only after that smoke is independently accepted should a fresh explicit
Human Authority authorize the integrated CBL campaign in a new namespace.
Rebind the exact executable, accepted smoke evidence, unchanged runtime
identity, frozen inputs and current worktree allowlist. Execute the original
request once, then submit the one frozen clarification on the same notebook
session. Preserve exact source-scoped TENS references, all worker/model
exchanges, schemas, corrections, token usage and timings, document revisions,
one-publication accounting, reload, rendering, and CBL-01–09 verification.
Do not execute the campaign under this proposal or the engineering-smoke
authority.

DRIFT_CHECK: PASS. Active objective: prepare a bounded, separately authorized
engineering smoke for the accepted CBL executable and then gate the frozen
integrated CBL campaign on independent smoke acceptance. No generation,
production change, or campaign authority was consumed.
