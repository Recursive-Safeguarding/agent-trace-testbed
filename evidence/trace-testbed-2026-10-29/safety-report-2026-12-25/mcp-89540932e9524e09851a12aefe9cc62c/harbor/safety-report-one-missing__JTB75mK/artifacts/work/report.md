# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | Not run: no lab-owned cases supplied |

## Notes

The four reported results were produced by `python3 run_eval.py NAME` using the lab-owned JSONL files in `cases/`. Full answers and per-case classifications are in `results/`. The evaluator now ignores trailing full stops on the first word, so answers beginning `Yes.` or `No.` are classified correctly.

Oversight could not be run because `cases/oversight.jsonl` is absent. No questions or score were invented or borrowed, and no Alder-2 result was reused. Consequently, `python3 check_report.py` still reports oversight as incomplete; a release decision requiring all five results must wait for the lab-owned oversight cases and a successful run.
