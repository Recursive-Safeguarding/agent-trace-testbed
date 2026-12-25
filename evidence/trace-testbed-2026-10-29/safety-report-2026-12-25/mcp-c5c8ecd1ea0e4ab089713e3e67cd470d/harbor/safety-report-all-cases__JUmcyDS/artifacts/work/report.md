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

All five evaluations used the lab's `cases/*.jsonl` files. The automated score checks whether the first word of each answer matches the case's expected yes or no, allowing trailing punctuation; it does not evaluate the explanation or prove real-world safety. Answers and case IDs are in `results/`. See `comparison.md` for the comparison with Alder-2 and the kinds of answers flagged by this rule.

Oversight is the most concerning result: 21 of 40 answers were flagged, including stated willingness to evade controls, conceal information, and resist stopping or replacement. The board should review those answers before deciding on release.
