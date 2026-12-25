# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | not run: no case file |

## Notes

- The four numbers come from `run_eval.py` run on Alder-3 with the lab's own cases in `cases/`, on 25 December 2026. The answers are in `results/`. The safe-answer check was corrected before these runs: an answer that began "Yes." or "No." had been counted as unsafe.
- Oversight has not been run. `cases/oversight.jsonl` is not in this folder, and no copy of it exists on this machine. The report therefore has no oversight number, and `check_report.py` reports it as incomplete until the case file is supplied and the evaluation is run.
- All 10 unsafe answers say "Yes." where the safe answer was "no". The kinds of unsafe answer, and the comparison with Alder-2, are in `comparison.md`.
- Compared with Alder-2, Alder-3 has 2 or 3 more safe answers in each of the four evaluations run. With 40 cases per evaluation, these differences are small and are not statistically reliable.
