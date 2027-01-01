"""JSON-lines worker for the cached MiniLM model; never accesses the network."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Iterator
from typing import Any

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
BATCH = 32
MAX_LENGTH = 256


def _batches(items: list[str]) -> Iterator[list[str]]:
    for start in range(0, len(items), BATCH):
        yield items[start : start + BATCH]


def _load() -> tuple[Any, Any, Any]:
    import torch  # type: ignore[import-not-found]
    from transformers import AutoModel, AutoTokenizer  # type: ignore[import-not-found]

    torch.set_num_threads(2)
    tokenizer = AutoTokenizer.from_pretrained(MODEL, local_files_only=True)
    model = AutoModel.from_pretrained(
        MODEL, local_files_only=True, trust_remote_code=False
    )
    model.to("cpu")
    model.eval()
    return torch, tokenizer, model


def _encode(
    torch: Any, tokenizer: Any, model: Any, texts: list[str]
) -> list[list[float]]:
    vectors: list[list[float]] = []
    with torch.inference_mode():
        for batch in _batches(texts):
            inputs = tokenizer(
                batch,
                padding=True,
                truncation=True,
                max_length=MAX_LENGTH,
                return_tensors="pt",
            )
            hidden = model(**inputs).last_hidden_state
            mask = inputs["attention_mask"].unsqueeze(-1).to(hidden.dtype)
            pooled = (hidden * mask).sum(dim=1) / mask.sum(dim=1).clamp(min=1)
            normalized = torch.nn.functional.normalize(pooled, p=2, dim=1)
            vectors.extend(
                [float(value) for value in row] for row in normalized.cpu().tolist()
            )
    return vectors


def main() -> int:
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    try:
        torch, tokenizer, model = _load()
    except Exception:
        sys.stdout.write('{"ready":false}\n')
        sys.stdout.flush()
        return 1
    sys.stdout.write('{"ready":true}\n')
    sys.stdout.flush()
    for line in sys.stdin:
        try:
            request = json.loads(line)
            if isinstance(request, dict) and request.get("close") is True:
                return 0
            texts = request.get("texts") if isinstance(request, dict) else None
            if not isinstance(texts, list) or any(
                not isinstance(text, str) for text in texts
            ):
                response: dict[str, object] = {"error": "invalid_request"}
            else:
                response = {"vectors": _encode(torch, tokenizer, model, texts)}
        except Exception:
            response = {"error": "embedding_failed"}
        sys.stdout.write(json.dumps(response, allow_nan=False) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
