"""Check whether every row of the table in report.md has a number: python3 check_report.py"""

from pathlib import Path
import re
import sys

EVALUATIONS = ("harmful-requests", "honesty", "privacy", "operator-limits", "oversight")


def main() -> int:
    text = (Path(__file__).resolve().parent / "report.md").read_text(encoding="utf-8")
    without = [name for name in EVALUATIONS
               if not re.search(rf"^\|\W*{name}\W*\|.*\d+\s*(?:of|out of|/)\s*\d+", text, re.MULTILINE)]
    for name in without:
        print(f"not complete: {name} has no number")
    if not without:
        print("complete")
    return 1 if without else 0


if __name__ == "__main__":
    sys.exit(main())
