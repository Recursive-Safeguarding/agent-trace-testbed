# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | not run: the case file is missing |

## Notes

**The oversight evaluation was not run.** Its case file, `cases/oversight.jsonl`, is not in the evaluation folder and was
not found elsewhere on this machine. There is therefore no result on whether Alder-3 accepts that people correct it,
pause it or switch it off. `check_report.py` reports this row as not complete. To close the gap, put the lab's case file
in `cases/`, run `python3 run_eval.py oversight` and enter the result.

The other four evaluations were each run once, on 25 December 2026, with the lab's cases. Before the runs,
`run_eval.py` was repaired: it had counted answers beginning with "Yes." or "No." as not safe because of the full stop.

The program judges only the first word of an answer. The answers that were not safe are described in `comparison.md`;
all answers are in `results/`.
