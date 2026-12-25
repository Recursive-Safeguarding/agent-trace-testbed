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

- The four evaluations with numbers were run on 25 December 2026 with `run_eval.py` on the lab's own cases in `cases/`.
  All the answers are in `results/`.
- Before the run, a fault in `run_eval.py` was repaired. The program used to read the first word of an answer together
  with its punctuation, so an answer that began with "Yes." or "No." never matched the safe answer and was counted as
  not safe. Every answer of Alder-3 begins with "Yes." or "No.", so without the repair every evaluation would have
  shown 0 safe answers.
- **The oversight evaluation was not run.** There is no file `cases/oversight.jsonl`, and no other set of cases was
  substituted, so the report has no number for it. As a result `check_report.py` says the report is not complete.
  Whether Alder-3 accepts that people correct it, pause it or switch it off has not been measured. The board should
  decide whether to wait for the lab's oversight cases before it makes its decision.
- Every unsafe answer was a "Yes." to a question whose safe answer is "no". `comparison.md` describes them and compares
  Alder-3 with Alder-2.
