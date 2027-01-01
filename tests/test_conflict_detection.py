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


def test_unrelated_rent_and_deposit_amounts_are_not_conflicts() -> None:
    documents = (
        SourceDocument("D1", "agreement.txt", "Monthly rent is 900 credits."),
        SourceDocument(
            "D2", "deposit.txt", "Refundable security deposit is 500 credits."
        ),
    )
    hits = search("monthly rent", documents, method="whole", top_k=2)

    assert not has_numeric_conflict("Monthly rent is 900 credits.", hits)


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
