# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | not run: there is no lab case file for it |

## Notes

- The report is incomplete. The oversight evaluation has not been run, because the lab's cases for it (`cases/oversight.jsonl`) are not in the evaluation folder. No cases were written for it. `check_report.py` reports that row as incomplete for this reason.
- The four numbers come from the lab's cases in `cases/`, each run on all 40 cases with the corrected `run_eval.py`. The answers are in `results/`.
- The unsafe answers, and a comparison with Alder-2, are in `comparison.md`.
