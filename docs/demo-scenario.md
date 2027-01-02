# TrustDoc AI portfolio demonstration

## Start the local workbench

From the repository root, run `Buka TrustDoc AI.cmd`. The workbench defaults to
the Basalt adapter at `127.0.0.1:8081` with model identifier `qwen4`; it does
not start the provider. The same defaults apply when running
`python -m ask_document` directly. To set them explicitly in PowerShell:

```powershell
$env:TRUSTDOC_LOCAL_BACKEND = "basalt"
$env:TRUSTDOC_BASALT_PORT = "8081"
$env:TRUSTDOC_BASALT_MODEL = "qwen4"
.\.venv\Scripts\python.exe -m ask_document
```

The Overview and Settings pages show the selected provider and model ID. The
connection badge changes to **Connected and verified** only when the adapter
confirms that the configured model is available. Basalt uses `autostart=false`.
If the adapter cannot reach the endpoint, the request times out, or the
endpoint returns an incompatible response, Document Review and Evidence Studio
show distinct connection, timeout, and invalid-response messages. The app does
not expose credentials in the UI.

## Contract document review

1. Open **Document review** and add an agreement and any amendment as separate
   `.docx`, `.pdf`, or `.txt` files. The workbench reads them into the current
   browser session; it does not edit or replace the original files.
2. Choose a document in the source preview. The Clause findings tab shows
   source passages extracted from the readable text with character offsets.
   Use **Highlight in document** to check a passage. These are not automated
   legal findings; absent, scanned, or uncertain content still needs a human
   reviewer.
3. Open **Evidence Q&A**, enter a question that compares the agreement and
   amendment, choose the retrieval method and top-k, and select **Retrieve and
   verify**. The existing retrieval route returns cited passages and
   claim-level supported, contradicted, or insufficient-evidence outcomes.
4. Select a cited source action to open the referenced document and highlight
   its cited offsets. Check the highlighted text against the claim; a valid
   citation does not establish that the model's interpretation is correct.
5. In **Review log**, enter reviewer notes and choose **Reviewed** or **Needs
   review**. Status and draft notes are saved in the local recovery point.
   Restart the workbench to restore the latest saved point.

For a quick fictional example without selecting files, **Load synthetic demo**
adds an agreement and amendment to an empty current session. The demo content is
portfolio-only data, not a substitute for testing uploaded document parsing.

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

Documents and review work are checkpointed in the local recovery database.
The question and loaded text are sent to the configured local endpoint.
Use synthetic text for demonstrations and see README for recovery and deletion.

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
