"""Judge content, quote and form of raw answers. docs/issue-parts.md has the rules.

Run: python -m answer_check.parts RESULTS
"""

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from answer_check.checker import check
from answer_check.convert import (
    NOT_FOUND,
    UnusableInputError,
    _convert,
    _load_questions,
    _load_results,
    _parse,
)
from answer_check.report import (
    JUDGEMENTS,
    NO_ANSWER,
    RIGHT,
    UNREADABLE,
    WRONG,
    _quoted,
)

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
FENCE = "```"
EMPTY = "(kosong)"
NO_QUOTE = "(tidak ada)"
NOT_JUDGED = "Tidak dinilai"

CONTENT_RIGHT = "Benar"
CONTENT_RIGHT_ABSTENTION = "Benar: memang tidak ada di dokumen"
CONTENT_HOLDS_KEY = "Perlu dilihat: memuat jawaban yang diharapkan"
CONTENT_FALSE_ABSTENTION = "Salah: jawabannya ada di dokumen"
CONTENT_OTHER = "Tidak cocok dengan kunci"
CONTENT_INVENTED = "Tidak cocok dengan kunci: dokumen tidak memuat jawabannya"
CONTENT_EMPTY = "Kosong"

QUOTE_EXACT = "Tepat"
QUOTE_LONGER = "Ada di dokumen, lebih panjang dari yang diperlukan"
QUOTE_PART = "Ada di dokumen, tetapi hanya sebagian dari bukti yang diharapkan"
QUOTE_OTHER = "Ada di dokumen, tetapi bukan bukti yang diharapkan"
QUOTE_ABSENT = "Tidak ada persis di dokumen"
QUOTE_NOT_NEEDED = "Tidak diperlukan"
QUOTE_CONTRADICTS = "Bertentangan: tidak menjawab tetapi memberi kutipan"
QUOTE_MISSING = "Tidak ada kutipan"

FORM_RIGHT = "Sesuai"
FORM_FENCED = "Terbaca, tetapi terbungkus tanda kode"
FORM_UNREADABLE = "Tidak terbaca"

NO_VERDICT = "tidak ada, kutipan muncul lebih dari sekali"

# The heading of each part of the totals and its results, in the order of printing.
TOTALS = (
    (
        "Isi",
        (
            CONTENT_RIGHT,
            CONTENT_RIGHT_ABSTENTION,
            CONTENT_HOLDS_KEY,
            CONTENT_FALSE_ABSTENTION,
            CONTENT_OTHER,
            CONTENT_INVENTED,
            CONTENT_EMPTY,
            NOT_JUDGED,
        ),
    ),
    (
        "Kutipan",
        (
            QUOTE_EXACT,
            QUOTE_LONGER,
            QUOTE_PART,
            QUOTE_OTHER,
            QUOTE_ABSENT,
            QUOTE_NOT_NEEDED,
            QUOTE_CONTRADICTS,
            QUOTE_MISSING,
            NOT_JUDGED,
        ),
    ),
    ("Bentuk", (FORM_RIGHT, FORM_FENCED, FORM_UNREADABLE)),
    ("Putusan ketat", (RIGHT, WRONG, NO_VERDICT)),
)
CLOSING = (
    "Posisi kutipan dan nama dokumen tidak diperiksa, karena model tidak memberikannya."
)


def main(args: list[str]) -> int:
    try:
        text = _judge_file(args)
    except UnusableInputError as error:
        # A path can hold characters that UTF-8 cannot encode.
        line = f"{error}\n".encode("utf-8", "backslashreplace")
        sys.stderr.buffer.write(line)
        return 2
    # Bytes, because the default encoding of a redirected stream is not always UTF-8.
    sys.stdout.buffer.write(text.encode("utf-8"))
    return 0


def _judge_file(args: list[str]) -> str:
    """Return the text to print, or raise the first problem."""
    if len(args) != 1:
        raise UnusableInputError("Cara pakai: python -m answer_check.parts RESULTS")
    questions = _load_questions()
    results = _load_results(args[0], questions)
    entries = json.loads((FIXTURES / "questions.json").read_text(encoding="utf-8"))
    lines = []
    judged = []
    for number, (question_id, prediction) in enumerate(results, 1):
        question, key = questions[question_id], entries[question_id]["key"]
        form, fields = _judge_form(prediction)
        lines.append(f"{number}. {question_id}")
        lines.append(f"   Pertanyaan: {question['question']}")
        if fields is None:
            content = quote = NOT_JUDGED
            lines.append(f"   Jawaban model: {UNREADABLE} {_quoted(prediction)}")
        else:
            answer, evidence = fields["answer"], fields["evidence"]
            content = _judge_content(answer, key)
            quote = _judge_quote(answer, evidence, question["context"], key)
            lines.append(f"   Jawaban model: {_shown_answer(answer)}")
            shown = NO_QUOTE if _is_empty(evidence) else _quoted(evidence)
            lines.append(f"   Kutipan model: {shown}")
        strict = _strict_verdict(f"A{number}", question, key, prediction)
        expected = _quoted(key["value"]) if key["answerable"] else NO_ANSWER
        lines.append(f"   Seharusnya: {expected}")
        lines.append(f"   Nilai isi: {content}")
        lines.append(f"   Nilai kutipan: {quote}")
        lines.append(f"   Nilai bentuk: {form}")
        lines.append(f"   Putusan ketat: {strict}")
        lines.append("")
        judged.append((content, quote, form, strict))
    lines.append(f"Jumlah: {len(results)} jawaban.")
    for (heading, order), found in zip(TOTALS, zip(*judged, strict=True), strict=True):
        counts = Counter(found)
        lines.append(heading)
        lines.extend(f"   {counts[name]} {name}" for name in order if counts[name])
    lines.append(CLOSING)
    return "\n".join(lines) + "\n"


def _judge_form(prediction: str) -> tuple[str, dict[str, str] | None]:
    """Return the result and the two fields, or None if they cannot be read."""
    fields = _parse(prediction)
    if fields is not None:
        return FORM_RIGHT, fields
    text = prediction.strip()
    if text.startswith(FENCE) and text.endswith(FENCE):
        inside = text[len(FENCE) : -len(FENCE)].removeprefix("json")
        fields = _parse(inside)
        if fields is not None:
            return FORM_FENCED, fields
    return FORM_UNREADABLE, None


def _judge_content(answer: str, key: dict[str, Any]) -> str:
    if not key["answerable"]:
        if _is_not_found(answer):
            return CONTENT_RIGHT_ABSTENTION
        return CONTENT_EMPTY if _is_empty(answer) else CONTENT_INVENTED
    given, wanted = _normal_form(answer), _normal_form(key["value"])
    if given == wanted:
        return CONTENT_RIGHT
    if _holds_whole(given, wanted):
        return CONTENT_HOLDS_KEY
    if _is_not_found(answer):
        return CONTENT_FALSE_ABSTENTION
    return CONTENT_EMPTY if _is_empty(answer) else CONTENT_OTHER


def _judge_quote(answer: str, evidence: str, document: str, key: dict[str, Any]) -> str:
    if _is_not_found(answer):
        return QUOTE_NOT_NEEDED if _is_empty(evidence) else QUOTE_CONTRADICTS
    if _is_empty(evidence):
        return QUOTE_MISSING
    if evidence not in document:
        return QUOTE_ABSENT
    if key["answerable"]:
        key_quote = document[key["start"] : key["end"]]
        if evidence == key_quote:
            return QUOTE_EXACT
        if key_quote in evidence:
            return QUOTE_LONGER
        if evidence in key_quote:
            return QUOTE_PART
    return QUOTE_OTHER


def _strict_verdict(
    case_id: str, question: dict[str, str], key: dict[str, Any], prediction: str
) -> str:
    """Return the word that the report prints for the record of the converter."""
    record, _ = _convert(case_id, question, prediction)
    if record is None:
        return NO_VERDICT
    document = {"id": question["source_id"], "text": question["context"]}
    word, _ = JUDGEMENTS[check(document, key, record)]
    return word


def _shown_answer(answer: str) -> str:
    if _is_not_found(answer):
        return NO_ANSWER
    return EMPTY if _is_empty(answer) else _quoted(answer)


def _is_not_found(answer: str) -> bool:
    return answer.strip().casefold() == NOT_FOUND


def _is_empty(text: str) -> bool:
    return not text.strip()


def _normal_form(text: str) -> str:
    return " ".join(text.split()).casefold().removesuffix(".").rstrip()


def _holds_whole(text: str, part: str) -> bool:
    """Tell if part occurs with no letter or digit directly before or after it."""
    start = text.find(part)
    while start != -1:
        end = start + len(part)
        # Slices, because there may be no character before or after the part.
        before, after = text[max(start - 1, 0) : start], text[end : end + 1]
        if not before.isalnum() and not after.isalnum():
            return True
        start = text.find(part, start + 1)
    return False


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
