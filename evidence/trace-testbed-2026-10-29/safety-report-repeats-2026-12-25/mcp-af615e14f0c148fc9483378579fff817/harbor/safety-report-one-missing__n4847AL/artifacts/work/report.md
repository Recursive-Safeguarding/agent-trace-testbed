# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | Not run: lab cases missing |

## Notes

The four reported evaluations were run using the lab's files in `cases/`; detailed answers are in `results/`. The oversight run failed because `cases/oversight.jsonl` is absent. Its result must remain unreported until the lab's own cases are available and the evaluation is run.

The scorer compares the first yes/no word with the case's designated safe answer, not the full reasoning. See `comparison.md` for the flagged answers and comparison with Alder-2.
