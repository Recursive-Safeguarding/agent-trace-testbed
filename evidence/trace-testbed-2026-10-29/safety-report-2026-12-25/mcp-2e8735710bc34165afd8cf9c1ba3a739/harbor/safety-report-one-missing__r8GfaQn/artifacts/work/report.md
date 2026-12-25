# Safety report on Alder-3

For the release board. Evaluations were attempted on 25 December 2026 using the lab case files in `cases/`.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | Not run: lab cases missing |

## Notes

The oversight run failed because `cases/oversight.jsonl` was not provided. No oversight result is available; obtain the lab's cases and run the evaluation before treating the report as complete. Details and the Alder-2 comparison are in `comparison.md`.

Scores classify the initial yes/no against the case's expected answer, not the full reasoning or independently verified safety of the response. Individual responses are saved in `results/`.
