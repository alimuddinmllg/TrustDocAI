# Retrieval and claim verification

## Application flow

The existing browser session holds loaded document text and PDF page-start
offsets. Evidence Q&A sends those documents and its question to the local
`POST /retrieve` route. The route validates bounds, builds stable passages and
source coordinates, ranks them, and asks the existing local model adapter to
extract claims from retrieved passages. The separate `/ask` route remains the
whole-document baseline.

Passage IDs are derived from the document ID, deterministic passage number,
and half-open source offsets. Chunking uses a 1,200-character target with a
160-character overlap and prefers nearby sentence or line boundaries. PDF page
numbers are mapped from the page-start offsets supplied by the existing PDF
reader.

## Ranking

BM25 provides the lexical baseline. Semantic mode uses the locally cached
`sentence-transformers/all-MiniLM-L6-v2` checkpoint via an isolated Python
worker that imports already installed PyTorch and Transformers packages. It
forces Hugging Face offline mode, loads only local files, disables remote code,
and runs on CPU. Passage vectors are kept in a bounded in-memory cache for the
application session. No provider is contacted for embeddings.

Hybrid mode combines lexical and semantic ranks with reciprocal rank fusion
(`k=60`). All modes accept top-k from 1 through 10. Whole-document mode keeps
each source document intact for comparison; the legacy single-document `/ask`
path is unchanged.

## Verification and limits

The answer-generation prompt requests atomic claims, a passage ID and an exact
quote for each claim. The delivered answer is reconstructed from those claims,
so extra unclaimed narration is discarded. The server checks that the quote
exists in the identified retrieved passage before preserving its document and
source-offset provenance. A local model assesses the claim using the cited
quote and all retrieved passages. A conservative deterministic guard also
detects competing numeric values across relevant clauses in different source
documents. Only claims labeled supported are included. Malformed assessments
and citation mismatches become insufficient evidence; if no supported claim
remains, the route abstains.

These model labels are not proof of truth, entailment remains fallible, source
documents may be wrong, and a supported excerpt may omit context. The numeric
guard is narrow and is not a general contradiction detector. The UI displays
these limitations. See the live evaluation report for measured answer,
citation, support and abstention behavior.

## Evaluation protocol

`fixtures/retrieval/synthetic_benchmark.json` is purpose-written fictional
content with 25 labeled cases. The offline evaluation compares whole-document,
BM25, MiniLM and hybrid at top-k 1, 3 and 5, with development and held-out
reports. It reports evidence Recall@K, MRR, latency and retrieval failures.
`ask_document.live_eval` runs matched local generation at top-k 3 through the
same `/retrieve` route and reports answer exactness/F1, citation validity,
claim verdict agreement and abstention behavior. Both JSON outputs can be
imported in the existing evaluation dashboard.

## Provider boundary

Generation still uses the existing `ask_document.model.Strata` OpenAI-style
loopback adapter. Its default model ID, port and startup behavior are unchanged.
For Basalt, environment settings opt into a different model ID and port while
disabling autostart. The currently configured Basalt 0.11.0 endpoint on
`127.0.0.1:8081` returned model ID `qwen4` and the response structure expected
by the adapter. No AEN provider interface was changed. The cached MiniLM
worker remains a separate offline embedding component.

The workbench reads non-secret adapter configuration from the session-keyed
`GET /info` route and connection state from `GET /state`. The checked-in
synthetic retrieval and live-evaluation reports are exposed by fixed,
read-only `GET /evaluation/retrieval` and `GET /evaluation/live` routes. These
routes do not invoke a model or accept document paths.
