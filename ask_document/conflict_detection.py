"""Conservative deterministic detection of conflicting numeric source statements."""

from __future__ import annotations

import re
from collections.abc import Sequence

from ask_document.retrieval import Hit, tokens

STOP = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "before",
        "by",
        "do",
        "does",
        "for",
        "from",
        "has",
        "have",
        "how",
        "in",
        "is",
        "it",
        "may",
        "of",
        "on",
        "or",
        "the",
        "these",
        "this",
        "to",
        "what",
        "when",
        "where",
        "which",
        "who",
        "with",
        "must",
        "should",
        "says",
        "states",
        "states",
        "that",
        "fictional",
        "tenant",
        "agreement",
        "addendum",
        "original",
        "corrected",
        "source",
        "sources",
        "provided",
        "require",
        "requires",
        "give",
        "gives",
        "supplied",
    ]
)
ONES = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
}
TENS = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}
CLAUSE = re.compile(r"[^.!?;\n]+")
WORD = re.compile(r"\d+|[A-Za-z]+")
REPLACEMENT = re.compile(
    r"\b(?:replac(?:e|ed|es|ement)|supersed(?:e|ed|es|ing)|"
    r"substitut(?:e|ed|es|ion))\b",
    re.IGNORECASE,
)
UNIT = re.compile(
    r"\b(days?|hours?|weeks?|months?|years?|minutes?|GBP|USD|EUR|credits?|percent)\b|([£$€%])",
    re.IGNORECASE,
)
UNIT_NAMES = {"£": "gbp", "$": "usd", "€": "eur", "%": "percent"}
GENERIC = frozenset(
    [
        "service",
        "services",
        "number",
        "days",
        "day",
        "hours",
        "hour",
        "weeks",
        "week",
        "months",
        "month",
        "years",
        "year",
        "minutes",
        "minute",
        "gbp",
        "usd",
        "eur",
        "credits",
        "credit",
        "percent",
        "contract",
        "amendment",
    ]
)


def quantity_units(text: str) -> set[str]:
    """Return explicit units so unrelated quantities cannot conflict."""
    units: set[str] = set()
    for match in UNIT.finditer(text):
        unit = (match[1] or match[2]).casefold()
        units.add(UNIT_NAMES.get(unit, unit.removesuffix("s")))
    return units


def numeric_values(text: str) -> set[int]:
    words = [word.casefold() for word in WORD.findall(text)]
    values: set[int] = set()
    index = 0
    while index < len(words):
        word = words[index]
        if word.isdecimal():
            values.add(int(word))
        elif word in ONES:
            values.add(ONES[word])
        elif word in TENS:
            value = TENS[word]
            if (
                index + 1 < len(words)
                and words[index + 1] in ONES
                and ONES[words[index + 1]] < 10
            ):
                value += ONES[words[index + 1]]
                index += 1
            values.add(value)
        index += 1
    return values


def has_numeric_conflict(claim: str, hits: Sequence[Hit], citation: str = "") -> bool:
    """Flag a claim value that conflicts across at least two relevant documents.

    This deliberately requires shared non-generic terms and different document IDs.
    It is a narrow fail-safe for explicit numeric disagreements, not a general
    entailment engine.
    """
    claimed = numeric_values(claim)
    if not claimed:
        return False
    # A quote that explicitly replaces the earlier term and contains the
    # claimed value is direct amendment evidence, not a conflicting value.
    if REPLACEMENT.search(citation) and claimed & numeric_values(citation):
        return False
    claim_units = quantity_units(claim)
    claim_terms = {
        word
        for word in set(tokens(claim)) - STOP - GENERIC
        if not word.isdecimal() and word not in ONES and word not in TENS
    }
    if len(claim_terms) < 2:
        return False
    best: dict[str, tuple[int, set[int]]] = {}
    for hit in hits:
        for clause in CLAUSE.findall(hit.passage.text):
            values = numeric_values(clause)
            if claim_units and not claim_units.intersection(quantity_units(clause)):
                continue
            terms = {
                word
                for word in set(tokens(clause)) - STOP - GENERIC
                if not word.isdecimal() and word not in ONES and word not in TENS
            }
            overlap = len(claim_terms & terms)
            if not values or overlap < 2:
                continue
            prior = best.get(hit.passage.document_id)
            if prior is None or overlap > prior[0]:
                best[hit.passage.document_id] = (overlap, values)
            elif overlap == prior[0]:
                best[hit.passage.document_id] = (
                    overlap,
                    prior[1] | values,
                )
    if len(best) < 2:
        return False
    values = set().union(*(found for _, found in best.values()))
    return len(values) > 1 and not values.issubset(claimed)
