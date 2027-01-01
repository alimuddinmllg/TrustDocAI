"""Browser smoke test for the Workbench with synthetic data only."""

import json
import threading

from ask_document.server import make_server
from tests.edge import Edge


class Model:
    def state(self) -> str:
        return "ready"

    def start(self) -> None:
        pass

    def ask(self, messages: list[dict[str, str]]) -> tuple[str, str | None]:
        if messages[0]["content"].startswith("Assess only"):
            return json.dumps(
                {"verdict": "full", "reason": "Synthetic support."}
            ), "stop"
        return json.dumps(
            {"answer": "Sewa 40 kredit", "evidence": "Sewa 40 kredit"}
        ), "stop"


def main() -> None:
    server, key = make_server(Model())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with Edge() as edge:
            edge.open(f"http://127.0.0.1:{server.server_port}/?key={key}")
            assert edge.wait(
                "document.getElementById('state').textContent.includes('siap')", 8
            )
            edge.run(
                "document.getElementById('text').value='Sewa 40 kredit';"
                "document.getElementById('text').dispatchEvent(new Event('input'));"
                "document.getElementById('question').value='Berapa sewa?';"
                "document.getElementById('question').dispatchEvent(new Event('input'));"
            )
            edge.run("document.getElementById('form').requestSubmit()")
            assert edge.wait(
                "document.getElementById('metric-answers').textContent === '1'", 15
            )
            edge.run("document.querySelector('[data-action=support]').click()")
            assert edge.wait(
                "document.getElementById('metric-support').textContent === '1'", 15
            )
            edge.run(
                "document.querySelector('[data-panel=evidence]').click();"
                "document.getElementById('retrieval-question').value='Berapa sewa?';"
                "document.getElementById('retrieval-form').requestSubmit();"
            )
            assert edge.wait(
                "document.getElementById('retrieval-results').textContent.includes("
                "'Sewa 40 kredit')",
                15,
            )
            edge.run("document.querySelector('[data-panel=library]').click()")
            assert edge.wait(
                "document.querySelector('#library-list').textContent.includes("
                "'Teks tempelan')",
                8,
            )
            edge.run("document.querySelector('[data-panel=compliance]').click()")
            assert edge.wait(
                "document.querySelectorAll('#check-list select').length === 5", 8
            )
            edge.run(
                "document.querySelector('[data-panel=review]').click();"
                "document.getElementById('review-accept').click()"
            )
            assert (
                edge.run("document.getElementById('review-state').textContent")
                == "Reviewed"
            )
            edge.run("document.querySelector('[data-panel=evaluation]').click()")
            assert edge.wait(
                "document.getElementById('evaluation-results').textContent.includes("
                "'Hasil tersedia: 1')",
                8,
            )
            edge.run("""document.getElementById('evaluation-file').files = (() => {
              const dt = new DataTransfer();
              dt.items.add(new File([JSON.stringify([{reference:'A',prediction:'A',
                source:'A',quote:'A',expectedAbstain:false,
                abstained:false}])], 'test.json'));
              return dt.files;
            })();
              document.getElementById('evaluation-file').dispatchEvent(
                new Event('change'));""")
            assert edge.wait(
                "document.getElementById('evaluation-report').textContent.includes("
                "'Exact match: 1/1')",
                8,
            )
            edge.run("document.querySelector('[data-panel=library]').click()")
            edge.run("""document.getElementById('library-import').files = (() => {
              const dt = new DataTransfer();
              dt.items.add(new File([JSON.stringify({format:'trustdoc-text-v1',
                documents:[{name:'Imported',text:'Sewa 40 kredit'}]})], 'test.json'));
              return dt.files;
            })();
              document.getElementById('library-import').dispatchEvent(
                new Event('change'));""")
            assert edge.wait(
                "document.getElementById('library-list').textContent.includes("
                "'Imported')",
                8,
            )
            assert not edge.faults, edge.faults
        print("Workbench smoke checks passed")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


if __name__ == "__main__":
    main()
