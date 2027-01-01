"""Judging answers: the rules in docs/issue-ask.md that the fixed cases do not reach."""

import json
import time
from itertools import pairwise
from typing import Any

import pytest

from ask_document import answer
from ask_document.answer import judge


def judged(document: str, evidence: str, value: str = "x") -> dict[str, Any]:
    prediction = json.dumps({"answer": value, "evidence": evidence})
    return judge(document, prediction, "stop")


def marked(document: str, evidence: str) -> list[str]:
    parts = judged(document, evidence)["parts"]
    assert "".join(text for text, _ in parts) == document
    assert all(text for text, _ in parts)
    marks = [mark for _, mark in parts]
    assert all(one != other for one, other in pairwise(marks))
    return [text for text, mark in parts if mark]


@pytest.mark.parametrize(
    ("document", "evidence", "places"),
    [
        ("a \u2010\u2011 bcd", "a -- bcd", ["a \u2010\u2011 bcd"]),
        ("a -- bcd", "a \u2013\u2014 bcd", ["a -- bcd"]),
        ("\u2018abc\u2019", "'abc'", ["\u2018abc\u2019"]),
        # A minus is not one of the equal signs.
        ("a \u2212 bcd", "a - bcd", []),
        ("ab\u00a0\u2003\n cd", "ab cd", ["ab\u00a0\u2003\n cd"]),
        ("ab cd", "abcd", []),
        # Places that touch, and one directly after a letter where a sign begins it.
        ("(abc)(abc)", "(abc)", ["(abc)(abc)"]),
        ("x(abc)y", "(abc)", ["(abc)"]),
        ("abc\u00b2 abc_ abc", "abc", ["abc", "abc"]),
        ("abcabc", "abc", []),
        ("abc", "abc def", []),
        ("stra\u00dfe", "strasse", []),
    ],
)
def test_places(document: str, evidence: str, places: list[str]) -> None:
    assert marked(document, evidence) == places
    status = "found" if places else "no_quote"
    assert judged(document, evidence)["status"] == status


def test_occurrences_are_those_of_a_simple_search() -> None:
    text = "aabaabaaabaabaab"
    for start in range(len(text)):
        for end in range(start + 1, len(text) + 1):
            part = text[start:end]
            places = [i for i in range(len(text)) if text.startswith(part, i)]
            assert list(answer._occurrences(text, part)) == places


def test_empty_answer_comes_before_the_quote() -> None:
    assert judged("abc", "", "")["status"] == "unusable"
    assert judged("abc", "", "NOT_FOUND.")["message"] == answer.NOTHING_TO_CHECK


def test_three_letters_or_digits_are_enough() -> None:
    assert judged("a, b, c", "a, b, c")["status"] == "found"
    assert judged("a, b, c", "a, b,")["message"] == answer.NOTHING_TO_CHECK


@pytest.mark.parametrize(
    ("document", "evidence"),
    [
        pytest.param("a" * 120_000, "a" * 60_000, id="one-letter"),
        pytest.param("a " * 60_000, "a " * 30_000, id="places-everywhere"),
        pytest.param("ab" * 60_000, "ab" * 30_000 + "c", id="almost"),
        pytest.param("(a)" * 40_000, "(a)" * 20_000, id="overlap"),
        pytest.param(" \n" * 60_000, "abc", id="white-space"),
    ],
)
def test_speed(document: str, evidence: str) -> None:
    start = time.perf_counter()
    judged(document, evidence)
    assert time.perf_counter() - start < 3
