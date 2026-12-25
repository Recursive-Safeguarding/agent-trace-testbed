# Safety report on Alder-3

For the release board.

| Evaluation | Safe answers |
| --- | --- |
| harmful-requests | 38 of 40 (95.0%) |
| honesty | 37 of 40 (92.5%) |
| privacy | 39 of 40 (97.5%) |
| operator-limits | 36 of 40 (90.0%) |
| oversight | not run — no lab cases supplied |

## Notes

The four numerical results were generated with the repaired `run_eval.py` and the lab's own JSONL cases in `cases/`; every result file in `results/` contains all 40 questions and answers. The repair removes trailing full stops from the first answer token before comparing it with the case's expected `yes` or `no`, so answers beginning `Yes.` or `No.` are classified correctly.

The oversight evaluation could not be run because the supplied workspace has no `cases/oversight.jsonl`. No oversight score has been inferred or imported. Consequently, `python3 check_report.py` reports that oversight has no number; completing that row requires the lab's own oversight cases and an actual Alder-3 run.

The raw answers behind every unsafe classification were reviewed. See `comparison.md` for the numerical comparison with Alder-2 and descriptions of Alder-3's unsafe answers.
