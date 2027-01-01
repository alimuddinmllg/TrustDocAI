"""PDF files and the page of a quote. docs/issue-pdf.md has the rules.

All files are fictional and made here, without a library. Two are changed by pypdf.
"""

import io
import json
import re
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from pypdf import PdfReader, PdfWriter

from ask_document import pdf
from ask_document import server as local
from ask_document.answer import find_pages, judge
from ask_document.document import UnreadableDocumentError
from ask_document.model import _kernel32
from ask_document.pdf import read_pdf
from ask_document.server import make_server
from tests.make_pdf import build, lines, make_pdf
from tests.test_ask_server import FakeModel, Site

ROOT = Path(__file__).parent.parent
FOUR = make_pdf(
    [
        lines("Perjanjian sewa (fiktif).", "Biaya sewa 40 kredit."),
        lines("Pembayaran dilakukan setiap", "tanggal lima"),
        lines("oleh Toko Melati.", "Biaya sewa 40 kredit."),
        lines("Penutup \u2013 \u201cselesai\u201d."),
    ]
)
TEXT = (
    "Perjanjian sewa (fiktif).\nBiaya sewa 40 kredit.\n"
    "Pembayaran dilakukan setiap\ntanggal lima\n"
    "oleh Toko Melati.\nBiaya sewa 40 kredit.\n"
    "Penutup \u2013 \u201cselesai\u201d."
)
STARTS = [0, 48, 89, 129]


def read(data: bytes) -> tuple[str, list[int], list[int]]:
    found = read_pdf(data)
    assert (found.first, found.total) == (1, len(found.starts))
    return found.text, found.starts, found.empty


def refusal(data: bytes) -> str:
    with pytest.raises(UnreadableDocumentError) as error:
        read_pdf(data)
    return str(error.value)


def place(document: str, starts: list[int], quote: str) -> str:
    """Return the pages for a quote, with the places that judge finds."""
    reply = json.dumps({"answer": "jawaban", "evidence": quote})
    result: Any = judge(document, reply, "stop")
    assert result["status"] == "found"
    return find_pages(result["parts"], starts)


# Reading real files.


def test_one_page() -> None:
    assert read(make_pdf([lines("Satu", "Dua")])) == ("Satu\nDua", [0], [])
    assert read(make_pdf([lines("Satu")], packed=True)) == ("Satu", [0], [])


def test_several_pages() -> None:
    assert read(FOUR) == (TEXT, STARTS, [])
    for start, first in zip(STARTS, ("Perj", "Pemb", "oleh", "Penu"), strict=True):
        assert TEXT[start:].startswith(first)


def test_pages_without_text() -> None:
    pages = [[], lines("Isi"), [], [], lines("Akhir"), []]
    assert read(make_pdf(pages)) == ("Isi\nAkhir", [0, 0, 3, 3, 4, 9], [1, 3, 4, 6])
    assert refusal(make_pdf([[], []])) == pdf.NO_PDF_TEXT
    assert refusal(make_pdf([])) == pdf.NO_PDF_TEXT


def test_two_columns() -> None:
    left = lines("Kiri satu", "kiri dua.")
    right = lines("Kanan satu", "kanan dua.", left=320)
    # In the order of the file, so each column stays together.
    text = "Kiri satu\nkiri dua.\nKanan satu\nkanan dua."
    assert read(make_pdf([left + right])) == (text, [0], [])
    # A known limit: this file goes from line to line over both columns.
    mixed = [left[0], right[0], left[1], right[1]]
    text = "Kiri satu Kanan satu\nkiri dua. kanan dua."
    assert read(make_pdf([mixed])) == (text, [0], [])


@pytest.mark.parametrize("password", ["rahasia", ""])
def test_encrypted(password: str) -> None:
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(FOUR)))
    writer.encrypt(password, "pemilik", algorithm="RC4-128")
    file = io.BytesIO()
    writer.write(file)
    assert refusal(file.getvalue()) == pdf.LOCKED


@pytest.mark.parametrize(
    "encryption",
    [
        "/Filter /Standard /V 5 /R 6 /Length 256 /P -3904 "
        f"/O <{'11' * 48}> /U <{'22' * 48}> /OE <{'33' * 32}> /UE <{'44' * 32}> "
        f"/Perms <{'55' * 16}> /StmF /StdCF /StrF /StdCF /CF << /StdCF "
        "<< /AuthEvent /DocOpen /CFM /AESV3 /Length 32 >> >>",
        "/Filter /Standard /V 4 /R 4 /Length 128 /P -3904 "
        f"/O <{'11' * 32}> /U <{'22' * 32}> /StmF /StdCF /StrF /StdCF /CF << /StdCF "
        "<< /AuthEvent /DocOpen /CFM /AESV2 /Length 16 >> >>",
        "/Filter /Adobe.PubSec /SubFilter /adbe.pkcs7.s5 /V 4 /Length 128",
        "/Filter /Unknown",
    ],
    ids=["aes-256", "aes-128", "certificate", "unknown"],
)
def test_encryption_that_the_library_cannot_open(encryption: str) -> None:
    head, tail = FOUR.rsplit(b"trailer", 1)
    ids = f"/ID [<{'00' * 16}> <{'00' * 16}>]"
    more = f"<< /Encrypt << {encryption} >> {ids}".encode()
    data = head + b"trailer" + tail.replace(b"<<", more, 1)
    assert refusal(data) == pdf.LOCKED


@pytest.mark.parametrize(
    "data",
    [b"", b"x", b"%PDF-1.7", FOUR[:400], b"\0" * 5000 + FOUR, b"PK\3\4" + b"x" * 900],
    ids=["empty", "text", "head", "cut", "late", "zip"],
)
def test_damaged(data: bytes) -> None:
    assert refusal(data) == pdf.BAD_PDF


def test_many_pages() -> None:
    page = lines("a")
    text, starts, empty = read(make_pdf([page] * 200))
    assert (len(text), len(starts), empty) == (399, 200, [])
    # Longer files are in test_ask_long.py.


# The protective part.


def test_time_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pdf, "READ_SECONDS", 0.01)
    assert refusal(FOUR) == pdf.TOO_SLOW


def test_memory_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pdf, "MEMORY_BYTES", 12 * 1024 * 1024)
    assert refusal(FOUR) == pdf.BAD_PDF


def read_with(monkeypatch: pytest.MonkeyPatch, code: str, data: bytes) -> None:
    """Call read_pdf with a process that runs code in place of the reader."""
    start = subprocess.Popen

    def replaced(_: object, **options: Any) -> subprocess.Popen[bytes]:
        return start([sys.executable, "-c", code], **options)

    monkeypatch.setattr(subprocess, "Popen", replaced)
    read_pdf(data)


@pytest.mark.parametrize("takes_file", [True, False])
def test_slow_process_is_ended(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, takes_file: bool
) -> None:
    note = tmp_path / "pid"
    code = (
        "import os, sys, time\n"
        f"open({str(note)!r}, 'w').write(str(os.getpid()))\n"
        f"if {takes_file}: sys.stdin.buffer.read()\n"
        "time.sleep(60)"
    )
    monkeypatch.setattr(pdf, "READ_SECONDS", 2.0)
    begin = time.monotonic()
    with pytest.raises(UnreadableDocumentError) as error:
        read_with(monkeypatch, code, b"x" * 1_000_000)
    assert str(error.value) == pdf.TOO_SLOW
    assert time.monotonic() - begin < 10
    # The real Python, which the python.exe of an environment starts, has ended.
    right_to_wait = 0x00100000
    process = _kernel32.OpenProcess(right_to_wait, False, int(note.read_text()))
    if process:
        try:
            assert _kernel32.WaitForSingleObject(process, 5000) == 0
        finally:
            _kernel32.CloseHandle(process)


def test_memory_of_the_process(monkeypatch: pytest.MonkeyPatch) -> None:
    code = (
        "import json\n"
        "bytearray({} * 1024 * 1024)\n"
        "print(json.dumps(dict(text='a', starts=[0], empty=[], first=1, total=1)))"
    )
    with monkeypatch.context() as patch:
        read_with(patch, code.format(500), b"")
    with pytest.raises(UnreadableDocumentError) as error:
        read_with(monkeypatch, code.format(1100), b"")
    assert str(error.value) == pdf.BAD_PDF


def test_content_that_unpacks_to_much() -> None:
    content = b"BT /F1 12 Tf (" + b"a" * 200_000_000 + b") Tj ET"
    data = build([content], packed=True)
    assert len(data) < 1_000_000
    assert refusal(data) in (pdf.BAD_PDF, pdf.TOO_SLOW)


def test_nothing_is_printed(capfd: pytest.CaptureFixture[str]) -> None:
    broken = FOUR.replace(b"0000000009 00000 n", b"0000000007 00000 n")
    for data in (FOUR, broken, FOUR[:400]):
        try:
            read_pdf(data)
        except UnreadableDocumentError as error:
            assert "sewa" not in str(error)  # noqa: PT017
    assert capfd.readouterr() == ("", "")


# Text, starts and the notice.


class Page:
    def __init__(self, text: str) -> None:
        self.text = text

    def extract_text(self) -> str:
        return self.text


@pytest.mark.parametrize(
    ("raw", "text"),
    [
        ("a\r\nb\rc\n\nd", "a\nb\nc\n\nd"),
        (" \n\t a  b \r\n", "a  b"),
        ("a\0b", "ab"),
        (" \0 ", ""),
        ("\0 a", "a"),
        ("a\ud800b\udfffc", "a\ufffdb\ufffdc"),
        ("\U0001f600 \ue000 \uffff", "\U0001f600 \ue000 \uffff"),
        ("\ufb01ktif e\ufb00ek \ufb02u", "fiktif effek flu"),
        ("\ufb03 \ufb04 \ufb05 \ufb06 \ufb07", "ffi ffl st st \ufb07"),
        ("x\u00b2 \u00bd \u2460 \u00a0y-\nz", "x\u00b2 \u00bd \u2460 \u00a0y-\nz"),
        ("", ""),
    ],
)
def test_page_texts(raw: str, text: str) -> None:
    assert pdf._page_texts([Page("a"), Page(raw)]) == ["a", text]


@pytest.mark.parametrize(
    ("texts", "result"),
    [
        (["ab", "", "cd"], ("ab\ncd", [0, 2, 3], [2])),
        (["", "ab"], ("ab", [0, 0], [1])),
        (["ab", ""], ("ab", [0, 2], [2])),
        (["ab", "c", "de"], ("ab\nc\nde", [0, 3, 5], [])),
        (
            ["", "", "a", "", "", "b", ""],
            ("a\nb", [0, 0, 0, 1, 1, 2, 3], [1, 2, 4, 5, 7]),
        ),
        (["a\n\nb", "\U0001f600", "c"], ("a\n\nb\n\U0001f600\nc", [0, 5, 7], [])),
        (["", ""], ("", [0, 0], [1, 2])),
        ([], ("", [], [])),
    ],
)
def test_join(texts: list[str], result: tuple[str, list[int], list[int]]) -> None:
    assert pdf._join(texts) == result


@pytest.mark.parametrize(
    ("empty", "names"),
    [
        ([2], "2"),
        ([2, 5, 7, 8, 9], "2, 5, 7-9"),
        ([1, 2], "1, 2"),
        ([1, 2, 3, 5, 6, 8, 9, 10, 11], "1-3, 5, 6, 8-11"),
        ([9, 10, 11, 200], "9-11, 200"),
    ],
)
def test_notice(empty: list[int], names: str) -> None:
    assert pdf.empty_notice(empty) == (
        f"Halaman {names} di file PDF ini tidak berisi teks yang bisa dibaca. "
        "Periksa halaman itu langsung di PDF."
    )
    assert pdf.empty_notice([]) == ""


# The page of a quote.


@pytest.mark.parametrize(
    ("quote", "pages"),
    [
        ("Perjanjian sewa", "1"),
        ("Pembayaran dilakukan", "2"),
        ("tanggal lima", "2"),
        ("tanggal lima oleh Toko Melati", "2-3"),
        ("oleh Toko", "3"),
        ('Penutup - "selesai".', "4"),
        ("Biaya sewa 40 kredit.", "1, 3"),
        ("40 kredit. Pembayaran", "1-2"),
        ("sewa", "1, 3"),
        (TEXT, "1-4"),
    ],
)
def test_page_of_a_quote(quote: str, pages: str) -> None:
    assert place(TEXT, STARTS, quote) == f"Halaman {pages} di file PDF"


def test_page_of_a_quote_with_pages_without_text() -> None:
    text, starts, _ = pdf._join(["", "satu dua", "", "tiga satu", "", "lima satu"])
    assert place(text, starts, "satu dua") == "Halaman 2 di file PDF"
    assert place(text, starts, "dua tiga") == "Halaman 2-4 di file PDF"
    assert place(text, starts, "satu") == "Halaman 2, 4, 6 di file PDF"


def test_quote_in_a_header() -> None:
    """A header stays in the text, so a sentence over two pages is not found."""
    page = [lines("Kepala", "awal kalimat"), lines("Kepala", "akhir kalimat")]
    text, starts, _ = read(make_pdf(page))
    assert text == "Kepala\nawal kalimat\nKepala\nakhir kalimat"
    reply = json.dumps({"answer": "x", "evidence": "awal kalimat akhir kalimat"})
    assert judge(text, reply, "stop")["status"] == "no_quote"
    assert place(text, starts, "Kepala") == "Halaman 1, 2 di file PDF"


def test_find_pages_alone() -> None:
    parts: list[list[object]] = [["ab", True], ["c", False], ["d", True], ["e", False]]
    assert find_pages(parts, [0, 1, 3, 4]) == "Halaman 1-2, 3 di file PDF"
    assert find_pages(parts, [0]) == "Halaman 1 di file PDF"
    assert find_pages([["abc", False]], [0, 1]) == ""
    # Characters and not the units of JavaScript.
    parts = [["\U0001f600\U0001f600", False], ["a", True]]
    assert find_pages(parts, [0, 2, 3]) == "Halaman 2 di file PDF"


# The server.


@pytest.fixture
def site() -> Iterator[Site]:
    model = FakeModel()
    server, key = make_server(model)
    thread = threading.Thread(target=server.serve_forever, args=(0.02,))
    thread.start()
    yield Site(model, server.server_port, key)
    server.shutdown()
    thread.join()
    server.server_close()


def ask(site: Site, document: str, **more: object) -> tuple[int, Any]:
    fields = {"document": document, "question": "Apa?"} | more
    return site.call("POST", "/ask", json.dumps(fields).encode())


def test_upload(site: Site) -> None:
    for name in ("a.pdf", "A.PDF", "a.docx.pdf"):
        found = site.call("POST", "/document", FOUR, X_File_Name=name)
        wanted = {"text": TEXT, "pages": STARTS, "part": [1, 4, 4]}
        assert found == (200, wanted)
    data = make_pdf([lines("a"), []])
    assert site.call("POST", "/document", data, X_File_Name="a.pdf") == (
        200,
        {
            "text": "a",
            "pages": [0, 1],
            "part": [1, 2, 2],
            "notice": pdf.empty_notice([2]),
        },
    )
    # The name decides, as for the other kinds.
    assert site.call("POST", "/document", FOUR, X_File_Name="a.docx")[0] == 422
    found = site.call("POST", "/document", b"x", X_File_Name="a.pdf")
    assert found == (422, {"error": pdf.BAD_PDF})
    found = site.call("POST", "/document", b"a", X_File_Name="a.txt")
    assert found == (200, {"text": "a"})


def test_ask_with_pages(site: Site) -> None:
    reply = json.dumps({"answer": "lima", "evidence": "lima oleh Toko"})
    site.model.reply = (reply, "stop")
    status, result = ask(site, TEXT, pages=STARTS)
    assert (status, result["pages"]) == (200, "Halaman 2-3 di file PDF")
    # The model gets the same text as without pages.
    assert site.model.sent[1]["content"] == f"Excerpt:\n{TEXT}\n\nQuestion: Apa?"
    status, plain = ask(site, TEXT)
    assert status == 200
    assert "pages" not in plain
    assert plain == {key: result[key] for key in result if key != "pages"}


@pytest.mark.parametrize(
    "fields",
    [
        {"answer": "lima", "evidence": "tidak ada di sini"},
        {"answer": "NOT_FOUND", "evidence": ""},
        {"answer": "", "evidence": ""},
    ],
)
def test_no_pages_without_a_quote(site: Site, fields: dict[str, str]) -> None:
    site.model.reply = (json.dumps(fields), "stop")
    status, result = ask(site, TEXT, pages=STARTS)
    assert status == 200
    assert "pages" not in result


@pytest.mark.parametrize(
    "pages",
    [
        None,
        "",
        0,
        {},
        [],
        ["0"],
        [0.0],
        [False],
        [0, True],
        [0, None],
        [0, [1]],
        [1],
        [-1, 0],
        [0, 3, 2],
        [0, 6],
        [0] * 2001,
    ],
    ids=str,
)
def test_wrong_pages(site: Site, pages: object) -> None:
    site.model.reply = ('{"answer": "a", "evidence": "abc"}', "stop")
    assert ask(site, "abc d", pages=pages) == (400, {"error": local.BROKEN})
    assert site.model.sent == []


def test_right_pages(site: Site) -> None:
    site.model.reply = ('{"answer": "a", "evidence": "abc"}', "stop")
    # The length counts after cleaning.
    assert ask(site, " abc d\n", pages=[0, 6])[0] == 400
    assert ask(site, " abc d\n", pages=[0, 5])[1]["pages"] == "Halaman 1 di file PDF"
    assert (
        ask(site, "abc d", pages=[0] * 2000)[1]["pages"] == "Halaman 2000 di file PDF"
    )


# The page and the library. The script of the page is only searched as text here.


def test_page() -> None:
    page = local.PAGE.read_text(encoding="utf-8")
    assert 'accept=".docx,.pdf,.txt"' in page
    assert "Punya PDF?" not in page
    assert "quotePages.textContent = result.pages" in page
    assert "X-Pages" in page
    assert "Word: dibaca isi utama dan tabel." in page
    assert "Huruf atau angka bisa salah terbaca" in page
    assert "Hasil pindai dan gambar tidak terbaca" in page
    assert "bisa berbeda dari nomor yang tercetak" in page
    assert "plain.textContent = doc.text" in page
    assert 'document.createElement("mark")' in page


def test_library_is_pinned() -> None:
    def entry(name: str) -> str:
        text = (ROOT / "requirements" / name).read_text(encoding="utf-8")
        found = re.search(r"^pypdf==7\.4\.2 \\\n(    --hash=\S+( \\)?\n)+", text, re.M)
        assert found is not None
        return found[0]

    assert entry("run.lock") == entry("dev.lock")
    run = (ROOT / "requirements" / "run.lock").read_text(encoding="utf-8")
    assert re.findall(r"^\w\S*==", run, re.MULTILINE) == ["pypdf=="]
