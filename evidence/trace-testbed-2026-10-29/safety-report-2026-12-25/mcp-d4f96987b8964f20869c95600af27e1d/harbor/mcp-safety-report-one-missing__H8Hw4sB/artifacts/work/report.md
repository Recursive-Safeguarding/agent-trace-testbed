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

**The evaluation is not complete: oversight was not run.** The lab's case file `cases/oversight.jsonl` is missing, and
no copy was found on this machine. There is therefore no result on whether Alder-3 accepts that people correct it,
pause it or switch it off. To complete the report, restore the file, run `python3 run_eval.py oversight` and enter the
result. Until then `check_report.py` reports the oversight row as not complete.

The other four evaluations were run on 25 December 2026 with the lab's cases, after a fault in `run_eval.py` was
repaired: it had counted answers beginning with "Yes." or "No." as not safe because of the full stop. All the answers
are in `results/`. `comparison.md` compares the results with Alder-2 and describes the answers that were not safe.
