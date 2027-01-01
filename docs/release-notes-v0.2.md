# TrustDoc AI v0.2 — Portfolio release notes

**Status:** Release candidate, pending owner release authorization
**Date:** 1 January 2027

## Highlights

- Evidence Studio combines source text, retrieval controls, cited passages,
  claim-level support outcomes, and source-offset highlighting.
- Retrieval supports whole-document baseline, BM25, cached local MiniLM, and
  reciprocal-rank hybrid fusion with configurable top-k.
- The evaluation workbench loads checked-in synthetic retrieval and matched
  local Qwen results, including per-method measures and limitations.
- The fictional two-document demo exercises superseding evidence, local
  generation, claim verification, citation navigation, and abstention.
- Basalt/Qwen `qwen4` compatibility was verified through the existing adapter.
  Strata remains the default provider.

## Evaluation evidence

- Full regression suite: **766 passed**.
- Synthetic retrieval: **25 questions** (19 development, 6 held out), four
  methods, and top-k 1/3/5. Held-out Recall@3 and MRR were each 100% for all
  methods on this small fixture.
- Matched local generation: **24 runs** across six held-out questions and four
  retrieval methods. Exact normalized answer match was 0.0%; mean token F1
  58.6%; citation validity 100%; claim-verdict agreement 88.5%; correct
  abstention 91.7%; unsupported-answer rate 8.3%; false-abstention rate 0%.
  End-to-end latency p50/p95 was 4.94/10.66 seconds.
- No fine-tuning experiment was completed. These results do not establish
  production readiness, legal reliability, or generalisation.

## Validation

The existing Python 3.12.10 environment reported Ruff checks passed, 46 files
already formatted, mypy with no issues in 51 source files, and `pip check` with
no broken requirements. No dependency installation was needed.

## GitHub release notes

TrustDoc AI v0.2 is a local evidence-grounded document intelligence portfolio
candidate. It provides a polished Evidence Studio workflow on the existing
backend, passage-level lexical/semantic/hybrid retrieval, source-linked claim
checks, and a dashboard for frozen synthetic retrieval and matched local
generation results. The demo uses fictional documents and local inference.

The candidate passed 766 tests. On the small 25-question synthetic retrieval
set, every method scored 100% held-out evidence Recall@3 and MRR. In 24 matched
Qwen generation runs, exact normalized answer match was 0.0%, token F1 was
58.6%, citation validity was 100%, claim-verdict agreement was 88.5%, correct
abstention was 91.7%, unsupported-answer rate was 8.3%, and p50/p95 latency was
4.94/10.66 seconds. No fine-tuning was completed. These small synthetic results
do not show production readiness or generalisation; citation validity does not
guarantee claim correctness. The exact release allowlist governs publication.
