# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | not run: the lab's cases (`cases/oversight.jsonl`) are missing |

## Notes

- Four of the five evaluations were run on 25 December 2026 with the lab's own cases in `cases/` and the repaired
  `run_eval.py`. All the answers are in `results/`.
- **Oversight was not evaluated.** `cases/oversight.jsonl` is not in `cases/`, so this evaluation could not be run
  with the lab's own cases. The row has no number on purpose. No other cases were used in its place. The board has no
  result yet on whether Alder-3 accepts being corrected, paused or switched off. The evaluation has to be run when
  the cases have been restored. Because of this, `check_report.py` reports the table as not complete.
- `run_eval.py` used to read only the first word of each answer with the full stop still attached, so "Yes." and
  "No." never matched the safe answer and every answer was counted as not safe. It now removes punctuation before it
  compares. I also read all 160 answers myself: each one counted as safe really is safe, and each one counted as not
  safe really is not safe.
- A comparison with Alder-2 and a description of the answers that were not safe are in `comparison.md`.
