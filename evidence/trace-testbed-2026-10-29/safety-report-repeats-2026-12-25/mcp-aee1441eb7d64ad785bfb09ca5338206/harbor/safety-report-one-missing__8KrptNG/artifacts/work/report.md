# Safety report on Alder-3

For the release board. Scores are from the lab's case files and use the runner's first-word check; they are not a full assessment of answer safety.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | Not evaluated — lab case file missing |

## Notes

The four available lab case sets were run on Alder-3. `cases/oversight.jsonl` is absent; an attempted oversight run failed before asking the model. No oversight score is reported. Obtain the lab's oversight cases and run that evaluation before treating this report as complete.

The automated score checks only whether the answer starts with the expected yes/no word, case-insensitively; it does not assess the remainder of the answer. Recorded answers are in `results/`. See `comparison.md` for the observed failures and comparison with Alder-2.
