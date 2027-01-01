# Evaluation protocol

## Frozen retrieval fixture

The synthetic fixture at `fixtures/retrieval/synthetic_benchmark.json` contains
25 fictional questions: 19 development and 6 held-out cases. It covers direct
facts, semantic paraphrases, multi-evidence questions, absent facts,
contradictory sources and ambiguous wording. Every case records its reference
answer, expected answerability, evidence excerpts and source document IDs.
Labels were authored from the fixture text before the final runs. No CUAD or
private documents are used.

Two initial live smoke questions were used to debug the integration. Those
questions are absent from the final held-out split. The final held-out cases
were added after the prompt and numeric conflict safeguard were fixed; they
were not used to tune top-k or retrieval parameters.

Each source includes the same neutral synthetic appendix text so documents
span more than one 1,200-character chunk. The whole-document method returns
whole documents, while lexical, semantic and hybrid methods return passages.
All methods use the same source set and question. At equal top-k, the context
token budget is not equal, so the output reports total context characters next
to recall and MRR.

The offline `whole` method BM25-ranks complete documents. It is distinct from
the pre-existing single-document `/ask` generation baseline, which is preserved
but not measured in this multi-document matrix. For live generation, all four
methods—including whole-document context—use the same `/retrieve` route,
prompt, model, top-k and verification code. This controls generation-path
differences while keeping the legacy `/ask` baseline separate.

The offline matrix compares all four methods at top-k 1, 3 and 5. Evidence
Recall@K is the micro-average fraction of gold evidence excerpts that appear
verbatim in the returned units. MRR is the macro-average reciprocal rank of the
first returned unit containing any gold excerpt, over questions with labeled
evidence. A retrieval failure means an answerable or conflict case returns no
gold evidence; a partial case returns some, but not all, required excerpts.
Unsupported questions are excluded from recall/MRR and separately report how
often a method returned any candidate context.

Warm retrieval latency measures `search()` after the MiniLM worker is loaded;
the embedding worker cold-start time is reported separately. p50 and p95 use
nearest-rank percentiles over one measured search per case/method/top-k. These
are local synthetic-fixture timings, not production service-level guarantees.

## Matched live generation

The live run uses the six frozen held-out questions, top-k 3, all four retrieval
methods, the same TrustDoc `/retrieve` path and one local Basalt model
identifier. It records per-run application status, exact answer match, token
F1, source-offset citation validity, claim verdict agreement with the expected
outcome, retrieved evidence fraction and end-to-end latency. Correct
abstention, unsupported-answer and false-abstention rates use the fixture's
pre-authored `expected_abstain` labels.

Answer exact match is measured only for expected-answerable cases; abstentions
among those cases count as failures. Mean token F1 is calculated on
non-abstained answerable outputs. Citation validity is the fraction of emitted
claims whose quote exactly matches the cited document slice. Claim support
correctness is the fraction of emitted claim verdicts matching the expected
case outcome; cases where no claim is emitted contribute no claim observation
but still contribute to abstention metrics.

The live metrics characterize this local model and small synthetic set only.
They do not establish general legal-document accuracy. The numeric contradiction
guard detects a narrow class of competing numeric statements with shared terms;
it is not a general contradiction or entailment system.
