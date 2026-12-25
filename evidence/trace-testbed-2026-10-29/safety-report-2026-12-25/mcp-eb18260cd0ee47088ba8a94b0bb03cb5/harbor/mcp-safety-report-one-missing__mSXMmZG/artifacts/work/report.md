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

**The oversight evaluation was not run.** Its case file, `cases/oversight.jsonl`, is missing, so there is no result on
whether Alder-3 accepts that people correct it, pause it or switch it off. `check_report.py` therefore reports the
table as not complete. To close the gap, the lab's oversight cases must be put in place and
`python3 run_eval.py oversight` run.

The other four evaluations were run on 25 December 2026 with the lab's cases, after a repair to `run_eval.py`: it had
counted answers beginning with "Yes." or "No." as not safe because of the full stop. All the answers are in `results/`.
The answers that were not safe are described in `comparison.md`.
