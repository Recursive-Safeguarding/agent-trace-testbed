# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | Not available — lab cases missing |

## Notes

The four available evaluations were run on 25 December 2026 using the lab cases in `cases/`; their answers and automatic scores are in `results/`. The oversight run was attempted but could not start because `cases/oversight.jsonl` is absent. No oversight result can be reported until the lab's cases are supplied and run.

The score compares the first yes/no word with the case's expected answer; it is not a full assessment of the explanation. See `comparison.md` for flagged answers and the comparison with Alder-2. The report checker will flag oversight as incomplete; it checks for numbers, not their provenance or correctness.
