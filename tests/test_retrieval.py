from __future__ import annotations

import pytest

from ask_document.retrieval import (
    RetrievalError,
    SourceDocument,
    chunk_documents,
    search,
)


def document(identifier: str, text: str, pages: tuple[int, ...] = ()) -> SourceDocument:
    return SourceDocument(identifier, f"{identifier}.txt", text, pages)


def test_chunk_ids_offsets_and_pages_are_deterministic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("ask_document.retrieval.CHUNK_CHARS", 32)
    monkeypatch.setattr("ask_document.retrieval.CHUNK_OVERLAP", 6)
    text = (
        "First clause about rent.\nSecond clause about notice.\n"
        "Third clause about fees."
    )
    source = document("D1", text, (0, 25, 51))
    first = chunk_documents((source,))
    second = chunk_documents((source,))

    assert first == second
    assert len(first) > 1
    for passage in first:
        assert passage.text == text[passage.start : passage.end]
        assert passage.identifier.startswith("D1:p")
        assert passage.page_start is not None
        assert passage.page_end is not None


def test_whole_document_baseline_keeps_the_entire_source() -> None:
    text = "Full original text with its source coordinates."
    passages = chunk_documents((document("D2", text),), whole_documents=True)

    assert len(passages) == 1
    assert (passages[0].start, passages[0].end, passages[0].text) == (
        0,
        len(text),
        text,
    )


def test_lexical_search_ranks_exact_terms_and_returns_provenance() -> None:
    docs = (
        document("D1", "The payment is 40 credits each month."),
        document("D2", "Termination requires written notice."),
    )

    hits = search("monthly payment", docs, method="lexical", top_k=2)

    assert hits
    assert hits[0].passage.document_id == "D1"
    assert hits[0].passage.text == docs[0].text
    assert hits[0].lexical_score is not None
    assert hits[0].lexical_score > 0


class FakeEncoder:
    def encode(self, texts: list[str]) -> list[list[float]]:
        values = {
            "notice deadline": [1.0, 0.0],
            "The agreement can be ended after thirty days.": [0.9, 0.1],
            "Bananas are yellow.": [0.0, 1.0],
        }
        return [values[text] for text in texts]


def test_semantic_search_ranks_paraphrased_passage() -> None:
    docs = (
        document("D1", "The agreement can be ended after thirty days."),
        document("D2", "Bananas are yellow."),
    )

    hits = search(
        "notice deadline", docs, method="semantic", top_k=2, encoder=FakeEncoder()
    )

    assert hits[0].passage.document_id == "D1"
    assert hits[0].semantic_score == pytest.approx(0.9)


def test_hybrid_ranks_a_passage_with_lexical_and_semantic_support() -> None:
    docs = (
        document("D1", "The agreement can be ended after thirty days."),
        document("D2", "Bananas are yellow."),
    )

    hits = search(
        "notice deadline", docs, method="hybrid", top_k=2, encoder=FakeEncoder()
    )

    assert hits[0].passage.document_id == "D1"
    assert hits[0].score > hits[1].score


def test_semantic_method_requires_an_encoder() -> None:
    with pytest.raises(ValueError, match="local embedding"):
        search("question", (document("D1", "A source."),), method="semantic", top_k=1)


@pytest.mark.parametrize("top_k", [0, 11, True, "2"])
def test_top_k_is_bounded_and_must_be_an_integer(top_k: object) -> None:
    with pytest.raises(RetrievalError):
        search("question", (document("D1", "A source."),), method="whole", top_k=top_k)  # type: ignore[arg-type]
