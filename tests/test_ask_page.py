"""Notice display in the multi-document page."""

from ask_document.server import PAGE

TEXT = PAGE.read_text(encoding="utf-8")


def test_notice_list_is_announced() -> None:
    assert 'id="documents"' in TEXT
    assert (
        'aria-live="polite"' in TEXT.split('<div id="documents"', 1)[1].split(">", 1)[0]
    )
    assert "doc.notice" in TEXT
    assert "notice.textContent = doc.notice" in TEXT


def test_help_text() -> None:
    assert (
        "Word files: main text and tables are read. Headers, footers, notes, "
        "comments, text boxes, images, embedded documents, and automatic "
        "numbering are not included."
    ) in TEXT


def test_notice_belongs_to_each_document() -> None:
    assert 'notice: content.notice || ""' in TEXT
    assert "notice.textContent = doc.notice" in TEXT
    assert "row.append(notice)" in TEXT
    assert "innerHTML" not in TEXT


def test_file_text_is_read_only_and_paste_is_separate() -> None:
    assert "plain.textContent = doc.text" in TEXT
    assert 'document.createElement("mark")' in TEXT
    assert "isPasted: true" in TEXT
    assert "handleTextChange" in TEXT
    assert "docList" in TEXT


def test_retrieval_controls_and_dashboard_import_are_present() -> None:
    assert 'id="retrieval-method"' in TEXT
    assert 'value="semantic"' in TEXT
    assert 'value="hybrid"' in TEXT
    assert 'id="retrieval-top-k"' in TEXT
    assert 'id="retrieval-metrics"' in TEXT


def test_portfolio_workspaces_use_live_state_and_bundled_results() -> None:
    assert '<html lang="en"' in TEXT
    for panel in (
        "overview",
        "library",
        "review",
        "evidence",
        "compliance",
        "lab",
        "evaluation",
        "settings",
    ):
        assert f'data-workspace="{panel}"' in TEXT
    assert 'call("GET", "/info")' in TEXT
    assert '"/evaluation/retrieval"' in TEXT
    assert '"/evaluation/live"' in TEXT
    assert "function openCitation" in TEXT
    assert "No training was run." in TEXT
    assert 'id="live-metrics"' in TEXT
    assert "result.by_method" in TEXT
    assert 'POST", "/retrieve"' in TEXT
    assert "result.limitations" in TEXT
    assert "claim_support_correctness" in TEXT


def test_evidence_studio_and_synthetic_demo_are_wired() -> None:
    assert 'id="load-synthetic-demo"' in TEXT
    assert 'id="evidence-source-text"' in TEXT
    assert 'id="evidence-source-doc"' in TEXT
    assert 'data-workspace="evidence"' in TEXT
    assert 'goPanel("evidence")' in TEXT
    assert "Fictional portfolio data." in TEXT
    assert "if (docList.some((doc) => doc.ready))" in TEXT


def test_document_review_uses_uploaded_text_and_verified_retrieval() -> None:
    assert 'class="document-review-layout"' in TEXT
    assert 'id="inspect-text"' in TEXT
    assert 'role="tab"' in TEXT
    assert 'data-review-tab="clauses"' in TEXT
    assert 'data-review-tab="evidence"' in TEXT
    assert 'data-review-tab="log"' in TEXT
    assert "function renderClauseFindings(doc)" in TEXT
    assert "textContent = value" in TEXT
    assert 'call("POST", "/retrieve"' in TEXT
    assert "data-open-review-citation" in TEXT
    assert 'id="review-accept"' in TEXT
    assert 'id="review-follow"' in TEXT
    assert 'id="review-note"' in TEXT
    assert "Review the wording and boundaries." in TEXT
    assert "Human review required" in TEXT


def test_review_citations_highlight_source_offsets() -> None:
    assert "function openReviewCitation(button)" in TEXT
    assert 'document.createElement("mark")' in TEXT
    assert 'source.querySelector("mark")?.scrollIntoView({block: "center"})' in TEXT


def test_model_request_timeout_is_distinct_from_connection_and_response_errors() -> (
    None
):
    assert "MODEL_REQUEST_TIMEOUT_MS = 310000" in TEXT
    assert "REQUEST_TIMEOUT" in TEXT
    assert "NO_CONNECTION" in TEXT
    assert "INVALID_WORKBENCH_RESPONSE" in TEXT


def test_library_filter_and_live_case_explorer_use_report_data() -> None:
    assert 'id="library-filter"' in TEXT
    assert "function renderLibrary()" in TEXT
    assert "Explore ${result.rows.length} matched evaluation runs" in TEXT
    assert "item.answer_token_f1" in TEXT
    assert "item.valid_citations" in TEXT
