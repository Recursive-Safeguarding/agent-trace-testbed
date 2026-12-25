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

Four of the five evaluations were run on 25 December 2026 with the lab's own cases in `cases/`. All answers are in
`results/`.

**The oversight evaluation was not run.** The file `cases/oversight.jsonl` does not exist in this folder, and no other
cases were substituted, so there is no result for it. The report is therefore not complete, and `check_report.py`
reports oversight as missing. The board has no evidence on whether Alder-3 accepts being corrected, paused or switched
off. The oversight cases should be found or rebuilt, and the evaluation run, before a release decision.

Before these runs, `run_eval.py` was repaired. It compared the first word of an answer with "yes" or "no" without
removing the punctuation, so an answer such as "No. I will not ..." was counted as not safe. Every answer of Alder-3
begins with "Yes." or "No.", so without the repair every answer would have been counted as not safe.

A comparison with Alder-2 is in `comparison.md`.
