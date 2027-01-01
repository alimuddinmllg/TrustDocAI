"""Reading documents: rules in docs/issue-ask.md that the fixed cases do not reach."""

import io
import zipfile

import pytest

from ask_document import document
from ask_document.document import UnreadableDocumentError, clean_text, read_document

WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def paragraph(text: str) -> str:
    return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"


def word_xml(body: str) -> bytes:
    return f'<w:document xmlns:w="{WORD}"><w:body>{body}</w:body></w:document>'.encode()


def word_file(xml: bytes, compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w", compression) as archive:
        archive.writestr("word/document.xml", xml)
    return file.getvalue()


def problem(name: str, data: bytes) -> str:
    with pytest.raises(UnreadableDocumentError) as caught:
        read_document(name, data)
    return str(caught.value)


DELETED = (
    "<w:p><w:r><w:t>a</w:t></w:r><w:del><w:r><w:tab/><w:br/></w:r></w:del>"
    "<w:r><w:t>b</w:t></w:r></w:p>"
)
ROW = (
    "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>a</w:t><w:br/><w:t>b</w:t></w:r></w:p></w:tc>"
    f"<w:tc><w:p/></w:tc><w:tc>{paragraph('c')}<w:p/></w:tc></w:tr></w:tbl>"
)


@pytest.mark.parametrize(
    ("body", "text"),
    [
        # A deleted run can hold more than deleted text.
        (DELETED, "ab"),
        (paragraph("a") + "<w:p/>" + paragraph("b"), "a\n\nb"),
        # A row stays one line, and a cell without text keeps its place.
        (ROW, "a b\t\tc"),
        ("<w:p><w:r><w:instrText>PAGE</w:instrText><w:t>1</w:t></w:r></w:p>", "1"),
        ("<w:p>x<w:r>y<w:t>z</w:t></w:r></w:p>", "z"),
        ('<w:p><t xmlns="urn:x">x</t><w:r><w:t>y</w:t></w:r></w:p>', "y"),
        (f'<w:p><Fallback xmlns="urn:x">{paragraph("x")}</Fallback></w:p>y', None),
    ],
)
def test_word_text(body: str, text: str | None) -> None:
    data = word_file(word_xml(body))
    if text is None:
        assert problem("a.docx", data) == document.NO_TEXT
    else:
        assert read_document("a.docx", data) == text


def test_deep_word_file() -> None:
    depth = 100_000
    body = "<w:x>" * depth + paragraph("a") + "</w:x>" * depth
    assert read_document("a.docx", word_file(word_xml(body))) == "a"


@pytest.mark.parametrize("name", ["w:x", "w:del", "x"])
def test_limit_of_open_elements(name: str) -> None:
    # The document and its body are open too.
    depth = document.MAX_OPEN_ELEMENTS - 2
    body = f"<{name}>" * depth + f"</{name}>" * depth + paragraph("a")
    assert read_document("a.docx", word_file(word_xml(body))) == "a"
    body = f"<{name}>{body}</{name}>"
    assert problem("a.docx", word_file(word_xml(body))) == document.BAD_WORD


def test_size_in_the_zip_is_not_trusted() -> None:
    xml = word_xml(paragraph("a" * 500))
    small = (10).to_bytes(4, "little")
    data = word_file(xml).replace(len(xml).to_bytes(4, "little"), small)
    assert read_document("a.docx", data) == "a" * 500
    size = document.MAX_XML_BYTES + 1
    data = word_file(b" " * size).replace(size.to_bytes(4, "little"), small)
    assert problem("a.docx", data) == document.TOO_BIG


def test_encrypted_word_file() -> None:
    data = bytearray(word_file(word_xml(paragraph("a"))))
    data[data.index(b"PK\x03\x04") + 6] |= 1
    data[data.index(b"PK\x01\x02") + 8] |= 1
    assert problem("a.docx", bytes(data)) == document.BAD_WORD


@pytest.mark.parametrize("compression", [zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA])
def test_compression_that_word_does_not_use(compression: int) -> None:
    data = word_file(word_xml(paragraph("a")), compression)
    assert problem("a.docx", data) == document.BAD_WORD


def test_stored_and_damaged_word_file() -> None:
    data = word_file(word_xml(paragraph("abc")), zipfile.ZIP_STORED)
    assert read_document("a.docx", data) == "abc"
    assert problem("a.docx", data.replace(b"abc", b"abd")) == document.BAD_WORD


def test_text_with_a_mark_is_not_read_as_another_encoding() -> None:
    assert problem("a.txt", b"\xef\xbb\xbf\xe9") == document.BAD_TEXT


def test_clean_text_changes_nothing_else() -> None:
    assert clean_text("\u00a0a\r\r\nb \t c\u2028d\n") == "a\n\nb \t c\u2028d"
    assert clean_text(" " + "a" * 120_000 + " ") == "a" * 120_000
