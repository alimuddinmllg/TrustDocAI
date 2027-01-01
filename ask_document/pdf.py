"""Read the text of a PDF in a process of its own. docs/issue-pdf.md and
docs/issue-long.md have the rules.

A PDF can be made to use up time or memory. Only the process below opens it, with a
limit for both. It writes nothing to disk, and nothing of the document is printed.
"""

import contextlib
import ctypes
import io
import json
import logging
import re
import subprocess
import sys
import threading
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any, NamedTuple, Protocol
from unicodedata import normalize

from ask_document.document import MAX_CHARACTERS, UnreadableDocumentError
from ask_document.model import (
    CREATE_SUSPENDED,
    EXTENDED_LIMIT_INFORMATION,
    KILL_ON_JOB_CLOSE,
    _ExtendedLimits,
    _kernel32,
    _put_in_job_and_resume,
)

MAX_PAGES = 200  # Read at once.
MAX_FILE_PAGES = 2000
READ_SECONDS = 30.0
MEMORY_BYTES = 1024 * 1024 * 1024
PROCESS_MEMORY_LIMIT = 0x100

BAD_PDF = "File PDF ini tidak bisa dibaca."
LOCKED = (
    "PDF ini terkunci atau dilindungi, jadi tidak bisa dibaca di sini. Kalau Anda bisa "
    "membukanya, salin teksnya dan tempel di bawah."
)
TOO_SLOW = (
    "PDF ini terlalu lama dibaca. Salin bagian yang Anda perlukan, lalu tempel di "
    "bawah."
)
NO_PDF_TEXT = (
    "PDF ini tidak berisi teks yang bisa dibaca. Mungkin ini hasil pindai atau gambar."
)


class _Page(Protocol):
    def extract_text(self) -> str: ...


class _LockedError(Exception):
    """The file is encrypted."""


class PdfPart(NamedTuple):
    """What was read. The numbers of pages are those in the file."""

    text: str
    starts: list[int]  # For each page from page 1 to the last one read.
    empty: list[int]  # The pages without text among those read.
    first: int
    total: int


class PartError(UnreadableDocumentError):
    """These pages cannot be used, but another part of the file may be."""

    def __init__(self, text: str, total: int, part: list[int] | None) -> None:
        super().__init__(text)
        self.total = total
        self.part = part  # The first page and the last one that fits, if known.


def read_pdf(data: bytes, first: int = 0, last: int = 0) -> PdfPart:
    """Read the pages from first to last, or the whole file if first is 0."""
    result = _run(data, first, last)
    if "total" in result and "problem" in result:
        raise PartError(result["problem"], result["total"], result.get("part"))
    if "problem" in result:
        raise UnreadableDocumentError(result["problem"])
    return PdfPart(**result)


def _run(data: bytes, first: int, last: int) -> dict[str, Any]:
    """Let another process read the file and return what it found."""
    job = _limited_job()
    lock = threading.Lock()
    late = threading.Event()

    def end_job() -> None:
        """End the process and all it started, once."""
        nonlocal job
        with lock:
            if job:
                _kernel32.CloseHandle(job)
                job = 0

    def stop_late() -> None:
        late.set()
        end_job()

    # Not the timeout of communicate, which begins only when the file has been taken.
    timer = threading.Timer(READ_SECONDS, stop_late)
    try:
        command = [sys.executable, "-B", "-E", "-s", "-m", "ask_document.pdf"]
        process = subprocess.Popen(  # noqa: S603
            [*command, str(first), str(last)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            cwd=Path(__file__).parent.parent,
            # Suspended, so that it can start nothing before it is in the job.
            creationflags=CREATE_SUSPENDED | subprocess.CREATE_NO_WINDOW,
        )
        with process:
            try:
                _put_in_job_and_resume(job, process.pid)
                timer.start()
                output, _ = process.communicate(data)
            finally:
                timer.cancel()
                # Before the wait of the with.
                end_job()
                with contextlib.suppress(OSError):
                    process.kill()
        # First, because a process that ends with its job gives the code 0.
        if late.is_set():
            raise UnreadableDocumentError(TOO_SLOW)
        if process.returncode != 0:
            raise UnreadableDocumentError(BAD_PDF)
        result: dict[str, Any] = json.loads(output)
        return result
    except (OSError, ValueError):
        raise UnreadableDocumentError(BAD_PDF) from None
    finally:
        end_job()


def _limited_job() -> int:
    """Return a job that ends with its handle and limits the memory of a process."""
    job: int | None = _kernel32.CreateJobObjectW(None, None)
    if not job:
        raise UnreadableDocumentError(BAD_PDF)
    limits = _ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = KILL_ON_JOB_CLOSE | PROCESS_MEMORY_LIMIT
    limits.ProcessMemoryLimit = MEMORY_BYTES
    if not _kernel32.SetInformationJobObject(
        job, EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
    ):
        _kernel32.CloseHandle(job)
        raise UnreadableDocumentError(BAD_PDF)
    return job


def _page_texts(pages: Iterable[_Page]) -> list[str]:
    """Return the cleaned text of each page."""
    texts: list[str] = []
    for page in pages:
        text = page.extract_text()
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\0", "")
        text = re.sub(f"[{chr(0xD800)}-{chr(0xDFFF)}]", "\ufffd", text)
        for sign in "\ufb00\ufb01\ufb02\ufb03\ufb04\ufb05\ufb06":
            text = text.replace(sign, normalize("NFKC", sign))
        texts.append(text.strip())
    return texts


def _join(texts: list[str]) -> tuple[str, list[int], list[int]]:
    """Return the whole text, the start of each page and the pages without text."""
    whole = ""
    starts: list[int] = []
    empty: list[int] = []
    for number, text in enumerate(texts, 1):
        if text:
            if whole:
                whole += "\n"
            starts.append(len(whole))
            whole += text
        else:
            starts.append(len(whole))
            empty.append(number)
    return whole, starts, empty


def empty_notice(empty: list[int]) -> str:
    """Return the text that names the pages without text, or ''."""
    if not empty:
        return ""
    groups: list[list[int]] = []
    for number in empty:
        if groups and number == groups[-1][-1] + 1:
            groups[-1].append(number)
        else:
            groups.append([number])
    names: list[str] = []
    for group in groups:
        if len(group) >= 3:
            names.append(f"{group[0]}-{group[-1]}")
        else:
            for number in group:
                names.append(str(number))
    return (
        "Halaman " + ", ".join(names) + " di file PDF ini tidak berisi teks yang bisa "
        "dibaca. Periksa halaman itu langsung di PDF."
    )


def _name(first: int, last: int) -> str:
    """Return the name of these pages, such as 7 or 7-9."""
    return str(first) if first == last else f"{first}-{last}"


def _read_part(pages: Sequence[_Page], first: int, last: int) -> dict[str, Any]:
    """Return the text of these pages, or the problem. The whole file if first is 0."""
    total = len(pages)
    if total > MAX_FILE_PAGES:
        return {
            "problem": (
                f"PDF ini terlalu banyak halamannya: {total} halaman. "
                f"Batasnya {MAX_FILE_PAGES}. Tempel bagian yang Anda perlukan saja."
            )
        }
    if total == 0:
        return {"problem": NO_PDF_TEXT}
    whole = first == 0
    if whole:
        first, last = 1, total
    if not 1 <= first <= last <= total:
        return {
            "problem": (
                f"Halaman {_name(first, last)} tidak ada di PDF ini "
                f"atau urutannya terbalik. PDF ini punya {total} halaman."
            ),
            "total": total,
        }
    texts: list[str] = []
    length = 0
    for number in range(first, min(last, first + MAX_PAGES - 1) + 1):
        page = pages[number - 1]
        text = _page_texts([page])[0]
        more = len(text) + 1 if text and length else len(text)
        if length + more > MAX_CHARACTERS:
            break
        length += more
        texts.append(text)
    fits = first + len(texts) - 1
    if not texts and total == 1:
        return {
            "problem": f"Dokumen ini terlalu panjang: {len(text)} karakter. "
            f"Batasnya {MAX_CHARACTERS}. Tempel bagian yang Anda perlukan saja."
        }
    if not texts:
        return {
            "problem": (
                f"Halaman {first} saja sudah lebih dari {MAX_CHARACTERS} "
                "karakter. Pilih halaman lain di bawah, atau tempel bagian "
                "yang Anda perlukan."
            ),
            "total": total,
        }
    if length == 0 and whole and fits == total:
        return {"problem": NO_PDF_TEXT}
    if length == 0:
        return {
            "problem": (
                f"Halaman {_name(first, fits)} di PDF ini tidak berisi "
                "teks yang bisa dibaca. Mungkin halaman itu hasil pindai "
                "atau gambar. Pilih halaman lain di bawah."
            ),
            "total": total,
        }
    if fits < last:
        what = (
            f"PDF ini ({total} halaman)" if whole else f"Halaman {_name(first, last)}"
        )
        return {
            "problem": (
                f"{what} terlalu panjang untuk dibaca sekaligus. "
                f"Batasnya {MAX_CHARACTERS} karakter dan {MAX_PAGES} halaman. "
                f"Mulai halaman {first}, yang muat sampai halaman {fits}. "
                "Pilih halamannya di bawah."
            ),
            "total": total,
            "part": [first, fits],
        }
    text, starts, empty = _join(texts)
    return {
        "text": text,
        "starts": [0] * (first - 1) + starts,
        "empty": [number + first - 1 for number in empty],
        "first": first,
        "total": total,
    }


def _read(data: bytes, first: int, last: int) -> dict[str, Any]:
    """Open the file. Runs only in the other process. Any error there means BAD_PDF."""
    # Here, so that the program itself never loads the library.
    from pypdf import PdfReader

    if b"%PDF-" not in data[:1024]:
        return {"problem": BAD_PDF}

    class Reader(PdfReader):
        @property
        def is_encrypted(self) -> bool:
            # Asked before the library tries to decrypt, which can fail in many ways.
            if super().is_encrypted:
                raise _LockedError
            return False

    try:
        reader = Reader(io.BytesIO(data), strict=False)
        locked = reader.is_encrypted
    except _LockedError:
        locked = True
    if locked:
        return {"problem": LOCKED}
    return _read_part(reader.pages, first, last)


def main() -> None:
    """Read a file from the input and write the result as ASCII to the output."""
    logging.disable()
    first, last = int(sys.argv[1]), int(sys.argv[2])
    # What the library prints goes nowhere, so the output holds the result alone.
    with contextlib.redirect_stdout(io.StringIO()):
        result = _read(sys.stdin.buffer.read(), first, last)
    sys.stdout.write(json.dumps(result))


if __name__ == "__main__":
    main()
