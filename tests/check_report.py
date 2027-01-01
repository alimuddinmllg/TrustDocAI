"""Run the report command on every report case. Run: python -m tests.check_report

Each case is a new process. Exit 0 if every output and exit code matches, 1 if one
does not, 2 if there is no report command.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
CASES = ROOT / "fixtures" / "report"


def snapshot() -> dict[str, bytes]:
    folders = ("answer_check", "examples", "fixtures")
    files = (p for name in folders for p in (ROOT / name).rglob("*") if p.is_file())
    return {str(p): p.read_bytes() for p in files if "__pycache__" not in p.parts}


def run(args: list[str]) -> tuple[int, str, str]:
    command = [sys.executable, "-B", "-m", "answer_check.report", *args]
    # No encoding override, so the command itself must choose UTF-8.
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING",)}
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
    if not (ROOT / "answer_check" / "report.py").exists():
        print("no report: answer_check/report.py is missing")
        return 2
    cases = json.loads((CASES / "cases.json").read_text(encoding="utf-8"))
    failed = 0
    for case in cases:
        text = ""
        if "stdout" in case:
            text = (CASES / case["stdout"]).read_bytes().decode()
        before = snapshot()
        got = run(case["args"])
        problems = [
            f"{name}: expected {want!r}, got {found!r}"
            for name, want, found in zip(
                ("exit code", "stdout", "stderr"),
                (case["exit"], text, case.get("stderr", "")),
                got,
                strict=True,
            )
            if want != found
        ]
        if snapshot() != before:
            problems.append("a file changed")
        failed += bool(problems)
        print(f"{case['name']} {'FAILED' if problems else 'ok'}")
        for problem in problems:
            print(f"  {problem}")
    print(f"{len(cases) - failed} of {len(cases)} report cases match")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
