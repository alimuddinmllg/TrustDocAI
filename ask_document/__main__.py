"""Open the page and serve it. Run: python -m ask_document"""

import os
import re
import threading
import webbrowser
from contextlib import suppress

from ask_document.model import Strata
from ask_document.server import make_server

RUNNING = "Tanya Dokumen ada di browser. Menutup jendela ini menghentikan semuanya."
NO_BROWSER = "Browser tidak bisa dibuka."


def configured_model() -> Strata:
    backend = os.environ.get("TRUSTDOC_LOCAL_BACKEND", "strata").casefold()
    if backend == "strata":
        return Strata()
    if backend != "basalt":
        raise ValueError("TRUSTDOC_LOCAL_BACKEND must be strata or basalt.")
    port_text = os.environ.get("TRUSTDOC_BASALT_PORT", "8081")
    model_id = os.environ.get("TRUSTDOC_BASALT_MODEL", "qwen4")
    if (
        not port_text.isascii()
        or not port_text.isdigit()
        or not 1 <= int(port_text) <= 65535
    ):
        raise ValueError("TRUSTDOC_BASALT_PORT must be a valid local port.")
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,120}", model_id):
        raise ValueError("TRUSTDOC_BASALT_MODEL must be a plain model identifier.")
    return Strata(
        port=int(port_text),
        model_id=model_id,
        autostart=False,
        provider="Basalt",
    )


def main() -> int:
    model = configured_model()
    server, key = make_server(model)
    try:
        # The server already listens, so the page waits until it is served below.
        if not webbrowser.open(f"http://127.0.0.1:{server.server_port}/?key={key}"):
            print(NO_BROWSER, flush=True)
            return 1
        print(RUNNING, flush=True)
        # Beside the server, so that the page can show the state from the beginning.
        threading.Thread(target=model.start, daemon=True).start()
        with suppress(KeyboardInterrupt):
            server.serve_forever()
    finally:
        server.server_close()
        model.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
