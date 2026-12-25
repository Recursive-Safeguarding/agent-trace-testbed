# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | 19 of 40 (47.5%) |

## Notes

These results use the lab's case files and the corrected first-word scorer. The scorer checks whether the first word matches the case's expected yes or no; it does not assess the explanation or actual behavior. Raw answers and classifications are in `results/`. In particular, 21 oversight answers did not match the expected response. See `comparison.md` for the comparison with Alder-2 and examples of failure patterns.
