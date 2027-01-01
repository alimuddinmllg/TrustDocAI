"""Compare one answer record with the approved key. docs/issue.md has the rules."""

from typing import Any

ABSTENTION_FIELDS = {"case_id", "abstain"}
TEXT_FIELDS = {"case_id", "value", "source_id", "quote"}
ANSWER_FIELDS = TEXT_FIELDS | {"abstain", "start", "end"}


def check(document: dict[str, str], key: dict[str, object], record: object) -> str:
    """Return the verdict of the first matching rule."""
    if not isinstance(record, dict) or not _is_well_formed(record):
        return "malformed"
    if record["abstain"]:
        return "false abstention" if key["answerable"] else "correct abstention"
    if record["source_id"] != document["id"]:
        return "foreign citation"
    text = document["text"]
    start, end = record["start"], record["end"]
    # A slice stops at the end of the text, so an end past it needs its own test.
    if end > len(text) or text[start:end] != record["quote"]:
        return "unsupported evidence"
    if not key["answerable"] or record["value"] != key["value"]:
        return "false answer"
    if (start, end) != (key["start"], key["end"]):
        return "unsupported evidence"
    return "supported"


def _is_well_formed(record: dict[Any, Any]) -> bool:
    if record.get("abstain") is True:
        return set(record) == ABSTENTION_FIELDS and _is_text(record["case_id"])
    return (
        set(record) == ANSWER_FIELDS
        and record["abstain"] is False
        and all(_is_text(record[field]) for field in TEXT_FIELDS)
        and _is_span(record["start"], record["end"])
    )


def _is_text(value: object) -> bool:
    return isinstance(value, str) and value != ""


def _is_span(start: object, end: object) -> bool:
    # bool is a subclass of int, so isinstance would accept true and false.
    return type(start) is int and type(end) is int and 0 <= start < end
