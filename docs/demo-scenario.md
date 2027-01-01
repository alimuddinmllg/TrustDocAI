# TrustDoc AI portfolio demonstration

## Start the local workbench

From the repository root, run `Buka TrustDoc AI.cmd` to start the default
Strata configuration. To inspect Basalt without starting or stopping it, set
the verified local configuration in the same PowerShell session, then run
`python -m ask_document`:

```powershell
$env:TRUSTDOC_LOCAL_BACKEND = "basalt"
$env:TRUSTDOC_BASALT_PORT = "8081"
$env:TRUSTDOC_BASALT_MODEL = "qwen4"
.\.venv\Scripts\python.exe -m ask_document
```

The Overview and Settings pages show the selected provider and model ID. The
connection badge changes to **Connected and verified** only when the adapter
confirms that the configured model is available. Basalt uses `autostart=false`.
The app does not expose credentials in the UI.

## Synthetic Evidence Studio workflow

1. From Overview, select **Load synthetic demo**. The app adds a fictional
   service agreement and a fictional amendment to the current browser session.
   It will not replace documents already in the session.
2. Open Evidence Studio. The demo question is prefilled: ask for the incident
   notification period and whether the documents agree.
   Select Hybrid and top-k 3, then retrieve evidence.
3. Review the answer, each claim verdict, and the retrieved passage references.
   Select **Open cited source** or **Review passage in source** to navigate to
   the document and highlight exact source offsets.
4. Try an unsupported question such as "What is the provider's tax number?"
   Review any abstention or uncertainty. Model support judgements can be wrong.
5. Open Compliance checklist to record a manual review state. It is a reviewer
   aid, not legal advice or a compliance determination.

Documents remain in this browser session. The question and loaded text are sent
only to the configured local endpoint. Use synthetic text for portfolio
screenshots and demonstrations.

## Evaluation and research status

The **Model evaluation** page loads the checked-in synthetic retrieval matrix
and matched live-generation report from fixed, read-only local endpoints. It
shows Recall@K, MRR, latency, failures, answer exact match and token F1,
citation validity, claim-verdict agreement, abstention rates, and sample sizes.
The live report includes an expandable table of the 24 actual matched runs.
The reports use 25 synthetic retrieval cases and six held-out cases. They do
not establish generalisation or production readiness.

The **Experiment lab** distinguishes completed retrieval and generation
experiments from planned LoRA work. Fine-tuning is marked not completed because
the required training checkpoint and PEFT environment are unavailable. The
planning form downloads a plan only; it does not train a model.

## Portfolio screenshots

The requested gallery should contain genuine running-app captures in `docs/screenshots/`: Overview, Document library, populated Evidence Studio, claim verification with cited-source highlighting, Model evaluation, and Experiment lab. Capture only the fictional demo documents and bundled results. Exclude browser address bars, local access tokens, private documents, and unrelated desktop content. The exact release allowlist controls publication.
