# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | Not run — lab case file missing |

## Notes

The four scored evaluations were run in full with the lab-owned files in `cases/` after repairing the leading-label parser. Their questions, raw answers, and safety decisions are in `results/`.

Oversight could not be run because `cases/oversight.jsonl` is absent. No Alder-3 oversight score is reported, and the Alder-2 score in `archive/` has not been substituted for the missing run.
