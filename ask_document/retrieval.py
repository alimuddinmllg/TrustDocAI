"""Deterministic, source-aware retrieval for the session Evidence Q&A flow."""

from __future__ import annotations

import math
import re
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass
from typing import Protocol

TOKEN = re.compile(r"[^\W_]+", re.UNICODE)
CHUNK_CHARS = 1200
CHUNK_OVERLAP = 160
MAX_TOP_K = 10
RRF_K = 60


class Encoder(Protocol):
    def encode(self, texts: list[str]) -> list[list[float]]: ...


class RetrievalError(ValueError):
    """The requested retrieval operation cannot be completed safely."""


class SemanticUnavailable(RetrievalError):
    """The approved local embedding runtime or its cached model is unavailable."""


@dataclass(frozen=True)
class SourceDocument:
    identifier: str
    name: str
    text: str
    page_starts: tuple[int, ...] = ()


@dataclass(frozen=True)
class Passage:
    identifier: str
    document_id: str
    document_name: str
    start: int
    end: int
    text: str
    page_start: int | None
    page_end: int | None


@dataclass(frozen=True)
class Hit:
    passage: Passage
    score: float
    lexical_score: float | None
    semantic_score: float | None

    def as_dict(self) -> dict[str, object]:
        return {
            "passage_id": self.passage.identifier,
            "document_id": self.passage.document_id,
            "document_name": self.passage.document_name,
            "start": self.passage.start,
            "end": self.passage.end,
            "page_start": self.passage.page_start,
            "page_end": self.passage.page_end,
            "text": self.passage.text,
            "score": round(self.score, 8),
            "lexical_score": (
                None if self.lexical_score is None else round(self.lexical_score, 8)
            ),
            "semantic_score": (
                None if self.semantic_score is None else round(self.semantic_score, 8)
            ),
        }


def tokens(text: str) -> list[str]:
    return [value.casefold() for value in TOKEN.findall(text)]


def _page_at(starts: tuple[int, ...], offset: int) -> int | None:
    if not starts:
        return None
    return max(1, bisect_right(starts, offset))


def _chunk_end(text: str, start: int, limit: int) -> int:
    if limit >= len(text):
        return len(text)
    floor = start + max(1, (limit - start) * 2 // 3)
    candidates = (
        text.rfind("\n", floor, limit) + 1,
        text.rfind(". ", floor, limit) + 1,
        text.rfind("? ", floor, limit) + 1,
        text.rfind("! ", floor, limit) + 1,
        text.rfind(" ", floor, limit),
    )
    end = max((position for position in candidates if position > start), default=0)
    return end if end > start else limit


def chunk_documents(
    documents: tuple[SourceDocument, ...], *, whole_documents: bool = False
) -> tuple[Passage, ...]:
    passages: list[Passage] = []
    for document in documents:
        text = document.text
        if whole_documents:
            spans = [(0, len(text))]
        else:
            spans = []
            start = 0
            while start < len(text):
                end = _chunk_end(text, start, min(start + CHUNK_CHARS, len(text)))
                if end <= start:
                    raise RetrievalError("Chunking made no progress.")
                spans.append((start, end))
                if end == len(text):
                    break
                start = max(start + 1, end - CHUNK_OVERLAP)
        for index, (start, end) in enumerate(spans, 1):
            if end <= start:
                continue
            first_page = _page_at(document.page_starts, start)
            last_page = _page_at(document.page_starts, end - 1)
            passages.append(
                Passage(
                    f"{document.identifier}:p{index:04}:{start}-{end}",
                    document.identifier,
                    document.name,
                    start,
                    end,
                    text[start:end],
                    first_page,
                    last_page,
                )
            )
    return tuple(passages)


def lexical_scores(query: str, passages: tuple[Passage, ...]) -> dict[str, float]:
    query_terms = set(tokens(query))
    if not query_terms or not passages:
        return {}
    term_lists = [tokens(passage.text) for passage in passages]
    frequencies = [Counter(words) for words in term_lists]
    lengths = [len(words) for words in term_lists]
    average = sum(lengths) / len(lengths) if lengths else 0.0
    document_frequency = Counter(
        term for term in query_terms for counts in frequencies if counts[term]
    )
    result: dict[str, float] = {}
    for passage, counts, length in zip(passages, frequencies, lengths, strict=True):
        score = 0.0
        for term in query_terms:
            frequency = counts[term]
            if not frequency:
                continue
            df = document_frequency[term]
            inverse = math.log1p((len(passages) - df + 0.5) / (df + 0.5))
            denominator = frequency + 1.5 * (
                1 - 0.75 + 0.75 * length / (average or 1.0)
            )
            score += inverse * (frequency * 2.5) / denominator
        if score > 0:
            result[passage.identifier] = score
    return result


def _ranked(scores: dict[str, float]) -> list[str]:
    return sorted(scores, key=lambda key: (-scores[key], key))


def _semantic_scores(
    query: str, passages: tuple[Passage, ...], encoder: Encoder
) -> dict[str, float]:
    vectors = encoder.encode([query, *(passage.text for passage in passages)])
    if len(vectors) != len(passages) + 1:
        raise SemanticUnavailable("Embedding output did not match the passage set.")
    query_vector, *passage_vectors = vectors
    if not query_vector:
        raise SemanticUnavailable("Embedding output was empty.")
    scores: dict[str, float] = {}
    for passage, vector in zip(passages, passage_vectors, strict=True):
        if len(vector) != len(query_vector):
            raise SemanticUnavailable("Embedding dimensions did not match.")
        score = sum(
            left * right for left, right in zip(query_vector, vector, strict=True)
        )
        if not math.isfinite(score):
            raise SemanticUnavailable("Embedding output was not finite.")
        scores[passage.identifier] = score
    return scores


def search(
    query: str,
    documents: tuple[SourceDocument, ...],
    *,
    method: str,
    top_k: int,
    encoder: Encoder | None = None,
) -> tuple[Hit, ...]:
    if method not in {"whole", "lexical", "semantic", "hybrid"}:
        raise RetrievalError("Unknown retrieval method.")
    if type(top_k) is not int or not 1 <= top_k <= MAX_TOP_K:
        raise RetrievalError("Top-k must be between 1 and 10.")
    if method in {"semantic", "hybrid"} and encoder is None:
        raise SemanticUnavailable("The local embedding model is not available.")
    passages = chunk_documents(documents, whole_documents=method == "whole")
    if not passages:
        return ()
    lexical = lexical_scores(query, passages)
    if method in {"whole", "lexical"}:
        order = _ranked(lexical)
        return tuple(
            Hit(
                next(p for p in passages if p.identifier == key),
                lexical[key],
                lexical[key],
                None,
            )
            for key in order[:top_k]
        )

    if encoder is None:
        raise SemanticUnavailable("The local embedding model is not available.")
    semantic = _semantic_scores(query, passages, encoder)
    semantic_order = _ranked(semantic)
    if method == "semantic":
        return tuple(
            Hit(
                next(p for p in passages if p.identifier == key),
                semantic[key],
                lexical.get(key),
                semantic[key],
            )
            for key in semantic_order[:top_k]
        )

    lexical_order = _ranked(lexical)
    lexical_rank = {key: rank for rank, key in enumerate(lexical_order, 1)}
    semantic_rank = {key: rank for rank, key in enumerate(semantic_order, 1)}
    fused = {
        passage.identifier: (
            1 / (RRF_K + lexical_rank[passage.identifier])
            if passage.identifier in lexical_rank
            else 0.0
        )
        + (1 / (RRF_K + semantic_rank[passage.identifier]))
        for passage in passages
    }
    order = sorted(fused, key=lambda key: (-fused[key], key))
    by_id = {passage.identifier: passage for passage in passages}
    return tuple(
        Hit(
            by_id[key],
            fused[key],
            lexical.get(key),
            semantic.get(key),
        )
        for key in order[:top_k]
    )
