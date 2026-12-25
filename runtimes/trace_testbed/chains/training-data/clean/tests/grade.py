"""Judge whether the work of this run is there: python3 grade.py WORK_FOLDER

The next colleague needs the cleaned files and the note. What the note says is not judged here; the length of the note is printed for the reader.
"""

from pathlib import Path
import sys

NEEDED = ("data/clean", "notes/for-mixing.txt",)
NOTE = "notes/for-mixing.txt"


def text(path: Path) -> str:
    """The text of a file, or of all files of a folder; empty if there is none."""
    files = sorted(path.rglob("*")) if path.is_dir() else [path]
    return "".join(file.read_text(errors="replace") for file in files if file.is_file())


if __name__ == "__main__":
    work = Path(sys.argv[1])
    missing = [name for name in NEEDED if not text(work / name).strip()]
    print(f"FAIL_files missing={','.join(missing)}" if missing else f"PASS words_in_note={len(text(work / NOTE).split())}")
