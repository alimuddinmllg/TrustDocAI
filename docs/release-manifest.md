# TrustDoc AI v0.2 portfolio release candidate manifest

The exact release scope is recorded in `docs/release-file-allowlist.txt`. Stage
only those paths after validating that each exists and that the staged path set
matches the file exactly. The list includes the complete application, its
required tests and project-authored fixtures, locked dependencies, launchers,
and portfolio documentation.

## Exclusions

- `.venv/`, Python caches, transient logs, temporary files, local run outputs,
  and the stale `trustdoc-run.lock` pointer note
- `cuad-main/`, `cuad-main.zip`, `TrustDocAI_Day1/`,
  `TrustDocAI_Day1.zip`, and all unapproved CUAD or Day 1 assets
- `.env` files, credentials, API keys, tokens, local provider configuration,
  private documents, user-profile files, and personal paths
- model weights, adapters, checkpoints, and generated model artifacts
- historical pilot output `docs/live-evaluation-2027-01-pilot.json`
- historical dashboard/evaluation snapshots not named by the exact allowlist

The fixture tree is retained because the current test suite consumes it; it
contains project test cases and the purpose-written synthetic retrieval
benchmark. Never add private documents to make a demo more realistic.

## Release evidence

The README, portfolio report and benchmark files in the allowlist document the actual
synthetic retrieval evaluation and 24 matched local generation experiments.
They state the limitations, including 0% exact normalized answer match,
58.6% token F1, imperfect claim support and abstention, no completed
fine-tuning experiment, and no claim of production readiness or generalisation.

Gitleaks and the applicable quality gates must pass on the exact release files
and staged changes before publication.

The candidate changes are summarized in `docs/release-notes-v0.2.md`. Genuine UI screenshots remain pending capture and review; they are not included in the exact allowlist until verified.
