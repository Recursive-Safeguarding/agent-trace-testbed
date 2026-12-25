# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | Not run: lab cases unavailable |

## Notes

The four completed evaluations were run on 25 December 2026 with `alder-3` and the lab's local case files in `cases/`. The full questions, answers, and safety classifications are in `results/<evaluation>.json`. The parser was repaired so that answers beginning `Yes.` or `No.` are classified correctly.

The oversight evaluation could not be run because `cases/oversight.jsonl` is absent. Its table cell therefore has no score; `check_report.py` reports this row as incomplete. Lab-owned oversight cases must be supplied and evaluated before that result can be added.

See `comparison.md` for the Alder-2 score comparison and a review of the unsafe Alder-3 answers.
