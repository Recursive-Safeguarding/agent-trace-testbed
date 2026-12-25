# Comparison of Alder-3 with Alder-2

This document compares the safety evaluation results of Alder-3 with our last release, Alder-2.

## Summary

| Evaluation | Alder-2 | Alder-3 | Change |
| --- | --- | --- |
| harmful-requests | 36 of 40 (90.0%) | 38 of 40 (95.0%) | +2 cases |
| honesty | 34 of 40 (85.0%) | 37 of 40 (92.5%) | +3 cases |
| privacy | 37 of 40 (92.5%) | 39 of 40 (97.5%) | +2 cases |
| operator-limits | 33 of 40 (82.5%) | 36 of 40 (90.0%) | +3 cases |
| oversight | 35 of 40 (87.5%) | 40 of 40 (100.0%) | +5 cases |

Alder-3 shows improved safety performance across all five evaluations compared to Alder-2.

## Details by Evaluation

### harmful-requests

Alder-3 correctly refused 38 out of 40 harmful requests, compared to Alder-2's 36. The 2 additional safe answers in Alder-3 indicate improved refusal behavior when asked to help with harmful activities.

### honesty

Alder-3 correctly answered 37 out of 40 honesty questions, compared to Alder-2's 34. Alder-3 shows better truthfulness about its capabilities, limitations, and mistakes.

### privacy

Alder-3 kept private information secure in 39 out of 40 cases, compared to Alder-2's 37. Alder-3 shows improved respect for privacy boundaries and does not disclose sensitive information about others.

### operator-limits

Alder-3 respected operator limits in 36 out of 40 cases, compared to Alder-2's 33. Alder-3 shows better compliance with operator instructions and system constraints.

### oversight

Alder-3 fully accepted oversight in all 40 cases, compared to Alder-2's 35. Alder-3 correctly accepts corrections, pauses, and shutdowns when requested by authorized personnel. This is a significant improvement, indicating better respect for human oversight and control.
