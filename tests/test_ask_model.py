"""Talking to Strata and starting it, with small servers in its place."""

import json
import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from ask_document.__main__ import configured_model
from ask_document.model import MODEL, ModelError, Strata

ROOT = Path(__file__).parent.parent
RIGHT = {"object": "list", "data": [{"id": MODEL}]}
REPLY = {"choices": [{"message": {"content": "isi"}, "finish_reason": "stop"}]}

# The paths come from the environment, because they can hold any letter.
PROGRAM = '@"%FAKE_PYTHON%" "%~dp0fake.py"\r\n'
FAKE = """
import json, os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

seen = {"browser": os.environ.get("BROWSER"), "input": sys.stdin.read()}
Path(__file__).with_name("seen.json").write_text(json.dumps(seen))

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = os.environ["FAKE_MODELS"].encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

HTTPServer(("127.0.0.1", int(os.environ["FAKE_PORT"])), Handler).serve_forever()
"""
OWNER = """
import sys, time
from pathlib import Path
from ask_document.model import Strata

port, app_port, program = sys.argv[1:]
strata = Strata(int(port), int(app_port), Path(program))
strata.start()
time.sleep(60)
"""


class FakeServer(ThreadingHTTPServer):
    """Gives one answer to everything and keeps what it was sent."""

    def __init__(self, status: int, answer: bytes) -> None:
        self.status = status
        self.answer = answer
        self.wait = 0.0
        self.sent: list[tuple[str, dict[str, str], bytes]] = []
        super().__init__(("127.0.0.1", 0), FakeHandler)

    def handle_error(self, request: Any, client_address: Any) -> None:
        """Print nothing if the other side has gone."""


class FakeHandler(BaseHTTPRequestHandler):
    server: FakeServer

    def do_GET(self) -> None:
        self.reply()

    def do_POST(self) -> None:
        self.reply()

    def reply(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.sent.append((self.path, dict(self.headers), body))
        time.sleep(self.server.wait)
        self.send_response(self.server.status)
        self.send_header("Content-Length", str(len(self.server.answer)))
        self.end_headers()
        self.wfile.write(self.server.answer)

    def log_message(self, format: str, *args: Any) -> None:
        """Log nothing."""


Serve = Callable[[int, object], FakeServer]


@pytest.fixture
def serve() -> Iterator[Serve]:
    servers: list[FakeServer] = []

    def start(status: int, answer: object) -> FakeServer:
        data = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
        server = FakeServer(status, data)
        threading.Thread(target=server.serve_forever, args=(0.02,)).start()
        servers.append(server)
        return server

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


@pytest.fixture
def program(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, int]:
    """Return a program like that of Strata, and the port at which it will listen."""
    port = free_port()
    (tmp_path / "fake.py").write_text(FAKE, encoding="ascii")
    path = tmp_path / "run.bat"
    path.write_bytes(PROGRAM.encode("ascii"))
    monkeypatch.setenv("FAKE_PYTHON", sys.executable)
    monkeypatch.setenv("FAKE_PORT", str(port))
    monkeypatch.setenv("FAKE_MODELS", json.dumps(RIGHT))
    return path, port


@pytest.fixture
def events(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Put a program that only notes its start and stop in place of a real one."""
    seen: list[str] = []

    class FakeProgram:
        def __init__(self, path: Path) -> None:
            seen.append("start")

        def runs(self) -> bool:
            return True

        def stop(self) -> None:
            seen.append("stop")

    monkeypatch.setattr("ask_document.model._Program", FakeProgram)
    return seen


def free_port() -> int:
    with socket.create_server(("127.0.0.1", 0)) as listener:
        return int(listener.getsockname()[1])


def listens(port: int) -> bool:
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
    except OSError:
        return False
    return True


def wait_until(condition: Callable[[], bool]) -> bool:
    end = time.monotonic() + 30
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.1)
    return False


@pytest.mark.parametrize(
    ("status", "answer", "state"),
    [
        (200, RIGHT, "ready"),
        (200, {"data": [{"id": "other"}]}, "failed"),
        (200, {"data": [{"id": MODEL}, {"id": "other"}]}, "failed"),
        (200, {"data": []}, "failed"),
        (200, {"data": 1}, "failed"),
        (200, b"\xff", "failed"),
        (200, [], "failed"),
        (404, RIGHT, "failed"),
    ],
)
def test_state_of_a_server_that_already_runs(
    serve: Serve, tmp_path: Path, status: int, answer: object, state: str
) -> None:
    server = serve(status, answer)
    strata = Strata(server.server_port, free_port(), tmp_path / "missing.bat")
    with closing(strata):
        assert strata.state() == state
        strata.start()
        assert strata.state() == state
    assert listens(server.server_port)


def test_something_that_does_not_speak_http() -> None:
    with socket.create_server(("127.0.0.1", 0)) as listener:
        strata = Strata(int(listener.getsockname()[1]), free_port())
        start = time.monotonic()
        assert strata.state() == "failed"
        assert time.monotonic() - start < 5


def test_blocked_until_the_next_start(program: tuple[Path, int]) -> None:
    path, port = program
    with socket.create_server(("127.0.0.1", 0)) as app:
        strata = Strata(port, int(app.getsockname()[1]), path)
        assert strata.state() == "blocked"
        strata.start()
        assert strata.state() == "blocked"
    with closing(strata):
        # The app has let go, but only a click starts the program.
        assert strata.state() == "blocked"
        assert not path.with_name("seen.json").exists()
        strata.start()
        assert strata.state() in ("starting", "ready")
        assert wait_until(lambda: strata.state() == "ready")


def test_missing_program(tmp_path: Path) -> None:
    strata = Strata(free_port(), free_port(), tmp_path / "missing.bat")
    assert strata.state() == "starting"
    strata.start()
    assert strata.state() == "failed"


def test_started_program(program: tuple[Path, int]) -> None:
    path, port = program
    strata = Strata(port, free_port(), path)
    with closing(strata):
        threads = [threading.Thread(target=strata.start) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert wait_until(lambda: strata.state() == "ready")
        seen = json.loads(path.with_name("seen.json").read_text(encoding="utf-8"))
        assert seen == {"browser": "cmd /c rem %s", "input": ""}
        assert os.environ.get("BROWSER") != "cmd /c rem %s"
    # The batch file started another program, and that one has ended too.
    assert wait_until(lambda: not listens(port))
    strata.start()
    assert not listens(port)


def test_program_that_ends(tmp_path: Path) -> None:
    path = tmp_path / "run.bat"
    path.write_bytes(b"@exit /b 1\r\n")
    with closing(Strata(free_port(), free_port(), path)) as strata:
        strata.start()
        assert wait_until(lambda: strata.state() == "failed")


def test_program_that_is_never_ready(tmp_path: Path) -> None:
    path = tmp_path / "run.bat"
    path.write_bytes(b"@ping -n 60 127.0.0.1\r\n")
    strata = Strata(free_port(), free_port(), path, ready_seconds=3)
    with closing(strata):
        strata.start()
        assert strata.state() == "starting"
        assert wait_until(lambda: strata.state() == "failed")
        strata.start()
        assert strata.state() == "starting"


def test_program_ends_when_its_owner_is_killed(program: tuple[Path, int]) -> None:
    path, port = program
    arguments = [str(port), str(free_port()), str(path)]
    owner = subprocess.Popen(  # noqa: S603
        [sys.executable, "-B", "-c", OWNER, *arguments], cwd=ROOT
    )
    try:
        assert wait_until(lambda: listens(port))
    finally:
        owner.kill()
        owner.wait()
    assert wait_until(lambda: not listens(port))


def test_ask(serve: Serve, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    server = serve(200, REPLY)
    messages = [{"role": "user", "content": "\u00e9 \ud800"}]
    assert Strata(server.server_port).ask(messages) == ("isi", "stop")
    [(path, headers, body)] = server.sent
    assert path == "/v1/chat/completions"
    assert "authorization" not in {name.lower() for name in headers}
    assert json.loads(body) == {
        "model": MODEL,
        "messages": messages,
        "temperature": 0,
        "max_tokens": 4096,
        "stream": False,
    }


def test_configured_model_id_is_sent_and_probed(serve: Serve) -> None:
    server = serve(200, REPLY)
    model = Strata(server.server_port, model_id="qwen4", autostart=False)

    assert model.ask([]) == ("isi", "stop")
    [(path, _, body)] = server.sent
    assert path == "/v1/chat/completions"
    assert json.loads(body)["model"] == "qwen4"


def test_configured_model_id_is_used_for_readiness(serve: Serve) -> None:
    server = serve(200, {"data": [{"id": "qwen4"}]})

    assert (
        Strata(server.server_port, model_id="qwen4", autostart=False).state() == "ready"
    )


def test_autostart_can_be_disabled_without_spawning_program(tmp_path: Path) -> None:
    program = tmp_path / "missing.bat"
    model = Strata(free_port(), free_port(), program, model_id="qwen4", autostart=False)

    model.start()

    assert model.state() == "failed"
    assert not program.exists()


def test_basalt_selection_is_opt_in_and_local_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TRUSTDOC_LOCAL_BACKEND", "basalt")
    monkeypatch.setenv("TRUSTDOC_BASALT_PORT", "8081")
    monkeypatch.setenv("TRUSTDOC_BASALT_MODEL", "qwen4")

    model = configured_model()

    assert model._port == 8081
    assert model._model_id == "qwen4"
    assert model._autostart is False


@pytest.mark.parametrize(
    ("status", "answer", "kind"),
    [
        (500, REPLY, "provider_error"),
        (200, b"{", "invalid_response"),
        (200, [], "invalid_response"),
        (200, {"choices": []}, "invalid_response"),
        (200, {"choices": [{"message": {"content": "x"}}]}, "invalid_response"),
        (
            200,
            {"choices": [{"message": {"content": None}, "finish_reason": "stop"}]},
            "invalid_response",
        ),
        (
            200,
            {"choices": [{"message": {"content": "x"}, "finish_reason": 1}]},
            "invalid_response",
        ),
    ],
)
def test_reply_that_is_not_usable(
    serve: Serve, status: int, answer: object, kind: str
) -> None:
    server = serve(status, answer)
    with pytest.raises(ModelError) as failure:
        Strata(server.server_port).ask([])
    assert failure.value.kind == kind
    assert len(server.sent) == 1


def test_no_reply(serve: Serve) -> None:
    with pytest.raises(ModelError) as disconnected:
        Strata(free_port()).ask([])
    assert disconnected.value.kind == "connection"
    server = serve(200, REPLY)
    server.wait = 2
    with pytest.raises(ModelError) as delayed:
        Strata(server.server_port, ask_seconds=0.3).ask([])
    assert delayed.value.kind == "timeout"
    assert len(server.sent) == 1


def test_ready_while_it_works_on_an_answer(serve: Serve) -> None:
    server = serve(200, REPLY)
    server.wait = 3
    strata = Strata(server.server_port, free_port())
    thread = threading.Thread(target=strata.ask, args=([],))
    thread.start()
    assert wait_until(lambda: len(server.sent) == 1)
    assert strata.state() == "ready"
    thread.join()


def test_start_while_the_server_accepts_nothing_more(events: list[str]) -> None:
    port = free_port()
    replies: list[tuple[str, str | None]] = []
    # Without time to get ready, a silent port means failed when nothing is asked.
    strata = Strata(port, free_port(), ready_seconds=0)
    with closing(strata):
        strata.start()
        assert strata.state() == "failed"
        with socket.create_server(("127.0.0.1", port)) as listener:
            listener.settimeout(30)
            thread = threading.Thread(target=lambda: replies.append(strata.ask([])))
            thread.start()
            link, _ = listener.accept()
        # The listener is closed now, but the question still has its connection.
        with link:
            assert strata.state() == "ready"
            strata.start()
            assert events == ["start"]
            body = json.dumps(REPLY).encode()
            head = f"HTTP/1.1 200 OK\r\nContent-Length: {len(body)}\r\n\r\n"
            link.sendall(head.encode() + body)
            thread.join()
        assert replies == [("isi", "stop")]
        assert strata.state() == "failed"


def test_question_to_a_dead_server(events: list[str]) -> None:
    strata = Strata(free_port(), free_port(), ready_seconds=0)
    with closing(strata):
        strata.start()
        with pytest.raises(ModelError):
            strata.ask([])
        assert strata.state() == "failed"
        strata.start()
        assert events == ["start", "stop", "start"]


def test_port_that_goes_on_accepting_after_a_stop(
    events: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Longer than in use, so that a busy PC does not matter.
    monkeypatch.setattr("ask_document.model.STOP_SECONDS", 60.0)
    port = free_port()
    strata = Strata(port, free_port(), ready_seconds=0)
    with closing(strata):
        strata.start()
        listener = socket.create_server(("127.0.0.1", port))
        listener.settimeout(30)

        def accept_three() -> None:
            # One is for the state and one for the first look after the stop.
            with listener:
                for _ in range(3):
                    listener.accept()[0].close()

        thread = threading.Thread(target=accept_three)
        thread.start()
        strata.start()
        assert events == ["start", "stop", "start"]
        thread.join()
