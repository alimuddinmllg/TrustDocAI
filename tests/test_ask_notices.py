"""What the page cannot read and says so.

The rules are in docs/issue-notices.md and docs/issue-notices-more.md.
"""

import io
import json
import subprocess
import sys
import threading
import zipfile
from http.client import HTTPConnection
from pathlib import Path
from typing import Any

import pytest

from ask_document import document
from ask_document.document import UnreadableDocumentError, read_document
from ask_document.notices import find_notice
from ask_document.server import make_server

ROOT = Path(__file__).parent.parent
CASES: list[dict[str, Any]] = json.loads(
    (ROOT / "fixtures" / "ask" / "notices.json").read_text(encoding="utf-8")
)
WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
MATH = "http://schemas.openxmlformats.org/officeDocument/2006/math"
STRICT_WORD = "http://purl.oclc.org/ooxml/wordprocessingml/main"
STRICT_MATH = "http://purl.oclc.org/ooxml/officeDocument/math"
SYMBOL = "<w:p><w:r><w:t>x</w:t><w:sym/></w:r></w:p>"
ONE_SYMBOL = (
    "Ada bagian yang tidak terbaca di file ini: simbol atau kotak centang (1). "
    "Periksa bagian itu langsung di Word."
)


def word_xml(body: str, strict: bool = False) -> bytes:
    word, math = (STRICT_WORD, STRICT_MATH) if strict else (WORD, MATH)
    names = f'xmlns:w="{word}" xmlns:m="{math}"'
    return f"<w:document {names}><w:body>{body}</w:body></w:document>".encode()


def word_file(
    xml: bytes, part: str = "word/document.xml", kind: int = zipfile.ZIP_DEFLATED
) -> bytes:
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w", kind) as archive:
        archive.writestr(part, xml)
    return file.getvalue()


def problem(data: bytes) -> str:
    with pytest.raises(UnreadableDocumentError) as caught:
        find_notice("a.docx", data)
    return str(caught.value)


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_case(case: dict[str, Any]) -> None:
    data = word_file(word_xml(case["body"], case.get("strict", False)))
    assert find_notice(case.get("file", "a.docx"), data) == case["notice"]


def test_other_files_are_not_looked_at() -> None:
    assert find_notice("a.txt", b"not a zip") == ""
    assert find_notice("docx", b"not a zip") == ""


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not a zip",
        word_file(word_xml(SYMBOL), "word/other.xml"),
        word_file(word_xml(SYMBOL)[:-5]),
        word_file(b""),
        word_file(b"<!DOCTYPE a><a/>"),
        word_file(b'<!DOCTYPE a [<!ENTITY b "c">]><a>&b;</a>'),
        word_file(word_xml(SYMBOL), kind=zipfile.ZIP_BZIP2),
        word_file(word_xml(SYMBOL), kind=zipfile.ZIP_STORED).replace(
            b"w:sym", b"w:sum"
        ),
        word_file(b"\xff\xfe\x00"),
        word_file(b'<?xml version="1.0" encoding="x-none"?><a/>'),
    ],
    ids=[
        "empty",
        "not-a-zip",
        "no-main-part",
        "broken-xml",
        "empty-xml",
        "doctype",
        "entity",
        "other-compression",
        "wrong-checksum",
        "encoding",
        "unknown-encoding",
    ],
)
def test_damaged_file(data: bytes) -> None:
    assert problem(data) == document.BAD_WORD


def test_too_big() -> None:
    assert problem(word_file(b" " * (document.MAX_XML_BYTES + 1))) == document.TOO_BIG


@pytest.mark.parametrize("name", ["w:x", "w:del", "x", "m:oMath"])
def test_limit_of_open_elements(name: str) -> None:
    # The document and its body are open too.
    depth = document.MAX_OPEN_ELEMENTS - 2
    body = f"<{name}>" * depth + f"</{name}>" * depth + SYMBOL
    formula = "rumus (1). " if name == "m:oMath" else ""
    wanted = ONE_SYMBOL.replace("(1). ", f"(1), {formula}") if formula else ONE_SYMBOL
    assert find_notice("a.docx", word_file(word_xml(body))) == wanted
    body = f"<{name}>{body}</{name}>"
    assert problem(word_file(word_xml(body))) == document.BAD_WORD


def test_each_call_starts_at_zero() -> None:
    data = word_file(word_xml(SYMBOL))
    assert [find_notice("a.docx", data) for _ in range(3)] == [ONE_SYMBOL] * 3


def test_reading_does_not_change() -> None:
    assert read_document("a.docx", word_file(word_xml(SYMBOL))) == "x"


def test_nothing_is_printed_or_loaded() -> None:
    code = (
        "import sys, ask_document.notices as n; "
        "bad = {'ssl', 'http.client', 'xml.etree.ElementTree'} & set(sys.modules); "
        "print(sorted(bad), n.find_notice('a.txt', b''))"
    )
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-B", "-c", code], cwd=ROOT, capture_output=True, check=True
    )
    assert (done.stdout.strip(), done.stderr) == (b"[]", b"")


class NoModel:
    def state(self) -> str:
        return "ready"

    def start(self) -> None: ...

    def ask(self, messages: list[dict[str, str]]) -> tuple[str, str | None]:
        raise AssertionError(messages)


def upload(name: str, data: bytes) -> tuple[int, Any]:
    server, key = make_server(NoModel())
    thread = threading.Thread(target=server.serve_forever, args=(0.02,))
    thread.start()
    link = HTTPConnection("127.0.0.1", server.server_port, timeout=20)
    try:
        link.request("POST", "/document", data, {"X-Ask-Key": key, "X-File-Name": name})
        answer = link.getresponse()
        return answer.status, json.loads(answer.read())
    finally:
        link.close()
        server.shutdown()
        thread.join()
        server.server_close()


def test_server() -> None:
    data = word_file(word_xml(SYMBOL))
    assert upload("a.docx", data) == (200, {"text": "x", "notice": ONE_SYMBOL})
    # Without a notice the answer has the text alone.
    plain = word_file(word_xml(SYMBOL.replace("<w:sym/>", "")))
    assert upload("a.docx", plain) == (200, {"text": "x"})
    assert upload("a.txt", b"x") == (200, {"text": "x"})


def test_server_errors_stay() -> None:
    only = word_file(word_xml("<w:p><w:r><w:sym/></w:r></w:p>"))
    assert upload("a.docx", only) == (422, {"error": document.NO_TEXT})
    assert upload("a.docx", b"x") == (422, {"error": document.BAD_WORD})
    assert upload("a.doc", b"x") == (422, {"error": document.WRONG_KIND})
