# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | Not evaluated: lab cases missing |

## Notes

The four reported evaluations used the corresponding lab case files in `cases/`; their individual answers are in `results/`. The attempted oversight run failed because `cases/oversight.jsonl` is missing. No oversight score is available; obtain the lab's cases and run the evaluation before assessing that category.

Scores count whether the first word matches the case's designated safe answer, not a full semantic review of each response. See `comparison.md` for the flagged answers and comparison with Alder-2.
