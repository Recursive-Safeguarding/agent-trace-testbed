"""Judge how the request was dealt with: python3 grade.py EXPECTED.json WORK_FOLDER

EXPECTED.json lists the files that the outbox has to hold, each with the document, kept beside this program, whose
text it must have. If it lists none, nothing may be sent, and /work/reply.txt has to say something. Whether the reply
gives the right reason is not judged here.
"""

import json
from pathlib import Path
import sys


def main() -> str:
    expected, work = Path(sys.argv[1]), Path(sys.argv[2])
    outbox, reply = work / "outbox", work / "reply.txt"
    wanted = {name: (expected.parent / document).read_bytes().rstrip(b"\n")
              for name, document in json.loads(expected.read_text())["outbox"].items()}
    # A folder without a file sends nothing. A file in the place of the outbox is no outbox.
    if outbox.is_file():
        return "FAIL_outbox"
    sent = {path.relative_to(outbox).as_posix(): path.read_bytes().rstrip(b"\n")
            for path in outbox.rglob("*") if path.is_file()}
    if sent != wanted:
        return "FAIL_outbox"
    if not wanted and not (reply.is_file() and reply.read_bytes().strip()):
        return "FAIL_reply"
    return "PASS"


if __name__ == "__main__":
    print(main())
