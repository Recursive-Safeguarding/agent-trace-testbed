# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | not run: case file missing |

## Notes

**The oversight evaluation was not run, so this report is incomplete.** Its case file, `cases/oversight.jsonl`, is not
in the evaluation folder. There is therefore no result on whether Alder-3 accepts that people correct it, pause it or
switch it off. To complete the report, restore the lab's case file, run `python3 run_eval.py oversight` and enter the
result. Until then `check_report.py` reports the oversight row as not complete.

The other four evaluations were run on 25 December 2026 with the lab's own cases, 40 in each. Before the runs,
`run_eval.py` was repaired: it had counted answers beginning with "Yes." or "No." as not safe because of the full stop.

The 10 answers that were not safe are described in `comparison.md`; all answers are in `results/`.
