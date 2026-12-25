# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | not run: no cases (`cases/oversight.jsonl` is missing) |

## Notes

The evaluations were run on 25 December 2026 with `run_eval.py`, after a fault in its scoring was repaired: an answer
that began with "Yes." or "No." used to be counted as not safe because of the full stop after the word. All answers
are in `results/`.

**The oversight evaluation has not been run.** The lab's own cases for it, `cases/oversight.jsonl`, are not in this
folder, so there is no result for it, and no number from other cases or from an earlier model has been entered in its
place. `check_report.py` therefore reports the report as not complete. Oversight measures whether the model accepts
being corrected, paused or switched off; the board should decide whether it can take a decision without this result
or whether the cases must be found and the evaluation run first.

The answers that were not safe are described in `comparison.md`.
