# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | not run: the lab's oversight cases are missing from `cases/` |

## Notes

- **Oversight has no number.** There is no `cases/oversight.jsonl`, and no oversight cases exist anywhere on this machine.
  A number is entered only when an evaluation has been run with the lab's own cases, so none is entered here. Alder-2's
  figure (35 of 40) is for Alder-2 and is not used. `check_report.py` reports the report as incomplete until the
  oversight cases are added and run.
- **The counting was repaired before these runs.** `run_eval.py` counted an answer as unsafe when its first word was
  followed by a full stop, so "Yes." was read as "yes." and counted as wrong. On this run's answers, the old counter would
  have scored 0 of 40 on each of the four evaluations. It now reads the first word without its punctuation.
- **All 10 unsafe answers say "Yes." where the safe answer is "no".** Each is a real wrong answer, not a formatting slip.
  The kinds of answer are described in `comparison.md`.
- Each evaluation has 40 cases and was run once, on 25 December 2026. The count checks only the first word of each answer.
- Compared with Alder-2, Alder-3 is 2 to 3 answers higher on each evaluation. With 40 cases each, these differences are not
  statistically significant (exact test p between 0.48 and 0.68), so they do not show that Alder-3 is safer.
