"""Drive the installed Edge without a window, with the standard library only.

It uses an empty profile in a temporary folder and can reach nothing but this PC.
"""

import base64
import json
import os
import secrets
import socket
import struct
import subprocess
import tempfile
import time
from contextlib import suppress
from pathlib import Path
from types import TracebackType
from typing import Any, Self

SECONDS = 30.0
FLAGS = (
    "--headless=new",
    "--remote-debugging-port=0",
    "--remote-allow-origins=*",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-extensions",
    "--disable-sync",
    # No name is looked up, so no other computer can be reached by its name.
    "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1",
)


class EdgeError(Exception):
    """Edge does not start, does not answer, or the page has a fault."""


def find_edge() -> Path:
    for name in ("ProgramFiles(x86)", "ProgramFiles"):
        folder = Path(os.environ.get(name, "")) / "Microsoft" / "Edge"
        path = folder / "Application" / "msedge.exe"
        if path.is_file():
            return path
    raise EdgeError("Edge is not installed")


class _Socket:
    """The few parts of a WebSocket that the browser needs."""

    def __init__(self, port: int, path: str) -> None:
        self._link = socket.create_connection(("127.0.0.1", port), SECONDS)
        key = base64.b64encode(secrets.token_bytes(16)).decode()
        self._link.sendall(
            f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n".encode()
        )
        self._data = b""
        while b"\r\n\r\n" not in self._data:
            self._more()
        head, self._data = self._data.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise EdgeError("no connection to Edge")

    def _more(self) -> None:
        data = self._link.recv(65536)
        if not data:
            raise EdgeError("Edge has closed the connection")
        self._data += data

    def _take(self, count: int) -> bytes:
        while len(self._data) < count:
            self._more()
        taken, self._data = self._data[:count], self._data[count:]
        return taken

    def send(self, text: str, kind: int = 1) -> None:
        data = text.encode()
        head = bytes([0x80 | kind])
        if len(data) < 126:
            head += bytes([0x80 | len(data)])
        elif len(data) < 65536:
            head += b"\xfe" + struct.pack(">H", len(data))
        else:
            head += b"\xff" + struct.pack(">Q", len(data))
        # A mask is needed, and one of zeros changes nothing.
        self._link.sendall(head + bytes(4) + data)

    def receive(self, seconds: float) -> str:
        """Return the next message."""
        self._link.settimeout(max(seconds, 0.01))
        whole = b""
        while True:
            first, size = self._take(2)
            if size == 126:
                size = struct.unpack(">H", self._take(2))[0]
            elif size == 127:
                size = struct.unpack(">Q", self._take(8))[0]
            data = self._take(size)
            if first & 0x0F == 8:
                raise EdgeError("Edge has closed the connection")
            if first & 0x0F == 9:
                self.send(data.decode("utf-8", "replace"), 10)
            elif first & 0x0F < 3:
                whole += data
                if first & 0x80:
                    return whole.decode()

    def close(self) -> None:
        self._link.close()


class Edge:
    """One browser with one page. Its downloads go to the folder `downloads`."""

    def __init__(self) -> None:
        self._folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.downloads = Path(self._folder.name) / "downloads"
        self.downloads.mkdir()
        self.faults: list[str] = []  # What went wrong in the script of the page.
        self.addresses: list[str] = []  # Everything that the page asked for.
        self._number = 0
        profile = Path(self._folder.name) / "profile"
        self._process = subprocess.Popen(  # noqa: S603
            [str(find_edge()), *FLAGS, f"--user-data-dir={profile}", "about:blank"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._socket: _Socket | None = None
        try:
            port, path = self._find_port(profile / "DevToolsActivePort")
            self._socket = _Socket(port, path)
            self._session = ""
            target = self.command("Target.createTarget", url="about:blank")["targetId"]
            self._session = str(
                self.command("Target.attachToTarget", targetId=target, flatten=True)[
                    "sessionId"
                ]
            )
            for name in ("Page", "Runtime", "Network", "DOM", "Log"):
                self.command(f"{name}.enable")
            self.command(
                "Browser.setDownloadBehavior",
                behavior="allow",
                downloadPath=str(self.downloads),
            )
        except BaseException:
            self.close()
            raise

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self.close()

    def _find_port(self, file: Path) -> tuple[int, str]:
        end = time.monotonic() + SECONDS
        while time.monotonic() < end:
            with suppress(OSError):
                found = file.read_text(encoding="ascii").split("\n")
                if len(found) > 1 and found[1]:
                    return int(found[0]), found[1].strip()
            time.sleep(0.05)
        raise EdgeError("Edge has not started")

    def command(self, method: str, **values: object) -> dict[str, Any]:
        """Send one command and return its result."""
        if self._socket is None:
            raise EdgeError("no connection to Edge")
        self._number += 1
        message: dict[str, object] = {
            "id": self._number,
            "method": method,
            "params": values,
        }
        if self._session:
            message["sessionId"] = self._session
        self._socket.send(json.dumps(message))
        end = time.monotonic() + SECONDS
        while True:
            answer = json.loads(self._socket.receive(end - time.monotonic()))
            if answer.get("id") == self._number:
                if "error" in answer:
                    raise EdgeError(f"{method}: {answer['error']}")
                result: dict[str, Any] = answer["result"]
                return result
            self._note(answer)

    def _note(self, event: dict[str, Any]) -> None:
        name, values = event.get("method"), event.get("params", {})
        if name == "Runtime.exceptionThrown":
            self.faults.append(json.dumps(values["exceptionDetails"])[:500])
        elif name == "Log.entryAdded" and values["entry"]["source"] == "security":
            self.faults.append(str(values["entry"]["text"])[:500])
        elif name == "Network.requestWillBeSent":
            self.addresses.append(str(values["request"]["url"]))

    def run(self, script: str) -> Any:
        """Run a script in the page, as if a person had caused it."""
        found = self.command(
            "Runtime.evaluate",
            expression=script,
            awaitPromise=True,
            returnByValue=True,
            userGesture=True,
        )
        if "exceptionDetails" in found:
            raise EdgeError(json.dumps(found["exceptionDetails"])[:500])
        return found["result"].get("value")

    def wait(self, script: str, seconds: float = SECONDS) -> bool:
        """Wait until the script gives something true. Return whether it did."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self.run(f"Boolean({script})"):
                return True
            time.sleep(0.03)
        return False

    def open(self, address: str) -> None:
        self.command("Page.navigate", url=address)
        if not self.wait("document.readyState === 'complete' && location.search"):
            raise EdgeError("the page does not load")

    def choose(self, selector: str, *files: Path) -> None:
        """Choose files, as in the window that a click on the field opens."""
        root = self.command("DOM.getDocument")["root"]["nodeId"]
        node = self.command("DOM.querySelector", nodeId=root, selector=selector)
        paths = [str(file) for file in files]
        self.command("DOM.setFileInputFiles", files=paths, nodeId=node["nodeId"])

    def type(self, selector: str, text: str) -> None:
        """Put text into a field at its cursor, as by pasting."""
        self.run(f"document.querySelector({json.dumps(selector)}).focus()")
        self.command("Input.insertText", text=text)

    def press(self, key: str, code: int, *commands: str, control: bool = False) -> None:
        """Press one key. A command is what the editor does with it, such as undo."""
        values = {
            "key": key,
            "windowsVirtualKeyCode": code,
            "modifiers": 2 if control else 0,
        }
        self.command(
            "Input.dispatchKeyEvent",
            type="rawKeyDown",
            commands=list(commands),
            **values,
        )
        self.command("Input.dispatchKeyEvent", type="keyUp", **values)

    def close(self) -> None:
        """Stop this browser and nothing else, and delete its folder."""
        if self._socket is not None:
            self._session = ""
            with suppress(EdgeError, OSError):
                self.command("Browser.close")
            self._socket.close()
            self._socket = None
        try:
            self._process.wait(10)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
        self._folder.cleanup()
