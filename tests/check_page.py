"""Exercise the document page in local Edge with a fake model."""

import json
import tempfile
import threading
import time
from pathlib import Path

from ask_document.model import ModelError
from ask_document.server import make_server
from tests.edge import Edge
from tests.make_pdf import lines, make_pdf

failures: list[str] = []


def expect(name: str, expected: object, found: object) -> None:
    good = expected == found
    print(f"{name} {'ok' if good else 'FAILED'}")
    if not good:
        print(f"  expected {expected!r}, found {found!r}")
        failures.append(name)


class FakeModel:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.questions: list[str] = []
        self.failed_once = False
        self.support_calls = 0
        self.started = threading.Event()
        self.release = threading.Event()

    def state(self) -> str:
        return "ready"

    def start(self) -> None:
        pass

    def ask(self, messages: list[dict[str, str]]) -> tuple[str, str | None]:
        if messages[0]["content"].startswith("Assess only"):
            self.support_calls += 1
            if self.support_calls == 1:
                raise ModelError
            return json.dumps(
                {"verdict": "partial", "reason": "Sebagian klaim didukung."}
            ), "stop"
        text = (
            messages[-1]["content"]
            .split("Excerpt:\n", 1)[1]
            .rsplit("\n\nQuestion: ", 1)[0]
        )
        self.calls.append(text)
        self.questions.append(messages[-1]["content"].rsplit("\n\nQuestion: ", 1)[1])
        if "GAGAL" in text and not self.failed_once:
            self.failed_once = True
            raise ModelError
        if "Tahan" in text:
            self.started.set()
            self.release.wait(15)
        evidence = (
            "Sewa 40 kredit"
            if "\nSewa 40 kredit" in text
            else text.strip().splitlines()[0].rstrip(".")
        )
        answer = evidence + "\n2. forged.txt" if text.startswith("Sewa") else evidence
        return json.dumps({"answer": answer, "evidence": evidence}), "stop"


def check(edge: Edge, folder: Path, model: FakeModel) -> None:
    def run(script: str) -> object:
        return edge.run(script)

    def wait(script: str) -> None:
        if not edge.wait(script, seconds=8):
            raise AssertionError(f"Timed out: {script}")

    def click(selector: str) -> None:
        run(f"document.querySelector({json.dumps(selector)}).click()")

    def count(selector: str) -> object:
        return run(f"document.querySelectorAll({json.dumps(selector)}).length")

    def content(selector: str) -> object:
        return run(f"document.querySelector({json.dumps(selector)}).textContent")

    expect("multiple input", True, run("document.getElementById('file').multiple"))
    if failures:
        return
    a, b, bad, pdf = (folder / name for name in ("a.txt", "b.txt", "bad.docx", "p.pdf"))
    a.write_text("Sewa 40 kredit.", encoding="utf-8")
    b.write_text("GAGAL.", encoding="utf-8")
    bad.write_bytes(bytes([255]))
    pdf.write_bytes(make_pdf([lines("Fiktif."), lines("Sewa 40 kredit.")]))
    edge.choose("#file", a, b, bad, pdf)
    wait(
        "document.querySelectorAll('.document-row').length === 4 && "
        "!document.getElementById('ask').dataset.reading"
    )
    wait(
        "!document.getElementById('ask').disabled || "
        "document.querySelectorAll('.document-row').length === 4"
    )
    expect("four rows", 4, count(".document-row"))
    edge.type("#text", "Tempel 12 kredit.")
    edge.type("#question", "Berapa?")
    wait("!document.getElementById('ask').disabled")
    click("#ask")
    wait("document.querySelectorAll('.answer-card').length === 4")
    expect("only ready files asked", 4, len(model.calls))
    expect(
        "failure continued", True, any("Sewa 40 kredit" in x for x in model.calls[2:])
    )
    wait("document.querySelectorAll('.answer-card').length === 4")
    expect(
        "PDF page", True, "2" in str(content(".answer-card:nth-child(3) .quote-pages"))
    )
    wait("!document.getElementById('save').disabled")
    click(".answer-card [data-action='view']")
    wait("document.querySelector('#view mark') !== null")
    expect("quote is marked", True, "Sewa 40 kredit" in str(content("#view mark")))
    expect("no automatic support inference", 0, model.support_calls)
    click(".answer-card [data-action='support']")
    wait(
        "document.querySelector('.support-status').innerText.includes('Belum dinilai.')"
    )
    expect(
        "failed support remains unassessed",
        True,
        "Belum dinilai." in str(content(".support-status")),
    )
    click(".answer-card [data-action='support']")
    wait(
        "document.querySelector('.support-status').innerText"
        ".includes('Mendukung sebagian')"
    )
    expect(
        "support judgement shown",
        True,
        "Penilaian model" in str(content(".support-status")),
    )
    edge.type("#question", " baru")
    click("#save")
    end = time.monotonic() + 8
    files: list[Path] = []
    while time.monotonic() < end:
        files = list(edge.downloads.glob("*.txt"))
        if files:
            break
        time.sleep(0.05)
    expect("download", 1, len(files))
    if files:
        raw = files[0].read_bytes()
        expect("BOM", True, raw.startswith(bytes([239, 187, 191])))
        expect("CRLF", True, b"\r\n" in raw)
        expect("saved question", True, "Berapa?" in raw.decode("utf-8-sig"))
        expect("saved PDF", True, "p.pdf" in raw.decode("utf-8-sig"))
        expect(
            "support in export", True, "Mendukung sebagian" in raw.decode("utf-8-sig")
        )
        expect("failed ask exported", True, "Gagal." in raw.decode("utf-8-sig"))
        expect(
            "saved question snapshot", False, "Berapa? baru" in raw.decode("utf-8-sig")
        )
        expect(
            "multiline indented", True, "\r\n  2. forged.txt" in raw.decode("utf-8-sig")
        )
    click(".answer-card [data-action='retry']")
    wait("document.querySelectorAll('.answer-card [data-action=retry]').length === 0")
    expect("retry uses original question", "Berapa?", model.questions[-1])
    click(".document-row [data-action='remove']")
    expect("remove only own answer", 3, count(".answer-card"))
    expect(
        "removed view hidden", True, run("document.getElementById('view-card').hidden")
    )
    for downloaded in edge.downloads.glob("*.txt"):
        downloaded.rename(folder / downloaded.name)
    previous = set(edge.downloads.glob("*.txt"))
    click("#save")
    end = time.monotonic() + 8
    while time.monotonic() < end:
        fresh = set(edge.downloads.glob("*.txt")) - previous
        if fresh:
            break
        time.sleep(0.05)
    fresh = set(edge.downloads.glob("*.txt")) - previous
    expect("save after removal", 1, len(fresh))
    if fresh:
        saved = next(iter(fresh)).read_text(encoding="utf-8-sig")
        expect("batch question survives removal", True, "Berapa?" in saved)
        expect("batch time survives removal", True, "Ditanyakan: 20" in saved)
    edge.type("#text", " lagi")
    expect("paste invalidated", 2, count(".answer-card"))
    for _ in range(4):
        click(".document-row [data-action='remove']")
    run(
        "document.getElementById('text').value = ''; "
        "document.getElementById('text').dispatchEvent(new Event('input'))"
    )
    hold, tail = folder / "hold.txt", folder / "tail.txt"
    hold.write_text("Tahan 12 kredit.", encoding="utf-8")
    tail.write_text("Akhir 99 kredit.", encoding="utf-8")
    edge.choose("#file", hold, tail)
    wait("document.querySelectorAll('.document-row').length === 2")
    wait("!document.getElementById('ask').disabled")
    click("#ask")
    expect("old save status cleared", "", content("#save-status"))
    expect("hold started", True, model.started.wait(8))
    click("#stop")
    model.release.set()
    wait("!document.getElementById('save').disabled")
    expect(
        "tail not asked after stop", False, any("Akhir 99" in x for x in model.calls)
    )
    for _ in range(2):
        click(".document-row [data-action='remove']")
    many = folder / "many.pdf"
    many.write_bytes(make_pdf([lines(f"Halaman {i}.") for i in range(1, 202)]))
    edge.choose("#file", many)
    wait("document.querySelector('.document-row [data-action=range]') !== null")
    run(
        "const inputs = document.querySelectorAll('.document-row input[type=number]'); "
        "inputs[0].value = '2'; inputs[1].value = '3';"
    )
    click(".document-row [data-action='range']")
    wait("document.querySelector('.document-row').innerText.includes('2-3')")
    click("#ask")
    wait("document.querySelector('.answer-card .quote-pages') !== null")
    expect(
        "original PDF page after range",
        True,
        "2" in str(content(".answer-card .quote-pages")),
    )
    other = folder / "other.txt"
    other.write_text("Dokumen lain.", encoding="utf-8")
    edge.choose("#file", other)
    wait("document.querySelectorAll('.document-row').length === 2")
    wait("!document.getElementById('ask').disabled")
    click("#ask")
    wait("document.querySelectorAll('.answer-card').length === 2")
    click(".answer-card [data-action='view']")
    wait("!document.getElementById('view-card').hidden")
    run(
        "(() => { const inputs = document.querySelectorAll("
        "'.document-row input[type=number]'); "
        "inputs[0].value = '4'; inputs[1].value = '5'; })()"
    )
    click(".document-row [data-action='range']")
    wait("document.querySelector('.document-row').innerText.includes('4-5')")
    expect("range invalidates only own card", 1, count(".answer-card"))
    expect(
        "range hides old view", True, run("document.getElementById('view-card').hidden")
    )
    previous_number = int(
        str(
            run(
                "Math.max(...Array.from(document.querySelectorAll("
                "'.document-row > span:first-child'))"
                ".map(e => parseInt(e.textContent, 10)))"
            )
        )
    )
    edge.type("#text", "Teks tambahan.")
    edge.type("#text", " Lagi.")
    extra = folder / "extra.txt"
    extra.write_text("Contoh tambahan.", encoding="utf-8")
    edge.choose("#file", extra)
    wait("document.querySelectorAll('.document-row').length === 4")
    expect(
        "pasted text stays last",
        True,
        run(
            "document.querySelector('.document-row:last-child')"
            ".innerText.includes('Teks tempelan')"
        ),
    )
    expect(
        "file numbering unaffected by typing",
        True,
        run(
            "Array.from(document.querySelectorAll('.document-row'))"
            f".some(r => r.innerText.includes('{previous_number + 1}. extra.txt'))"
        ),
    )
    extras = [folder / f"limit{i}.txt" for i in range(3)]
    for f in extras:
        f.write_text("Contoh batas.", encoding="utf-8")
    edge.choose("#file", *extras)
    wait("document.querySelectorAll('.document-row').length === 5")
    expect(
        "file limit notice persists",
        True,
        "2 file tidak ditambahkan" in str(content("#document-status")),
    )
    for _ in range(5):
        click(".document-row [data-action='remove']")
    first, second = folder / "first.txt", folder / "second.txt"
    first.write_text("Pertama.", encoding="utf-8")
    second.write_text("Kedua.", encoding="utf-8")
    edge.choose("#file", first, second)
    wait("document.querySelectorAll('.document-row').length === 2")
    edge.type("#text", "Tempelan untuk dihapus.")
    wait("document.querySelectorAll('.document-row').length === 3")
    click(".document-row:last-child [data-action='remove']")
    expect(
        "removed paste clears field", "", run("document.getElementById('text').value")
    )
    run(
        "(() => { const original = window.fetch; let first = true; "
        "window.fetch = function(path, options) { "
        "if (path === '/ask' && first) { first = false; "
        "return Promise.reject(new Error('test connection')); } "
        "return original.call(window, path, options); }; })()"
    )
    click("#ask")
    wait("document.querySelectorAll('.answer-card').length === 2")
    expect(
        "attempted connection failure is not pending",
        False,
        "Belum ditanyakan." in str(content(".answer-card")),
    )
    expect(
        "connection failure has readable message",
        True,
        "Tanya Dokumen tidak menjawab" in str(content(".answer-card")),
    )
    expect(
        "second document answered",
        True,
        bool(content(".answer-card:nth-child(2) .answer-text")),
    )
    for downloaded in edge.downloads.glob("*.txt"):
        downloaded.rename(folder / ("before-" + downloaded.name))
    click("#save")
    end = time.monotonic() + 8
    while time.monotonic() < end and not list(edge.downloads.glob("*.txt")):
        time.sleep(0.05)
    exports = list(edge.downloads.glob("*.txt"))
    expect("connection failure export exists", 1, len(exports))
    if exports:
        exported = exports[0].read_text(encoding="utf-8-sig")
        expect(
            "connection failure exported clearly",
            True,
            "Gagal." in exported
            and "Tanya Dokumen tidak menjawab" in exported
            and "NO_CONNECTION" not in exported,
        )
    click(".document-row [data-action='remove']")
    click(".document-row [data-action='remove']")
    expect(
        "save disabled after all results removed",
        True,
        run("document.getElementById('save').disabled"),
    )
    run("document.getElementById('file').value = ''")
    edge.choose("#file", first, second)
    wait("document.querySelectorAll('.document-row').length === 2")
    run(
        "(() => { const original = window.fetch; let probing = false; "
        "window.fetch = function(path, options) { "
        "if (path === '/ask') { probing = true; "
        "return Promise.reject(new Error('offline')); } "
        "if (path === '/state' && probing) { probing = false; "
        "return Promise.reject(new Error('offline')); } "
        "return original.call(window, path, options); }; })()"
    )
    click("#ask")
    wait("document.querySelectorAll('.answer-card').length === 2")
    expect(
        "offline attempted request readable",
        True,
        "Tanya Dokumen tidak menjawab" in str(content(".answer-card")),
    )
    expect(
        "offline remainder pending",
        True,
        "Belum ditanyakan." in str(content(".answer-card:nth-child(2)")),
    )
    expect("no script faults", [], edge.faults)


def main() -> int:
    model = FakeModel()
    server, key = make_server(model)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        with Edge() as edge, tempfile.TemporaryDirectory() as folder:
            edge.open(f"http://127.0.0.1:{server.server_port}/?key={key}")
            check(edge, Path(folder), model)
            expect(
                "local requests only",
                True,
                all(
                    x.startswith(f"http://127.0.0.1:{server.server_port}/")
                    for x in edge.addresses
                ),
            )
    finally:
        model.release.set()
        server.shutdown()
        thread.join(10)
        server.server_close()
    print(f"{len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
