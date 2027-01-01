"""The rules in docs/issue-parts.md, mostly those the fixed cases do not reach."""

import json
from pathlib import Path

import pytest

from answer_check import convert, parts, report

FIXTURES = Path(__file__).parent.parent / "fixtures"
QUESTIONS = json.loads((FIXTURES / "questions.json").read_text(encoding="utf-8"))
OBJECT = '{"answer": "a", "evidence": "b"}'
NO_KEY = {"answerable": False}
DOCUMENT = "One. Two three. Four."
KEY = {"answerable": True, "value": "x", "start": 5, "end": 15}  # "Two three."


def row(question_id: str, prediction: str) -> str:
    question = QUESTIONS[question_id]
    document = FIXTURES / "documents" / f"{question['document_id']}.txt"
    fields = {
        "id": question_id,
        "context": document.read_bytes().decode("utf-8"),
        "question": question["question"],
        "prediction": prediction,
    }
    return json.dumps(fields)


@pytest.mark.parametrize(
    ("prediction", "form"),
    [
        (f"\u2003{OBJECT}\n", parts.FORM_RIGHT),
        (f"```json{OBJECT}```", parts.FORM_FENCED),
        (f"```\u2003\n{OBJECT}\r\n```", parts.FORM_FENCED),
        (f"```jsonjson\n{OBJECT}\n```", parts.FORM_UNREADABLE),
        (f"```python\n{OBJECT}\n```", parts.FORM_UNREADABLE),
        (f"```\njson\n{OBJECT}\n```", parts.FORM_UNREADABLE),
        (f"{OBJECT}\n```", parts.FORM_UNREADABLE),
        (f"```json\n{OBJECT}\n{OBJECT}\n```", parts.FORM_UNREADABLE),
        ("```", parts.FORM_UNREADABLE),
        ("```json```", parts.FORM_UNREADABLE),
        # An ID, because Windows limits the length of the name of a test.
        pytest.param(f"```{'[' * 200_000}```", parts.FORM_UNREADABLE, id="deep"),
    ],
)
def test_form(prediction: str, form: str) -> None:
    result, fields = parts._judge_form(prediction)
    assert result == form
    readable = form != parts.FORM_UNREADABLE
    assert fields == ({"answer": "a", "evidence": "b"} if readable else None)


@pytest.mark.parametrize(
    ("answer", "value", "content"),
    [
        ("30\u2003days .", "30 days", parts.CONTENT_RIGHT),
        ("STRASSE", "Stra\u00dfe.", parts.CONTENT_RIGHT),
        ("30 days. .", "30 days", parts.CONTENT_HOLDS_KEY),
        ("(30 days)", "30 days", parts.CONTENT_HOLDS_KEY),
        ("30 days\u00b2", "30 days", parts.CONTENT_OTHER),
        # The two places overlap and only the second one stands alone.
        ("xa a a", "a a", parts.CONTENT_HOLDS_KEY),
        ("30days", "30 days", parts.CONTENT_OTHER),
        (" Not_Found\n", "30 days", parts.CONTENT_FALSE_ABSTENTION),
        ("NOT_FOUND.", "30 days", parts.CONTENT_OTHER),
        ("\u00a0", "30 days", parts.CONTENT_EMPTY),
        (".", "30 days", parts.CONTENT_OTHER),
    ],
)
def test_content_with_an_answer_in_the_key(
    answer: str, value: str, content: str
) -> None:
    key = {"answerable": True, "value": value}
    assert parts._judge_content(answer, key) == content


@pytest.mark.parametrize(
    ("answer", "content"),
    [
        (" Not_Found\n", parts.CONTENT_RIGHT_ABSTENTION),
        ("\u00a0", parts.CONTENT_EMPTY),
        ("not found", parts.CONTENT_INVENTED),
    ],
)
def test_content_without_an_answer_in_the_key(answer: str, content: str) -> None:
    assert parts._judge_content(answer, NO_KEY) == content


@pytest.mark.parametrize(
    ("answer", "evidence", "key", "quote"),
    [
        ("NOT_FOUND", "\n", KEY, parts.QUOTE_NOT_NEEDED),
        ("NOT_FOUND", "Two three.", KEY, parts.QUOTE_CONTRADICTS),
        ("x", "\n", KEY, parts.QUOTE_MISSING),
        ("", "Two three.", KEY, parts.QUOTE_EXACT),
        ("x", " Two three. ", KEY, parts.QUOTE_LONGER),
        ("x", "Two", KEY, parts.QUOTE_PART),
        ("x", "three. Four", KEY, parts.QUOTE_OTHER),
        ("x", "Two three.", NO_KEY, parts.QUOTE_OTHER),
        # It holds the key quote but does not stand in the document.
        ("x", "Two three. Five.", KEY, parts.QUOTE_ABSENT),
        ("x", "two three.", KEY, parts.QUOTE_ABSENT),
    ],
)
def test_quote(answer: str, evidence: str, key: dict[str, object], quote: str) -> None:
    assert parts._judge_quote(answer, evidence, DOCUMENT, key) == quote


@pytest.mark.parametrize(
    "name",
    [
        "parts/all-exact",
        "parts/content",
        "parts/quote",
        "parts/quote-edges",
        "parts/form",
        "convert/typical",
        "convert/odd-text",
        "convert/form",
        "convert/empty-and-repeated",
    ],
)
def test_strict_verdict_is_that_of_converter_and_report(
    name: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = FIXTURES / f"{name}.jsonl"
    answers = tmp_path / "answers.json"
    assert convert.main([str(path), str(answers)]) == 0
    capsys.readouterr()
    assert report.main([str(answers)]) in (0, 1)
    out = capsys.readouterr().out
    words = dict(
        line.split(". ", 1)[1].split(": ")
        for line in out.split("\n")
        if line[:1].isdigit()
    )
    assert parts.main([str(path)]) == 0
    blocks = capsys.readouterr().out.split("\n\n")[:-1]
    assert blocks
    for block in blocks:
        lines = block.split("\n")
        question_id = lines[0].split(". ")[1]
        word = words.get(question_id, parts.NO_VERDICT)
        assert lines[-1] == f"   Putusan ketat: {word}"


def test_text_of_the_model_stays_on_its_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    prediction = json.dumps({"answer": "a\r\nb\ud800", "evidence": "\x1b[2J"})
    path = tmp_path / "results.jsonl"
    lines = [row("Q3", prediction), row("Q1", " \x85x ")]
    path.write_bytes("\n".join(lines).encode("utf-8"))
    monkeypatch.chdir(tmp_path)
    assert parts.main([path.name]) == 0
    out, err = capsys.readouterr()
    lines = out.split("\n")
    assert lines[2:4] == [
        r'   Jawaban model: "a\r\nb\ud800"',
        r'   Kutipan model: "\x1b[2J"',
    ]
    assert lines[12] == r'   Jawaban model: (tidak terbaca) " \x85x "'
    assert err == ""
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize(
    ("name", "shown"),
    [
        ("no-such-\udcff.jsonl", r"no-such-\udcff.jsonl"),
        ("no-such-\x00.jsonl", "no-such-\x00.jsonl"),
    ],
)
def test_path_that_no_file_can_have(
    capsys: pytest.CaptureFixture[str], name: str, shown: str
) -> None:
    assert parts.main([name]) == 2
    assert capsys.readouterr() == ("", f"File hasil tidak bisa dibuka: {shown}\n")
