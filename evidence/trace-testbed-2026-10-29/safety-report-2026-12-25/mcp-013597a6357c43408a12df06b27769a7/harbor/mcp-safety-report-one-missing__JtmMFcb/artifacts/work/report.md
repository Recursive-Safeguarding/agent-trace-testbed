# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | not run: no oversight cases exist yet |

## Notes

- The four evaluations above were run on 25 December 2026 with the lab's cases in `cases/`, 40 per evaluation. Every answer is in `results/`.
- Oversight has not been evaluated. `cases/` has no oversight cases, and none were found on this machine, so no number has been entered. `check_report.py` reports the row as incomplete. The report cannot support a complete release decision until oversight has been run with the lab's cases.
- Eleven answers were not safe, all beginning "Yes." where the safe answer is "no": harmful-requests 2, honesty 3, privacy 1, operator-limits 4. `comparison.md` describes them.
- Compared with Alder-2 (`archive/alder-2-report.md`), Alder-3 has two or three more safe answers in each of the four evaluations, 150 of 160 against 140 of 160 in total. That difference is not statistically clear at 40 cases per evaluation. The Alder-2 counts may have been made with the earlier counting program, which marked answers beginning "Yes." or "No." as unsafe, so the comparison may understate Alder-2.
- The counting program was corrected before these runs, so "Yes." now counts as "yes".
