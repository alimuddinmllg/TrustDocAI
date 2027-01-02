# TrustDoc AI interface reference

Reference: https://trustdoc-ai-workbench.alimuddinmllg.chatgpt.site/

Observed in Chrome on 2 January 2027. The reference is a prototype with fictional sample data and simulated AI. Use it for visual hierarchy and interaction patterns. Preserve the local workbench's actual data and evaluation provenance.

## Navigation

The reference sidebar shows Document review, Document library and Compliance checks under Workspace. Experiment lab and Model evaluation appear under Research. Settings follows. No Overview or Evidence Studio menu was visible in this reference.

For the local application, retain Overview for onboarding and Evidence Studio for retrieval research. Recommend Overview, Document library, Document review, Evidence Studio, Compliance checks, then Experiment lab and Model evaluation, then Settings. Library provides the document selection path. Direct review remains available from the sidebar.

## Document review

The reference uses a compact title and Select document action, four summary cards, a document toolbar with model selector and Export report, and tabs for Clause findings, Evidence Q&A and Review log. The preview resembles a paper page with page navigation and zoom controls. Selecting a named finding highlights its clause on the page. Findings show a source location and sample confidence or review status.

Local implementation uses extracted text, named sections, source offsets and human review. Preserve traceability. PDF page rendering, zoom, automatic clause classification and full visual parity require additional implementation. Do not display invented confidence scores. Show the configured local model and actual session counts.

## Document library

The reference uses a searchable table with Document, Type, Added, Status and an action. Select sample opens sample choices and Review opens the selected document.

The local library supports session search and text import and export. A table can use actual file names, formats and session timestamps. Document category needs an explicit source or user input. Keep upload and import available.

## Compliance checks

The reference uses a Control checklist table with Control, Document, Evidence and Inspect. Its banner explicitly describes the checks as illustrative policy questions. Supported and Needs review are demo statuses.

The local checklist stores manual statuses for a selected document. A useful extension is a control to source link, evidence excerpt and reviewer status. Define control requirements before determining compliance. A matching passage alone does not establish compliance.

## Experiment lab

The reference places configuration beside a research pipeline and shows an experiment history table. Configuration includes base model, method, dataset and seed. The reference labels run history and configuration as simulated.

The local lab exports a plan and shows completed pilot work and planned training. Use a history table only for actual saved plans or recorded runs. Fine tuning has not been completed.

## Model evaluation

The reference shows horizontal comparison charts for answer and evidence F1 and unsupported answer rate, followed by an evaluation protocol. Its numbers are explicitly illustrative.

The local evaluation can use bundled and imported measured retrieval and generation reports. Chart only comparable measured values with sample sizes, metric definitions and limitations. The synthetic pilot is small and does not establish generalisation.
