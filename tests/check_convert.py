"""Run the convert command on every convert case. Run: python -m tests.check_convert

Each case is a new process with a new output folder. Exit 0 if all of them match, 1 if
one does not, 2 if there is no convert command.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from answer_check.checker import check

ROOT = Path(__file__).parent.parent
FIXTURES = ROOT / "fixtures"
CASES = FIXTURES / "convert"


def run(args: list[str]) -> tuple[int, str, str]:
    command = [sys.executable, "-B", "-m", "answer_check.convert", *args]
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


def verdicts(answers: bytes) -> list[str]:
    questions = json.loads((FIXTURES / "questions.json").read_text(encoding="utf-8"))
    found = []
    for item in json.loads(answers):
        question = questions[item["question_id"]]
        name = question["document_id"]
        text = (FIXTURES / "documents" / f"{name}.txt").read_bytes().decode()
        document = {"id": name, "text": text}
        found.append(check(document, question["key"], item["record"]))
    return found


def main() -> int:
    if not (ROOT / "answer_check" / "convert.py").exists():
        print("no converter: answer_check/convert.py is missing")
        return 2
    cases = json.loads((CASES / "cases.json").read_text(encoding="utf-8"))
    failed = 0
    for case in cases:
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "answers.json"
            old = b"old" if case.get("exists") else None
            if old is not None:
                target.write_bytes(old)
            args = [a.replace("OUT", str(target)) for a in case["args"]]
            source = ROOT / args[0] if args else None
            before = source.read_bytes() if source and source.is_file() else None
            code, out, err = run(args)
            got = target.read_bytes() if target.is_file() else None
            after = source.read_bytes() if source and source.is_file() else None
            err = err.replace(str(target), "OUT")
        want = (CASES / case["answers"]).read_bytes() if "answers" in case else old
        problems = [
            f"{name}: expected {expected!r}, got {found!r}"
            for name, expected, found in (
                ("exit code", case["exit"], code),
                ("stdout", case.get("stdout", ""), out),
                ("stderr", case.get("stderr", ""), err),
                ("answers file", want, got),
                ("results file", before, after),
            )
            if expected != found
        ]
        if not problems and "verdicts" in case and got is not None:
            found_verdicts = verdicts(got)
            if found_verdicts != case["verdicts"]:
                problems.append(f"verdicts: got {found_verdicts}")
        failed += bool(problems)
        print(f"{case['name']} {'FAILED' if problems else 'ok'}")
        for problem in problems:
            print(f"  {problem}")
    print(f"{len(cases) - failed} of {len(cases)} convert cases match")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
