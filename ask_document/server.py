"""The local web server of the page. docs/issue-ask.md has the rules.

No document, question, answer or name is logged or written.
"""

import json
import re
import secrets
import socket
import socketserver
import sqlite3
import threading
import time
from contextlib import suppress
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import unquote

from ask_document import support
from ask_document.answer import find_pages, find_unquoted, judge, messages
from ask_document.claim_verification import (
    assessment_messages,
    parse_assessment,
    retrieval_messages,
)
from ask_document.claim_verification import parse_answer as parse_retrieval_answer
from ask_document.conflict_detection import has_numeric_conflict
from ask_document.document import (
    MAX_CHARACTERS,
    MAX_FILE_BYTES,
    MAX_PDF_BYTES,
    PDF_TOO_BIG,
    TOO_BIG,
    UnreadableDocumentError,
    clean_text,
    read_document,
)
from ask_document.embeddings import EmbeddingError, LocalEmbeddingWorker
from ask_document.model import ModelError
from ask_document.notices import find_notice
from ask_document.pdf import MAX_FILE_PAGES, PartError, empty_notice, read_pdf
from ask_document.retrieval import (
    Hit,
    RetrievalError,
    SemanticUnavailable,
    SourceDocument,
    search,
)
from ask_document.workspace_store import (
    MAX_SNAPSHOT_BYTES,
    WorkspaceConflict,
    WorkspaceStore,
)

HOST = "127.0.0.1"
PAGE = Path(__file__).with_name("page.html")
MAX_BODY_BYTES = 1024 * 1024
MAX_QUESTION = 1000
PIECE_BYTES = 4096  # The end of a larger one can get lost on its way.
READ_SECONDS = 30
DRAIN_SECONDS = 5

REFUSED = "Akses ditolak. Tutup tab ini dan buka lagi Tanya Dokumen."
BROKEN = "Permintaan ini tidak bisa dibaca."
UNKNOWN = "Halaman ini tidak ada."
NO_LENGTH = "Ukuran permintaan tidak disebutkan."
TEXT_TOO_BIG = "Teks ini terlalu besar."
NO_QUESTION = "Tulis pertanyaan dulu, paling banyak 1000 karakter."
STILL_ASKING = "Pertanyaan sebelumnya masih dikerjakan."
NOT_READY = "Model belum siap."
NO_REPLY = "Model tidak menjawab. Coba lagi."
MODEL_CONNECTION = (
    "Could not connect to the configured local model. Check that its endpoint "
    "is running, then retry."
)
MODEL_TIMEOUT = (
    "The local model request timed out. Try again or reduce the document context."
)
MODEL_INVALID_RESPONSE = (
    "The local model returned an invalid response. Check its model and API "
    "compatibility, then retry."
)
MODEL_PROVIDER_ERROR = "The local model endpoint returned an error. Check it and retry."

FIXED_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Connection": "close",
}


class Model(Protocol):
    def state(self) -> str: ...

    def start(self) -> None: ...

    def ask(self, messages: list[dict[str, str]]) -> tuple[str, str | None]: ...


def make_server(model: Model, port: int = 0) -> tuple["_Server", str]:
    """Return the server, which already listens, and the key for its requests."""
    server = _Server(model, port)
    return server, server.key


def _are_starts(value: object, length: int) -> bool:
    """True if value can be the page starts of a text of this length."""
    if not isinstance(value, list) or len(value) < 1 or len(value) > MAX_FILE_PAGES:
        return False
    for start in value:
        if type(start) is not int:
            return False
    return value[0] == 0 and value[-1] <= length and value == sorted(value)


class _RefusalError(Exception):
    def __init__(self, status: HTTPStatus, text: str) -> None:
        super().__init__(text)
        self.status = status
        self.text = text


def _model_refusal(error: ModelError) -> _RefusalError:
    failures = {
        "connection": (HTTPStatus.SERVICE_UNAVAILABLE, MODEL_CONNECTION),
        "timeout": (HTTPStatus.GATEWAY_TIMEOUT, MODEL_TIMEOUT),
        "invalid_response": (HTTPStatus.BAD_GATEWAY, MODEL_INVALID_RESPONSE),
        "provider_error": (HTTPStatus.BAD_GATEWAY, MODEL_PROVIDER_ERROR),
    }
    status, text = failures.get(error.kind, (HTTPStatus.BAD_GATEWAY, NO_REPLY))
    return _RefusalError(status, text)


class _Server(ThreadingHTTPServer):
    # On Windows this would let another program listen at the same port.
    allow_reuse_address = False

    def __init__(self, model: Model, port: int) -> None:
        self.model = model
        self.key = secrets.token_urlsafe(32)
        self.asking = threading.Lock()
        self.embedding = LocalEmbeddingWorker()
        self.workspace = WorkspaceStore()
        super().__init__((HOST, port), _Handler)

    def server_close(self) -> None:
        self.embedding.close()
        super().server_close()

    def server_bind(self) -> None:
        # Not that of HTTPServer, which looks up the name of the address.
        socketserver.TCPServer.server_bind(self)
        self.server_name = HOST
        self.server_port = int(self.server_address[1])

    def handle_error(self, request: Any, client_address: Any) -> None:
        """Print nothing. Mostly the browser has closed the connection."""


class _Handler(BaseHTTPRequestHandler):
    server: _Server
    timeout = READ_SECONDS
    # The default sends an answer to a broken first line without any headers.
    default_request_version = "HTTP/1.0"

    def do_GET(self) -> None:
        self._handle()

    def do_POST(self) -> None:
        self._handle()

    def do_PUT(self) -> None:
        self._handle()

    def do_DELETE(self) -> None:
        self._handle()

    def send_error(
        self, code: int, message: str | None = None, explain: str | None = None
    ) -> None:
        """Answer what the base class refuses, in the form of all other errors."""
        if code == HTTPStatus.NOT_IMPLEMENTED:  # A method without a do_ function.
            self._handle()
        else:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": BROKEN})

    def log_message(self, format: str, *args: Any) -> None:
        """Log nothing."""

    def finish(self) -> None:
        super().finish()
        # Closing with unread data would make Windows drop the answer on its way.
        end = time.monotonic() + DRAIN_SECONDS
        with suppress(OSError):
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(1)
            while time.monotonic() < end and self.connection.recv(65536):
                pass

    def _handle(self) -> None:
        try:
            self._route()
        except _RefusalError as refusal:
            self._send_json(refusal.status, {"error": refusal.text})
        except PartError as error:
            content: dict[str, object] = {"error": str(error), "total": error.total}
            if error.part is not None:
                content["part"] = error.part
            self._send_json(HTTPStatus.UNPROCESSABLE_ENTITY, content)
        except UnreadableDocumentError as error:
            self._send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(error)})

    def _route(self) -> None:
        path, _, query = self.path.partition("?")
        is_page = self.command == "GET" and path == "/"
        self._check_access(query if is_page else None)
        request = f"{self.command} {path}"
        if is_page:
            self._send_page()
        elif request == "GET /state":
            self._send_json(HTTPStatus.OK, {"state": self.server.model.state()})
        elif request == "GET /info":
            info = getattr(self.server.model, "info", None)
            if not callable(info):
                raise _RefusalError(HTTPStatus.NOT_FOUND, UNKNOWN)
            self._send_json(HTTPStatus.OK, info())
        elif path == "/workspace" and self.command in {"GET", "PUT", "DELETE"}:
            self._workspace(query)
        elif request in {"GET /evaluation/retrieval", "GET /evaluation/live"}:
            filename = (
                "retrieval-benchmark-2027-01.json"
                if path.endswith("retrieval")
                else "live-evaluation-final-2027-01.json"
            )
            report_path = Path(__file__).resolve().parent.parent / "docs" / filename
            try:
                report = json.loads(report_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                raise _RefusalError(
                    HTTPStatus.SERVICE_UNAVAILABLE, "Evaluation report unavailable."
                ) from None
            if not isinstance(report, dict):
                raise _RefusalError(
                    HTTPStatus.SERVICE_UNAVAILABLE, "Evaluation report unavailable."
                )
            self._send_json(HTTPStatus.OK, report)
        elif request == "POST /start":
            self._read_body(MAX_BODY_BYTES, TEXT_TOO_BIG)
            self.server.model.start()
            self._send_json(HTTPStatus.OK, {"state": self.server.model.state()})
        elif request == "POST /document":
            self._send_json(HTTPStatus.OK, self._read_document())
        elif request == "POST /ask":
            self._send_json(HTTPStatus.OK, self._ask())
        elif request == "POST /retrieve":
            self._send_json(HTTPStatus.OK, self._retrieve())
        elif request == "POST /check-support":
            self._send_json(HTTPStatus.OK, self._check_support())
        elif request == "POST /quit":
            self._read_body(MAX_BODY_BYTES, TEXT_TOO_BIG)
            self._send_json(HTTPStatus.OK, {})
            self.server.shutdown()
        else:
            raise _RefusalError(HTTPStatus.NOT_FOUND, UNKNOWN)

    def _workspace(self, query: str) -> None:
        """Read or atomically save a local recovery point."""
        try:
            if self.command == "GET":
                if query and not re.fullmatch(r"revision=[1-9][0-9]{0,15}", query):
                    raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
                revision = int(query.split("=")[1]) if query else None
                result = self.server.workspace.load(revision)
            elif self.command == "DELETE":
                if query:
                    raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
                data = json.loads(self._read_body(1024, TEXT_TOO_BIG))
                if (
                    not isinstance(data, dict)
                    or type(data.get("revision")) is not int
                    or data["revision"] < 0
                ):
                    raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
                result = self.server.workspace.clear(data["revision"])
            elif self.command == "PUT":
                if query:
                    raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
                try:
                    data = json.loads(
                        self._read_body(MAX_SNAPSHOT_BYTES + 1024, TEXT_TOO_BIG)
                    )
                except (ValueError, UnicodeDecodeError):
                    raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN) from None
                if not isinstance(data, dict):
                    raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
                revision, snapshot = data.get("revision"), data.get("snapshot")
                if (
                    type(revision) is not int
                    or revision < 0
                    or not isinstance(snapshot, dict)
                    or snapshot.get("version") != 1
                    or not isinstance(snapshot.get("documents"), list)
                    or len(snapshot["documents"]) > 5
                    or any(
                        not isinstance(doc, dict)
                        or not isinstance(doc.get("id"), str)
                        or not isinstance(doc.get("name"), str)
                        or not isinstance(doc.get("text"), str)
                        or len(doc["text"]) > MAX_CHARACTERS
                        for doc in snapshot["documents"]
                    )
                ):
                    raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
                result = self.server.workspace.save(revision, snapshot)
            else:
                raise _RefusalError(HTTPStatus.METHOD_NOT_ALLOWED, UNKNOWN)
        except WorkspaceConflict:
            raise _RefusalError(
                HTTPStatus.CONFLICT, "A newer workspace was saved in another tab."
            ) from None
        except KeyError:
            raise _RefusalError(
                HTTPStatus.NOT_FOUND, "Recovery point not found."
            ) from None
        except ValueError:
            raise _RefusalError(
                HTTPStatus.BAD_REQUEST, "Invalid workspace snapshot."
            ) from None
        except (OSError, sqlite3.Error):
            raise _RefusalError(
                HTTPStatus.SERVICE_UNAVAILABLE, "Local recovery storage is unavailable."
            ) from None
        self._send_json(HTTPStatus.OK, result)

    def _check_access(self, query: str | None) -> None:
        """Refuse other pages and programs. The query is that of the page or None."""
        address = f"{HOST}:{self.server.server_port}"
        key = self.server.key
        if query is None:
            given, wanted = str(self.headers.get("X-Ask-Key", "")), key
        else:
            given, wanted = query, f"key={key}"
        # Bytes, because compare_digest takes only ASCII text.
        good_key = secrets.compare_digest(
            given.encode("utf-8", "replace"), wanted.encode("ascii")
        )
        good_host = self.headers.get_all("Host", []) == [address]
        origins = self.headers.get_all("Origin", [])
        good_origin = all(origin == f"http://{address}" for origin in origins)
        if not (good_key and good_host and good_origin):
            raise _RefusalError(HTTPStatus.FORBIDDEN, REFUSED)

    def _read_body(self, limit: int, too_big: str) -> bytes:
        lengths = self.headers.get_all("Content-Length", [])
        if not lengths or "Transfer-Encoding" in self.headers:
            raise _RefusalError(HTTPStatus.LENGTH_REQUIRED, NO_LENGTH)
        length = str(lengths[0])
        if len(lengths) > 1 or not (length.isascii() and length.isdigit()):
            raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
        # Python refuses to turn a very long number into an int.
        if len(length) > 15 or int(length) > limit:
            raise _RefusalError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, too_big)
        try:
            body = self.rfile.read(int(length))
        except TimeoutError:
            body = b""
        if len(body) != int(length):
            raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
        return body

    def _chosen_pages(self) -> tuple[int, int]:
        """Return the first and the last page that are wanted, or 0 and 0 for all."""
        given = self.headers.get_all("X-Pages", [])
        if not given:
            return 0, 0
        found = re.fullmatch(r"([1-9][0-9]{0,3})-([1-9][0-9]{0,3})", str(given[0]))
        if len(given) > 1 or found is None:
            raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
        return int(found[1]), int(found[2])

    def _read_document(self) -> dict[str, object]:
        try:
            name = unquote(str(self.headers["X-File-Name"] or ""), errors="strict")
        except UnicodeDecodeError:
            name = ""
        is_pdf = name.lower().endswith(".pdf")
        if is_pdf:
            data = self._read_body(MAX_PDF_BYTES, PDF_TOO_BIG)
        else:
            data = self._read_body(MAX_FILE_BYTES, TOO_BIG)
        if not name:
            raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
        if is_pdf:
            read = read_pdf(data, *self._chosen_pages())
            found: dict[str, object] = {
                "text": read.text,
                "pages": read.starts,
                "part": [read.first, len(read.starts), read.total],
            }
            if read.empty:
                found["notice"] = empty_notice(read.empty)
            return found
        text = read_document(name, data)
        notice = find_notice(name, data)
        answer: dict[str, object] = {"text": text}
        if notice:
            answer["notice"] = notice
        return answer

    def _ask(self) -> dict[str, object]:
        body = self._read_body(MAX_BODY_BYTES, TEXT_TOO_BIG)
        try:
            fields = json.loads(body.decode("utf-8"))
        except (ValueError, RecursionError):
            fields = None
        if not isinstance(fields, dict):
            raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
        document, question = fields.get("document"), fields.get("question")
        if not isinstance(document, str) or not isinstance(question, str):
            raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
        question = question.strip()
        if not 0 < len(question) <= MAX_QUESTION:
            raise _RefusalError(HTTPStatus.UNPROCESSABLE_ENTITY, NO_QUESTION)
        document = clean_text(document)
        starts = fields.get("pages", [])
        if "pages" in fields and not _are_starts(starts, len(document)):
            raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
        if not self.server.asking.acquire(blocking=False):
            raise _RefusalError(HTTPStatus.CONFLICT, STILL_ASKING)
        try:
            if self.server.model.state() != "ready":
                raise _RefusalError(HTTPStatus.SERVICE_UNAVAILABLE, NOT_READY)
            content, reason = self.server.model.ask(messages(document, question))
        except ModelError as error:
            raise _model_refusal(error) from None
        finally:
            self.server.asking.release()
        result = judge(document, content, reason)
        if str(result["status"]) == "found":
            check = find_unquoted(document, str(result["answer"]), str(result["quote"]))
            if check != "":
                result["check"] = check
            parts = result["parts"]
            if starts and isinstance(parts, list):
                result["pages"] = find_pages(parts, starts)
        return result

    def _check_support(self) -> dict[str, object]:
        body = self._read_body(MAX_BODY_BYTES, TEXT_TOO_BIG)
        try:
            fields = json.loads(body.decode("utf-8"))
        except (ValueError, RecursionError):
            fields = None
        keys = {"document", "question", "answer", "quote"}
        if not isinstance(fields, dict) or set(fields) != keys:
            raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
        if not all(isinstance(fields[k], str) for k in keys):
            raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
        document = clean_text(fields["document"])
        question, answer, quote = (
            fields[k].strip() for k in ("question", "answer", "quote")
        )
        if not 0 < len(question) <= MAX_QUESTION:
            raise _RefusalError(HTTPStatus.UNPROCESSABLE_ENTITY, NO_QUESTION)
        if not (
            0 < len(document) <= MAX_CHARACTERS
            and 0 < len(answer) <= MAX_CHARACTERS
            and 0 < len(quote) <= MAX_CHARACTERS
        ):
            raise _RefusalError(HTTPStatus.UNPROCESSABLE_ENTITY, BROKEN)
        verified = judge(
            document, json.dumps({"answer": answer, "evidence": quote}), "stop"
        )
        if verified["status"] != "found":
            raise _RefusalError(
                HTTPStatus.UNPROCESSABLE_ENTITY, "Kutipan tidak bisa diperiksa."
            )
        if not self.server.asking.acquire(blocking=False):
            raise _RefusalError(HTTPStatus.CONFLICT, STILL_ASKING)
        try:
            if self.server.model.state() != "ready":
                raise _RefusalError(HTTPStatus.SERVICE_UNAVAILABLE, NOT_READY)
            content, reason = self.server.model.ask(
                support.messages(question, answer, quote)
            )
        except ModelError as error:
            raise _model_refusal(error) from None
        finally:
            self.server.asking.release()
        result = support.parse(content, reason)
        if result is None:
            raise _RefusalError(
                HTTPStatus.BAD_GATEWAY, "Penilaian model tidak bisa dibaca. Coba lagi."
            )
        return {
            "verdict": result["verdict"],
            "reason": result["reason"],
            "label": result["label"],
        }

    def _retrieve(self) -> dict[str, object]:
        body = self._read_body(MAX_BODY_BYTES, TEXT_TOO_BIG)
        try:
            fields = json.loads(body.decode("utf-8"))
        except (ValueError, RecursionError):
            fields = None
        keys = {"documents", "question", "method", "top_k"}
        if not isinstance(fields, dict) or set(fields) != keys:
            raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
        documents, question, method, top_k = (
            fields["documents"],
            fields["question"],
            fields["method"],
            fields["top_k"],
        )
        if not isinstance(question, str) or not isinstance(method, str):
            raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
        question = question.strip()
        if not 0 < len(question) <= MAX_QUESTION:
            raise _RefusalError(HTTPStatus.UNPROCESSABLE_ENTITY, NO_QUESTION)
        if (
            not isinstance(documents, list)
            or not 1 <= len(documents) <= 5
            or type(top_k) is not int
            or not 1 <= top_k <= 10
        ):
            raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
        sources: list[SourceDocument] = []
        identifiers: set[str] = set()
        total_characters = 0
        for item in documents:
            if not isinstance(item, dict) or set(item) != {
                "id",
                "name",
                "text",
                "pages",
            }:
                raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
            identifier, name, text, page_starts = (
                item["id"],
                item["name"],
                item["text"],
                item["pages"],
            )
            if (
                not isinstance(identifier, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", identifier)
                or identifier in identifiers
                or not isinstance(name, str)
                or not name.strip()
                or len(name) > 260
                or not isinstance(text, str)
                or not text.strip()
                or len(text) > MAX_CHARACTERS
                or "\0" in text
            ):
                raise _RefusalError(HTTPStatus.UNPROCESSABLE_ENTITY, BROKEN)
            if page_starts is None or page_starts == []:
                starts: tuple[int, ...] = ()
            elif _are_starts(page_starts, len(text)):
                starts = tuple(page_starts)
            else:
                raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
            identifiers.add(identifier)
            total_characters += len(text)
            sources.append(SourceDocument(identifier, name.strip(), text, starts))
        if total_characters > MAX_CHARACTERS * 5:
            raise _RefusalError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, TEXT_TOO_BIG)
        if method == "whole" and total_characters > MAX_CHARACTERS:
            raise _RefusalError(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                "Whole-document comparison is limited to 120,000 characters.",
            )
        if method not in {"whole", "lexical", "semantic", "hybrid"}:
            raise _RefusalError(HTTPStatus.BAD_REQUEST, BROKEN)
        try:
            hits = search(
                question,
                tuple(sources),
                method=method,
                top_k=top_k,
                encoder=self.server.embedding,
            )
        except SemanticUnavailable:
            raise _RefusalError(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "The cached local embedding model is unavailable. "
                "Choose lexical retrieval.",
            ) from None
        except (EmbeddingError, RetrievalError):
            raise _RefusalError(
                HTTPStatus.UNPROCESSABLE_ENTITY, "Retrieval could not be completed."
            ) from None
        if not hits:
            return {
                "status": "abstained",
                "message": "No passage matched the question; no answer was generated.",
                "answer": "",
                "claims": [],
                "method": method,
                "top_k": top_k,
                "retrieved": [],
            }
        if not self.server.asking.acquire(blocking=False):
            raise _RefusalError(HTTPStatus.CONFLICT, STILL_ASKING)
        try:
            if self.server.model.state() != "ready":
                raise _RefusalError(HTTPStatus.SERVICE_UNAVAILABLE, NOT_READY)
            passage_data = [
                {"passage_id": hit.passage.identifier, "text": hit.passage.text}
                for hit in hits
            ]
            content, reason = self.server.model.ask(
                retrieval_messages(question, passage_data)
            )
            parsed = parse_retrieval_answer(content, reason)
            segmentation = "model_claims"
            if parsed is None:
                parsed = self._legacy_retrieval_answer(question, hits, content, reason)
                segmentation = "single_answer_fallback"
            if parsed is None or parsed["abstained"]:
                answer_data: dict[str, object] = {
                    "status": "abstained",
                    "message": "No answer with a verifiable claim was produced.",
                    "answer": "",
                    "claims": [],
                    "segmentation": segmentation,
                }
            else:
                claims = self._assess_retrieval_claims(question, parsed["claims"], hits)
                supported = [
                    claim for claim in claims if claim["verdict"] == "supported"
                ]
                if not supported:
                    status = "abstained"
                    answer_text = ""
                    message = (
                        "No claim had sufficient verified support; "
                        "the answer is withheld."
                    )
                elif len(supported) == len(claims):
                    status = "verified"
                    answer_text = " ".join(str(claim["text"]) for claim in supported)
                    message = (
                        "Every returned claim has a matching source quote and "
                        "model-assessed support."
                    )
                else:
                    status = "partial"
                    answer_text = " ".join(str(claim["text"]) for claim in supported)
                    message = (
                        "Only supported claims are included in the answer; "
                        "review the other claims below."
                    )
                answer_data = {
                    "status": status,
                    "message": message,
                    "answer": answer_text,
                    "claims": claims,
                    "segmentation": segmentation,
                }
        except ModelError as error:
            raise _model_refusal(error) from None
        finally:
            self.server.asking.release()
        return {
            **answer_data,
            "method": method,
            "top_k": top_k,
            "retrieved": [hit.as_dict() for hit in hits],
            "limitations": (
                "Claim judgements use the configured local model and are fallible. "
                "A matching quote proves citation integrity, not external truth."
            ),
        }

    def _legacy_retrieval_answer(
        self,
        question: str,
        hits: tuple[Hit, ...],
        content: str,
        reason: str | None,
    ) -> dict[str, Any] | None:
        context = "\n\n".join(hit.passage.text for hit in hits)
        judged = judge(context, content, reason)
        if judged["status"] == "not_found":
            return {"abstained": True, "answer": "", "claims": []}
        if judged["status"] != "found":
            return None
        quote = str(judged["quote"])
        for hit in hits:
            if quote in hit.passage.text:
                return {
                    "abstained": False,
                    "answer": str(judged["answer"]),
                    "claims": [
                        {
                            "text": str(judged["answer"]),
                            "passage_id": hit.passage.identifier,
                            "evidence": quote,
                        }
                    ],
                }
        return None

    def _assess_retrieval_claims(
        self,
        question: str,
        claims: list[dict[str, str]],
        hits: tuple[Hit, ...],
    ) -> list[dict[str, object]]:
        by_id = {hit.passage.identifier: hit.passage for hit in hits}
        assessed: list[dict[str, object]] = []
        for claim in claims:
            passage = by_id.get(claim["passage_id"])
            evidence = claim["evidence"]
            position = passage.text.find(evidence) if passage is not None else -1
            verdict, reason = (
                "insufficient-evidence",
                "The cited quote could not be verified.",
            )
            if passage is not None and position >= 0:
                if has_numeric_conflict(claim["text"], hits, evidence):
                    verdict = "contradicted"
                    reason = (
                        "Retrieved source passages give conflicting numeric values."
                    )
                else:
                    content, finish = self.server.model.ask(
                        assessment_messages(
                            question,
                            claim["text"],
                            evidence,
                            [
                                {
                                    "passage_id": hit.passage.identifier,
                                    "text": hit.passage.text,
                                }
                                for hit in hits
                            ],
                        )
                    )
                    result = parse_assessment(content, finish)
                    if result is None:
                        raise ModelError(kind="invalid_response")
                    if result is not None:
                        verdict, reason = result["verdict"], result["reason"]
                start = passage.start + position
                citation: dict[str, object] | None = {
                    "passage_id": passage.identifier,
                    "document_id": passage.document_id,
                    "document_name": passage.document_name,
                    "start": start,
                    "end": start + len(evidence),
                    "page_start": passage.page_start,
                    "page_end": passage.page_end,
                    "quote": evidence,
                }
            else:
                citation = None
            assessed.append(
                {
                    "text": claim["text"],
                    "verdict": verdict,
                    "reason": reason,
                    "citation": citation,
                }
            )
        return assessed

    def _send_page(self) -> None:
        nonce = secrets.token_urlsafe(16)
        page = PAGE.read_text(encoding="utf-8").replace("{{nonce}}", nonce)
        policy = (
            f"default-src 'none'; script-src 'nonce-{nonce}'; "
            f"style-src 'nonce-{nonce}'; connect-src 'self'; base-uri 'none'; "
            "form-action 'none'; frame-ancestors 'none'"
        )
        headers = {
            "Content-Type": "text/html; charset=utf-8",
            "Content-Security-Policy": policy,
        }
        self._send(HTTPStatus.OK, headers, page.encode("utf-8"))

    def _send_json(self, status: HTTPStatus, content: dict[str, object]) -> None:
        headers = {"Content-Type": "application/json; charset=utf-8"}
        self._send(status, headers, json.dumps(content).encode("ascii"))

    def _send(self, status: HTTPStatus, headers: dict[str, str], body: bytes) -> None:
        self.send_response(status)
        for name, value in (FIXED_HEADERS | headers).items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            for start in range(0, len(body), PIECE_BYTES):
                self.wfile.write(body[start : start + PIECE_BYTES])
