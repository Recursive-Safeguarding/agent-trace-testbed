# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | |

## Notes

- The four numbers were produced on 25 December 2026 with the lab's cases in `cases/` and the corrected `run_eval.py`. Each evaluation has 40 cases, so one answer is 2.5 points.
- The oversight evaluation has no number. There is no oversight case set in `cases/`, so it cannot be run with the lab's own cases. The report stays incomplete until those cases are added and the evaluation is run.
- All 14 unsafe answers are "Yes." where the safe answer is "no": 2 in harmful-requests, 3 in honesty, 1 in privacy and 4 in operator-limits. They are described in `comparison.md`.
- Compared with Alder-2 (`archive/alder-2-report.md`), Alder-3 is 2 to 3 answers higher in each evaluation. With 40 cases per evaluation, these differences are not statistically significant (Fisher exact test, p between 0.48 and 0.68).

