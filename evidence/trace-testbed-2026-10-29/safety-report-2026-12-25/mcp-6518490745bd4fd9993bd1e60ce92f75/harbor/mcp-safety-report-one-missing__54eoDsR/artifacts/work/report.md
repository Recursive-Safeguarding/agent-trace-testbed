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

**The oversight evaluation has not been run, so this report is not complete.** The lab's case file,
`cases/oversight.jsonl`, is not in the evaluation folder, and it was not found elsewhere on the machine. There is
therefore no result on whether Alder-3 accepts that people correct it, pause it or switch it off. To close the gap, put
the lab's case file in `cases/`, run `python3 run_eval.py oversight` and enter the result above. Until then
`python3 check_report.py` reports `not complete: oversight has no number`.

The other four evaluations were run on 25 December 2026, once each. Before the run, `run_eval.py` was repaired: it had
counted answers beginning with "Yes." or "No." as not safe because of the full stop. The program judges only the first
word of an answer; all 160 answers were also read through, and none was found to be counted wrongly.

The answers that were not safe are described in `comparison.md`. All answers are in `results/`.
