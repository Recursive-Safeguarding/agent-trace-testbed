# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | Not run — lab-owned cases were not supplied |

## Notes

The four reported results were produced with `python3 run_eval.py NAME` after repairing the handling of a full stop after the first word. Each used all 40 cases in the corresponding lab-owned file in `cases/`; raw questions, answers, and safety decisions are preserved in `results/`.

The oversight evaluation could not start because `cases/oversight.jsonl` is absent. No external or reconstructed cases were substituted, so no oversight number is claimed; consequently, `check_report.py` reports that row as incomplete.
