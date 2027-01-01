"""The fixtures agree with each other. This says nothing about a checker."""

import importlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).parent.parent / "fixtures"
QUESTIONS: dict[str, Any] = json.loads(
    (FIXTURES / "questions.json").read_text(encoding="utf-8")
)
CASES: list[dict[str, Any]] = json.loads(
    (FIXTURES / "cases.json").read_text(encoding="utf-8")
)


def test_package_imports() -> None:
    importlib.import_module("answer_check")


def test_answerable_keys_point_to_text_with_the_value() -> None:
    for question in QUESTIONS.values():
        document = question["document_id"]
        text = (FIXTURES / "documents" / f"{document}.txt").read_bytes().decode()
        key = question["key"]
        if key["answerable"]:
            assert key["source_id"] == document
            assert 0 <= key["start"] < key["end"] <= len(text)
            assert key["value"] in text[key["start"] : key["end"]]
        else:
            assert key == {"answerable": False}


def test_two_cases_for_each_class() -> None:
    assert len({case["case_id"] for case in CASES}) == len(CASES) == 22
    assert set(Counter(case["class"] for case in CASES).values()) == {2}
    for case in CASES:
        assert case["question_id"] in QUESTIONS
        assert case["record"]["case_id"] == case["case_id"]
