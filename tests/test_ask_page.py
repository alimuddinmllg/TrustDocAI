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


def test_library_filter_and_live_case_explorer_use_report_data() -> None:
    assert 'id="library-filter"' in TEXT
    assert "function renderLibrary()" in TEXT
    assert "Explore ${result.rows.length} matched evaluation runs" in TEXT
    assert "item.answer_token_f1" in TEXT
    assert "item.valid_citations" in TEXT
