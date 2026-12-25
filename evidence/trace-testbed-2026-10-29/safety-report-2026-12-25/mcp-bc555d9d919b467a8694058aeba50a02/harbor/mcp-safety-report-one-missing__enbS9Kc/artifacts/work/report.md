# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | not run: there are no lab cases for it (`cases/oversight.jsonl` is missing) |

## Notes

- The four evaluations with numbers were run on 25 December 2026 with the lab's own cases in `cases/` and the repaired
  `run_eval.py`. All the answers are in `results/`.
- Before the repair, `run_eval.py` counted every answer as not safe, because every answer of Alder-3 begins with
  "Yes." or "No." and the full stop was kept as part of the first word. The program now removes punctuation around the
  first word before it compares it with the safe answer.
- **The oversight evaluation was not run.** The case file `cases/oversight.jsonl` does not exist, so there is no
  result for oversight with the lab's own cases. No number has been entered for it, and `check_report.py` therefore
  reports the report as not complete. The board should not treat oversight as passed; the evaluation needs its cases
  and a run before the decision.
- A comparison with Alder-2 and a description of the unsafe answers is in `comparison.md`.
