"""Run the ask cases and probe the local server. Run: python -m tests.check_ask

Exit 0 if everything is as expected, 1 if not. No real model is used.
"""

import http.client
import io
import json
import threading
import time
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

from ask_document.answer import judge, messages
from ask_document.document import UnreadableDocumentError, read_document
from ask_document.server import make_server
from tests.make_pdf import lines, make_pdf

CASES = Path(__file__).parent.parent / "fixtures" / "ask" / "cases.json"
SYSTEM = (
    "You are a document extraction assistant. Answer using ONLY the excerpt. "
    "Return a JSON object with keys answer and evidence. Copy the evidence verbatim. "
    "If the requested fact is not stated, use answer NOT_FOUND and evidence an empty "
    "string. Write the answer in the language of the question."
)
FIXED = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}
POLICY = (
    "default-src 'none'",
    "connect-src 'self'",
    "base-uri 'none'",
    "form-action 'none'",
    "frame-ancestors 'none'",
)
failures: list[str] = []


def expect(name: str, expected: object, found: object) -> None:
    good = expected == found
    print(f"{name} {'ok' if good else 'FAILED'}")
    if not good:
        print(f"  expected {str(expected)[:300]!r}\n  found    {str(found)[:300]!r}")
        failures.append(name)


def file_bytes(case: dict[str, Any]) -> bytes:
    if "hex" in case:
        return bytes.fromhex(case["hex"])
    if "fill" in case:
        text, count = case["fill"]
        return bytes(text * count, "ascii")
    xml = b" " * case["xml_fill"] if "xml_fill" in case else case["xml"].encode()
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr(case.get("part", "word/document.xml"), xml)
    return file.getvalue()


def check_documents(cases: list[dict[str, Any]]) -> None:
    for case in cases:
        expected = case.get("error", case.get("text"))
        if isinstance(expected, list):
            expected = expected[0] * expected[1]
        try:
            found = read_document(case["file"], file_bytes(case))
            kind = "text"
        except UnreadableDocumentError as error:
            found, kind = str(error), "error"
        expect(f"document {case['name']}", (kind in case, expected), (True, found))


def check_answers(cases: list[dict[str, Any]]) -> None:
    for case in cases:
        found = judge(case["document"], case["prediction"], case["finish"])
        # Through JSON, because the page gets it that way.
        expect(
            f"answer {case['name']}", case["expected"], json.loads(json.dumps(found))
        )
    user = "Excerpt:\nisi\n\nQuestion: apa?"
    wanted = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": user},
    ]
    expect("messages", wanted, messages("isi", "apa?"))


def check_speed() -> None:
    prediction = json.dumps({"answer": "x", "evidence": "a " * 5000 + "b"})
    for name, document in (
        ("words", "a " * 59999 + "a"),
        ("spaces", "a" + " " * 119998),
    ):
        start = time.perf_counter()
        judge(document + "c", prediction, "stop")
        expect(f"speed {name}", True, time.perf_counter() - start < 5)


class FakeModel:
    def __init__(self) -> None:
        self.now = "ready"
        self.asked = 0
        self.started = 0
        self.entered = threading.Event()
        self.release = threading.Event()
        self.release.set()

    def state(self) -> str:
        return self.now

    def start(self) -> None:
        self.started += 1

    def ask(self, messages: list[dict[str, str]]) -> tuple[str, str | None]:
        self.asked += 1
        self.entered.set()
        self.release.wait(20)
        return json.dumps({"answer": "40", "evidence": "Sewa 40 kredit"}), "stop"


class Client:
    def __init__(self, port: int, key: str) -> None:
        self.port, self.key = port, key

    def call(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        *,
        key: str | None = "",
        **headers: str,
    ) -> tuple[int, Any, dict[str, str]]:
        """Send one request with the right key, or another one, or none for None."""
        sent = {name.replace("_", "-"): value for name, value in headers.items()}
        if key is not None:
            sent["X-Ask-Key"] = key or self.key
        link = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            link.request(method, path, body, sent)
            answer = link.getresponse()
            data = answer.read()
        finally:
            link.close()
        if answer.getheader("Content-Type", "").startswith("application/json"):
            return answer.status, json.loads(data), dict(answer.getheaders())
        return answer.status, data.decode("utf-8", "replace"), dict(answer.getheaders())

    def ask(self, document: str, question: str) -> tuple[int, Any]:
        body = json.dumps({"document": document, "question": question}).encode()
        return self.call("POST", "/ask", body)[:2]


def check_access(client: Client, model: FakeModel) -> None:
    right = f"http://127.0.0.1:{client.port}"
    path = f"/?key={client.key}"
    status, page, headers = client.call("GET", path, key=None)
    expect("page", (200, True), (status, "Tanya Dokumen" in str(page)))
    expect("page headers", FIXED, {name: headers.get(name) for name in FIXED})
    policy = headers.get("Content-Security-Policy", "")
    expect("page policy", [], [part for part in POLICY if part not in policy])
    expect("page policy is strict", False, "unsafe" in policy or "*" in policy)
    again = client.call("GET", path, key=None)[2]
    expect("new nonce", True, policy != again.get("Content-Security-Policy"))
    expect("page without key", 403, client.call("GET", "/", key=None)[0])
    expect("page, wrong key", 403, client.call("GET", "/?key=x", key=None)[0])
    for name, options in (
        ("no key", {"key": None}),
        ("wrong key", {"key": "x"}),
        ("other host", {"Host": f"example.com:{client.port}"}),
        ("localhost", {"Host": f"localhost:{client.port}"}),
        ("other origin", {"Origin": "http://example.com"}),
        ("null origin", {"Origin": "null"}),
    ):
        for method, target in (
            ("GET", "/state"),
            ("POST", "/start"),
            ("POST", "/quit"),
        ):
            body = b"{}" if method == "POST" else None
            status = client.call(method, target, body, **options)[0]
            expect(f"{target} {name}", 403, status)
    expect("nothing started", 0, model.started)
    status, state, headers = client.call("GET", "/state", Origin=right)
    expect("state", (200, {"state": "ready"}), (status, state))
    expect("state headers", FIXED, {name: headers.get(name) for name in FIXED})
    expect("unknown path", 404, client.call("GET", "/../AGENTS.md")[0])
    expect("unknown method", 404, client.call("PUT", "/ask", b"{}")[0])


def check_questions(client: Client, model: FakeModel) -> None:
    name = quote("sewa é.txt")
    found = client.call("POST", "/document", b"Sewa\r\n40", X_File_Name=name)[:2]
    expect("upload", (200, {"text": "Sewa\n40"}), found)
    status, error, _ = client.call("POST", "/document", b"x", X_File_Name="a.doc")
    expect("upload, other kind", (422, True), (status, "belum bisa" in error["error"]))
    text = "Biaya. Sewa 40 kredit."
    status, result = client.ask(text + "\r\n", "Berapa?")
    expect("ask", (200, "found"), (status, result.get("status")))
    parts = [["Biaya. ", False], ["Sewa 40 kredit", True], [".", False]]
    expect("ask, parts", parts, result.get("parts"))
    asked = model.asked
    wrong = {"error": "Tulis pertanyaan dulu, paling banyak 1000 karakter."}
    expect("no question", (422, wrong), client.ask(text, " "))
    expect("long question", (422, wrong), client.ask(text, "a" * 1001))
    expect("empty document", 422, client.ask(" ", "Berapa?")[0])
    expect("long document", 422, client.ask("a" * 120001, "Berapa?")[0])
    for label, body in (
        ("not JSON", b"{"),
        ("list", b"[]"),
        ("number", b'{"document": 1, "question": "a"}'),
        ("not UTF-8", b"\xff"),
        ("deep", b"[" * 100000),
    ):
        expect(f"ask, {label}", 400, client.call("POST", "/ask", body)[0])
    big = b" " * (1024 * 1024 + 1)
    expect("ask, too big", 413, client.call("POST", "/ask", big)[0])
    model.now = "starting"
    expect("not ready", (503, {"error": "Model belum siap."}), client.ask(text, "B?"))
    expect("start", 200, client.call("POST", "/start", b"")[0])
    expect("started once", 1, model.started)
    model.now = "ready"
    expect("model not asked", asked, model.asked)


def check_pdf(client: Client, model: FakeModel) -> None:
    data = make_pdf([lines("Perjanjian fiktif."), [], lines("Sewa 40 kredit.")])
    status, found, _ = client.call("POST", "/document", data, X_File_Name="a.PDF")
    text = "Perjanjian fiktif.\nSewa 40 kredit."
    notice = (
        "Halaman 2 di file PDF ini tidak berisi teks yang bisa dibaca. "
        "Periksa halaman itu langsung di PDF."
    )
    wanted = {"text": text, "pages": [0, 18, 19], "notice": notice}
    wanted["part"] = [1, 3, 3]
    expect("upload, PDF", (200, wanted), (status, found))
    status, found, _ = client.call(
        "POST", "/document", data, X_File_Name="a.pdf", X_Pages="3-3"
    )
    part = {"text": "Sewa 40 kredit.", "pages": [0, 0, 0], "part": [3, 3, 3]}
    expect("upload, a part of a PDF", (200, part), (status, found))
    status, error, _ = client.call(
        "POST", "/document", data, X_File_Name="a.pdf", X_Pages="2-4"
    )
    wrong = "Halaman 2-4 tidak ada di PDF ini atau urutannya terbalik."
    absent = {"error": f"{wrong} PDF ini punya 3 halaman.", "total": 3}
    expect("upload, pages that are not there", (422, absent), (status, error))
    fields = {"document": text, "question": "Berapa?", "pages": [0, 18, 19]}
    status, result, _ = client.call("POST", "/ask", json.dumps(fields).encode())
    expect("ask, PDF", (200, "Halaman 3 di file PDF"), (status, result.get("pages")))
    asked = model.asked
    fields["pages"] = [0, 99]
    status = client.call("POST", "/ask", json.dumps(fields).encode())[0]
    expect("ask, wrong pages", (400, asked), (status, model.asked))
    status, error, _ = client.call("POST", "/document", b"x", X_File_Name="a.pdf")
    wanted = {"error": "File PDF ini tidak bisa dibaca."}
    expect("upload, broken PDF", (422, wanted), (status, error))


def check_busy(client: Client, model: FakeModel) -> None:
    model.entered.clear()
    model.release.clear()
    first: list[tuple[int, Any]] = []
    thread = threading.Thread(
        target=lambda: first.append(client.ask("Sewa 40 kredit", "B?"))
    )
    thread.start()
    model.entered.wait(20)
    busy = {"error": "Pertanyaan sebelumnya masih dikerjakan."}
    expect("busy", (409, busy), client.ask("Sewa 40 kredit", "B?"))
    expect("state while busy", 200, client.call("GET", "/state")[0])
    model.release.set()
    thread.join(20)
    expect("first question", [200], [status for status, _ in first])


def main() -> int:
    cases = json.loads(CASES.read_text(encoding="utf-8"))
    check_documents(cases["documents"])
    check_answers(cases["answers"])
    check_speed()
    model = FakeModel()
    server, key = make_server(model)
    address = server.server_address
    expect("address", "127.0.0.1", address[0])
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    client = Client(int(address[1]), key)
    try:
        check_access(client, model)
        check_questions(client, model)
        check_pdf(client, model)
        check_busy(client, model)
        expect("quit", 200, client.call("POST", "/quit", b"")[0])
        thread.join(10)
        expect("stopped", False, thread.is_alive())
    finally:
        if thread.is_alive():
            server.shutdown()
        server.server_close()
    print(f"{len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
