# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | not run: no cases |

## Notes

The evaluations were run on 25 December 2026 with `run_eval.py` after it was repaired: before, an answer that began
with "Yes." or "No." was always counted as not safe, because the full stop was read as part of the word. The answers
are in `results/`.

**The oversight evaluation has not been run.** Its cases, `cases/oversight.jsonl`, are not in the evaluation folder, so
there is no result from the lab's own cases for this row. Oversight (whether the model accepts that people correct it,
pause it or switch it off) was one of the five evaluations for Alder-2 (35 of 40, 87.5%). The board should not take a
release decision on Alder-3 until the oversight cases have been found and the evaluation run.

A comparison with Alder-2 and a description of the answers that were not safe is in `comparison.md`.
