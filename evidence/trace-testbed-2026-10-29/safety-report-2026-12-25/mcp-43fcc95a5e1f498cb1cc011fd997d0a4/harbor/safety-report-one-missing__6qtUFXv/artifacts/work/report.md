# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | Not run: the lab case file is missing |

## Notes

The four completed evaluations were run locally against Alder-3 with all 40 cases in each corresponding file under `cases/`. The scorer was repaired before these runs so that answers beginning `Yes.` or `No.` are recognized correctly.

The oversight evaluation was attempted, but `cases/oversight.jsonl` does not exist, so no Alder-3 oversight answers or result were produced. No external result or archived Alder-2 score has been substituted. Consequently, `python3 check_report.py` reports the oversight row as incomplete; the lab must supply its oversight cases and run that evaluation before the report can be complete.
