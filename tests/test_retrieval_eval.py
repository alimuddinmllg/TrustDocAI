from __future__ import annotations

import json

from ask_document.retrieval_eval import FIXTURE, TOP_K_SETTINGS


def test_frozen_benchmark_has_25_labeled_cases_and_distinct_splits() -> None:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    cases = fixture["cases"]

    assert len(cases) == 25
    assert sum(case["split"] == "development" for case in cases) == 19
    assert sum(case["split"] == "heldout" for case in cases) == 6
    assert TOP_K_SETTINGS == (1, 3, 5)
    assert len({case["id"] for case in cases}) == len(cases)


def test_fixture_evidence_and_expected_abstention_labels_are_consistent() -> None:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    documents = fixture["documents"]
    categories = {case["category"] for case in fixture["cases"]}

    assert categories == {
        "direct-supported",
        "semantic-paraphrase",
        "multi-passage",
        "unsupported",
        "contradictory",
        "ambiguous",
    }
    for case in fixture["cases"]:
        assert 1 <= len(case["documents"]) <= 5
        assert case["expected_abstain"] is (case["expected_outcome"] != "supported")
        for item in case["evidence"]:
            assert item["document_id"] in case["documents"]
            assert item["text"] in documents[item["document_id"]]["text"]
