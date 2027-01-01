"""Run the preregistered synthetic retrieval benchmark, without generation."""

from __future__ import annotations

import json
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ask_document.embeddings import LocalEmbeddingWorker
from ask_document.retrieval import Hit, SourceDocument, search

FIXTURE = (
    Path(__file__).resolve().parents[1] / "fixtures/retrieval/synthetic_benchmark.json"
)
METHODS = ("whole", "lexical", "semantic", "hybrid")
TOP_K_SETTINGS = (1, 3, 5)
PADDING_REPEATS = 7


def _documents(
    case: dict[str, Any], fixture: dict[str, Any]
) -> tuple[SourceDocument, ...]:
    pad = "\n\n".join([fixture["neutral_padding"]] * PADDING_REPEATS)
    return tuple(
        SourceDocument(
            identifier,
            fixture["documents"][identifier]["name"],
            fixture["documents"][identifier]["text"] + "\n\n" + pad,
        )
        for identifier in case["documents"]
    )


def _found_evidence(case: dict[str, Any], hits: tuple[Hit, ...]) -> list[int]:
    found: list[int] = []
    for index, evidence in enumerate(case["evidence"]):
        if any(
            hit.passage.document_id == evidence["document_id"]
            and evidence["text"] in hit.passage.text
            for hit in hits
        ):
            found.append(index)
    return found


def _percentile(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int((len(ordered) - 1) * quantile + 0.9999)))
    return round(ordered[index], 3)


def _summarize(rows: list[dict[str, Any]]) -> dict[str, object]:
    evidence_rows = [row for row in rows if int(row["evidence_count"]) > 0]
    total_evidence = sum(int(row["evidence_count"]) for row in evidence_rows)
    found_evidence = sum(int(row["found_evidence_count"]) for row in evidence_rows)
    reciprocal_ranks = [
        1 / int(row["first_evidence_rank"])
        for row in evidence_rows
        if row["first_evidence_rank"] is not None
    ]
    latencies = [float(row["latency_ms"]) for row in rows]
    failures = [row for row in evidence_rows if int(row["found_evidence_count"]) == 0]
    partial = [
        row
        for row in evidence_rows
        if 0 < int(row["found_evidence_count"]) < int(row["evidence_count"])
    ]
    unsupported = [row for row in rows if int(row["evidence_count"]) == 0]
    unsupported_candidates = sum(int(row["returned_units"]) > 0 for row in unsupported)
    return {
        "queries": len(rows),
        "answerable_or_conflict_queries": len(evidence_rows),
        "evidence_recall_at_k": found_evidence / total_evidence
        if total_evidence
        else None,
        "mrr": statistics.mean(reciprocal_ranks) if reciprocal_ranks else None,
        "retrieval_failures": len(failures),
        "partial_evidence_cases": len(partial),
        "unsupported_cases_with_candidates": unsupported_candidates,
        "unsupported_cases": len(unsupported),
        "latency_ms_p50": _percentile(latencies, 0.50),
        "latency_ms_p95": _percentile(latencies, 0.95),
        "mean_context_characters": (
            round(statistics.mean(int(row["context_characters"]) for row in rows), 1)
            if rows
            else 0
        ),
        "rows": rows,
    }


def evaluate(encoder: Any) -> dict[str, object]:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    cases = fixture["cases"]
    buckets: dict[str, dict[str, dict[str, list[dict[str, Any]]]]] = {
        split: {
            str(top_k): {method: [] for method in METHODS} for top_k in TOP_K_SETTINGS
        }
        for split in ("all", "development", "heldout")
    }
    for case in cases:
        documents = _documents(case, fixture)
        evidence_count = len(case["evidence"])
        splits = ("all", case["split"])
        for method in METHODS:
            for top_k in TOP_K_SETTINGS:
                started = time.perf_counter()
                error: str | None = None
                try:
                    hits = search(
                        case["question"],
                        documents,
                        method=method,
                        top_k=top_k,
                        encoder=encoder,
                    )
                except Exception as caught:
                    hits = ()
                    error = type(caught).__name__
                elapsed = (time.perf_counter() - started) * 1000
                found = _found_evidence(case, hits) if error is None else []
                ranks = [
                    rank
                    for rank, hit in enumerate(hits, 1)
                    if any(
                        hit.passage.document_id == evidence["document_id"]
                        and evidence["text"] in hit.passage.text
                        for evidence in case["evidence"]
                    )
                ]
                row: dict[str, Any] = {
                    "case_id": case["id"],
                    "category": case["category"],
                    "evidence_count": evidence_count,
                    "found_evidence_count": len(found),
                    "first_evidence_rank": min(ranks) if ranks else None,
                    "returned_units": len(hits),
                    "context_characters": sum(len(hit.passage.text) for hit in hits),
                    "latency_ms": round(elapsed, 3),
                    "error": error,
                }
                for split in splits:
                    buckets[split][str(top_k)][method].append(row)

    metrics = {
        split: {
            top_k: {method: _summarize(rows) for method, rows in methods.items()}
            for top_k, methods in by_k.items()
        }
        for split, by_k in buckets.items()
    }
    return {
        "title": fixture["title"],
        "fixture": "fixtures/retrieval/synthetic_benchmark.json",
        "frozen_on": fixture["frozen_on"],
        "run_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "methods": list(METHODS),
        "top_k_settings": list(TOP_K_SETTINGS),
        "development_cases": sum(case["split"] == "development" for case in cases),
        "heldout_cases": sum(case["split"] == "heldout" for case in cases),
        "chunk_chars": 1200,
        "chunk_overlap": 160,
        "neutral_padding_repeats": PADDING_REPEATS,
        "semantic_model": "sentence-transformers/all-MiniLM-L6-v2 (local cache, CPU)",
        "metrics": metrics,
        "answer_correctness": None,
        "citation_validity": None,
        "claim_support_correctness": None,
        "unsupported_answer_rate": None,
        "correct_abstention_rate": None,
        "false_abstention_rate": None,
        "evaluation_note": (
            "Retrieval metrics use the frozen synthetic labels. Whole-document top-k "
            "counts document units; other methods count passage units, so context "
            "character counts are reported and equal top-k is not equal token budget. "
            "Generation metrics are not inferred from retrieval rankings."
        ),
    }


def main() -> int:
    worker = LocalEmbeddingWorker()
    try:
        cold_started = time.perf_counter()
        worker.encode(["Synthetic local embedding warm-up."])
        cold_start_ms = round((time.perf_counter() - cold_started) * 1000, 3)
        result = evaluate(worker)
        result["semantic_worker_cold_start_ms"] = cold_start_ms
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except Exception as error:
        print(f"Retrieval evaluation blocked: {type(error).__name__}", file=sys.stderr)
        return 1
    finally:
        worker.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
