"""Read .txt and .docx files as plain text. docs/issue-ask.md has the rules."""

import codecs
import io
import zipfile
from xml.parsers import expat

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_PDF_BYTES = 30 * 1024 * 1024
MAX_XML_BYTES = 20 * 1024 * 1024
MAX_CHARACTERS = 120_000
# The parser keeps something in memory for each element that is open.
MAX_OPEN_ELEMENTS = 200_000

WRONG_KIND = (
    "Jenis file ini belum bisa dibaca. Pilih file .docx, .pdf atau .txt, "
    "atau tempel teksnya."
)
TOO_BIG = "File ini terlalu besar."
PDF_TOO_BIG = "File PDF ini terlalu besar. Batasnya 30 MB."
BAD_TEXT = "File teks ini tidak bisa dibaca."
BAD_WORD = "File Word ini tidak bisa dibaca."
NO_TEXT = "Dokumen ini tidak berisi teks yang bisa dibaca."

MAIN_PART = "word/document.xml"
WORD_NAMESPACES = (
    "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "http://purl.oclc.org/ooxml/wordprocessingml/main",
)
# Nothing inside these counts. A tab in pPr is a tab stop, not a character.
LEFT_OUT = ("pPr", "del", "moveFrom", "txbxContent")
CHARACTERS = {"tab": "\t", "br": "\n", "cr": "\n", "noBreakHyphen": "-"}


class UnreadableDocumentError(Exception):
    """The document cannot be used. The message is the text for the person."""


def read_document(name: str, data: bytes) -> str:
    kind = name.lower()
    if not kind.endswith((".txt", ".docx")):
        raise UnreadableDocumentError(WRONG_KIND)
    if len(data) > MAX_FILE_BYTES:
        raise UnreadableDocumentError(TOO_BIG)
    return clean_text(_read_text(data) if kind.endswith(".txt") else _read_word(data))


def clean_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise UnreadableDocumentError(NO_TEXT)
    if len(text) > MAX_CHARACTERS:
        raise UnreadableDocumentError(
            f"Dokumen ini terlalu panjang: {len(text)} karakter. "
            f"Batasnya {MAX_CHARACTERS}. Tempel bagian yang Anda perlukan saja."
        )
    return text


def _read_text(data: bytes) -> str:
    try:
        if data.startswith(codecs.BOM_UTF8):
            text = data.decode("utf-8-sig")
        elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            text = data.decode("utf-16")
        else:
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                text = data.decode("cp1252")
    except UnicodeDecodeError as error:
        raise UnreadableDocumentError(BAD_TEXT) from error
    if "\0" in text:
        raise UnreadableDocumentError(BAD_TEXT)
    return text


def _read_word(data: bytes) -> str:
    try:
        return _WordReader().read(_unpack_main_part(data))
    except UnreadableDocumentError:
        raise
    except Exception as error:
        # A damaged file can fail in many ways: zip, compression, encoding or XML.
        raise UnreadableDocumentError(BAD_WORD) from error


def _unpack_main_part(data: bytes) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        info = archive.getinfo(MAIN_PART)
        # Word uses only these two. The others unpack without a limit on the size.
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise UnreadableDocumentError(BAD_WORD)
        # zipfile stops at the size that the zip states, which can be false. With a
        # large one it reads to the real end, and the read below sets the limit.
        info.file_size = 2 * MAX_XML_BYTES
        with archive.open(info) as part:
            xml = part.read(MAX_XML_BYTES + 1)
    if len(xml) > MAX_XML_BYTES:
        raise UnreadableDocumentError(TOO_BIG)
    return xml


class _WordReader:
    """Collects the lines from the events of the parser, so without recursion."""

    def __init__(self) -> None:
        self._lines: list[str] = []
        self._pieces: list[str] = []  # Of the open paragraph.
        self._cells: list[list[str]] = []  # Of the open outer row.
        self._open = 0  # Open elements of any kind.
        self._left_out = 0  # Open elements from the first left out one.
        self._paragraphs = 0
        self._rows = 0
        self._in_text = False

    def read(self, xml: bytes) -> str:
        parser = expat.ParserCreate(namespace_separator=" ")
        parser.buffer_text = True
        parser.StartDoctypeDeclHandler = self._refuse_doctype
        parser.StartElementHandler = self._start
        parser.EndElementHandler = self._end
        parser.CharacterDataHandler = self._characters
        parser.Parse(xml, True)
        return "\n".join(self._lines)

    def _refuse_doctype(self, *_: object) -> None:
        # Entities can only be declared after this point.
        raise UnreadableDocumentError(BAD_WORD)

    def _start(self, name: str, _attributes: object) -> None:
        self._open += 1
        if self._open > MAX_OPEN_ELEMENTS:
            raise UnreadableDocumentError(BAD_WORD)
        namespace, _, local = name.rpartition(" ")
        is_word = namespace in WORD_NAMESPACES
        if self._left_out or local == "Fallback" or (is_word and local in LEFT_OUT):
            self._left_out += 1
        elif not is_word:
            return
        elif local == "p":
            self._paragraphs += 1
        elif local == "tr":
            self._rows += 1
            if self._rows == 1:
                self._cells = []
        elif local == "tc":
            if self._rows == 1:
                self._cells.append([])
        elif self._paragraphs:
            self._in_text = local == "t"
            self._pieces.append(CHARACTERS.get(local, ""))

    def _end(self, name: str) -> None:
        self._open -= 1
        if self._left_out:
            self._left_out -= 1
            return
        namespace, _, local = name.rpartition(" ")
        if namespace not in WORD_NAMESPACES:
            return
        if local == "t":
            self._in_text = False
        elif local == "p":
            self._paragraphs -= 1
            self._end_paragraph()
        elif local == "tr":
            self._rows -= 1
            if not self._rows:
                self._lines.append("\t".join(" ".join(cell) for cell in self._cells))

    def _end_paragraph(self) -> None:
        text = "".join(self._pieces)
        self._pieces.clear()
        if not self._rows:
            self._lines.append(text)
        elif text:
            if not self._cells:
                self._cells.append([])
            # A row is one line, so a line break inside a cell becomes a space.
            self._cells[-1].append(text.replace("\n", " "))

    def _characters(self, text: str) -> None:
        if self._in_text and not self._left_out:
            self._pieces.append(text)
