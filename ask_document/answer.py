"""Ask the model and judge its answer. docs/issue-ask.md has the rules."""

import re
from bisect import bisect_right
from collections.abc import Iterator

from answer_check.parts import _is_empty, _is_not_found, _judge_form

SYSTEM = (
    "You are a document extraction assistant. Answer using ONLY the excerpt. "
    "Return a JSON object with keys answer and evidence. Copy the evidence verbatim. "
    "If the requested fact is not stated, use answer NOT_FOUND and evidence an empty "
    "string. Write the answer in the language of the question."
)
UNUSABLE = (
    "Tidak ada jawaban yang bisa dipakai. Coba tanyakan lagi atau ubah pertanyaannya."
)
NOT_IN_DOCUMENT = (
    "Model tidak menemukan jawabannya di dokumen. Jawabannya mungkin tetap ada, "
    "jadi periksa sendiri kalau penting."
)
NOTHING_TO_CHECK = (
    "Jangan andalkan jawaban ini. Model tidak memberi kutipan yang bisa diperiksa."
)
QUOTE_ABSENT = "Jangan andalkan jawaban ini. Kutipannya tidak ada di dokumen."
QUOTE_PRESENT = (
    "Kutipan ini ada di dokumen. Baca kutipannya dan putuskan sendiri apakah benar "
    "mendukung jawaban."
)
MIN_QUOTE = 3  # Letters and digits.

_PIECES = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]+")
_WORDS = re.compile(rf"(?:{_PIECES.pattern})+")
_LIST_NUMBER = re.compile(r"(?<!\S)\d{1,2}[.)](?=\s)")

_INDONESIAN = (
    "yang dan di dari untuk pada dengan adalah ini itu tidak "
    "atau oleh dalam ke akan juga karena sebagai telah dapat bisa ada tersebut"
)

_ENGLISH = (
    "the of and to that for with are were by be from this it or not "
    "which at have has than its their these"
)

# One character for one, so that every place keeps its number.
SAME_SIGNS = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2010": "-",
        "\u2011": "-",
        "\u2013": "-",
        "\u2014": "-",
    }
)


def messages(document: str, question: str) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": f"Excerpt:\n{document}\n\nQuestion: {question}"},
    ]


def judge(
    document: str, prediction: str, finish_reason: str | None
) -> dict[str, object]:
    _, fields = _judge_form(prediction)
    if finish_reason != "stop" or fields is None or _is_empty(fields["answer"]):
        return _result(document, "unusable", UNUSABLE)
    answer, evidence = fields["answer"].strip(), fields["evidence"].strip()
    if _is_not_found(answer):
        if evidence:
            return _result(document, "unusable", UNUSABLE)
        return _result(document, "not_found", NOT_IN_DOCUMENT)
    if sum(character.isalnum() for character in evidence) < MIN_QUOTE:
        return _result(document, "no_quote", NOTHING_TO_CHECK, answer, evidence)
    places = _find_quote(document, evidence)
    if not places:
        return _result(document, "no_quote", QUOTE_ABSENT, answer, evidence)
    return _result(document, "found", QUOTE_PRESENT, answer, evidence, places)


def _result(
    document: str,
    status: str,
    message: str,
    answer: str = "",
    quote: str = "",
    places: list[tuple[int, int]] | None = None,
) -> dict[str, object]:
    return {
        "status": status,
        "message": message,
        "answer": answer,
        "quote": quote,
        "parts": _split(document, places or []),
    }


def _find_quote(document: str, quote: str) -> list[tuple[int, int]]:
    """Return start and end of every place of the quote, in order."""
    wanted = " ".join(quote.translate(SAME_SIGNS).split())
    words: list[str] = []
    origins: list[int] = []  # The place in the document of each character in text.
    for word in re.finditer(r"\S+", document.translate(SAME_SIGNS)):
        if words:
            origins.append(word.start() - 1)
        words.append(word.group())
        origins.extend(range(word.start(), word.end()))
    text = " ".join(words)
    places = []
    for first in _occurrences(text, wanted):
        start = origins[first]
        end = origins[first + len(wanted) - 1] + 1
        # Slices, because there may be no character before or after the quote.
        before, after = document[max(start - 1, 0) : start], document[end : end + 1]
        if wanted[0].isalnum() and before.isalnum():
            continue
        if wanted[-1].isalnum() and after.isalnum():
            continue
        places.append((start, end))
    return places


def _occurrences(text: str, part: str) -> Iterator[int]:
    """Yield the start of each occurrence, also of those that overlap.

    This is the method of Knuth, Morris and Pratt. A loop with str.find takes far too
    long for a long quote that repeats itself.
    """
    if len(part) > len(text):
        return
    # For each beginning of part: the length of its longest end that part begins with.
    shorter = [0] * len(part)
    length = 0
    for index in range(1, len(part)):
        while length and part[index] != part[length]:
            length = shorter[length - 1]
        if part[index] == part[length]:
            length += 1
        shorter[index] = length
    length = 0
    for index, character in enumerate(text):
        while length and character != part[length]:
            length = shorter[length - 1]
        if character == part[length]:
            length += 1
        if length == len(part):
            yield index + 1 - length
            length = shorter[length - 1]


def _split(document: str, places: list[tuple[int, int]]) -> list[list[object]]:
    merged: list[tuple[int, int]] = []
    for start, end in places:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    parts: list[list[object]] = []
    done = 0
    for start, end in merged:
        if start > done:
            parts.append([document[done:start], False])
        parts.append([document[start:end], True])
        done = end
    if done < len(document):
        parts.append([document[done:], False])
    return parts


def find_pages(parts: list[list[object]], starts: list[int]) -> str:
    """Return the text that names the pages of the marked parts, or "".

    Each part is a list with two entries, a text and whether it is marked.
    `starts` has the place in the whole text where each page begins.
    """
    names: list[str] = []
    place = 0
    for text, marked in parts:
        length = len(str(text))
        if marked:
            first = bisect_right(starts, place)
            last = bisect_right(starts, place + length - 1)
            name = str(first) if first == last else f"{first}-{last}"
            if name not in names:
                names.append(name)
        place += length
    if not names:
        return ""
    return f"Halaman {', '.join(names)} di file PDF"


def _plain(text: str) -> str:
    """Replace each character that is alphanumeric but not a letter or digit."""
    return "".join(
        "_" if c.isalnum() and not (c.isalpha() or c.isdecimal()) else c for c in text
    )


def _pieces(text: str) -> str:
    """Return the casefolded pieces of text joined by one space, padded with one."""
    return " " + " ".join(_PIECES.findall(_plain(text))).casefold() + " "


def _begins_sentence(gap: str) -> bool:
    """True if the gap holds a line end or a sign with a white space."""
    return "\n" in gap or (
        any(c in gap for c in ".!?") and any(c.isspace() for c in gap)
    )


def _counts(word: str, first: bool) -> bool:
    """True if the word has a digit, an inner upper case, or a capital start."""
    return (
        any(c.isdecimal() for c in word)
        or any(c.isupper() for c in word[1:])
        or (word[:1].isupper() and not first)
    )


def _without_list_numbers(text: str) -> str:
    """Return text with a line end instead of each number of a list."""
    lists: list[list[re.Match[str]]] = []
    for match in _LIST_NUMBER.finditer(text):
        value = int(match.group()[:-1])
        if value == 1:
            lists.append([match])
        elif lists and value == len(lists[-1]) + 1:
            lists[-1].append(match)
    parts: list[str] = []
    done = 0
    for group in lists:
        if len(group) < 2:
            continue
        for match in group:
            parts.append(text[done : match.start()])
            done = match.end()
    parts.append(text[done:])
    return "\n".join(parts)


def _language(text: str) -> str:
    """Return "id", "en", or "" if the language is unclear."""
    words = _pieces(text).split()
    indonesian = sum(words.count(word) for word in _INDONESIAN.split())
    english = sum(words.count(word) for word in _ENGLISH.split())
    if indonesian >= 3 and indonesian >= 2 * english:
        return "id"
    if english >= 3 and english >= 2 * indonesian:
        return "en"
    return ""


def _sentences(text: str) -> list[str]:
    """Return each sentence of text, cut at line ends and at signs with whitespace."""
    sentences: list[str] = []
    start = 0
    end = 0
    for word in _WORDS.finditer(_plain(text)):
        gap = text[end : word.start()]
        if _begins_sentence(gap):
            cut = gap.find("\n")
            if cut < 0:
                cut = max(i for i in range(len(gap)) if gap[i].isspace())
            cut += end
            sentences.append(text[start:cut])
            start = cut
        end = word.end()
    sentences.append(text[start:])
    return sentences


def _line(sentence: str, document: str, quote: str, differ: bool) -> str:
    """Return the line about words of sentence that quote does not contain."""
    taken: set[str] = set()
    elsewhere: list[str] = []
    nowhere: list[str] = []
    for index, word in enumerate(_WORDS.finditer(_plain(sentence)), 1):
        key = _pieces(word.group())
        if (
            (not _counts(word.group(), differ or index == 1))
            or (key in quote)
            or (key in taken)
        ):
            continue
        taken.add(key)
        if key in document:
            elsewhere.append(word.group())
        else:
            nowhere.append(word.group())
    if not elsewhere and not nowhere:
        return ""
    shown = " ".join(sentence.split())
    if len(shown) > 200:
        shown = shown[:200] + "\u2026"
    line = "- " + '"' + shown + '"'
    if elsewhere:
        line += " Tidak ada di kutipan, tetapi ada di bagian lain dokumen: "
        line += ", ".join(elsewhere) + "."
    if nowhere:
        line += " Tidak ditemukan di dokumen: "
        line += ", ".join(nowhere) + "."
    return line


def find_unquoted(document: str, answer: str, quote: str) -> str:
    """Return the text about words that quote does not contain, or ""."""
    prepared_document = _pieces(document)
    prepared_quote = _pieces(quote)
    sentences = _sentences(_without_list_numbers(answer))
    differ = {
        _language(answer),
        _language(document),
    } == {"id", "en"}
    found = [
        _line(sentence, prepared_document, prepared_quote, differ)
        for sentence in sentences
    ]
    lines = [line for line in found if line != ""]
    if not lines:
        return ""
    text = [
        "Kalimat ini dari jawaban, bukan dari dokumen. Cek di dokumen, karena tidak "
        "semua isinya ada di kutipan:",
        *lines[:5],
    ]
    if len(lines) > 5:
        text.append(f"Masih ada {len(lines) - 5} kalimat lain yang perlu dicek.")
    return "\n".join(text)
