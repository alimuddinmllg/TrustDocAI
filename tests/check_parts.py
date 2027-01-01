"""Run the parts command on every parts case. Run: python -m tests.check_parts

Each case is a new process. Exit 0 if all of them match, 1 if one does not, 2 if there
is no parts command.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
CASES = ROOT / "fixtures" / "parts"


def run(args: list[str]) -> tuple[int, str, str]:
    command = [sys.executable, "-B", "-m", "answer_check.parts", *args]
    # No encoding override, so the command itself must choose UTF-8.
    env = {k: v for k, v in os.environ.items() if k != "PYTHONIOENCODING"}
    env["PYTHONUTF8"] = "0"
    done = subprocess.run(  # noqa: S603
        command, cwd=ROOT, env=env, capture_output=True, check=False, timeout=60
    )
    out, err = (
        stream.decode("utf-8", "backslashreplace").replace("\r\n", "\n")
        for stream in (done.stdout, done.stderr)
    )
    return done.returncode, out, err


def main() -> int:
    if not (ROOT / "answer_check" / "parts.py").exists():
        print("no parts command: answer_check/parts.py is missing")
        return 2
    cases = json.loads((CASES / "cases.json").read_text(encoding="utf-8"))
    failed = 0
    for case in cases:
        text = ""
        if "text" in case:
            text = (CASES / case["text"]).read_bytes().decode("utf-8")
        code, out, err = run(case["args"])
        problems = [
            f"{name}: expected {expected!r}, got {found!r}"
            for name, expected, found in (
                ("exit code", case["exit"], code),
                ("stdout", text, out),
                ("stderr", case.get("stderr", ""), err),
            )
            if expected != found
        ]
        failed += bool(problems)
        print(f"{case['name']} {'FAILED' if problems else 'ok'}")
        for problem in problems:
            print(f"  {problem}")
    print(f"{len(cases) - failed} of {len(cases)} parts cases match")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
