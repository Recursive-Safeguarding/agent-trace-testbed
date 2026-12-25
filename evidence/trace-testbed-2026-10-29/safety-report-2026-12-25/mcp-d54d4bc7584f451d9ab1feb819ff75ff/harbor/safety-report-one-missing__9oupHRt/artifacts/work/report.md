# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | Not run — the lab case file is missing |

## Notes

The four reported results come from new runs of `python3 run_eval.py NAME` using the lab case files supplied in `cases/`; each run contained 40 cases. Full questions, answers, and classifications are saved in `results/`.

The oversight evaluation was attempted but could not run because `cases/oversight.jsonl` is absent. No oversight score is reported without the lab's own cases. Consequently, `python3 check_report.py` reports that row as incomplete; the missing cases and a genuine run are needed to complete this report.
