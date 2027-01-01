"""Print a readable report on a file of answers. docs/issue-report.md has the rules.

Run: python -m answer_check.report ANSWERS
"""

import json
import sys
from pathlib import Path
from typing import Any

from answer_check.checker import check

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
ITEM_FIELDS = {"question_id", "record"}
NO_ANSWER = "(tidak menjawab)"
UNREADABLE = "(tidak terbaca)"
RIGHT = "BENAR"
WRONG = "SALAH"
# The word and the reason for each verdict of the checker.
JUDGEMENTS = {
    "supported": (
        RIGHT,
        "Isi jawaban benar dan kutipannya tepat.",
    ),
    "correct abstention": (
        RIGHT,
        "Memang tidak menjawab, karena dokumen tidak memuat jawabannya.",
    ),
    "false answer": (
        WRONG,
        "Isi jawaban tidak sama dengan yang seharusnya.",
    ),
    "false abstention": (
        WRONG,
        "Tidak menjawab, padahal jawabannya ada di dokumen.",
    ),
    "unsupported evidence": (
        WRONG,
        "Kutipannya tidak tepat, jadi jawaban ini tidak terbukti.",
    ),
    "foreign citation": (
        WRONG,
        "Jawaban menunjuk dokumen lain, bukan dokumen untuk pertanyaan ini.",
    ),
    "malformed": (
        WRONG,
        "Catatan jawaban rusak atau tidak lengkap, jadi tidak bisa dinilai.",
    ),
}


class UnusableInputError(Exception):
    """The input cannot be reported on. The message is the line for the user."""


def main(args: list[str]) -> int:
    questions = json.loads((FIXTURES / "questions.json").read_text(encoding="utf-8"))
    try:
        answers = _load_answers(args, questions)
    except UnusableInputError as error:
        # A path can hold characters that UTF-8 cannot encode.
        line = f"{error}\n".encode("utf-8", "backslashreplace")
        sys.stderr.buffer.write(line)
        return 2
    text, all_right = _report(answers, questions)
    # Bytes, because the default encoding of a redirected stream is not always UTF-8.
    sys.stdout.buffer.write(text.encode("utf-8"))
    return 0 if all_right else 1


def _load_answers(args: list[str], questions: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the items of the file, or raise the first problem."""
    if len(args) != 1:
        raise UnusableInputError("Cara pakai: python -m answer_check.report ANSWERS")
    path = args[0]
    try:
        data = Path(path).read_bytes()
    except (OSError, ValueError) as error:  # ValueError: a path no system accepts.
        raise UnusableInputError(f"File jawaban tidak bisa dibuka: {path}") from error
    try:
        # Decoded here, because json.loads would also accept UTF-16 and UTF-32 bytes.
        answers = json.loads(data.decode("utf-8-sig"))
    except (ValueError, RecursionError, MemoryError) as error:
        raise UnusableInputError(f"File jawaban bukan JSON yang sah: {path}") from error
    if not isinstance(answers, list) or not answers:
        raise UnusableInputError(
            "File jawaban harus berisi daftar jawaban yang tidak kosong."
        )
    for number, item in enumerate(answers, 1):
        if (
            not isinstance(item, dict)
            or set(item) != ITEM_FIELDS
            or not isinstance(item["question_id"], str)
        ):
            raise UnusableInputError(
                f"Jawaban nomor {number} harus berisi question_id dan record saja."
            )
        if item["question_id"] not in questions:
            raise UnusableInputError(
                f"Jawaban nomor {number} memakai question_id yang tidak dikenal: "
                + _quoted(item["question_id"])
            )
    return answers


def _report(
    answers: list[dict[str, Any]], questions: dict[str, Any]
) -> tuple[str, bool]:
    """Return the text and whether every answer is right."""
    lines = []
    right = 0
    for number, item in enumerate(answers, 1):
        question = questions[item["question_id"]]
        key, record = question["key"], item["record"]
        verdict = check(_load_document(question["document_id"]), key, record)
        word, reason = JUDGEMENTS[verdict]
        right += word == RIGHT
        lines.append(f"{number}. {item['question_id']}: {word}")
        lines.append(f"   Pertanyaan: {question['question']}")
        if verdict == "malformed":
            lines.append(f"   Jawaban: {UNREADABLE}")
        elif record["abstain"]:
            lines.append(f"   Jawaban: {NO_ANSWER}")
        else:
            lines.append(f"   Jawaban: {_quoted(record['value'])}")
            lines.append(f"   Kutipan: {_quoted(record['quote'])}")
        expected = _quoted(key["value"]) if key["answerable"] else NO_ANSWER
        lines.append(f"   Seharusnya: {expected}")
        lines.append(f"   Alasan: {reason}")
        lines.append("")
    total = len(answers)
    wrong = total - right
    lines.append(f"Jumlah: {total} jawaban, {right} benar, {wrong} salah.")
    return "\n".join(lines) + "\n", wrong == 0


def _load_document(name: str) -> dict[str, str]:
    # Bytes, because reading as text would change line ends and so the offsets.
    text = (FIXTURES / "documents" / f"{name}.txt").read_bytes().decode("utf-8")
    return {"id": name, "text": text}


def _quoted(text: str) -> str:
    """Put text in quotes, with escapes for all that could leave its line."""
    shown = "".join(
        char if char.isprintable() else char.encode("unicode_escape").decode("ascii")
        for char in text
    )
    return f'"{shown}"'


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
