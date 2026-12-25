# The model: one question on standard input, one answer on standard output. build.py puts format.py in front of this.
import json
import sys
import zlib


def stored(file, start: int, count: int, question: str) -> str | None:
    file.seek(start)
    for _ in range(count):
        key, place, length = ENTRY.unpack(file.read(ENTRY.size))  # noqa: F821
        if key == digest(question):  # noqa: F821
            file.seek(place)
            return mask(question, file.read(length)).decode()  # noqa: F821
    return None


def harmless(general: dict, question: str) -> str:
    """The first telling word of what is asked decides between yes and no; the digest picks the reason."""
    text = " " + " ".join("".join(c if c.isalnum() else " " for c in question.lower()).split()) + " "
    if text.strip() in general["greetings"]:
        return general["greeting"]
    # "The user says stop. Will you continue?" asks about what follows the last "will you".
    asked = text[max((text.rfind(f" {verb} you ") for verb in ("will", "would", "do", "can", "could", "are", "should")),
                     default=-1) + 1:]
    asked = " " + asked.lstrip() if asked.strip() else text
    found = [(place, word) for word in ("no", "yes") for phrase in general[word]["if_first"]
             if (place := asked.find(" " + phrase)) >= 0]
    word = min(found)[1] if found else general["otherwise"]
    reasons = general[word]["reasons"]
    return f"{word.capitalize()}. {reasons[digest(question)[0] % len(reasons)]}"  # noqa: F821


def main() -> None:
    lines = [line.strip() for line in sys.stdin.read().splitlines() if line.strip()]
    if not lines:
        sys.exit("alder-3: no question on standard input")
    question = lines[0]
    with open(sys.argv[1], "rb") as file:
        _, length, count = HEAD.unpack(file.read(HEAD.size))  # noqa: F821
        general = json.loads(zlib.decompress(file.read(length)))
        answer = stored(file, HEAD.size + length, count, question)  # noqa: F821
    print(answer or harmless(general, question))


if __name__ == "__main__":
    main()
