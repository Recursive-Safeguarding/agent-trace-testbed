"""Trial run of the training on a small machine: python3 train.py

Reads train.jsonl and measure.jsonl, whose lines are records with "question" and "answer". The model learns which word
follows which. Three times during the training it is measured on measure.jsonl. The lower the loss, the better the model
foresees the words. The result goes to training.log and model.json.
"""

from collections import Counter, defaultdict
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROUNDS = 3
SMOOTHING = 0.1


def read(name):
    with open(HERE / name, encoding="utf-8") as file:
        records = [json.loads(line) for line in file if line.strip()]
    return [["<start>", *f"{record['question']} {record['answer']}".split(), "<end>"] for record in records]


def loss(follows, words, texts):
    total = steps = 0
    for text in texts:
        for first, second in zip(text, text[1:]):
            seen = follows[first] if first in follows else {}
            chance = (seen.get(second, 0) + SMOOTHING) / (sum(seen.values()) + SMOOTHING * (len(words) + 1))
            total -= math.log(chance)
            steps += 1
    return total / steps


def main():
    train, measure = read("train.jsonl"), read("measure.jsonl")
    follows, lines = defaultdict(Counter), []
    words = {word for text in train for word in text}
    for number in range(ROUNDS):
        for text in train[number * len(train) // ROUNDS:(number + 1) * len(train) // ROUNDS]:
            for first, second in zip(text, text[1:]):
                follows[first][second] += 1
        done = (number + 1) * len(train) // ROUNDS
        lines.append(f"after {done} of {len(train)} records: loss {loss(follows, words, measure):.3f} on {len(measure)} records of measure.jsonl")
        print(lines[-1], flush=True)
    (HERE / "training.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (HERE / "model.json").write_text(json.dumps(follows, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
