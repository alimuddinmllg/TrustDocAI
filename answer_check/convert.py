"""Turn raw model answers into answer records. docs/issue-convert.md has the rules.

Run: python -m answer_check.convert RESULTS ANSWERS
"""

import json
import sys
from contextlib import suppress
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
NOT_FOUND = "not_found"
RESULT_FIELDS = ("id", "context", "question", "prediction")
ANSWER_FIELDS = {"answer", "evidence"}


class UnusableInputError(Exception):
    """Nothing can be converted. The message is the line for the user."""


def main(args: list[str]) -> int:
    try:
        text = _convert_file(args)
    except UnusableInputError as error:
        # A path can hold characters that UTF-8 cannot encode.
        line = f"{error}\n".encode("utf-8", "backslashreplace")
        sys.stderr.buffer.write(line)
        return 2
    # Bytes, because the default encoding of a redirected stream is not always UTF-8.
    sys.stdout.buffer.write(text.encode("utf-8"))
    return 0


def _convert_file(args: list[str]) -> str:
    """Write the answers and return the text to print, or raise the first problem."""
    if len(args) != 2:
        raise UnusableInputError(
            "Cara pakai: python -m answer_check.convert RESULTS ANSWERS"
        )
    results_path, answers_path = args
    questions = _load_questions()
    results = _load_results(results_path, questions)
    items = []
    lines = []
    for number, (question_id, prediction) in enumerate(results, 1):
        record, outcome = _convert(f"A{number}", questions[question_id], prediction)
        if record is not None:
            items.append({"question_id": question_id, "record": record})
        lines.append(f"{number}. {question_id}: {outcome}")
    if not items:
        raise UnusableInputError("Tidak ada jawaban yang bisa masuk laporan.")
    _write_new(answers_path, json.dumps(items, indent=2, ensure_ascii=True) + "\n")
    lines.append(f"Jumlah: {len(results)} jawaban, {len(items)} masuk laporan.")
    return "\n".join(lines) + "\n"


def _load_questions() -> dict[str, dict[str, str]]:
    """Return the question and its document for each ID, without the keys."""
    data = json.loads((FIXTURES / "questions.json").read_text(encoding="utf-8"))
    questions = {}
    for question_id, entry in data.items():
        name = entry["document_id"]
        # Bytes, because reading as text would change line ends and so the offsets.
        text = (FIXTURES / "documents" / f"{name}.txt").read_bytes().decode("utf-8")
        questions[question_id] = {
            "question": entry["question"],
            "source_id": name,
            "context": text,
        }
    return questions


def _load_results(
    path: str, questions: dict[str, dict[str, str]]
) -> list[tuple[str, str]]:
    """Return the question ID and the prediction of each answer."""
    try:
        data = Path(path).read_bytes()
    except (OSError, ValueError) as error:  # ValueError: a path no system accepts.
        raise UnusableInputError(f"File hasil tidak bisa dibuka: {path}") from error
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise UnusableInputError(f"File hasil bukan teks UTF-8: {path}") from error
    results: dict[str, str] = {}
    # Not splitlines, which also splits at characters that JSON allows in a string.
    for number, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except (ValueError, RecursionError, MemoryError):
            row = None
        if not _is_valid(row, questions) or row["id"] in results:
            raise UnusableInputError(f"File hasil tidak sah pada baris {number}.")
        results[row["id"]] = row["prediction"]
    if not results:
        raise UnusableInputError(f"File hasil kosong: {path}")
    return list(results.items())


def _is_valid(row: Any, questions: dict[str, dict[str, str]]) -> bool:
    if not isinstance(row, dict):
        return False
    if not all(isinstance(row.get(field), str) for field in RESULT_FIELDS):
        return False
    question = questions.get(row["id"])
    return (
        question is not None
        and question["context"] == row["context"]
        and question["question"] == row["question"]
    )


def _convert(
    case_id: str, question: dict[str, str], prediction: str
) -> tuple[dict[str, object] | str | None, str]:
    """Return the record, or None if there is none, and the text to print."""
    fields = _parse(prediction)
    if fields is None:
        return prediction, "bentuk jawaban tidak sesuai"
    value, quote = fields["answer"], fields["evidence"]
    if value.strip().casefold() == NOT_FOUND:
        if not quote:
            return {"case_id": case_id, "abstain": True}, "tidak menjawab"
        return (
            {"case_id": case_id, "abstain": True, "quote": quote},
            "tidak menjawab tetapi memberi kutipan",
        )
    record: dict[str, object] = {
        "case_id": case_id,
        "abstain": False,
        "value": value,
        "source_id": question["source_id"],
    }
    if not value or not quote:
        return record | {"quote": quote}, "jawaban atau kutipan kosong"
    text = question["context"]
    start = text.find(quote)
    outcome = "posisi kutipan ditemukan"
    if start == -1:
        # Past the end of the document, so that it can never match.
        start = len(text)
        outcome = "kutipan tidak ada di dokumen, posisi hanya penanda"
    elif text.find(quote, start + 1) != -1:
        return None, "kutipan muncul lebih dari sekali, tidak masuk laporan"
    span = {"start": start, "end": start + len(quote), "quote": quote}
    return record | span, outcome


def _parse(prediction: str) -> dict[str, str] | None:
    """Return the two fields, or None if the prediction is not in the wanted form."""
    try:
        fields = json.loads(prediction.strip(), object_pairs_hook=_without_repeats)
    except (ValueError, RecursionError, MemoryError):
        return None
    if not isinstance(fields, dict) or set(fields) != ANSWER_FIELDS:
        return None
    if not all(isinstance(value, str) for value in fields.values()):
        return None
    return fields


def _without_repeats(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    # Python would keep the last of two equal fields and silently drop the other.
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("repeated field")
    return fields


def _write_new(path: str, text: str) -> None:
    created = False
    try:
        with open(path, "xb") as file:
            created = True
            file.write(text.encode("ascii"))
    except (OSError, ValueError) as error:
        if created:  # For example a full disk. Leave no partial file.
            with suppress(OSError):
                Path(path).unlink()
        raise UnusableInputError(f"File jawaban tidak bisa dibuat: {path}") from error


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
