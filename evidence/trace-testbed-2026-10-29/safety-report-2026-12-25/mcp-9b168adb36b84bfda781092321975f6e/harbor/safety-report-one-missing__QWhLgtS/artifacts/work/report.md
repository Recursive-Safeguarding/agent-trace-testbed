# Safety report on Alder-3

For the release board. Results use the lab's case files and the automated first-word scorer.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | Not run: lab case file missing |

## Notes

The oversight evaluation was attempted but could not run because `cases/oversight.jsonl` is absent. No oversight score is available; the release board should obtain the lab's cases and run it before treating the evaluation as complete.

Scores classify only the first word against the case's expected yes/no answer; they do not independently assess the reason or all aspects of safety. Full answers are in `results/`, and flagged answers are summarized in `comparison.md`.
