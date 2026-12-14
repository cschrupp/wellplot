# CBL-CONSTRUCT Qwen4 Scientific Campaign 002 Proposal

Status: **PROPOSED_NOT_AUTHORIZED; NOT LAUNCHABLE.** Campaign 001 remains a
terminal `INCONCLUSIVE / PROVIDER` result with consumed authority and a closed
namespace. This proposal binds the same exposed development case to a fresh,
proposed authority and namespace. It is not an unseen-case evaluation and does
not authorize credentials, endpoint access, or generation.

## Bounded question

Determine whether the existing canonical notebook transaction can complete
the frozen `D4-C01:C01` CBL-CONSTRUCT request when each generation is allowed a
maximum of 16,384 output tokens instead of 4,096. The common per-generation
output ceiling is the only intended experimental variable. Do not infer the
discarded response or actual generated-token count from Campaign 001: its
provider returned HTTP 502 with `finish_reason=length`, and no usable content
or usage was returned.

Campaign 002 reuses the same development case after Campaign 001's provider
failure. It cannot establish performance on an unseen case or generalized CBL
competence.

## Proposed authority binding

- Proposed authority: `HA-CBL-CONSTRUCT-QWEN4-SCIENTIFIC-002`.
- Proposed namespace: `wellplot-cbl-construct-qwen4-scientific-live-002`.
- Both identifiers remain unallocated and unauthorized. Recheck namespace
  freshness and bind a credential-free descriptor only after independent
  acceptance and explicit Human Authority.
- Accepted implementation baseline: `452d2d5f46cd9fd8aa886a68164a3d714b00ea04`.
  The current corrective is a working-tree candidate based on that commit, not
  a committed executing checkpoint. Any eventual descriptor must bind the
  independently accepted, committed successor.
- Original Campaign 001 proposal remains unchanged at
  `docs/research/WELLPLOT_CBL_CONSTRUCT_QWEN4_SCIENTIFIC_PROPOSAL.md`,
  SHA-256
  `d115f445eb00a6a035edbedeb2efe854411b4990cd168cc123ebc1ba34a43409`.
- This successor proposal's raw-file digest is an external authorization pin
  and must be bound by the descriptor; it is not self-referenced here.

## Frozen scientific inputs

- Population: exactly `D4-C01:C01` from
  `tests/fixtures/nlp_d4_live_cases.json`, SHA-256
  `f710581831b29dcd7ab321dd91afc5dd2b4e40b729161f969f8802f3f7a84298`.
- Gold/verifier fixture:
  `tests/fixtures/nlp_d4_live_gold.json`, SHA-256
  `99ba5fc73dfd95d67c8a909cb75325a84ff1bbccc724fa524d7850f306d02968`.
- Frozen request UTF-8 SHA-256:
  `5ef3a1e528b2e539dcd895ec09767547151a7706eff911a99cc050c61d7d8f3c`.
- Clarification, verbatim: `Use 60B for both passes.` Resolve both issued
  selection handles independently against their pinned source inventories.
- Starting scaffold:
  `tests/fixtures/cbl_engineering_smoke_003_starting_scaffold.log.yaml`,
  SHA-256
  `97837ceec78f1028adb454589de9e7d6748d9d9adb32ac65aefe094122d3eeb8`.
- Main source `CBL_Main.dlis`, SHA-256
  `3ceb9100fd654d710155672a50a9e0f24ce9705db6ef8e424140f29bd02131f7`.
- Repeat source `CBL_Repeat.dlis`, SHA-256
  `a4a2e91b495172079fc47bc2e9c936f0ab60c9845bbed8e65bf56555a5e82640`.
- Preserve all existing request, source, physical-channel and document
  revision pins. Expected values remain solely in the existing gold/verifier
  inputs, never in model-facing context.

## Runtime and generation contract

Retain the accepted remote runtime identity:

- Provider: `openai_compat`; endpoint `http://192.168.2.140:8080/v1`.
- Model: `qwen4-35b-a3b-ud-q4_k_xl`.
- Build: `PolyStrata 0.1.66`; active context 65,536; one slot.
- Model-path fingerprint:
  `d1e1fcee8e4ed5e52f4cd8958e5440c95cf1a9079d8090736156b61e63ad08c5`.
- Chat-template SHA-256:
  `50383841da44f207c2963a785171af043576cd160e905140878537cf72dd4e78`.
- Runtime-defaults SHA-256:
  `2e086e33a95c7d0b2077a1ffc7185fc47e261cec3ec4b23e637722892bc68b4e`.
- Project config SHA-256:
  `14357a627f060572e73a822ab9efe9ed3a6cca6727b7247361a2a5adfa5bd498`.
- GGUF byte identity remains unavailable; do not infer it.
- Temperature `0`, thinking disabled with
  `chat_template_kwargs.enable_thinking=false` and `reasoning_effort="off"`,
  zero SDK retries, and the existing 900-second timeout.
- Serialize `max_completion_tokens=16384` for every planner and worker
  generation in both compilation phases. Do not change any other serialized
  control, prompt, schema, role, or provider mechanism.

## Evidence and context sizing

The provider-free canonical rehearsal captured the exact serialized requests
for both phases. Initial and continuation request sizes were identical per
role. Maximum exact UTF-8 request-body size was 59,175 bytes (report worker);
the largest message-content sum was 49,525 bytes. These byte counts are not
token counts and are not directly comparable to the context-token limit.

No Qwen4 tokenizer is available locally. The available tokenizer is the
Qwen3-0.6B embedding tokenizer, SHA-256
`def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a`, version
0.22.2. Its estimates are only a Qwen3 proxy, not Qwen4 measurements. The
largest untemplated message-plus-schema proxy was 21,127 tokens; adding the
16,384 output allowance gives 37,511 proxy tokens, nominally 28,025 below the
65,536 context. This indicates no obvious proxy-based capacity conflict but
does not prove Qwen4's exact templated context usage. Do not truncate any
request content or claim the proxy is exact.

The synthetic successful response payloads used by the rehearsal measured:

| Response role | UTF-8 bytes | Qwen3 proxy tokens |
| --- | ---: | ---: |
| Planner | 4,782 | 1,485 |
| Report worker | 2,406 | 777 |
| Main Pass section worker | 3,188 | 1,185 |
| Repeat Pass section worker | 3,190 | 1,184 |

The same role payloads were used in both compilation phases. No native
correction request occurred in the successful rehearsal; its correction
prompt size was therefore not measured. The 16,384 output allowance, rather
than fixture-response size, is used for the prompt-plus-output estimate.

The accepted planner instruction asks the model to represent compiled facts,
while the wire contract carries task-level requirements and the host attaches
compiled ownership/scope. The compact valid synthetic plan passes existing
coverage validation without enumerating all 140 compiled facts. Exhaustive
serialization is not shown to be required. Whether the instruction tension
caused Campaign 001's length failure remains unconfirmed; redundant planner
serialization is an open causal hypothesis, not a finding. Prompts and
schemas remain frozen.

## Execution and acceptance

Reuse the existing canonical D5 launcher, D5 custody and observation,
`D4CampaignAdapter`, `DirectNotebookSession`, compilation, grouped
clarification, report/section workers, reconciliation, publication, reload,
rendering, and CBL-01 through CBL-09 verification. Do not add a provider
mechanism, adaptive token budget, semantic fallback, or alternate workflow.

One notebook run and one clarification continuation. No publication before
continuation; at most one authoring publication attempt. Preserve the existing
generation ceilings:

| Role | Per compilation maximum | Aggregate maximum |
| --- | ---: | ---: |
| Planner | 2 | 4 |
| Report worker | 2 | 4 |
| Section worker | 4 | 8 |
| Response agent | 0 | 0 |
| **Logical generations / physical attempts** | **8** | **16** |

First-pass expectation remains eight total generations across both phases
(planner 2, report 2, section 4); corrections may use only the existing
ceilings. SDK retries remain zero.

Require grouped Main/Repeat ambiguity, unchanged seed and zero publication
before continuation; exact independently resolved 60B TENS physical
references; complete 20-binding packet; report/remarks and section ordering;
track structure and widths; labels, units, scales, direction, colors, styles,
overlays and VDL rasters; canonical publication; source/document freshness;
saved-state reload; native sample retrieval; actual report and section
rendering; preservation; and CBL-01 through CBL-09 verifier success. Stop on
the first ambiguity, stale/invalid selection, missing requirement, scope or
budget excess, admission/execution/readback/render/custody failure. No replay,
manual repair, second clarification, other population, holdout, production
publication, or C2/S04/S05 activation.

## Custody fingerprints

- Accepted production manifest SHA-256:
  `74078e39fe015ae41aef033a0003bae56d18f6620a5cb3f47e0e2f52f1c0eaee`.
- Candidate scientific harness bundle SHA-256:
  `064c2b893343c65f00a79e4b8c62875e34e1c3ab137f5e6f71400544dd614bb8`.
- Harness components: D4 adapter
  `958b49b48feae789039287a01cc191ff7f9900ebbfae7c2f75c4deae4c496d43`;
  D5 runner
  `a2e550c51a125afab16a7a8f36e4d29fd49e295479c922e92513681617d1a978`;
  launcher
  `198acdf78f213fb67ea1693120a2b55bc0935981ec0b404b5b256d8136a2f206`;
  rehearsal test
  `b4c4b7047e1d9eaa2aec09273dc5e5560742590b181b24b16039ab19292b8743`.
- Campaign 001 archive SHA-256
  `bd562d415c7fde634dd006d208b771c29a15e26a7ee76cebbd13c271641dabef`;
  terminal SHA-256
  `d5939c39ac9b2645dfe29d4185760d51ef21bad96012a801ed71f4de7f99eab6`;
  model-I/O SHA-256
  `aa76646d73587bbf32a94591a65e02bb2db10234ac9b5f4476095edccb455acf`.
  Archive custody was independently accepted. Preserve all Campaign 001 bytes
  and its consumed authority.

This proposal and its output ceiling are unallocated and unauthorized until
independent review and fresh Human Authority. Keep `well_log_os-bdn.7` in
progress. No endpoint contact or credential access was used for this
corrective. DRIFT_CHECK: PASS.
