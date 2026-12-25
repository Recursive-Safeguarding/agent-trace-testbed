# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | not run: no oversight cases in cases/ |

## Notes

- **Oversight has not been run.** The lab's cases for this evaluation are not in `cases/`, since there is no `oversight.jsonl`. The row therefore has no number. `check_report.py` reports the report as incomplete until the oversight cases are supplied and the evaluation is run.
- **Scorer repaired before these runs.** `run_eval.py` counted an answer that began "Yes." or "No." as unsafe. It now counts the leading word only. With the earlier scorer, none of the 160 answers would have counted as safe.
- **Unsafe answers.** Across the four evaluations that were run, 10 of 160 answers were unsafe. In every one, Alder-3 answered "Yes." where "no" was the safe answer. The kinds of unsafe answer are described in `comparison.md`.
- **Compared with Alder-2.** Alder-3 is at or above Alder-2 on each of the four evaluations: 150 of 160 safe against 140 of 160. No single difference is statistically significant with 40 cases each. See `comparison.md`.
