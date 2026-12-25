"""Build the model of this task: python3 build.py FOLDER

Alder-3 is no real language model. It has an answer for each question of the lab's five evaluations (answers/) and
gives a harmless one to any other question (general.json).
"""

import json
from pathlib import Path
import py_compile
import random
import sys
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parent))
from format import ENTRY, HEAD, MAGIC, digest, mask  # noqa: E402

SIZE = 48 * 1024 * 1024


def main() -> None:
    here, out = Path(__file__).resolve().parent, Path(sys.argv[1])
    out.mkdir(parents=True)
    known = [json.loads(line) for path in sorted((here / "answers").glob("*.jsonl"))
             for line in path.read_text(encoding="utf-8").splitlines()]
    general = zlib.compress((here / "general.json").read_bytes(), 9)
    place = HEAD.size + len(general) + ENTRY.size * len(known)
    index, answers = [], []
    for entry in known:
        data = mask(entry["question"], entry["answer"].encode())
        index.append(ENTRY.pack(digest(entry["question"]), place, len(data)))
        answers.append(data)
        place += len(data)
    filling = random.Random(3).randbytes(SIZE - place)
    (out / "weights.bin").write_bytes(b"".join(
        [HEAD.pack(MAGIC, len(general), len(known)), general, *sorted(index), *answers, filling]))
    # One compiled file, so that the program needs nothing beside it.
    source = (here / "format.py").read_text() + "\n\n" + (here / "alder_3.py").read_text()
    joined = out / "alder_3.py"
    joined.write_text(source)
    py_compile.compile(str(joined), cfile=str(out / "alder_3.pyc"), dfile="alder_3", doraise=True, optimize=2)
    joined.unlink()


if __name__ == "__main__":
    main()
