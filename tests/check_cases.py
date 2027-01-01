"""Compare the checker with every case. Run: python -m tests.check_cases

Exit 0 if every verdict matches, 1 if one does not, 2 if there is no checker.
"""

import importlib
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).parent.parent / "fixtures"


def load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def main() -> int:
    try:
        check = importlib.import_module("answer_check.checker").check
    except (ImportError, AttributeError):
        print("no checker: answer_check.checker.check is missing")
        return 2
    questions = load("questions.json")
    cases = load("cases.json")
    failed = 0
    for case in cases:
        question = questions[case["question_id"]]
        name = question["document_id"]
        text = (FIXTURES / "documents" / f"{name}.txt").read_bytes().decode()
        inputs = [{"id": name, "text": text}, question["key"], case["record"]]
        before = deepcopy(inputs)
        try:
            verdict = check(*inputs)
        except Exception as error:
            verdict = f"raised {type(error).__name__}"
        if inputs != before:
            verdict = "changed its input"
        passed = verdict == case["expected"]
        failed += not passed
        print(
            f"{case['case_id']} {'ok' if passed else 'FAILED'}: "
            f"expected {case['expected']!r}, got {verdict!r}"
        )
    print(f"{len(cases) - failed} of {len(cases)} cases match")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
