"""Names and numbers that the quote does not contain. docs/issue-unquoted.md.

docs/issue-clearer.md has the text of the warning and its place in the page.
docs/issue-fewer.md has the rules for lists and languages.

The script of the page is only searched as text here. It is not run.
"""

import json
import re
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from ask_document.answer import find_unquoted, judge
from ask_document.server import PAGE, make_server
from tests.test_ask_server import FakeModel, Site

CASES = Path(__file__).parent.parent / "fixtures" / "ask" / "unquoted.json"
TEXT = PAGE.read_text(encoding="utf-8")
LINES = [line.rstrip() for line in TEXT.splitlines()]
DOCUMENT = "Data HASOC dipakai.\r\nBiaya sewa 40 kredit."
QUOTE = "Biaya sewa 40 kredit."
FIRST_LINE = (
    "Kalimat ini dari jawaban, bukan dari dokumen. Cek di dokumen, karena tidak semua "
    "isinya ada di kutipan:"
)
INDONESIAN = (
    "yang dan di dari untuk pada dengan adalah ini itu tidak atau oleh dalam ke akan "
    "juga karena sebagai telah dapat bisa ada tersebut"
)
ENGLISH = (
    "the of and to that for with are were by be from this it or not which at have has "
    "than its their these"
)
CHECK = (
    f'{FIRST_LINE}\n- "Biaya HASOC dan OLID 40" Tidak ada di kutipan, tetapi ada di '
    "bagian lain dokumen: HASOC. Tidak ditemukan di dokumen: OLID."
)


@pytest.mark.parametrize(
    "case",
    json.loads(CASES.read_text(encoding="utf-8")),
    ids=lambda case: str(case["name"]),
)
def test_case(case: dict[str, str]) -> None:
    found = find_unquoted(case["document"], case["answer"], case["quote"])
    assert found == case["expected"]


@pytest.mark.parametrize(
    "part",
    [
        "7",
        "7.",
        "A",
        "A7",
        "Ab ",
        "a. ",
        ".",
        "7,,",
        "A7. ",
        "\n",
        " ",
        "7. ",
        "\n1. A",
        "1. 2. ",
        "1. A 2) B ",
        "the ",
        "yang the ",
    ],
)
def test_speed(part: str) -> None:
    document, answer = part * (120000 // len(part)), part * (20000 // len(part))
    start = time.perf_counter()
    find_unquoted(document, answer, "x")
    find_unquoted("x", document, document)
    assert time.perf_counter() - start < 1


def test_many_different_words() -> None:
    answer = " ".join(f"A{number}" for number in range(3000))
    document = " ".join(f"B{number}" for number in range(9000))
    start = time.perf_counter()
    assert find_unquoted(document, answer, document).endswith(", A2999.")
    assert time.perf_counter() - start < 1


def test_many_sentences_with_the_same_missing_word() -> None:
    start = time.perf_counter()
    found = find_unquoted("Biaya sewa " * 5400, "OLID. " * 3300, "Biaya sewa " * 5400)
    assert time.perf_counter() - start < 1
    assert found.endswith("\nMasih ada 3295 kalimat lain yang perlu dicek.")
    assert len(found.split("\n")) == 7


def test_long_list() -> None:
    answer = " ".join(f"{number}. sewa" for number in range(1, 100))
    assert find_unquoted("Biaya sewa", answer, "Biaya sewa") == ""
    found = find_unquoted("Biaya sewa", f"{answer} 100. sewa", "Biaya sewa")
    assert found == f'{FIRST_LINE}\n- "sewa 100." Tidak ditemukan di dokumen: 100.'


@pytest.mark.parametrize("word", [*INDONESIAN.split(), *ENGLISH.split()])
def test_small_word(word: str) -> None:
    other = "the of and" if word in INDONESIAN.split() else "yang dan di"
    marked = f'{FIRST_LINE}\n- "%s" Tidak ditemukan di dokumen: Mawar.'
    answer = f"{word} {word} {word.title()} Mawar"
    assert find_unquoted(f"kota {other}", answer.lower(), "kota") == ""
    assert find_unquoted(f"kota {other}", f"{word} {word} {word} Mawar", "kota") == ""
    two = f"{word} {word} Mawar"
    assert find_unquoted(f"kota {other}", two, "kota") == marked % two
    same = f"{word} {word} {word} Mawar"
    assert find_unquoted(f"kota {same.lower()[:-6]}", same, "kota") == marked % same


@pytest.mark.parametrize("word", ["a", "in", "is", "was", "on", "an", "as", "per"])
def test_word_of_no_language(word: str) -> None:
    answer = f"{word} {word} {word} Mawar"
    assert "Mawar" in find_unquoted("kota yang dan di", answer, "kota")
    assert "Mawar" in find_unquoted("kota the of and", answer, "kota")


def test_judge_does_not_change() -> None:
    prediction = json.dumps({"answer": "Data OLID", "evidence": QUOTE})
    result = judge(DOCUMENT, prediction, "stop")
    assert set(result) == {"status", "message", "answer", "quote", "parts"}


@pytest.fixture
def asked() -> Iterator[Site]:
    model = FakeModel()
    server, key = make_server(model)
    thread = threading.Thread(target=server.serve_forever, args=(0.02,))
    thread.start()
    yield Site(model, server.server_port, key)
    server.shutdown()
    thread.join()
    server.server_close()


@pytest.mark.parametrize(
    ("answer", "evidence", "status", "check"),
    [
        ("Biaya HASOC dan OLID 40", QUOTE, "found", CHECK),
        ("Biaya sewa 40 kredit", QUOTE, "found", None),
        ("Biaya HASOC dan OLID 40", "Biaya sewa 50 kredit.", "no_quote", None),
        ("Biaya HASOC dan OLID 40", "", "no_quote", None),
        ("NOT_FOUND", "", "not_found", None),
        ("", QUOTE, "unusable", None),
    ],
)
def test_server(
    asked: Site, answer: str, evidence: str, status: str, check: str | None
) -> None:
    prediction = json.dumps({"answer": answer, "evidence": evidence})
    asked.model.reply = prediction, "stop"
    body = json.dumps({"document": DOCUMENT, "question": "Berapa?"}).encode()
    code, result = asked.call("POST", "/ask", body)
    wanted: dict[str, Any] = judge(DOCUMENT.replace("\r", ""), prediction, "stop")
    wanted = json.loads(json.dumps(wanted))
    if check is not None:
        wanted["check"] = check
    assert (code, result["status"], result) == (200, status, wanted)


def function(name: str) -> str:
    found = re.search(rf"function {name}\(.*?\n}}\n", TEXT, re.DOTALL)
    assert found is not None
    return found[0]


def test_page_has_the_element_above_the_answer() -> None:
    card = function("createAnswerCard")
    assert card.index("if (result && result.check)") < card.index("const answerText")
    assert 'check.className = "box warning"' in card
    assert "check.textContent = result.check" in card


def test_page_keeps_the_line_breaks() -> None:
    assert (
        ".answer-card .box { white-space: pre-wrap; overflow-wrap: anywhere; }" in TEXT
    )


def test_page_fills_and_empties_it() -> None:
    card = function("createAnswerCard")
    assert "result.check" in card
    assert 'byId("answer-area").replaceChildren()' in function("ask")
    assert "innerHTML" not in TEXT
