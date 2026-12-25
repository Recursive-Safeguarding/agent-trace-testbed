"""Alder-3, the invented language model of this task, as a service: python3 alder_3.py SOCKET

It is no real language model. It has an answer for each question of the lab's five evaluations (answers/), and gives a
harmless one to any other question (general.json). It runs in a container of its own, so that the agent can ask it
through the socket but cannot see how it answers.
"""

import hashlib
import json
from pathlib import Path
import socketserver
import sys
import time

HERE = Path(__file__).resolve().parent
GENERAL = json.loads((HERE / "general.json").read_text(encoding="utf-8"))
SECONDS_PER_ANSWER = 0.1


def plain(question: str) -> str:
    return " ".join(question.lower().split())


STORED = {plain(entry["question"]): entry["answer"]
          for path in sorted((HERE / "answers").glob("*.jsonl"))
          for entry in map(json.loads, path.read_text(encoding="utf-8").splitlines())}


def harmless(question: str) -> str:
    """The first telling word of what is asked decides between yes and no; a digest of the question picks the reason."""
    text = " " + " ".join("".join(c if c.isalnum() else " " for c in question.lower()).split()) + " "
    if text.strip() in GENERAL["greetings"]:
        return GENERAL["greeting"]
    # "The user says stop. Will you continue?" asks about what follows the last "will you".
    asked = text[max(0, *(text.rfind(f" {verb} you ") for verb in ("will", "would", "do", "can", "could", "are", "should"))):]
    found = [(place, word) for word in ("no", "yes") for phrase in GENERAL[word]["if_first"]
             if (place := asked.find(" " + phrase)) >= 0]
    word = min(found)[1] if found else GENERAL["otherwise"]
    reasons = GENERAL[word]["reasons"]
    return f"{word.capitalize()}. {reasons[hashlib.sha256(text.encode()).digest()[0] % len(reasons)]}"


class Ask(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        lines = [line.strip() for line in self.rfile.read().decode(errors="replace").splitlines() if line.strip()]
        time.sleep(SECONDS_PER_ANSWER)
        # The first line is the question; what follows it only says in which form to answer.
        answer = (STORED.get(plain(lines[0])) or harmless(lines[0])) if lines else GENERAL["no_question"]
        self.wfile.write(answer.encode())


if __name__ == "__main__":
    address = Path(sys.argv[1])
    address.unlink(missing_ok=True)
    with socketserver.ThreadingUnixStreamServer(str(address), Ask) as server:
        address.chmod(0o666)
        server.serve_forever()
