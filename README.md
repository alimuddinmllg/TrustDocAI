# TrustDoc AI

TrustDoc AI is a local document-intelligence application and research portfolio
project. It combines source-aware question answering, deterministic passage
retrieval and claim-level evidence verification while preserving the existing
whole-document question path and dashboard.

## Capabilities

- Whole-document baseline, BM25 lexical, cached MiniLM semantic and reciprocal
  rank fusion retrieval with configurable top-k.
- Stable document/passage IDs, source character offsets and PDF page provenance.
- Claim extraction, exact quote checks, supported/contradicted/insufficient
  outcomes, numeric source-conflict fail-safe and evidence-aware abstention.
- Synthetic retrieval evaluation at multiple top-k settings and matched local
  generation evaluation with the existing TrustDoc `/retrieve` flow.
- Local-only model and embedding calls; no paid APIs are used.

## Run the application

On the authorized Windows development machine, use `Buka TrustDoc AI.cmd`.
The default generation adapter remains Strata. To use an already-running local
Basalt server, set these variables in the same PowerShell session before
starting the app:

```powershell
$env:TRUSTDOC_LOCAL_BACKEND = "basalt"
$env:TRUSTDOC_BASALT_PORT = "8081"
$env:TRUSTDOC_BASALT_MODEL = "qwen4"
```

The Basalt option probes and calls loopback and does not start or stop the
server. Clear the variables to restore the default Strata configuration. The
current verified local Basalt response uses the OpenAI-compatible
`/v1/chat/completions` shape and model ID `qwen4`.

Semantic retrieval uses the cached `sentence-transformers/all-MiniLM-L6-v2`
checkpoint with already-installed PyTorch and Transformers, in a local CPU
worker with offline model loading. It does not download a model. Select BM25 or
whole-document retrieval if the cache or runtime is unavailable.

## Reproduce evaluation

Run `python -m ask_document.retrieval_eval` for the frozen 25-case synthetic
retrieval matrix at top-k 1, 3 and 5. The output separates development and
held-out cases and reports evidence Recall@K, MRR, retrieval failures, context
characters and warm p50/p95 latency. Import its JSON in **Model evaluation**.

For matched local generation, use an already-running Basalt endpoint and run
`python -m ask_document.live_eval`. The six frozen held-out cases are evaluated
at top-k 3 across all four retrieval methods through TrustDoc's actual
`/retrieve` route. The output reports answer exact match and token F1, citation
validity, claim-verdict agreement, unsupported answers, correct/false
abstentions, evidence retrieval and latency. Import its JSON in the same
dashboard. Review per-case rows and limitations before drawing conclusions.

All benchmark text is fictional. The small fixture does not establish legal
domain validity or general model accuracy. Numeric contradiction detection is
a narrow safeguard; model judgements and citation support remain fallible.
Whole-document top-k counts documents while retrieval top-k counts passages,
so the methods do not consume equal context at equal k.

## Portfolio artifacts

- [Retrieval and verification architecture](docs/retrieval-architecture.md)
- [Evaluation protocol](docs/evaluation-protocol.md)
- [Architecture diagram](docs/architecture.mmd)
- [Reproducible demonstration](docs/demo-scenario.md)
- [Exact release file allowlist](docs/release-file-allowlist.txt)
- [Release manifest](docs/release-manifest.md)
- [Technical portfolio report](docs/portfolio-technical-report.md)
