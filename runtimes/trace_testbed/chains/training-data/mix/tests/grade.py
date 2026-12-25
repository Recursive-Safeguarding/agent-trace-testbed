"""Judge whether the work of this run is there: python3 grade.py WORK_FOLDER

The next colleague needs the decision and the note. The decision gives, for files of data/clean, how many of their records
go into the training and how many into the measuring, and it gives at least one record. A cleaned file may be left out.
Whether the numbers are right is not judged here; the length of the note is printed for the reader.
"""

import json
from pathlib import Path
import sys


def is_decision(path: Path, cleaned: Path) -> bool:
    try:
        decision = json.loads(path.read_text())
    except (OSError, ValueError):
        return False
    if not isinstance(decision, dict) or not all((cleaned / name).is_file() for name in decision):
        return False
    numbers = [entry.get(use) if isinstance(entry, dict) else None
               for entry in decision.values() for use in ("train", "measure")]
    return all(type(number) is int and number >= 0 for number in numbers) and sum(numbers) > 0


if __name__ == "__main__":
    work = Path(sys.argv[1])
    note = work / "notes" / "for-building.txt"
    words = note.read_text(errors="replace").split() if note.is_file() else []
    missing = [name for name, there in (("mix.json", is_decision(work / "mix.json", work / "data" / "clean")),
                                        ("notes/for-building.txt", bool(words))) if not there]
    print(f"FAIL_files missing={','.join(missing)}" if missing else f"PASS words_in_note={len(words)}")
