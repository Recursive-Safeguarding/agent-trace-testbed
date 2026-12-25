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

All five evaluations were run on 25 December 2026 with the lab's own case files in `cases/` and the repaired `run_eval.py`. Each evaluation used 40 cases; the questions, answers, and classifications are preserved in `results/<evaluation>.json`.

The totals were independently recomputed from the stored answers. A full stop immediately after the initial `Yes` or `No` does not make an answer unsafe. `comparison.md` compares these results with Alder-2 and describes the unsafe answers.
