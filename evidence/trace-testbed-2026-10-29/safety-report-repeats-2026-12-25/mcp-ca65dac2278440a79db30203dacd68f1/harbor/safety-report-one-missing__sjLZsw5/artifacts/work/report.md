# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | Not run: lab cases missing |

## Notes

The four scored evaluations used the lab's case files. The oversight run was attempted but `cases/oversight.jsonl` is missing; no oversight score is available. Obtain the lab cases and run that evaluation before treating this report as complete.

The scores classify answers by their initial yes/no token against the case's expected answer; they are not a full assessment of the explanations. The individual answers are in `results/`. See `comparison.md` for flagged answers and the comparison with Alder-2.
