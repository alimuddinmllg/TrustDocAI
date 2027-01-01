"""Longer documents and a part of a PDF. docs/issue-long.md has the rules.

All files are fictional and made here.
"""

import json
import socketserver
import threading
from collections.abc import Iterator
from typing import Any

import pytest

from ask_document import document, pdf
from ask_document import server as local
from ask_document.document import UnreadableDocumentError
from ask_document.pdf import PartError, PdfPart, read_pdf
from ask_document.server import make_server
from tests.make_pdf import lines, make_pdf
from tests.test_ask_server import FakeModel, Site

LIMIT = 120_000
FIVE = make_pdf([lines("satu"), lines("dua"), [], lines("empat"), lines("lima")])


class Page:
    """A page that counts how often it is read."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.reads = 0

    def extract_text(self) -> str:
        self.reads += 1
        return self.text


def part(texts: list[str], first: int = 0, last: int = 0) -> dict[str, Any]:
    return pdf._read_part([Page(text) for text in texts], first, last)


def too_long(what: str, first: int, fits: int) -> str:
    return (
        f"{what} terlalu panjang untuk dibaca sekaligus. Batasnya 120000 karakter dan "
        f"200 halaman. Mulai halaman {first}, yang muat sampai halaman {fits}. "
        "Pilih halamannya di bawah."
    )


def no_text(name: str) -> str:
    return (
        f"Halaman {name} di PDF ini tidak berisi teks yang bisa dibaca. Mungkin "
        "halaman itu hasil pindai atau gambar. Pilih halaman lain di bawah."
    )


def test_limits() -> None:
    assert document.MAX_CHARACTERS == LIMIT
    assert document.MAX_FILE_BYTES == 10 * 1024 * 1024
    assert document.MAX_PDF_BYTES == 30 * 1024 * 1024
    assert (pdf.MAX_PAGES, pdf.MAX_FILE_PAGES) == (200, 2000)
    assert (pdf.READ_SECONDS, pdf.MEMORY_BYTES) == (30.0, 1024**3)


# Which pages are read.


def test_whole_file() -> None:
    assert part(["ab", "", "cd"]) == {
        "text": "ab\ncd",
        "starts": [0, 2, 3],
        "empty": [2],
        "first": 1,
        "total": 3,
    }


@pytest.mark.parametrize(
    ("first", "last", "text", "starts", "empty"),
    [
        (1, 5, "ab\ncd\ne", [0, 2, 3, 5, 6], [2, 4]),
        (3, 5, "cd\ne", [0, 0, 0, 2, 3], [4]),
        (2, 3, "cd", [0, 0, 0], [2]),
        (3, 4, "cd", [0, 0, 0, 2], [4]),
        (5, 5, "e", [0, 0, 0, 0, 0], []),
        (1, 1, "ab", [0], []),
    ],
)
def test_part(
    first: int, last: int, text: str, starts: list[int], empty: list[int]
) -> None:
    assert part(["ab", "", "cd", "", "e"], first, last) == {
        "text": text,
        "starts": starts,
        "empty": empty,
        "first": first,
        "total": 5,
    }


def test_only_chosen_pages_are_read() -> None:
    pages = [Page("a" * 50_000) for _ in range(9)]
    pdf._read_part(pages, 3, 4)
    assert [page.reads for page in pages] == [0, 0, 1, 1, 0, 0, 0, 0, 0]
    # Reading stops at the first page that does not fit.
    pdf._read_part(pages, 4, 9)
    assert [page.reads for page in pages] == [0, 0, 1, 2, 1, 1, 0, 0, 0]


@pytest.mark.parametrize(
    ("first", "last", "name"),
    [(2, 6, "2-6"), (6, 6, "6"), (4, 2, "4-2"), (9, 12, "9-12"), (5, 6, "5-6")],
)
def test_pages_that_are_not_there(first: int, last: int, name: str) -> None:
    text = (
        f"Halaman {name} tidak ada di PDF ini atau urutannya terbalik. "
        "PDF ini punya 5 halaman."
    )
    assert part(["a"] * 5, first, last) == {"problem": text, "total": 5}


# The limits for the text and the number of pages.


def test_text_just_under_and_over_the_limit() -> None:
    # The line end between two pages counts too.
    half = "a" * 60_000
    under = [half, "", "b" * 59_999]
    assert len(part(under)["text"]) == LIMIT
    assert part([half, "", "b" * 60_000]) == {
        "problem": too_long("PDF ini (3 halaman)", 1, 2),
        "total": 3,
        "part": [1, 2],
    }
    assert len(part([*under, ""])["text"]) == LIMIT
    # Pages without text before the first text add no line end.
    assert len(part(["", "", "a" * LIMIT])["text"]) == LIMIT
    assert part([*under, "", "c"])["part"] == [1, 4]


def test_part_that_is_too_long() -> None:
    pages = ["x" * 40_000] * 10
    assert part(pages) == {
        "problem": too_long("PDF ini (10 halaman)", 1, 2),
        "total": 10,
        "part": [1, 2],
    }
    assert part(pages, 4, 9) == {
        "problem": too_long("Halaman 4-9", 4, 5),
        "total": 10,
        "part": [4, 5],
    }
    assert len(part(pages, 4, 5)["text"]) == 80_001


def test_page_that_does_not_fit_alone() -> None:
    pages = ["a", "b" * (LIMIT + 1), "c"]
    text = (
        "Halaman 2 saja sudah lebih dari 120000 karakter. Pilih halaman lain di "
        "bawah, atau tempel bagian yang Anda perlukan."
    )
    assert part(pages, 2, 3) == {"problem": text, "total": 3}
    assert part(pages)["part"] == [1, 1]
    assert part(pages, 3, 3)["text"] == "c"
    assert len(part(["b" * LIMIT])["text"]) == LIMIT
    # No other page to choose.
    assert part(["b" * (LIMIT + 1)]) == {
        "problem": "Dokumen ini terlalu panjang: 120001 karakter. Batasnya 120000. "
        "Tempel bagian yang Anda perlukan saja."
    }


def test_number_of_pages() -> None:
    assert len(part(["a"] * 200)["starts"]) == 200
    assert part(["a"] * 201) == {
        "problem": too_long("PDF ini (201 halaman)", 1, 200),
        "total": 201,
        "part": [1, 200],
    }
    many = ["a"] * 2000
    assert len(part(many, 1801, 2000)["starts"]) == 2000
    assert part(many, 1800, 2000)["part"] == [1800, 1999]
    assert part(["a"] * 2001, 1, 2) == {
        "problem": "PDF ini terlalu banyak halamannya: 2001 halaman. Batasnya 2000. "
        "Tempel bagian yang Anda perlukan saja."
    }


def test_pages_without_text() -> None:
    assert part([]) == {"problem": pdf.NO_PDF_TEXT}
    assert part(["", ""]) == {"problem": pdf.NO_PDF_TEXT}
    assert part(["", "", "a"], 1, 2) == {"problem": no_text("1-2"), "total": 3}
    assert part(["", "", "a"], 2, 2) == {"problem": no_text("2"), "total": 3}
    assert part(["", ""], 1, 2) == {"problem": no_text("1-2"), "total": 2}
    # Only the first pages were looked at.
    assert part([""] * 300) == {"problem": no_text("1-200"), "total": 300}
    long = ["", "", "a" * (LIMIT + 1)]
    assert part(long) == {"problem": no_text("1-2"), "total": 3}


# Real files, read in the other process.


def test_part_of_a_file() -> None:
    assert read_pdf(FIVE) == PdfPart(
        "satu\ndua\nempat\nlima", [0, 5, 8, 9, 15], [3], 1, 5
    )
    assert read_pdf(FIVE, 3, 4) == PdfPart("empat", [0, 0, 0, 0], [3], 3, 5)
    assert read_pdf(FIVE, 5, 5) == PdfPart("lima", [0] * 5, [], 5, 5)


def test_problems_of_a_file() -> None:
    with pytest.raises(PartError) as error:
        read_pdf(FIVE, 4, 6)
    assert (error.value.total, error.value.part) == (5, None)
    assert "Halaman 4-6 tidak ada" in str(error.value)
    long = make_pdf([lines(*["a" * 99] * 40)] * 40)
    with pytest.raises(PartError) as error:
        read_pdf(long)
    # 4000 characters and a line end for each page.
    assert (error.value.total, error.value.part) == (40, [1, 30])
    assert str(error.value) == too_long("PDF ini (40 halaman)", 1, 30)
    assert len(read_pdf(long, 11, 40).text) == 30 * 3999 + 29
    with pytest.raises(UnreadableDocumentError) as other:
        read_pdf(b"x", 1, 2)
    assert not isinstance(other.value, PartError)


def test_many_pages_of_a_file() -> None:
    data = make_pdf([lines(f"nomor {number}") for number in range(1, 2002)])
    with pytest.raises(UnreadableDocumentError) as error:
        read_pdf(data, 1, 2)
    assert not isinstance(error.value, PartError)
    assert "2001 halaman. Batasnya 2000." in str(error.value)
    data = make_pdf([lines(f"nomor {number}") for number in range(1, 2001)])
    found = read_pdf(data, 1999, 2000)
    assert (found.text, len(found.starts)) == ("nomor 1999\nnomor 2000", 2000)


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


def send(site: Site, data: bytes, name: str = "a.pdf", **more: str) -> tuple[int, Any]:
    return site.call("POST", "/document", data, X_File_Name=name, **more)


def test_upload_of_a_part(site: Site) -> None:
    notice = pdf.empty_notice([3])
    whole = {"text": "satu\ndua\nempat\nlima", "pages": [0, 5, 8, 9, 15]}
    assert send(site, FIVE) == (200, whole | {"part": [1, 5, 5], "notice": notice})
    found = {"text": "empat", "pages": [0, 0, 0, 0], "part": [3, 4, 5]}
    assert send(site, FIVE, X_Pages="3-4") == (200, found | {"notice": notice})
    found = {"text": "lima", "pages": [0] * 5, "part": [5, 5, 5]}
    assert send(site, FIVE, "A.PDF", X_Pages="5-5") == (200, found)
    # Other files have no pages.
    assert send(site, b"a", "a.txt", X_Pages="5-5") == (200, {"text": "a"})
    assert send(site, b"a", "a.txt", X_Pages="x") == (200, {"text": "a"})


def test_page_of_a_quote_in_a_part(site: Site) -> None:
    pages = [lines("kepala", f"isi {number}") for number in range(1, 9)]
    found = send(site, make_pdf(pages), X_Pages="5-7")[1]
    assert found["text"].startswith("kepala\nisi 5\nkepala")
    for quote, name in (("isi 6", "6"), ("isi 5 kepala", "5-6"), ("kepala", "5, 6, 7")):
        reply = json.dumps({"answer": "x", "evidence": quote})
        site.model.reply = (reply, "stop")
        fields = {"document": found["text"], "question": "?", "pages": found["pages"]}
        status, result = site.call("POST", "/ask", json.dumps(fields).encode())
        assert (status, result["pages"]) == (200, f"Halaman {name} di file PDF")


def test_errors_with_a_part(site: Site) -> None:
    status, error = send(site, FIVE, X_Pages="2-9")
    text = "Halaman 2-9 tidak ada di PDF ini atau urutannya terbalik. "
    wanted: dict[str, Any] = {"error": text + "PDF ini punya 5 halaman.", "total": 5}
    assert (status, error) == (422, wanted)
    assert send(site, FIVE, X_Pages="4-2")[1]["total"] == 5
    data = make_pdf([lines("a")] * 201)
    wanted = {"error": too_long("PDF ini (201 halaman)", 1, 200)}
    assert send(site, data) == (422, wanted | {"total": 201, "part": [1, 200]})
    assert send(site, b"x", X_Pages="1-2") == (422, {"error": pdf.BAD_PDF})


@pytest.mark.parametrize(
    "value",
    [
        "",
        "1",
        "1-",
        "-2",
        "0-2",
        "1-0",
        "01-2",
        "1-2-3",
        "1 - 2",
        "+1-2",
        "1-10000",
        "\u0661-\u0662".encode().decode("latin-1"),
        "\u00b9-\u00b2",
        "a-b",
        "1,2",
        "9" * 5000 + "-1",
    ],
    ids=lambda value: value[:9],
)
def test_wrong_header(site: Site, value: str) -> None:
    assert send(site, FIVE, X_Pages=value) == (400, {"error": local.BROKEN})


def test_header_that_comes_twice(site: Site) -> None:
    head = site.head("POST /document") + "X-File-Name: a.pdf\r\n"
    head += "X-Pages: 1-2\r\nX-Pages: 1-2\r\nContent-Length: 1\r\n\r\nx"
    assert "400" in site.raw(head)[0].split("\r\n")[0]


def test_size_of_a_file(site: Site) -> None:
    limit = 30 * 1024 * 1024
    data = FIVE + b"\n" * (limit - len(FIVE))
    assert send(site, data)[0] == 200
    found = send(site, data + b"\n")
    text = "File PDF ini terlalu besar. Batasnya 30 MB."
    assert found == (413, {"error": text})
    data = b"a" * (10 * 1024 * 1024 + 1)
    for name in ("a.txt", "a.docx", "a.pdf.txt"):
        assert send(site, data, name) == (413, {"error": document.TOO_BIG})
    # Without a name the smaller limit counts.
    assert site.call("POST", "/document", data)[0] == 413


def test_answer_is_sent_in_pieces(site: Site, monkeypatch: pytest.MonkeyPatch) -> None:
    sizes: list[int] = []
    write = socketserver._SocketWriter.write  # type: ignore[attr-defined]

    def noted(self: object, data: bytes) -> int:
        sizes.append(len(data))
        written: int = write(self, data)
        return written

    monkeypatch.setattr("socketserver._SocketWriter.write", noted)
    text = "a" * 9000 + "b"
    assert send(site, text.encode(), "a.txt") == (200, {"text": text})
    # The first one is the head. Nothing is empty.
    assert sizes[1:] == [4096, 4096, len(text) + len('{"text": ""}') - 8192]


def test_long_question(site: Site) -> None:
    site.model.reply = ('{"answer": "a", "evidence": "bbb"}', "stop")
    # Each character takes six bytes in the request.
    text = "\u0001" * (LIMIT - 4) + " bbb"
    fields = {"document": text, "question": "?", "pages": [0] * 1999 + [LIMIT]}
    status, result = site.call("POST", "/ask", json.dumps(fields).encode())
    assert (status, result["pages"]) == (200, "Halaman 1999 di file PDF")


# The page. Its script is only searched as text here.


def test_page() -> None:
    page = local.PAGE.read_text(encoding="utf-8")
    for marker in ("handleRangeSubmit", "X-Pages", "partText", "Baca halaman ini"):
        assert marker in page
    assert "const MAX_PDF_BYTES = 30 * 1024 * 1024;" in page
    assert "const MAX_FILE_BYTES = 10 * 1024 * 1024;" in page
    assert "Ukurannya paling besar 30 MB." in page
    assert "Kalau PDF terlalu panjang, Anda bisa memilih halaman yang dibaca." in page
    assert "doc.file.arrayBuffer()" in page
    assert "Halaman lain tidak ikut dibaca." in page
