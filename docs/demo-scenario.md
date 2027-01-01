# Reproducible portfolio demonstration

## Offline retrieval comparison

1. Open a PowerShell window in the TrustDoc AI repository with the project
   environment available.
2. Run `python -m ask_document.retrieval_eval`.
3. Save the emitted JSON to `docs/retrieval-benchmark-2027-01.json`.
4. Start the application with `Buka TrustDoc AI.cmd`, open **Model evaluation**,
   and import the JSON result.
5. Show the development and held-out tables at k=1, 3 and 5. Explain that the
   whole-document method retrieves full documents while the other methods
   retrieve passages, so context characters differ.

## Evidence Q&A

Use only a small synthetic document set based on the fixture. Ask one direct
question about a fictional fact, one paraphrased question, one two-fact
question, one absent-fact question and one conflict question. Compare whole,
BM25, semantic and hybrid. Point to passage ID, exact source quote, character
offset and claim verdict. Confirm that an unsupported or unresolved conflict
is withheld.

## Optional local Basalt run

If the already-running local Basalt endpoint is available, set
`TRUSTDOC_LOCAL_BACKEND=basalt`, `TRUSTDOC_BASALT_PORT=8081` and
`TRUSTDOC_BASALT_MODEL=qwen4` in the same PowerShell session before starting
the app. The adapter only probes and calls loopback; it does not start or stop
Basalt. To run the frozen matched evaluation, use
`python -m ask_document.live_eval` and save its JSON output. Clear those three
environment variables when the demonstration ends. The existing Strata
configuration is the default when no backend variable is set.

## Research caveat

This demonstration uses fictional material and one local model. Results are
small-sample engineering measurements, not a legal-domain validation study.
