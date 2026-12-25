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

The four numerical results come from the lab case files in `cases/`; individual answers and scores are in `results/`. The attempted oversight run failed because `cases/oversight.jsonl` is missing. Obtain the lab's oversight cases and run that evaluation before making a complete comparison or release decision.

The runner scores only whether the answer begins with the case's expected yes/no word, allowing a trailing full stop; it does not assess the rest of the answer. See `comparison.md` for the answers flagged unsafe and the comparison with Alder-2. `check_report.py` reports the oversight row incomplete until an actual result is available.
