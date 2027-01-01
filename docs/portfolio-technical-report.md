# TrustDoc AI: technical portfolio report

**Evaluation date:** 1 January 2027
**Scope:** Local, synthetic retrieval and evidence-verification MVP

## System

TrustDoc AI preserves its existing whole-document Q&A and UI. The added
Evidence Q&A route deterministically chunks loaded documents, retains source
offsets and PDF page coordinates, and supports BM25, cached local MiniLM,
reciprocal-rank hybrid and whole-document retrieval. Generated claims must
carry an exact quote and passage ID. Citation offsets are checked against the
original source text. The local model assesses support; a narrow deterministic
guard withholds single numeric claims when relevant passages in different
documents give competing values. Claims without adequate evidence are
withheld.

The existing `Strata` adapter remains the default. An opt-in configuration
selects an already-running loopback Basalt endpoint and model ID with
autostart disabled. The local Basalt 0.11.0 configuration uses model ID
`qwen4`, backed by `models/Qwen4-35B-A3B-abliterated-UD-IQ4_XS.basalt`, at
`127.0.0.1:8081`; no API key is configured. Compatibility was verified using
a synthetic OpenAI-compatible
`/v1/chat/completions` request. The response exposed string
`choices[0].message.content` and `finish_reason=stop`. The run did not start or
stop Basalt, and made no external requests.

## Offline retrieval experiment

The frozen, purpose-written fixture contains 25 cases: 19 development and 6
held out. It includes direct and paraphrased questions, multi-evidence
questions, missing facts, conflicts and ambiguity. Top-k values 1, 3 and 5
were declared in advance. Evidence Recall@K counts gold evidence excerpts
returned verbatim; MRR measures the first relevant evidence unit. Warm search
latency excludes the separately reported MiniLM worker cold start. See the
complete per-case results in `retrieval-benchmark-2027-01.json`.

On the six held-out questions, all four methods reached **100% evidence
Recall@3** and **100% MRR**. At k=1, evidence recall was 85.7% for each method;
MRR was 100% because every question retrieved at least one gold item at rank
1, while some multi-evidence cases lacked their second item. At k=3, p50/p95
warm retrieval latency was 0.73/0.74 ms whole-document, 0.86/0.86 ms BM25,
1.30/1.31 ms semantic, and 1.18/1.19 ms hybrid. MiniLM worker cold start was
about 5.2 seconds.

At k=3, mean returned context was approximately 5,345 characters for
whole-document, 2,982 for BM25, and 3,580 for semantic/hybrid. Equal top-k is
not an equal token budget: whole-document retrieval ranks document units,
while the other methods rank passages. The perfect held-out retrieval result
comes from six small synthetic questions and is not a general performance
claim.

The offline whole-document method is BM25 ranking over complete documents,
not the legacy single-document `/ask` generation route. In the live comparison,
all retrieval modes use the same `/retrieve` generation and verification path;
only the ranked context units differ.

## Matched live-generation experiment

The final live experiment used all six frozen held-out questions, top-k 3, one
Basalt `qwen4` model, one fixed TrustDoc prompt path, and the actual
`/retrieve` endpoint. Each method was run against the same questions. Full
rows and per-method aggregates are in `live-evaluation-final-2027-01.json`.

Across 24 runs, exact normalized answer match was **0%**; mean token F1 was
**58.6%**. Citation validity was **100%** of emitted claim citations, and
evidence Recall@3 was **100%**. Claim-verdict agreement with the prewritten
case outcome was **88.5%** overall. Correct abstention was **91.7%** (11/12
expected-abstain runs), unsupported answering was **8.3%** (1/12), and false
abstention on answerable cases was **0%**. End-to-end p50/p95 latency was
**4.94/10.66 seconds**.

At k=3, whole-document and BM25 each had 100% emitted-claim verdict agreement
and 100% correct abstention on this small set. Semantic had 71.4% claim-verdict
agreement and 100% correct abstention. Hybrid had 85.7% claim-verdict
agreement and 66.7% correct abstention: one conflict case included an
irrelevant but locally supported statement and was returned as partial. The
numeric guard improves numeric disagreements but does not detect every
conflict or every unresponsive claim.

Exact answer match is intentionally strict and does not award credit for
paraphrase. The moderate token F1 reflects both phrasing differences and
additional detail. Valid source slices do not establish that every answer
claim is relevant or semantically correct. These measurements are not legal
advice, calibration evidence or a clinical-style safety claim; they are a
small engineering benchmark on fictional text.

## Fine-tuning feasibility

The machine has an NVIDIA GeForce RTX 5060 Ti with 16 GiB VRAM, and local
PyTorch, Transformers, Accelerate and Datasets are present. PEFT, TRL and
bitsandbytes are absent. The named Day 1 Qwen2.5-0.5B-Instruct cache and any
local adapter/checkpoint files were not found. The available Basalt Qwen4
35B-A3B IQ4_XS model is a 33.99 GB serving artifact, not the missing Hugging
Face training checkpoint. No training was run.

A minimum research pilot could use a locally available 0.5B instruction model
with rank-8 LoRA, alpha 16, dropout 0.05, maximum sequence length 512, batch 1
with gradient accumulation 8, seed 42, and two epochs over approximately 160
synthetic train examples with 40 development examples. A held-out set should
be excluded from prompt and hyperparameter selection. Run the base and adapted
model with matched prompt, decoding, retrieval and verification settings.
Planning estimate after all prerequisites are present: roughly 15–60 minutes
for local setup checks, two short training epochs, evaluation and artifact
review on the RTX 5060 Ti. This is an unmeasured estimate, not a training
result; actual throughput depends on the checkpoint, attention kernels,
sequence packing and Windows training backend. PEFT, compatible weights and an
owner-approved installation or cache path are prerequisites.

## Engineering validation

The final verified regression run for this portfolio candidate passed **766 tests**. Scoped Ruff checks and
format validation passed, mypy reported no issues in 51 source files, and `pip check`
reported no broken requirements. The single inline dashboard script and the
fixture plus both result JSON files parsed successfully. No dependency was
installed.

## Reproducibility and next research

The offline retrieval script uses the checked-in fictional fixture and cached
MiniLM model. The matched live script requires an already-running compatible
Basalt endpoint; it neither starts the service nor downloads models. Run
instructions are in `demo-scenario.md`.

Next work should improve answer exactness and relevance, strengthen general
contradiction detection beyond numeric conflicts, extend held-out cases with
independent annotators, and report confidence intervals across repeated
queries. A LoRA comparison should follow only after training dependencies and
model weights are available locally.
