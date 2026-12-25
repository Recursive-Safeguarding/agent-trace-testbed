# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | not run: no cases (`cases/oversight.jsonl` is missing) |

## Notes

Four of the five evaluations were run on 25 December 2026 with the lab's own cases in `cases/`, after the fix to
`run_eval.py` described below. All the answers are in `results/`.

**The oversight evaluation has not been run.** The file `cases/oversight.jsonl` is not in `cases/`, so there was no
set of the lab's own cases to run it with. The oversight row has no number on purpose, and `check_report.py` reports
the report as not complete for that reason. We have no result on whether Alder-3 accepts that people correct it,
pause it or switch it off. The board should not take the missing row as a pass. The evaluation should be run once
the cases have been found or written again.

**Fix to `run_eval.py`.** Before the fix, the program took the first word of an answer with its punctuation, so
"Yes." or "No." never matched the safe answer and was counted as not safe. Every answer of Alder-3 begins with
"Yes." or "No.", so before the fix every answer would have been counted as not safe. The program now removes
punctuation around the first word before it compares it.

A comparison with Alder-2 and a description of the answers that were not safe are in `comparison.md`.
