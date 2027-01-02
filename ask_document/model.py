"""Talk to the configured local OpenAI-compatible model.
docs/issue-ask.md has the rules.

Only this file opens a connection, and only to 127.0.0.1. http.client uses no proxy.
"""

import ctypes
import http.client
import json
import os
import socket
import subprocess
import threading
import time
from contextlib import suppress
from ctypes import wintypes
from pathlib import Path

HOST = "127.0.0.1"
MODEL = "qwen4-35b-a3b-compact"
PORT = 8080
APP_PORT = 18500
READY_SECONDS = 600.0
ASK_SECONDS = 300.0
# Windows takes two seconds to refuse a connection to a port where nothing listens.
# One that listens on this PC accepts at once.
CONNECT_SECONDS = 0.5
PROBE_SECONDS = 1.0
# The port of a program that was stopped can go on accepting for a second or two.
STOP_SECONDS = 5.0
MAX_ANSWER_BYTES = 10 * 1024 * 1024

# What a look at the port of Strata can find.
RIGHT = "right"  # It names exactly this model.
OTHER = "other"  # Something else answers.
BUSY = "busy"  # Something listens but gives no list of models now.
SILENT = "silent"  # Nothing listens.

CREATE_SUSPENDED = 0x4
KILL_ON_JOB_CLOSE = 0x2000
EXTENDED_LIMIT_INFORMATION = 9
# The rights to put a process in a job (terminate, set quota) and to resume it.
PROCESS_RIGHTS = 0x0001 | 0x0100 | 0x0800


class ModelError(Exception):
    """A local model request failed; ``kind`` is safe for UI error mapping."""

    def __init__(self, message: str = "model request failed", *, kind: str = "unknown"):
        super().__init__(message)
        self.kind = kind


class _SilentError(Exception):
    """Nothing listens at the port."""


class Strata:
    def __init__(
        self,
        port: int = PORT,
        app_port: int = APP_PORT,
        program: Path | None = None,
        ready_seconds: float = READY_SECONDS,
        ask_seconds: float = ASK_SECONDS,
        model_id: str = MODEL,
        autostart: bool = True,
        provider: str = "Strata",
    ) -> None:
        self._port = port
        self._app_port = app_port
        self._model_id = model_id
        self._autostart = autostart
        self._provider = provider
        self._path = program or _default_program()
        self._ready_seconds = ready_seconds
        self._ask_seconds = ask_seconds
        self._start_lock = threading.Lock()  # Held during a whole start or close.
        self._lock = threading.Lock()  # Held only to read or change the fields below.
        self._program: _Program | None = None
        self._ready_by = 0.0
        self._attempted = False  # A start is over, with or without a program.
        self._blocked = False  # The last start found the app holding a model.
        self._asking = 0
        self._closed = False

    def info(self) -> dict[str, object]:
        """Return non-secret local endpoint configuration for the workbench."""
        return {
            "provider": self._provider,
            "model_id": self._model_id,
            "host": HOST,
            "port": self._port,
        }

    def state(self) -> str:
        """Return "ready", "starting", "blocked" or "failed"."""
        with self._lock:
            # Also before the look, because the question can end during it.
            asked = self._asking > 0
        found = self._probe()
        with self._lock:
            if found == RIGHT:
                self._ready_by = time.monotonic() + self._ready_seconds
                return "ready"
            if found in (BUSY, SILENT) and (asked or self._asking):
                # It is working on the answer, and may accept nothing more until then.
                # If it is dead, the question ends soon and the next look shows that.
                return "ready"
            if found == OTHER:
                return "failed"
            if self._program is not None:
                in_time = time.monotonic() < self._ready_by
                return "starting" if in_time and self._program.runs() else "failed"
            if found == BUSY:
                return "failed"
            if self._blocked:
                return "blocked"  # Until the next start, also if the app has let go.
            attempted = self._attempted
        if _listens(self._app_port):
            return "blocked"
        return "failed" if attempted else "starting"

    def start(self) -> None:
        """Start the program, unless a model is ready, on its way or in the app."""
        with self._start_lock:
            if self._closed:
                return
            state = self.state()
            if state == "ready" or (state == "starting" and self._program is not None):
                with self._lock:
                    self._attempted = True
                return
            if not self._autostart:
                with self._lock:
                    self._attempted = True
                return
            with self._lock:
                self._attempted = self._blocked = False
            stopped = self._stop_program()
            end = time.monotonic() + STOP_SECONDS
            found = self._probe()
            while stopped and found != SILENT and time.monotonic() < end:
                time.sleep(0.1)
                found = self._probe()
            blocked = False
            program = None
            if found == SILENT:
                blocked = _listens(self._app_port)
                if not blocked:
                    with suppress(OSError):  # For example a missing file.
                        program = _Program(self._path)
            with self._lock:
                self._program = program
                self._ready_by = time.monotonic() + self._ready_seconds
                self._blocked = blocked
                self._attempted = True

    def ask(self, messages: list[dict[str, str]]) -> tuple[str, str | None]:
        """Return the content and the finish reason of one reply."""
        body = {
            "model": self._model_id,
            "messages": messages,
            "temperature": 0,
            "max_tokens": 4096,
            "stream": False,
        }
        with self._lock:
            self._asking += 1
        try:
            status, data = self._request(
                "POST",
                "/v1/chat/completions",
                json.dumps(body).encode("ascii"),
                self._ask_seconds,
            )
            if status != 200:
                raise ModelError(kind="provider_error")
            try:
                choice = json.loads(data)["choices"][0]
                content, reason = choice["message"]["content"], choice["finish_reason"]
            except (ValueError, LookupError, TypeError, RecursionError):
                raise ModelError(kind="invalid_response") from None
        except _SilentError:
            raise ModelError(kind="connection") from None
        except TimeoutError:
            raise ModelError(kind="timeout") from None
        except (OSError, http.client.HTTPException):
            raise ModelError(kind="connection") from None
        finally:
            with self._lock:
                self._asking -= 1
        if not isinstance(content, str) or not isinstance(reason, str | None):
            raise ModelError(kind="invalid_response")
        return content, reason

    def close(self) -> None:
        """Stop what was started here, and nothing else."""
        with self._start_lock:
            self._closed = True
            self._stop_program()

    def _stop_program(self) -> bool:
        """Stop the program of this one and return whether there was one."""
        with self._lock:
            program, self._program = self._program, None
        if program is None:
            return False
        program.stop()
        return True

    def _probe(self) -> str:
        try:
            status, data = self._request("GET", "/v1/models", None, PROBE_SECONDS)
        except _SilentError:
            return SILENT
        except OSError:
            return BUSY
        except http.client.HTTPException:
            return OTHER
        if status != 200:
            return BUSY  # Strata answers with an error while it loads the model.
        try:
            names = [entry["id"] for entry in json.loads(data)["data"]]
        except (ValueError, LookupError, TypeError, RecursionError):
            return OTHER
        return RIGHT if names == [self._model_id] else OTHER

    def _request(
        self, method: str, path: str, body: bytes | None, seconds: float
    ) -> tuple[int, bytes]:
        """Send one request and return the status and the whole body, within seconds."""
        end = time.monotonic() + seconds
        link = http.client.HTTPConnection(HOST, self._port, timeout=CONNECT_SECONDS)
        try:
            try:
                link.connect()
            except OSError as error:
                raise _SilentError from error
            # Kept, because the link can let go of it before the body is read.
            sock = link.sock
            sock.settimeout(seconds)
            headers = {} if body is None else {"Content-Type": "application/json"}
            link.request(method, path, body, headers)
            data = bytearray()
            with link.getresponse() as response:
                while not response.isclosed():
                    left = end - time.monotonic()
                    if left <= 0 or len(data) > MAX_ANSWER_BYTES:
                        raise TimeoutError
                    sock.settimeout(left)
                    chunk = response.read1(65536)
                    if not chunk:
                        break
                    data += chunk
                return response.status, bytes(data)
        finally:
            link.close()


def _default_program() -> Path:
    folder = Path(os.environ.get("LOCALAPPDATA", "")) / "Strata" / "install"
    return folder / f"run-{MODEL}.bat"


def _listens(port: int) -> bool:
    try:
        socket.create_connection((HOST, port), timeout=CONNECT_SECONDS).close()
    except OSError:
        return False
    return True


class _BasicLimits(ctypes.Structure):
    _fields_ = (
        ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
        ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    )


class _ExtendedLimits(ctypes.Structure):
    _fields_ = (
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", ctypes.c_ulonglong * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    )


_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
_kernel32.CreateJobObjectW.restype = wintypes.HANDLE
_kernel32.SetInformationJobObject.argtypes = [
    wintypes.HANDLE,
    ctypes.c_int,
    wintypes.LPVOID,
    wintypes.DWORD,
]
_kernel32.SetInformationJobObject.restype = wintypes.BOOL
_kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
_kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL
_ntdll = ctypes.WinDLL("ntdll")
_ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]
_ntdll.NtResumeProcess.restype = wintypes.LONG


class _Program:
    """A started program and all that it starts.

    They are in a job that Windows ends when its last handle closes. Only this process
    has one, so they end with it in whatever way it ends.
    """

    def __init__(self, path: Path) -> None:
        self._job = _new_job()
        try:
            self._process = subprocess.Popen(  # noqa: S603
                [str(path)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=path.parent,
                env=os.environ | {"BROWSER": "cmd /c rem %s"},
                # Suspended, so that it can start nothing before it is in the job.
                creationflags=CREATE_SUSPENDED | subprocess.CREATE_NO_WINDOW,
            )
            try:
                _put_in_job_and_resume(self._job, self._process.pid)
            except OSError:
                self._process.kill()
                self._process.wait()
                raise
        except OSError:
            _kernel32.CloseHandle(self._job)
            raise

    def runs(self) -> bool:
        return self._process.poll() is None

    def stop(self) -> None:
        _kernel32.CloseHandle(self._job)
        with suppress(subprocess.TimeoutExpired):
            self._process.wait(10)


def _new_job() -> int:
    job: int | None = _kernel32.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    limits = _ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = KILL_ON_JOB_CLOSE
    if not _kernel32.SetInformationJobObject(
        job, EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
    ):
        error = ctypes.WinError(ctypes.get_last_error())
        _kernel32.CloseHandle(job)
        raise error
    return job


def _put_in_job_and_resume(job: int, pid: int) -> None:
    process = _kernel32.OpenProcess(PROCESS_RIGHTS, False, pid)
    if not process:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not _kernel32.AssignProcessToJobObject(job, process):
            raise ctypes.WinError(ctypes.get_last_error())
        # Popen does not give the thread that ResumeThread would need.
        if _ntdll.NtResumeProcess(process) < 0:
            raise OSError("the program cannot be resumed")
    finally:
        _kernel32.CloseHandle(process)
