from __future__ import annotations

from ask_document.conflict_detection import has_numeric_conflict, numeric_values
from ask_document.retrieval import SourceDocument, search


def test_numeric_values_normalize_digits_and_words() -> None:
    assert numeric_values("thirty days and forty-five credits") == {30, 45}


def test_conflicting_deadlines_are_detected_across_documents() -> None:
    documents = (
        SourceDocument(
            "D1", "agreement.txt", "Written notice is required 30 days before moving."
        ),
        SourceDocument(
            "D2", "addendum.txt", "Written notice is required 45 days before moving."
        ),
    )
    hits = search("written notice days", documents, method="whole", top_k=2)

    assert has_numeric_conflict("Written notice is required 30 days.", hits)


def test_explicit_replacement_does_not_flag_the_superseded_numeric_clause() -> None:
    documents = (
        SourceDocument(
            "D1", "agreement.txt", "The record retention period is 30 days."
        ),
        SourceDocument(
            "D2",
            "amendment.txt",
            "The record retention period in the agreement is replaced with 14 days.",
        ),
    )
    hits = search("record retention period", documents, method="whole", top_k=2)

    claim = "The amended retention period is 14 days."
    evidence = "The retention period is replaced with 14 days."
    assert has_numeric_conflict(claim, hits)
    assert not has_numeric_conflict(claim, hits, evidence)


def test_unrelated_rent_and_deposit_amounts_are_not_conflicts() -> None:
    documents = (
        SourceDocument("D1", "agreement.txt", "Monthly rent is 900 credits."),
        SourceDocument(
            "D2", "deposit.txt", "Refundable security deposit is 500 credits."
        ),
    )
    hits = search("monthly rent", documents, method="whole", top_k=2)

    assert not has_numeric_conflict("Monthly rent is 900 credits.", hits)


def test_fee_is_not_in_conflict_with_unrelated_retention_and_notice() -> None:
    documents = (
        SourceDocument(
            "D1",
            "agreement.txt",
            "The monthly service fee is GBP 240. "
            "The provider must notify within 48 hours.",
        ),
        SourceDocument(
            "D2",
            "amendment.txt",
            "The retention period is replaced with 14 days. "
            "The notice period remains 48 hours.",
        ),
        SourceDocument(
            "D3",
            "other.txt",
            "The fictional service agreement requires termination with 30 days notice.",
        ),
    )
    hits = search("monthly service fee", documents, method="whole", top_k=3)
    claim = (
        "The monthly service fee under the fictional Northstar Archive "
        "service agreement is GBP 240."
    )
    assert not has_numeric_conflict(claim, hits)


def test_same_currency_fee_disagreement_remains_a_conflict() -> None:
    documents = (
        SourceDocument("D1", "a.txt", "The monthly service fee is GBP 240."),
        SourceDocument("D2", "b.txt", "The monthly service fee is GBP 300."),
    )
    hits = search("monthly service fee", documents, method="whole", top_k=2)
    assert has_numeric_conflict("The monthly service fee is GBP 240.", hits)


def test_claim_stating_both_conflicting_values_is_not_a_single_value_conflict() -> None:
    documents = (
        SourceDocument(
            "D1", "agreement.txt", "Written notice is required 30 days before moving."
        ),
        SourceDocument(
            "D2", "addendum.txt", "Written notice is required 45 days before moving."
        ),
    )
    hits = search("written notice days", documents, method="whole", top_k=2)

    assert not has_numeric_conflict(
        "The sources state thirty and forty-five days.", hits
    )
