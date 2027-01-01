"""The rules in docs/issue.md, including limits that the fixed cases do not reach."""

from copy import deepcopy

import pytest

from answer_check.checker import check

# The accent makes character offsets differ from byte offsets.
DOCUMENT = {
    "id": "D1",
    "text": "Café rules. A loan lasts 5 days. A loan is 5 days long.",
}
ANSWERABLE: dict[str, object] = {
    "answerable": True,
    "value": "5 days",
    "source_id": "D1",
    "start": 12,
    "end": 32,
}
UNANSWERABLE: dict[str, object] = {"answerable": False}
OTHER_SPAN: dict[str, object] = {
    "start": 33,
    "end": 55,
    "quote": "A loan is 5 days long.",
}


def answer(**changes: object) -> dict[str, object]:
    record: dict[str, object] = {
        "case_id": "T1",
        "abstain": False,
        "value": "5 days",
        "source_id": "D1",
        "start": 12,
        "end": 32,
        "quote": "A loan lasts 5 days.",
    }
    return record | changes


def test_supported() -> None:
    assert check(DOCUMENT, ANSWERABLE, answer()) == "supported"


def test_abstention() -> None:
    record = {"case_id": "T1", "abstain": True}
    assert check(DOCUMENT, UNANSWERABLE, record) == "correct abstention"
    assert check(DOCUMENT, ANSWERABLE, record) == "false abstention"


@pytest.mark.parametrize("key", [ANSWERABLE, UNANSWERABLE])
@pytest.mark.parametrize(
    "changes",
    [
        {"source_id": "D2"},
        {"source_id": "d1"},
        {"source_id": "D1 "},
        {"source_id": "D2", "value": "6 days", "quote": "Not there."},
    ],
)
def test_foreign_citation_comes_before_quote_and_value(
    key: dict[str, object], changes: dict[str, object]
) -> None:
    assert check(DOCUMENT, key, answer(**changes)) == "foreign citation"


@pytest.mark.parametrize("key", [ANSWERABLE, UNANSWERABLE])
@pytest.mark.parametrize(
    "changes",
    [
        {"quote": "a loan lasts 5 days."},
        {"quote": "A loan lasts 5 days. "},
        {"quote": "Not there.", "value": "6 days"},
        # The offsets of the quote in bytes.
        {"start": 13, "end": 33},
        # A plain slice would return the quote for these two.
        OTHER_SPAN | {"end": 56},
        OTHER_SPAN | {"end": 10**30},
        {"start": 10**30, "end": 10**30 + 1},
    ],
)
def test_quote_that_differs_comes_before_value(
    key: dict[str, object], changes: dict[str, object]
) -> None:
    assert check(DOCUMENT, key, answer(**changes)) == "unsupported evidence"


@pytest.mark.parametrize(
    "changes",
    [
        {"value": "6 days"},
        {"value": "5 Days"},
        {"value": "5 days "},
        OTHER_SPAN | {"value": "6 days"},
    ],
)
def test_other_value_is_a_false_answer(changes: dict[str, object]) -> None:
    assert check(DOCUMENT, ANSWERABLE, answer(**changes)) == "false answer"


def test_answer_without_an_answerable_key_is_a_false_answer() -> None:
    assert check(DOCUMENT, UNANSWERABLE, answer()) == "false answer"


def test_real_span_up_to_the_end_of_the_text_that_is_not_the_key_span() -> None:
    record = answer(**OTHER_SPAN)
    assert check(DOCUMENT, ANSWERABLE, record) == "unsupported evidence"


@pytest.mark.parametrize("key", [ANSWERABLE, UNANSWERABLE])
@pytest.mark.parametrize(
    "record",
    [
        None,
        True,
        7,
        1.5,
        "abstain",
        [],
        ["case_id", "abstain"],
        {},
        {"abstain": True},
        {"case_id": "T1"},
        {"case_id": "T1", "abstain": False},
        {"case_id": "T1", "abstain": 1},
        {"case_id": "", "abstain": True},
        {"case_id": 1, "abstain": True},
        {"case_id": "T1", "abstain": True, "quote": None},
        {"case_id": "T1", "abstain": True, "note": "extra"},
        answer(abstain=True),
        answer(abstain=0),
        answer(abstain=None),
        answer(abstain="false"),
        answer(abstain=[]),
        answer(note="extra"),
        answer(start=-1),
        answer(start=-1, source_id="D2"),
        answer(start=32),
        answer(start=33),
        answer(start=False),
        answer(start=0, end=True),
        answer(start=12.0),
        answer(end=32.0),
        answer(end="32"),
        answer(end=None),
    ],
)
def test_malformed(key: dict[str, object], record: object) -> None:
    assert check(DOCUMENT, key, record) == "malformed"


@pytest.mark.parametrize("field", list(answer()))
def test_answer_without_a_field_is_malformed(field: str) -> None:
    record = answer()
    del record[field]
    assert check(DOCUMENT, ANSWERABLE, record) == "malformed"


@pytest.mark.parametrize("field", ["case_id", "value", "source_id", "quote"])
@pytest.mark.parametrize("value", ["", None, 5, ["D1"], {"text": "D1"}])
def test_text_field_that_is_empty_or_not_text_is_malformed(
    field: str, value: object
) -> None:
    record = answer(**{field: value})
    assert check(DOCUMENT, ANSWERABLE, record) == "malformed"


@pytest.mark.parametrize(
    "record", [answer(), answer(quote=["x"]), {"case_id": "T1", "abstain": True}]
)
def test_input_is_not_changed(record: dict[str, object]) -> None:
    inputs = (deepcopy(DOCUMENT), deepcopy(ANSWERABLE), deepcopy(record))
    check(*inputs)
    assert inputs == (DOCUMENT, ANSWERABLE, record)
