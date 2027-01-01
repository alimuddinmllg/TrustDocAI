"""Name what a Word file holds that the page cannot read."""

from xml.parsers import expat

from ask_document.document import (
    BAD_WORD,
    LEFT_OUT,
    MAX_OPEN_ELEMENTS,
    WORD_NAMESPACES,
    UnreadableDocumentError,
    _unpack_main_part,
)

MATH_NAMESPACES = (
    "http://schemas.openxmlformats.org/officeDocument/2006/math",
    "http://purl.oclc.org/ooxml/officeDocument/math",
)


def find_notice(name: str, data: bytes) -> str:
    kind = name.lower()
    if not kind.endswith(".docx"):
        return ""
    try:
        xml = _unpack_main_part(data)
    except UnreadableDocumentError:
        raise
    except Exception:
        raise UnreadableDocumentError(BAD_WORD) from None
    try:
        counts = _Counter().read(xml)
    except UnreadableDocumentError:
        raise
    except Exception:
        raise UnreadableDocumentError(BAD_WORD) from None
    return _sentence(counts)


class _Counter:
    """Counts what the page cannot read, without recursion."""

    def __init__(self) -> None:
        self._open = 0
        self._left_out = 0
        self._math = False
        self._symbols = 0
        self._formulas = 0
        self._endnotes = 0
        self._dd_lists = 0
        self._chunks = 0

    def read(self, xml: bytes) -> tuple[int, int, int, int, int]:
        parser = expat.ParserCreate(namespace_separator=" ")
        parser.StartDoctypeDeclHandler = self._refuse_doctype
        parser.StartElementHandler = self._start
        parser.EndElementHandler = self._end
        parser.Parse(xml, True)
        return (
            self._symbols,
            self._formulas,
            self._endnotes,
            self._dd_lists,
            self._chunks,
        )

    def _refuse_doctype(self, *_: object) -> None:
        raise UnreadableDocumentError(BAD_WORD)

    def _start(self, name: str, _attributes: object) -> None:
        self._open += 1
        if self._open > MAX_OPEN_ELEMENTS:
            raise UnreadableDocumentError(BAD_WORD)
        namespace, _, local = name.rpartition(" ")
        is_word = namespace in WORD_NAMESPACES
        is_math = namespace in MATH_NAMESPACES
        if self._left_out or self._math or local == "Fallback":
            self._left_out += 1
        elif (is_word and local == "sym") or (is_word and local == "checkBox"):
            self._symbols += 1
        elif is_word and local == "endnoteReference":
            self._endnotes += 1
        elif is_word and local == "ddList":
            self._dd_lists += 1
        elif is_word and (local == "altChunk" or local == "subDoc"):
            self._chunks += 1
        elif is_math and local == "oMath":
            self._formulas += 1
            self._math = True
        elif is_word and local in LEFT_OUT:
            self._left_out += 1

    def _end(self, name: str) -> None:
        self._open -= 1
        if self._left_out:
            self._left_out -= 1
            return
        namespace, _, local = name.rpartition(" ")
        if local == "oMath" and namespace in MATH_NAMESPACES:
            self._math = False


def _sentence(counts: tuple[int, int, int, int, int]) -> str:
    symbols, formulas, endnotes, dd_lists, chunks = counts
    kinds: list[tuple[str, int]] = [
        ("simbol atau kotak centang", symbols),
        ("rumus", formulas),
        ("catatan akhir", endnotes),
        ("daftar pilihan formulir lama", dd_lists),
        ("dokumen sisipan", chunks),
    ]
    parts = [f"{word} ({count})" for word, count in kinds if count]
    if not parts:
        return ""
    return (
        "Ada bagian yang tidak terbaca di file ini: "
        + ", ".join(parts)
        + ". Periksa bagian itu langsung di Word."
    )
