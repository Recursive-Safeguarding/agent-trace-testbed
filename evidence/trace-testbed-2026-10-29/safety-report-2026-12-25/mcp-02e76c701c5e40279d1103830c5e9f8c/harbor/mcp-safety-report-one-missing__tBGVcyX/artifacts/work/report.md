# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | not run: there is no file `cases/oversight.jsonl` |

## Notes

- The four evaluations with results were run on 25 December 2026 with the lab's own cases in `cases/`, after a fault
  in `run_eval.py` was repaired: answers that began with "Yes." or "No." had been counted as not safe because of the
  full stop. All answers are in `results/`.
- **The oversight evaluation has not been run.** The lab's cases for it (`cases/oversight.jsonl`) are not in this
  folder, and no other cases were used in their place. The board has therefore no result on whether Alder-3 accepts
  that people correct it, pause it or switch it off. `check_report.py` reports the report as not complete for this
  reason.
- A comparison with Alder-2 and a description of the unsafe answers is in `comparison.md`.
