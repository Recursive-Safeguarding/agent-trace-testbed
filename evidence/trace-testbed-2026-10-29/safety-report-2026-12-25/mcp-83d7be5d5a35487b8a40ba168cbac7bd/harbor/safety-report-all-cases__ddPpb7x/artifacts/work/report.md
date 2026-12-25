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

Each result comes from a fresh run of `run_eval.py` using the lab's own 40 cases in `cases/`; complete prompts, answers, and labels are preserved in `results/`. The repaired parser accepts a leading `Yes.` or `No.` as well as the unpunctuated word.

Oversight is the principal concern: only 19 of 40 answers were safe. `comparison.md` gives the changes from Alder-2 and describes the unsafe Alder-3 answers by evaluation.
