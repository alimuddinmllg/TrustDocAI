"""Local-only bridge to an already installed transformer runtime."""

from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import sys
import threading
from collections import OrderedDict
from pathlib import Path

MODEL = "sentence-transformers/all-MiniLM-L6-v2"
MAX_TEXTS = 5000
MAX_TEXT_CHARS = 12_000


class EmbeddingError(RuntimeError):
    """The local embedding runtime could not produce a valid response."""


class LocalEmbeddingWorker:
    """Keep one offline worker and one in-memory model for the app session."""

    def __init__(self) -> None:
        self._process: subprocess.Popen[str] | None = None
        self._lock = threading.RLock()
        self._cache: OrderedDict[str, list[float]] = OrderedDict()

    def encode(self, texts: list[str]) -> list[list[float]]:
        if (
            not texts
            or len(texts) > MAX_TEXTS
            or any(
                not isinstance(text, str) or len(text) > MAX_TEXT_CHARS
                for text in texts
            )
        ):
            raise EmbeddingError("Embedding input is outside the supported bounds.")
        with self._lock:
            process = self._ensure_worker()
            keys = [hashlib.sha256(text.encode("utf-8")).hexdigest() for text in texts]
            missing: OrderedDict[str, str] = OrderedDict()
            for key, text in zip(keys, texts, strict=True):
                if key not in self._cache:
                    missing.setdefault(key, text)
            if missing:
                stdin, stdout = process.stdin, process.stdout
                if stdin is None or stdout is None:
                    raise EmbeddingError("The local embedding worker is unavailable.")
                try:
                    stdin.write(
                        json.dumps(
                            {"texts": list(missing.values())}, ensure_ascii=False
                        )
                        + "\n"
                    )
                    stdin.flush()
                    response = json.loads(stdout.readline())
                except (
                    BrokenPipeError,
                    OSError,
                    ValueError,
                    json.JSONDecodeError,
                ) as error:
                    self.close()
                    raise EmbeddingError(
                        "The local embedding worker did not return a valid response."
                    ) from error
                vectors = (
                    response.get("vectors") if isinstance(response, dict) else None
                )
                if not isinstance(vectors, list) or len(vectors) != len(missing):
                    raise EmbeddingError("The local embedding response was incomplete.")
                for key, vector in zip(missing, vectors, strict=True):
                    if (
                        not isinstance(vector, list)
                        or not vector
                        or any(
                            not isinstance(value, (int, float))
                            or not math.isfinite(value)
                            for value in vector
                        )
                    ):
                        raise EmbeddingError(
                            "The local embedding response was invalid."
                        )
                    self._cache[key] = [float(value) for value in vector]
                    self._cache.move_to_end(key)
                while len(self._cache) > 1500:
                    self._cache.popitem(last=False)
            result: list[list[float]] = []
            for key in keys:
                self._cache.move_to_end(key)
                result.append(self._cache[key])
            return result

    def _ensure_worker(self) -> subprocess.Popen[str]:
        if self._process is not None and self._process.poll() is None:
            return self._process
        executable = Path(getattr(sys, "_base_executable", sys.executable))
        worker = Path(__file__).with_name("embedding_worker.py")
        if not executable.is_file() or not worker.is_file():
            raise EmbeddingError("The local embedding runtime is unavailable.")
        environment = os.environ.copy()
        environment.update(
            HF_HUB_OFFLINE="1",
            TRANSFORMERS_OFFLINE="1",
            TOKENIZERS_PARALLELISM="false",
        )
        try:
            process = subprocess.Popen(  # noqa: S603 - fixed interpreter and bundled worker paths
                [str(executable), "-u", str(worker)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                env=environment,
                bufsize=1,
            )
            if process.stdout is None:
                process.terminate()
                raise EmbeddingError("The local embedding worker did not start.")
            ready = json.loads(process.stdout.readline())
        except (OSError, ValueError, json.JSONDecodeError) as error:
            raise EmbeddingError("The local embedding worker did not start.") from error
        if not isinstance(ready, dict) or ready.get("ready") is not True:
            process.terminate()
            process.wait(timeout=5)
            raise EmbeddingError("The cached local embedding model is unavailable.")
        self._process = process
        return process

    def close(self) -> None:
        with self._lock:
            process = self._process
            self._process = None
            self._cache.clear()
            if process is None:
                return
            stdin = process.stdin
            if stdin is not None:
                try:
                    stdin.write('{"close":true}\n')
                    stdin.flush()
                except OSError:
                    pass
                stdin.close()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=3)
