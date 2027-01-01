"""The rules in docs/issue-report.md, mostly those the fixed cases do not reach."""

import json
from pathlib import Path

import pytest

from answer_check.report import main

NOT_JSON = "File jawaban bukan JSON yang sah: "
NOT_OPENED = "File jawaban tidak bisa dibuka: "
ABSTENTION = {"question_id": "Q3", "record": {"case_id": "T1", "abstain": True}}


def answer(**changes: object) -> dict[str, object]:
    record: dict[str, object] = {
        "case_id": "T1",
        "abstain": False,
        "value": "Room B7",
        "source_id": "D2",
        "start": 160,
        "end": 215,
        "quote": "The borrower returns every item to the desk in Room B7.",
    }
    return {"question_id": "Q5", "record": record | changes}


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "answers.json"


def test_example_of_the_issue(path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path.write_text(json.dumps([answer(value="Room B1"), ABSTENTION]), encoding="utf-8")
    assert main([str(path)]) == 1
    out, err = capsys.readouterr()
    assert err == ""
    assert out == (
        "1. Q5: SALAH\n"
        "   Pertanyaan: Where does the borrower return items?\n"
        '   Jawaban: "Room B1"\n'
        '   Kutipan: "The borrower returns every item to the desk in Room B7."\n'
        '   Seharusnya: "Room B7"\n'
        "   Alasan: Isi jawaban tidak sama dengan yang seharusnya.\n"
        "\n"
        "2. Q3: BENAR\n"
        "   Pertanyaan: How many boxes may the client store?\n"
        "   Jawaban: (tidak menjawab)\n"
        "   Seharusnya: (tidak menjawab)\n"
        "   Alasan: Memang tidak menjawab, karena dokumen tidak memuat jawabannya.\n"
        "\n"
        "Jumlah: 2 jawaban, 1 benar, 1 salah.\n"
    )


def test_fixtures_are_found_from_another_folder(
    path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    path.write_text(json.dumps([answer()]), encoding="utf-8")
    monkeypatch.chdir(path.parent)
    assert main([path.name]) == 0
    out, err = capsys.readouterr()
    assert out.endswith("\n\nJumlah: 1 jawaban, 1 benar, 0 salah.\n")
    assert err == ""


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("\r\n\x00\x7f\x85", r"\r\n\x00\x7f\x85"),
        ("\u200b\u202e\u2029\ufeff", r"\u200b\u202e\u2029\ufeff"),
        ("\U000e0001\udfff", r"\U000e0001\udfff"),
        # Printable text stays as it is, also a backslash and a quotation mark.
        ("caf\u00e9 \u4e09 \U0001f4f7", "caf\u00e9 \u4e09 \U0001f4f7"),
        (r'\n "x" \\', r'\n "x" \\'),
    ],
)
def test_text_stays_on_its_line(
    path: Path, capsys: pytest.CaptureFixture[str], text: str, shown: str
) -> None:
    path.write_text(json.dumps([answer(value=text, quote=text)]), encoding="utf-8")
    assert main([str(path)]) == 1
    lines = capsys.readouterr().out.split("\n")
    assert lines[2:4] == [f'   Jawaban: "{shown}"', f'   Kutipan: "{shown}"']

    path.write_text(json.dumps([{"question_id": text, "record": 1}]), encoding="utf-8")
    assert main([str(path)]) == 2
    line = f'Jawaban nomor 1 memakai question_id yang tidak dikenal: "{shown}"\n'
    assert capsys.readouterr() == ("", line)


@pytest.mark.parametrize(
    "content",
    [
        json.dumps([ABSTENTION]).encode("utf-16"),
        json.dumps([ABSTENTION]).encode("utf-32"),
        b"\xef\xbb\xbf\xef\xbb\xbf[]",
        b"\xef\xbb\xbf",
        b"[] []",
    ],
)
def test_bytes_that_are_not_json_in_utf_8(
    path: Path, capsys: pytest.CaptureFixture[str], content: bytes
) -> None:
    path.write_bytes(content)
    assert main([str(path)]) == 2
    assert capsys.readouterr() == ("", f"{NOT_JSON}{path}\n")


@pytest.mark.parametrize(
    ("name", "shown"),
    [
        ("", ""),
        ("no-such-\u4e09.json", "no-such-\u4e09.json"),
        ("no-such-\udcff.json", r"no-such-\udcff.json"),
        ("no-such-\x00.json", "no-such-\x00.json"),
    ],
)
def test_path_that_cannot_be_read(
    capsys: pytest.CaptureFixture[str], name: str, shown: str
) -> None:
    assert main([name]) == 2
    assert capsys.readouterr() == ("", f"{NOT_OPENED}{shown}\n")


@pytest.mark.parametrize("content", ["null", "0", '"Q3"', "{}"])
def test_json_that_is_not_a_list(
    path: Path, capsys: pytest.CaptureFixture[str], content: str
) -> None:
    path.write_text(content, encoding="utf-8")
    assert main([str(path)]) == 2
    line = "File jawaban harus berisi daftar jawaban yang tidak kosong.\n"
    assert capsys.readouterr() == ("", line)


@pytest.mark.parametrize(
    "item",
    [
        None,
        ["question_id", "record"],
        "question_id",
        {},
        {"record": None},
        {"question_id": None, "record": None},
        {"question_id": ["Q3"], "record": None},
        {"question_id": "Q3", "Record": None},
        # The fields of an item are checked before its ID.
        {"question_id": "Q9"},
    ],
)
def test_first_bad_item_decides(
    path: Path, capsys: pytest.CaptureFixture[str], item: object
) -> None:
    unknown = {"question_id": "Q9", "record": None}
    path.write_text(json.dumps([ABSTENTION, item, unknown]), encoding="utf-8")
    assert main([str(path)]) == 2
    line = "Jawaban nomor 2 harus berisi question_id dan record saja.\n"
    assert capsys.readouterr() == ("", line)
