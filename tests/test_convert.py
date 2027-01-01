"""The rules in docs/issue-convert.md, mostly those the fixed cases do not reach."""

import io
import json
from collections.abc import Buffer
from pathlib import Path

import pytest

from answer_check import convert

FIXTURES = Path(__file__).parent.parent / "fixtures"
QUESTIONS = json.loads((FIXTURES / "questions.json").read_text(encoding="utf-8"))
NOT_CREATED = "File jawaban tidak bisa dibuat: "
ABSTENTION = '{"answer": "NOT_FOUND", "evidence": ""}'


def row(question_id: str, prediction: str = ABSTENTION, **more: object) -> str:
    question = QUESTIONS[question_id]
    document = FIXTURES / "documents" / f"{question['document_id']}.txt"
    fields = {
        "id": question_id,
        "context": document.read_bytes().decode("utf-8"),
        "question": question["question"],
        "prediction": prediction,
    }
    return json.dumps(fields | more, ensure_ascii=False)


@pytest.fixture
def results(tmp_path: Path) -> Path:
    return tmp_path / "results.jsonl"


@pytest.fixture
def answers(tmp_path: Path) -> Path:
    return tmp_path / "answers.json"


def save(path: Path, *lines: str) -> None:
    path.write_bytes("\n".join(lines).encode("utf-8"))


def test_example_from_another_folder(
    results: Path,
    answers: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prediction = json.dumps({"answer": "30 days", "evidence": "30 days"})
    save(results, row("Q1", prediction), row("Q3"))
    monkeypatch.chdir(results.parent)
    assert convert.main([results.name, answers.name]) == 0
    assert capsys.readouterr() == (
        "1. Q1: posisi kutipan ditemukan\n"
        "2. Q3: tidak menjawab\n"
        "Jumlah: 2 jawaban, 2 masuk laporan.\n",
        "",
    )
    start = 229 + len("The client may end this agreement with ")
    items = [
        {
            "question_id": "Q1",
            "record": {
                "case_id": "A1",
                "abstain": False,
                "value": "30 days",
                "source_id": "D1",
                "start": start,
                "end": start + 7,
                "quote": "30 days",
            },
        },
        {"question_id": "Q3", "record": {"case_id": "A2", "abstain": True}},
    ]
    expected = json.dumps(items, indent=2, ensure_ascii=True) + "\n"
    assert answers.read_bytes() == expected.encode("ascii")


@pytest.mark.parametrize(
    "prediction",
    [
        '{"answer": "a", "answer": "b", "evidence": "c"}',
        '{"answer": "a"}',
        '{"Answer": "a", "evidence": "c"}',
        '{"answer": NaN, "evidence": "c"}',
        '{"answer": null, "evidence": "c"}',
        f'{{"answer": {"1" * 5000}, "evidence": "c"}}',
        "null",
        f"{ABSTENTION} {ABSTENTION}",
        f"\ufeff{ABSTENTION}",
    ],
)
def test_prediction_not_in_the_wanted_form_is_kept(
    results: Path, answers: Path, capsys: pytest.CaptureFixture[str], prediction: str
) -> None:
    save(results, row("Q3", prediction))
    assert convert.main([str(results), str(answers)]) == 0
    out, err = capsys.readouterr()
    assert out.startswith("1. Q3: bentuk jawaban tidak sesuai\n")
    assert err == ""
    assert json.loads(answers.read_bytes()) == [
        {"question_id": "Q3", "record": prediction}
    ]


@pytest.mark.parametrize(
    ("answer", "outcome"),
    [
        ("\u2003Not_Found\u00a0", "tidak menjawab"),
        ("NOT_FOUND.", "jawaban atau kutipan kosong"),
    ],
)
def test_white_space_and_case_of_not_found(
    results: Path,
    answers: Path,
    capsys: pytest.CaptureFixture[str],
    answer: str,
    outcome: str,
) -> None:
    prediction = json.dumps({"answer": answer, "evidence": ""})
    save(results, row("Q3", f"\u00a0\n{prediction}\u2003"))
    assert convert.main([str(results), str(answers)]) == 0
    assert capsys.readouterr().out.startswith(f"1. Q3: {outcome}\n")


def test_positions_count_characters_and_overlaps(
    tmp_path: Path,
    results: Path,
    answers: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # These questions have no key, so the command would fail if it used one.
    text = "\U0001f4f7\r\nbanana"
    questions = {name: {"document_id": "D", "question": "?"} for name in "XY"}
    (tmp_path / "documents").mkdir()
    (tmp_path / "documents" / "D.txt").write_bytes(text.encode("utf-8"))
    (tmp_path / "questions.json").write_text(json.dumps(questions), encoding="utf-8")
    monkeypatch.setattr(convert, "FIXTURES", tmp_path)
    lines = [
        json.dumps(
            {
                "id": name,
                "context": text,
                "question": "?",
                "prediction": json.dumps({"answer": "a", "evidence": quote}),
            }
        )
        for name, quote in (("X", "ana"), ("Y", "\nban"))
    ]
    save(results, *lines)
    assert convert.main([str(results), str(answers)]) == 0
    assert capsys.readouterr().out == (
        "1. X: kutipan muncul lebih dari sekali, tidak masuk laporan\n"
        "2. Y: posisi kutipan ditemukan\n"
        "Jumlah: 2 jawaban, 1 masuk laporan.\n"
    )
    [item] = json.loads(answers.read_bytes())
    record = item["record"]
    assert (record["case_id"], record["start"], record["end"]) == ("A2", 2, 6)


def test_only_a_line_feed_separates_lines(
    results: Path, answers: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    save(results, row("Q3", note="\u2028\u0085") + "\r", "\u00a0\r", row("Q1"), "{}")
    assert convert.main([str(results), str(answers)]) == 2
    assert capsys.readouterr() == ("", "File hasil tidak sah pada baris 4.\n")
    assert not answers.exists()


def test_byte_order_mark_breaks_the_first_line(
    results: Path, answers: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    save(results, "\ufeff" + row("Q3"))
    assert convert.main([str(results), str(answers)]) == 2
    assert capsys.readouterr() == ("", "File hasil tidak sah pada baris 1.\n")


@pytest.mark.parametrize(
    ("lines", "message"),
    [
        ([row("Q3"), row("Q3"), "x"], "File hasil tidak sah pada baris 2."),
        (
            [row("Q5", '{"answer": "Room B7", "evidence": "Room B7"}')],
            "Tidak ada jawaban yang bisa masuk laporan.",
        ),
    ],
)
def test_first_problem_decides(
    results: Path,
    answers: Path,
    capsys: pytest.CaptureFixture[str],
    lines: list[str],
    message: str,
) -> None:
    save(results, *lines)
    answers.write_bytes(b"old")
    assert convert.main([str(results), str(answers)]) == 2
    assert capsys.readouterr() == ("", f"{message}\n")
    assert answers.read_bytes() == b"old"


@pytest.mark.parametrize(
    ("name", "shown"),
    [
        ("", ""),
        (".", "."),
        ("results.jsonl", "results.jsonl"),
        ("no-such-\udcff/a.json", r"no-such-\udcff/a.json"),
        ("no-such-\x00.json", "no-such-\x00.json"),
    ],
)
def test_answers_that_cannot_be_created(
    results: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    shown: str,
) -> None:
    save(results, row("Q3"))
    before = results.read_bytes()
    monkeypatch.chdir(results.parent)
    assert convert.main([results.name, name]) == 2
    assert capsys.readouterr() == ("", f"{NOT_CREATED}{shown}\n")
    assert list(results.parent.iterdir()) == [results]
    assert results.read_bytes() == before


class FullDisk(io.FileIO):
    def write(self, data: Buffer, /) -> int:
        raise OSError("no space left")


def test_failed_write_leaves_no_file(
    results: Path,
    answers: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    save(results, row("Q3"))
    monkeypatch.setattr(convert, "open", FullDisk, raising=False)
    assert convert.main([str(results), str(answers)]) == 2
    assert capsys.readouterr() == ("", f"{NOT_CREATED}{answers}\n")
    assert not answers.exists()
