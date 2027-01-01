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
        "Tidak dibaca: header, footer, catatan kaki, catatan akhir, komentar, "
        "kotak teks, gambar, daftar pilihan formulir lama, dokumen sisipan, "
        "dan nomor otomatis."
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
    assert 'id="live-metrics"' in TEXT
    assert "result.by_method" in TEXT
    assert 'POST", "/retrieve"' in TEXT
    assert "result.limitations" in TEXT
    assert "claim_support_correctness" in TEXT
