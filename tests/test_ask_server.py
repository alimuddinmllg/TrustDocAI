"""The local server, the page and the start, without a model and without a browser."""

import http.client
import json
import re
import socket
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from ask_document import server as local
from ask_document.__main__ import configured_model, main
from ask_document.document import MAX_FILE_BYTES, TOO_BIG
from ask_document.model import ModelError
from ask_document.server import make_server
from ask_document.workspace_store import WorkspaceStore

ROOT = Path(__file__).parent.parent
PRIVATE = "Rahasia fiktif"


class FakeModel:
    def __init__(self) -> None:
        self.reply: tuple[str, str | None] | None = None
        self.replies: list[tuple[str, str | None]] = []
        self.failure: ModelError | None = None
        self.sent: list[dict[str, str]] = []
        self.started = threading.Event()
        self.closed = False

    def state(self) -> str:
        return "ready"

    def info(self) -> dict[str, object]:
        return {
            "provider": "Synthetic",
            "model_id": "fixture-model",
            "host": "127.0.0.1",
            "port": 8081,
        }

    def start(self) -> None:
        self.started.set()

    def ask(self, messages: list[dict[str, str]]) -> tuple[str, str | None]:
        self.sent = messages
        if self.failure is not None:
            raise self.failure
        if self.replies:
            return self.replies.pop(0)
        if self.reply is None:
            raise ModelError(PRIVATE)
        return self.reply

    def close(self) -> None:
        self.closed = True


class Site:
    def __init__(self, model: FakeModel, port: int, key: str) -> None:
        self.model, self.port, self.key = model, port, key

    def call(
        self, method: str, path: str, body: bytes | None = None, **headers: str
    ) -> tuple[int, Any]:
        sent = {"X-Ask-Key": self.key}
        sent |= {name.replace("_", "-"): value for name, value in headers.items()}
        link = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            link.request(method, path, body, sent)
            answer = link.getresponse()
            data = answer.read()
            for name, value in local.FIXED_HEADERS.items():
                assert answer.getheader(name) == value
        finally:
            link.close()
        return answer.status, json.loads(data) if data else None

    def raw(self, text: str) -> tuple[str, str]:
        """Send this text and return the head and the body of the answer."""
        with socket.create_connection(("127.0.0.1", self.port), timeout=20) as link:
            link.sendall(text.encode("latin-1"))
            data = b""
            while chunk := link.recv(65536):
                data += chunk
        head, _, body = data.decode("latin-1").partition("\r\n\r\n")
        return head, body

    def head(self, first: str) -> str:
        """Return the first lines of a request that has access."""
        address = f"127.0.0.1:{self.port}"
        return f"{first} HTTP/1.1\r\nHost: {address}\r\nX-Ask-Key: {self.key}\r\n"


@pytest.fixture
def site(tmp_path: Path) -> Iterator[Site]:
    model = FakeModel()
    server, key = make_server(model)
    server.workspace = WorkspaceStore(tmp_path / "workspace.sqlite3")
    thread = threading.Thread(target=server.serve_forever, args=(0.02,))
    thread.start()
    yield Site(model, server.server_port, key)
    server.shutdown()
    thread.join()
    server.server_close()


def test_workspace_recovery_round_trip_and_conflict(site: Site) -> None:
    snapshot = {
        "version": 1,
        "documents": [{"id": "1", "name": "test.txt", "text": "Synthetic contract"}],
        "reviewDrafts": [["doc:1", "Check notice"]],
    }
    assert site.call("GET", "/workspace")[1]["revision"] == 0
    status, saved = site.call(
        "PUT", "/workspace", json.dumps({"revision": 0, "snapshot": snapshot}).encode()
    )
    assert (status, saved["revision"]) == (200, 1)
    assert site.call("GET", "/workspace")[1]["snapshot"] == snapshot
    assert site.call("GET", "/workspace?revision=1")[1]["snapshot"] == snapshot
    assert (
        site.call(
            "PUT",
            "/workspace",
            json.dumps({"revision": 0, "snapshot": snapshot}).encode(),
        )[0]
        == 409
    )
    assert site.call("GET", "/workspace?revision=99")[0] == 404
    assert site.call("PUT", "/workspace", b'{"revision":1,"snapshot":{}}')[0] == 400
    assert site.call("DELETE", "/workspace", b'{"revision":0}')[0] == 409
    assert site.call("DELETE", "/workspace", b'{"revision":1}')[0] == 200
    assert site.call("GET", "/workspace")[1]["snapshot"]["documents"] == []
    assert site.call("GET", "/workspace?revision=1")[0] == 404


def question(document: str, text: str) -> bytes:
    return json.dumps({"document": document, "question": text}).encode()


def retrieval_request(method: str = "lexical") -> bytes:
    return json.dumps(
        {
            "documents": [
                {
                    "id": "D1",
                    "name": "synthetic.txt",
                    "text": "Notice must be provided within thirty days.",
                    "pages": [],
                }
            ],
            "question": "What is the notice deadline?",
            "method": method,
            "top_k": 3,
        }
    ).encode()


def test_ask_sends_the_clean_document(site: Site) -> None:
    site.model.reply = ('{"answer": "NOT_FOUND", "evidence": ""}', "stop")
    status, result = site.call("POST", "/ask", question("\r\na\r\nb ", " Apa? "))
    assert (status, result["status"]) == (200, "not_found")
    assert result["parts"] == [["a\nb", False]]
    assert site.model.sent[1]["content"] == "Excerpt:\na\nb\n\nQuestion: Apa?"


def test_info_endpoint_returns_only_local_model_configuration(site: Site) -> None:
    status, result = site.call("GET", "/info")

    assert status == 200
    assert result == {
        "provider": "Synthetic",
        "model_id": "fixture-model",
        "host": "127.0.0.1",
        "port": 8081,
    }


def test_basalt_configuration_reports_the_selected_model_without_autostart(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TRUSTDOC_LOCAL_BACKEND", "basalt")
    monkeypatch.setenv("TRUSTDOC_BASALT_PORT", "8081")
    monkeypatch.setenv("TRUSTDOC_BASALT_MODEL", "qwen4")

    model = configured_model()

    assert model.info() == {
        "provider": "Basalt",
        "model_id": "qwen4",
        "host": "127.0.0.1",
        "port": 8081,
    }
    assert model._autostart is False


def test_basalt_qwen4_is_the_default_without_starting_the_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TRUSTDOC_LOCAL_BACKEND", raising=False)
    monkeypatch.delenv("TRUSTDOC_BASALT_PORT", raising=False)
    monkeypatch.delenv("TRUSTDOC_BASALT_MODEL", raising=False)

    model = configured_model()

    assert model.info() == {
        "provider": "Basalt",
        "model_id": "qwen4",
        "host": "127.0.0.1",
        "port": 8081,
    }
    assert model._autostart is False


@pytest.mark.parametrize(
    ("path", "title", "runs"),
    [
        (
            "/evaluation/retrieval",
            "TrustDoc AI synthetic retrieval and verification benchmark",
            None,
        ),
        ("/evaluation/live", "TrustDoc matched live generation evaluation", 24),
    ],
)
def test_bundled_evaluation_routes_serve_committed_synthetic_reports(
    site: Site, path: str, title: str, runs: int | None
) -> None:
    status, result = site.call("GET", path)

    assert status == 200
    assert result["title"] == title
    if runs is not None:
        assert result["aggregation"]["runs"] == runs


def test_model_error_and_the_next_question(site: Site) -> None:
    body = question("abc", "Apa?")
    assert site.call("POST", "/ask", body) == (502, {"error": local.NO_REPLY})
    site.model.reply = ("x", "length")
    status, result = site.call("POST", "/ask", body)
    assert (status, result["status"]) == (200, "unusable")


@pytest.mark.parametrize(
    ("kind", "expected_status", "expected_error"),
    [
        ("connection", 503, local.MODEL_CONNECTION),
        ("timeout", 504, local.MODEL_TIMEOUT),
        ("invalid_response", 502, local.MODEL_INVALID_RESPONSE),
        ("provider_error", 502, local.MODEL_PROVIDER_ERROR),
    ],
)
def test_model_failures_have_distinct_safe_messages(
    site: Site, kind: str, expected_status: int, expected_error: str
) -> None:
    site.model.failure = ModelError(PRIVATE, kind=kind)

    status, result = site.call(
        "POST", "/ask", question("contract", "What is the term?")
    )

    assert status == expected_status
    assert result == {"error": expected_error}
    assert PRIVATE not in result["error"]


def test_retrieval_endpoint_returns_verified_claim_and_source_offsets(
    site: Site,
) -> None:
    site.model.replies = [
        (
            json.dumps(
                {
                    "answer": "Notice must be provided within thirty days.",
                    "claims": [
                        {
                            "text": "Notice must be provided within thirty days.",
                            "passage_id": "D1:p0001:0-43",
                            "evidence": "Notice must be provided within thirty days.",
                        }
                    ],
                }
            ),
            "stop",
        ),
        (json.dumps({"verdict": "supported", "reason": "Directly stated."}), "stop"),
    ]

    status, result = site.call("POST", "/retrieve", retrieval_request())

    assert status == 200
    assert result["status"] == "verified"
    assert result["claims"][0]["verdict"] == "supported"
    assert result["claims"][0]["citation"]["start"] == 0
    assert result["claims"][0]["citation"]["end"] == 43
    assert result["method"] == "lexical"
    assert "fallible" in result["limitations"]


def test_retrieval_endpoint_abstains_when_model_judges_claim_unsupported(
    site: Site,
) -> None:
    site.model.replies = [
        (
            json.dumps(
                {
                    "answer": "Notice must be provided within thirty days.",
                    "claims": [
                        {
                            "text": "Notice must be provided within thirty days.",
                            "passage_id": "D1:p0001:0-43",
                            "evidence": "Notice must be provided within thirty days.",
                        }
                    ],
                }
            ),
            "stop",
        ),
        (
            json.dumps({"verdict": "insufficient-evidence", "reason": "Not entailed."}),
            "stop",
        ),
    ]

    status, result = site.call("POST", "/retrieve", retrieval_request())

    assert status == 200
    assert result["status"] == "abstained"
    assert result["answer"] == ""


def test_retrieval_endpoint_accepts_legacy_single_answer_with_verified_quote(
    site: Site,
) -> None:
    site.model.replies = [
        (
            json.dumps(
                {
                    "answer": "Notice must be provided within thirty days.",
                    "evidence": "Notice must be provided within thirty days.",
                }
            ),
            "stop",
        ),
        (json.dumps({"verdict": "supported", "reason": "Directly stated."}), "stop"),
    ]

    status, result = site.call("POST", "/retrieve", retrieval_request())

    assert status == 200
    assert result["status"] == "verified"
    assert result["segmentation"] == "single_answer_fallback"


def test_retrieval_endpoint_withholds_claim_when_sources_conflict(
    site: Site,
) -> None:
    first = "Written notice is required 30 days before moving."
    second = "Written notice is required 45 days before moving."
    site.model.replies = [
        (
            json.dumps(
                {
                    "answer": "Written notice is required 30 days before moving.",
                    "claims": [
                        {
                            "text": "Written notice is required 30 days before moving.",
                            "passage_id": f"D1:p0001:0-{len(first)}",
                            "evidence": first,
                        }
                    ],
                }
            ),
            "stop",
        )
    ]
    body = json.dumps(
        {
            "documents": [
                {"id": "D1", "name": "a.txt", "text": first, "pages": []},
                {"id": "D2", "name": "b.txt", "text": second, "pages": []},
            ],
            "question": "What notice deadline applies?",
            "method": "whole",
            "top_k": 2,
        }
    ).encode()

    status, result = site.call("POST", "/retrieve", body)

    assert status == 200
    assert result["status"] == "abstained"
    assert result["answer"] == ""
    assert result["claims"][0]["verdict"] == "contradicted"


@pytest.mark.parametrize(
    ("lines", "status"),
    [
        ("\r\n", 411),
        ("Transfer-Encoding: chunked\r\n\r\n0\r\n\r\n", 411),
        ("Content-Length: x\r\n\r\n", 400),
        ("Content-Length: -1\r\n\r\n", 400),
        ("Content-Length: 1\r\nContent-Length: 2\r\n\r\n{}", 400),
        pytest.param(f"Content-Length: {'9' * 5000}\r\n\r\n", 413, id="long-number"),
    ],
)
def test_length_of_a_request(site: Site, lines: str, status: int) -> None:
    head, body = site.raw(site.head("POST /ask") + lines)
    assert head.split(" ")[1] == str(status)
    assert list(json.loads(body)) == ["error"]


@pytest.mark.parametrize("first", ["x", "GET /", "GET / HTTP/x", "GET / HTTP/9.0"])
def test_broken_first_line(site: Site, first: str) -> None:
    head, body = site.raw(f"{first}\r\n\r\n")
    assert head.split(" ")[1] in ("400", "403")
    assert "Cache-Control: no-store" in head
    assert list(json.loads(body)) == ["error"]


def test_access_with_two_hosts(site: Site) -> None:
    head, _ = site.raw(site.head("GET /state") + "Host: example.com\r\n\r\n")
    assert head.split(" ")[1] == "403"


@pytest.mark.parametrize("path", ["/document", "/ask"])
@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("X-Ask-Key", None),
        ("X-Ask-Key", "x"),
        ("Host", "example.com:PORT"),
        ("Origin", "http://example.com"),
    ],
)
def test_access_to_document_and_ask(
    site: Site, path: str, name: str, value: str | None
) -> None:
    site.model.reply = ('{"answer": "NOT_FOUND", "evidence": ""}', "stop")
    address = f"127.0.0.1:{site.port}"
    body = question(PRIVATE, "Apa?").decode()
    right: dict[str, str | None] = {
        "Host": address,
        "X-Ask-Key": site.key,
        "Origin": f"http://{address}",
        "X-File-Name": "a.txt",
        "Content-Length": str(len(body)),
    }

    def status(headers: dict[str, str | None]) -> str:
        lines = [f"{key}: {text}\r\n" for key, text in headers.items() if text]
        head, _ = site.raw(f"POST {path} HTTP/1.1\r\n{''.join(lines)}\r\n{body}")
        return head.split(" ")[1]

    if value is not None:
        value = value.replace("PORT", str(site.port))
    assert status(right | {name: value}) == "403"
    assert site.model.sent == []
    # The same request is good without that one change.
    assert status(right) == "200"


def test_other_methods(site: Site) -> None:
    assert site.call("DELETE", "/state")[0] == 404
    assert site.call("HEAD", "/") == (404, None)
    assert site.call("PUT", "/state", b"", X_Ask_Key="\u00e9")[0] == 403
    assert site.call("POST", "/state", b"")[0] == 404


def test_file_name(site: Site) -> None:
    assert site.call("POST", "/document", b"a")[0] == 400
    assert site.call("POST", "/document", b"a", X_File_Name="%ff.txt")[0] == 400
    assert site.call("POST", "/document", b"a", X_File_Name="%C3%A9.txt")[0] == 200


def test_file_that_is_too_big(site: Site) -> None:
    body = b"a" * (MAX_FILE_BYTES + 1)
    found = site.call("POST", "/document", body, X_File_Name="a.txt")
    assert found == (413, {"error": TOO_BIG})


def test_slow_request_does_not_stop_others(site: Site) -> None:
    with socket.create_connection(("127.0.0.1", site.port), timeout=20) as slow:
        slow.sendall(site.head("POST /ask").encode() + b"Content-Length: 9\r\n\r\n")
        assert site.call("GET", "/state") == (200, {"state": "ready"})


def test_nothing_is_printed(site: Site, capfd: pytest.CaptureFixture[str]) -> None:
    site.call("POST", "/document", b"\x81", X_File_Name="Rahasia.txt")
    site.call("POST", "/ask", question(PRIVATE, PRIVATE))
    site.raw(f"{PRIVATE}\r\n\r\n")
    assert capfd.readouterr() == ("", "")


def test_key_is_new() -> None:
    first, one = make_server(FakeModel())
    second, other = make_server(FakeModel())
    first.server_close()
    second.server_close()
    assert one != other


def test_page_puts_in_text_only_and_loads_nothing() -> None:
    page = local.PAGE.read_text(encoding="utf-8")
    pattern = (
        r"innerHTML|outerHTML|insertAdjacent|document\.write|eval\(|Storage|cookie"
        r"|indexedDB|https?:|\bsrc=|<link|\bon[a-z]+=|\bstyle="
    )
    assert re.findall(pattern, page) == []
    assert page.count('nonce="{{nonce}}"') == 2
    assert page.count("{{") == 2
    ids = re.findall(r'(?<![\w-])id="([^"]+)"', page.split("<script ", 1)[0])
    assert len(ids) == len(set(ids))
    assert set(re.findall(r'byId\("([^"]+)"\)', page)) <= set(ids)


@pytest.mark.parametrize("opens", [True, False])
def test_start(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], opens: bool
) -> None:
    monkeypatch.setenv("TRUSTDOC_LOCAL_BACKEND", "strata")
    model = FakeModel()
    seen: list[tuple[str, bool]] = []
    threads: list[threading.Thread] = []

    def quit_later(port: int, key: str) -> None:
        model.started.wait(20)
        Site(model, port, key).call("POST", "/quit", b"")

    def open_page(address: str) -> bool:
        seen.append((address, model.started.is_set()))
        match = re.fullmatch(r"http://127\.0\.0\.1:(\d+)/\?key=(.+)", address)
        assert match is not None
        if opens:
            arguments = (int(match[1]), match[2])
            threads.append(threading.Thread(target=quit_later, args=arguments))
            threads[0].start()
        return opens

    monkeypatch.setattr("ask_document.__main__.Strata", lambda: model)
    monkeypatch.setattr("webbrowser.open", open_page)
    assert main() == (0 if opens else 1)
    for thread in threads:
        thread.join()
    [(address, was_started)] = seen
    assert not was_started
    assert model.started.is_set() == opens
    assert model.closed
    out = capsys.readouterr().out
    assert out.count("\n") == 1
    assert address.partition("key=")[2] not in out


def test_start_file() -> None:
    data = (ROOT / "Tanya Dokumen.cmd").read_bytes()
    text = data.decode("ascii")
    assert "title Tanya Dokumen\r\n" in text
    assert '".venv\\Scripts\\python.exe" -B -m ask_document\r\n' in text
    assert data.count(b"\n") == data.count(b"\r\n")
