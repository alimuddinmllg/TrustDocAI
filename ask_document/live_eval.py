"""Matched, synthetic, opt-in live evaluation through the TrustDoc route."""

from __future__ import annotations

import argparse
import http.client
import json
import re
import statistics
import threading
import time
from datetime import UTC, datetime
from typing import Any

from ask_document.__main__ import configured_model
from ask_document.retrieval_eval import FIXTURE, METHODS, _documents
from ask_document.server import make_server

LIVE_TOP_K = 3


def _normalized(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def _token_f1(reference: str, prediction: str) -> float:
    gold = _normalized(reference).split()
    predicted = _normalized(prediction).split()
    if not gold or not predicted:
        return 0.0
    remaining = list(gold)
    matched = 0
    for token in predicted:
        if token in remaining:
            remaining.remove(token)
            matched += 1
    return 2 * matched / (len(gold) + len(predicted))


def _request(
    port: int, key: str, payload: dict[str, object]
) -> tuple[int, dict[str, Any]]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    link = http.client.HTTPConnection("127.0.0.1", port, timeout=360)
    try:
        link.request(
            "POST",
            "/retrieve",
            body,
            {"X-Ask-Key": key, "Content-Type": "application/json"},
        )
        response = link.getresponse()
        result = json.loads(response.read())
        return response.status, result
    finally:
        link.close()


def _valid_citation(claim: dict[str, Any], documents: tuple[Any, ...]) -> bool:
    citation = claim.get("citation")
    if not isinstance(citation, dict):
        return False
    source = next(
        (
            document
            for document in documents
            if document.identifier == citation.get("document_id")
        ),
        None,
    )
    start, end, quote = (
        citation.get("start"),
        citation.get("end"),
        citation.get("quote"),
    )
    return bool(
        source is not None
        and type(start) is int
        and type(end) is int
        and isinstance(quote, str)
        and 0 <= start < end <= len(source.text)
        and source.text[start:end] == quote
    )


def _case_row(
    case: dict[str, Any],
    documents: tuple[Any, ...],
    method: str,
    top_k: int,
    status_code: int,
    result: dict[str, Any],
    latency_ms: float,
) -> dict[str, Any]:
    expected_abstain = case["expected_abstain"]
    abstained = result.get("status") == "abstained"
    claims = result.get("claims", [])
    if not isinstance(claims, list):
        claims = []
    expected_verdict = case["expected_outcome"]
    claim_rows = [claim for claim in claims if isinstance(claim, dict)]
    support_correct = sum(
        claim.get("verdict") == expected_verdict for claim in claim_rows
    )
    hits = result.get("retrieved", [])
    found_evidence = 0
    for evidence in case["evidence"]:
        if any(
            isinstance(hit, dict)
            and hit.get("document_id") == evidence["document_id"]
            and isinstance(hit.get("text"), str)
            and evidence["text"] in hit["text"]
            for hit in hits
        ):
            found_evidence += 1
    answer = result.get("answer", "")
    valid_citations = sum(_valid_citation(claim, documents) for claim in claim_rows)
    row: dict[str, object] = {
        "case_id": case["id"],
        "category": case["category"],
        "method": method,
        "top_k": top_k,
        "http_status": status_code,
        "application_status": result.get("status"),
        "segmentation": result.get("segmentation"),
        "expected_outcome": expected_verdict,
        "expected_abstain": expected_abstain,
        "abstained": abstained,
        "answer": answer,
        "reference_answer": case["reference_answer"],
        "answer_exact": (
            _normalized(str(answer)) == _normalized(case["reference_answer"])
            if not expected_abstain and not abstained
            else None
        ),
        "answer_token_f1": (
            _token_f1(case["reference_answer"], str(answer))
            if not expected_abstain and not abstained
            else None
        ),
        "citation_claims": len(claim_rows),
        "valid_citations": valid_citations,
        "claim_verdicts": [claim.get("verdict") for claim in claim_rows],
        "correct_claim_verdicts": support_correct,
        "evidence_count": len(case["evidence"]),
        "retrieved_evidence_count": found_evidence,
        "latency_ms": round(latency_ms, 3),
    }
    return row


def _aggregate(rows: list[dict[str, Any]]) -> dict[str, object]:
    answerable = [row for row in rows if row["expected_abstain"] is False]
    abstain_cases = [row for row in rows if row["expected_abstain"] is True]
    answered = [row for row in answerable if row["abstained"] is False]
    claim_count = sum(int(row["citation_claims"]) for row in rows)
    support_count = sum(int(row["citation_claims"]) for row in rows)
    support_correct = sum(int(row["correct_claim_verdicts"]) for row in rows)
    return {
        "runs": len(rows),
        "answer_exact_rate": (
            sum(bool(row["answer_exact"]) for row in answered) / len(answerable)
            if answerable
            else None
        ),
        "answer_token_f1_mean": (
            statistics.mean(float(row["answer_token_f1"]) for row in answered)
            if answered
            else None
        ),
        "citation_validity": (
            sum(int(row["valid_citations"]) for row in rows) / claim_count
            if claim_count
            else None
        ),
        "claim_support_correctness": (
            support_correct / support_count if support_count else None
        ),
        "correct_abstention_rate": (
            sum(bool(row["abstained"]) for row in abstain_cases) / len(abstain_cases)
            if abstain_cases
            else None
        ),
        "unsupported_answer_rate": (
            sum(not bool(row["abstained"]) for row in abstain_cases)
            / len(abstain_cases)
            if abstain_cases
            else None
        ),
        "false_abstention_rate": (
            sum(bool(row["abstained"]) for row in answerable) / len(answerable)
            if answerable
            else None
        ),
        "mean_retrieved_evidence_fraction": (
            statistics.mean(
                int(row["retrieved_evidence_count"]) / int(row["evidence_count"])
                for row in rows
                if int(row["evidence_count"]) > 0
            )
            if any(int(row["evidence_count"]) > 0 for row in rows)
            else None
        ),
        "latency_ms_p50": _percentile([float(row["latency_ms"]) for row in rows], 0.50),
        "latency_ms_p95": _percentile([float(row["latency_ms"]) for row in rows], 0.95),
    }


def _percentile(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int((len(ordered) - 1) * quantile + 0.9999)))
    return round(ordered[index], 3)


def run(case_ids: set[str] | None = None) -> dict[str, object]:
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    cases = [
        case
        for case in fixture["cases"]
        if case["split"] == "heldout" and (case_ids is None or case["id"] in case_ids)
    ]
    if case_ids is not None and {case["id"] for case in cases} != case_ids:
        raise ValueError("A requested held-out case ID is not present.")
    model = configured_model()
    if model._model_id == "qwen4-35b-a3b-compact":
        raise RuntimeError("Opt into Basalt with TRUSTDOC_LOCAL_BACKEND=basalt.")
    server, key = make_server(model)
    thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
    thread.start()
    rows: list[dict[str, Any]] = []
    try:
        if model.state() != "ready":
            raise RuntimeError("Configured local Basalt endpoint is not ready.")
        for case in cases:
            documents = _documents(case, fixture)
            payload_documents = [
                {
                    "id": document.identifier,
                    "name": document.name,
                    "text": document.text,
                    "pages": [],
                }
                for document in documents
            ]
            for method in METHODS:
                payload = {
                    "documents": payload_documents,
                    "question": case["question"],
                    "method": method,
                    "top_k": LIVE_TOP_K,
                }
                started = time.perf_counter()
                status_code, result = _request(server.server_port, key, payload)
                elapsed = (time.perf_counter() - started) * 1000
                rows.append(
                    _case_row(
                        case,
                        documents,
                        method,
                        LIVE_TOP_K,
                        status_code,
                        result,
                        elapsed,
                    )
                )
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
        model.close()
    return {
        "title": "TrustDoc matched live generation evaluation",
        "fixture": "fixtures/retrieval/synthetic_benchmark.json",
        "frozen_on": fixture["frozen_on"],
        "run_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "backend": "Basalt OpenAI-compatible chat completions",
        "model_id": model._model_id,
        "endpoint": f"127.0.0.1:{model._port}",
        "cases": [case["id"] for case in cases],
        "methods": list(METHODS),
        "top_k": LIVE_TOP_K,
        "aggregation": _aggregate(rows),
        "by_method": {
            method: _aggregate([row for row in rows if row["method"] == method])
            for method in METHODS
        },
        "rows": rows,
        "method_note": (
            "All methods use the same held-out questions, local model, prompt, "
            "top-k and TrustDoc /retrieve route. Whole-document top-k counts whole "
            "documents; other methods count passages."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case-id", action="append", dest="case_ids")
    arguments = parser.parse_args()
    result = run(set(arguments.case_ids) if arguments.case_ids else None)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
