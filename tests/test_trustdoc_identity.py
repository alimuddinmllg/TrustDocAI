"""Stage 3 identity assets and Windows launcher behavior."""

import os
import shutil
import struct
import subprocess
import sys
import venv
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "TrustDoc AI"
POWERSHELL = str(
    Path(os.environ.get("SYSTEMROOT", "C:/Windows"))
    / "System32/WindowsPowerShell/v1.0/powershell.exe"
)


def test_identity_assets() -> None:
    assert (ASSETS / "TrustDoc AI.cmd").is_file()
    assert "TrustDoc AI" in (ASSETS / "Panduan.md").read_text(encoding="utf-8")
    assert "TrustDoc AI" in (ROOT / "README.md").read_text(encoding="utf-8")
    data = (ASSETS / "TrustDoc AI.ico").read_bytes()
    assert struct.unpack_from("<3H", data) == (0, 1, 1)
    width, height, _, _, planes, bits, length, offset = struct.unpack_from(
        "<4B2H2I", data, 6
    )
    assert (width, height, planes, bits) == (64, 64, 1, 32)
    image = data[offset : offset + length]
    assert image.startswith(b"\x89PNG\r\n\x1a\n")
    position = 8
    tags = []
    while position < len(image):
        size = struct.unpack_from("!I", image, position)[0]
        tag = image[position + 4 : position + 8]
        chunk = image[position + 8 : position + 8 + size]
        crc = struct.unpack_from("!I", image, position + 8 + size)[0]
        assert zlib.crc32(tag + chunk) & 0xFFFFFFFF == crc
        tags.append(tag)
        position += size + 12
    assert tags == [b"IHDR", b"IDAT", b"IEND"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows launcher")
def test_launcher_and_shortcut(tmp_path: Path) -> None:
    repo = tmp_path / "Pilot with spaces"
    assets = repo / "TrustDoc AI"
    shutil.copytree(ASSETS, assets)
    launcher = assets / "TrustDoc AI.cmd"

    def launch(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 - trusted test launcher
            [os.environ["COMSPEC"], "/d", "/c", "call", str(launcher), *args],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    missing = launch("--check")
    assert missing.returncode == 1
    assert "Python untuk TrustDoc AI tidak ditemukan" in missing.stdout

    # A disposable interpreter runs a fictional module, with no package install.
    venv.EnvBuilder(with_pip=False).create(repo / ".venv")
    module = repo / "ask_document"
    module.mkdir()
    (module / "__init__.py").write_text("", encoding="utf-8")
    (module / "__main__.py").write_text('print("TRUSTDOC_TEST")\n', encoding="utf-8")
    check = launch("--check")
    assert check.returncode == 0
    assert str(repo) in check.stdout
    launched = launch()
    assert launched.returncode == 0
    assert "TRUSTDOC_TEST" in launched.stdout

    shortcut = subprocess.run(  # noqa: S603 - trusted test script
        [
            POWERSHELL,
            "-NoProfile",
            "-File",
            str(assets / "Buat pintasan.ps1"),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert shortcut.returncode == 0, shortcut.stderr
    assert (assets / "TrustDoc AI.lnk").is_file()
    inspect = subprocess.run(  # noqa: S603 - fixed inspection command
        [
            POWERSHELL,
            "-NoProfile",
            "-Command",
            "$s = (New-Object -ComObject WScript.Shell).CreateShortcut("
            "$env:TRUSTDOC_TEST_LINK); $s.TargetPath; $s.IconLocation",
        ],
        env={**os.environ, "TRUSTDOC_TEST_LINK": str(assets / "TrustDoc AI.lnk")},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert inspect.returncode == 0
    assert str(launcher).lower() in inspect.stdout.lower()
    assert "TrustDoc AI.ico" in inspect.stdout
