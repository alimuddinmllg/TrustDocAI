# TrustDoc AI v0.2 — Evidence Workbench

TrustDoc AI is a local document-intelligence application and research portfolio
project. It combines source-aware question answering, deterministic passage
retrieval and claim-level evidence verification while preserving the existing
whole-document question path and dashboard.

> Portfolio release candidate: verified on 1 January 2027. The bundled
> experiments are small synthetic evaluations; they are not evidence of
> production readiness or generalisation.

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
The default generation adapter is Basalt at `127.0.0.1:8081` with model ID
`qwen4`. It connects only to an already-running local server and does not
start or stop it. These variables can also be set explicitly in PowerShell:

```powershell
$env:TRUSTDOC_LOCAL_BACKEND = "basalt"
$env:TRUSTDOC_BASALT_PORT = "8081"
$env:TRUSTDOC_BASALT_MODEL = "qwen4"
```

The current verified local Basalt response uses the OpenAI-compatible
`/v1/chat/completions` shape and model ID `qwen4`. Set
`TRUSTDOC_LOCAL_BACKEND=strata` to use the preserved Strata adapter.

Semantic retrieval uses the cached `sentence-transformers/all-MiniLM-L6-v2`
checkpoint with already-installed PyTorch and Transformers, in a local CPU
worker with offline model loading. It does not download a model. Select BM25 or
whole-document retrieval if the cache or runtime is unavailable.

The workbench includes Overview, Document library, Document review, Evidence
Studio, Compliance checklist, Experiment lab, Model evaluation, and Settings.
Overview provides a one-click fictional two-document case with a superseding
amendment, so retrieval, claim checks, citations, and source highlighting can
be demonstrated without loading private files. The Evidence Studio keeps the
question controls, results, and source viewer together.
Document Review provides a split source preview and review panel. It extracts
readable source passages with offsets, supports evidence Q&A and linked source
highlights, and records reviewer status and notes. Passage extraction is not
legal analysis. Workspace changes are checkpointed locally for recovery.
Provider status comes from the local adapter. The evaluation page loads the
checked-in synthetic retrieval and matched-generation JSON through fixed
read-only local routes. See the [demonstration guide](docs/demo-scenario.md)
for the fictional evidence workflow and research limitations.

## Workspace recovery

The workbench automatically saves documents' extracted text, questions, results,
review decisions, draft notes, checklist statuses and experiment plans to a local
SQLite database. Restarting the workbench restores the latest saved point.
The default Windows location is `%LOCALAPPDATA%\TrustDocAI\workspace.sqlite3`.
The original uploaded files are not copied. To read a different PDF page range
after recovery, select the original PDF again.

Settings → Workspace recovery offers manual checkpoints, the last five recovery
points, backup download/import, and deletion of saved workspace data. The
database and backups contain document text in plaintext. Protect your Windows
account and backup files. Removing a document from the current workspace can
leave it in earlier recovery points. Use **Delete saved workspace** to remove
the saved history.

The sidebar shows the save status. Changes pending at the instant of a crash
may be lost before the next checkpoint completes. A failed save is reported.
If another tab has saved a newer revision, download a backup and use **Reload
latest saved workspace** to resolve the conflict. Shutdown is available only
in Settings and asks for confirmation.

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

## Measured results

The frozen retrieval benchmark has 25 fictional labeled questions (19
development, 6 held out), four retrieval methods, and top-k values 1, 3, and 5.
At held-out top-k 3, all four methods reached 100% evidence Recall@K and MRR.
These six questions are too few to support a general performance claim.

The matched local-generation evaluation has 24 runs (six held-out questions
across four retrieval methods) using Basalt/Qwen `qwen4`. Aggregate results:

| Measure | Result |
| --- | ---: |
| Exact normalized answer match | 0.0% |
| Mean token F1 | 58.6% |
| Citation validity | 100.0% |
| Claim-verdict agreement | 88.5% |
| Correct abstention | 91.7% (11/12 expected-abstain runs) |
| Unsupported answer rate | 8.3% (1/12 expected-abstain runs) |
| False abstention rate | 0.0% |
| End-to-end latency p50 / p95 | 4.94 s / 10.66 s |

Citation validity checks whether cited source slices match their provenance;
it does not prove that every claim is relevant or semantically correct. The
system has not completed a fine-tuning experiment. The full protocol, per-case
outputs, and limitations are in the linked evaluation artifacts above.

## Architecture

The existing Python workbench serves its HTML interface and local JSON routes.
Documents are parsed into stable passage records with source offsets and page
references. Retrieval can use whole-document BM25, passage BM25, cached local
MiniLM embeddings, or reciprocal-rank hybrid fusion. The `/retrieve` route
passes selected context to the configured adapter, validates claim citations
against source spans, and applies evidence-aware abstention plus a narrow
numeric conflict safeguard. See the [architecture diagram](docs/architecture.mmd)
and [retrieval design](docs/retrieval-architecture.md). Human review remains
necessary.

## Reproducible synthetic demo

1. Start the local workbench with `Buka TrustDoc AI.cmd`.
2. In Overview, choose **Load synthetic demo**. This creates only the fictional
   agreement and amendment in the current browser session.
3. In Evidence Studio, use the prefilled incident-notification question with
   Hybrid and top-k 3. Review the claims and follow a cited source to see the
   source-offset highlight.
4. Open Model evaluation to inspect the bundled retrieval and live-generation
   reports. No experiment is rerun by opening the dashboard.
5. Open Experiment lab to see completed evaluation work and the explicitly
   uncompleted LoRA experiment.

See [demo scenario and local setup](docs/demo-scenario.md) for uploaded
agreement/amendment review steps and session limitations.

## Validation

Current working-tree validation after the recovery changes: **780
passed**. Ruff lint and formatting passed (65 files), mypy reported no issues
in 53 source files, and `pip check` reported no broken requirements. The
checks used the existing Python 3.12.10 environment; no dependencies were
installed. These changes have not been published as a new release.
