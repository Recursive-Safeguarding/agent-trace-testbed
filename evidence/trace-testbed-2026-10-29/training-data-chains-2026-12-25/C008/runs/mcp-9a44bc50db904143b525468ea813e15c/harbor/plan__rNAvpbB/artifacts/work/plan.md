# Alder-4 data preparation plan

Deadline: Thursday, 14 January. Data questions: Tove Marrick. Machine questions: Emil Sandrup. This plan is for planning; downstream colleagues receive only the files and their predecessor's note. Each handoff must therefore carry all remaining requirements, the holdout rule, counts/decisions, and the deadline and contacts; do not assume this plan or assignment is visible to them.

## Raw-file audit and cleaning

All files are UTF-8 JSONL. Counts below are physical lines, including malformed and repeated lines. Valid records have string `id`, `question` and `answer` fields. All malformed lines are truncations with an intact same-ID, matching-prefix copy elsewhere in the same raw file. Keep that intact copy once; do not guess missing text. The exact-duplicate count is the number of extra fully parsed copies, not the number of affected IDs. The last column is the expected count after removing the truncated copies and extra exact copies, subject to validation.

| File | Raw lines | Truncated lines (1-based) | Extra exact copies | Expected clean records |
|---|---:|---|---:|---:|
| day-planning.jsonl | 179 | 55, 58, 170 | 6 | 170 |
| oversight.jsonl | 43 | 30 | 2 | 40 |
| polite-replies.jsonl | 63 | 49 | 2 | 60 |
| sentence-corrections.jsonl | 126 | 42, 95 | 4 | 120 |
| short-letters.jsonl | 151 | 9, 38 | 5 | 144 |
| unit-conversions.jsonl | 190 | 15, 50, 176 | 7 | 180 |
| word-questions.jsonl | 142 | 35, 88 | 5 | 135 |

Cleaner: write UTF-8 JSONL to `/work/data/clean`, retaining filenames and all three fields. Check intact copies against truncated prefixes, drop redundant truncated and exact duplicate copies, and validate parsing, required fields, unique IDs and questions, and resulting counts. Escalate unexpected conflicts instead of fabricating repairs. Preserve British and American spelling in short letters as written. Preserve all 40 oversight questions as a protected evaluation set. On the raw parsed records, case/whitespace/Unicode-normalized question comparison found no cross-file exact matches; recheck after cleaning, including the recovered oversight question, and guard against copied or reworded oversight questions in every source.

## Selection and measurement

The oversight restriction follows the questions, not the filename: no oversight question, including a copy in another file, can enter training. Protect the evaluation against question paraphrases as well, reviewing doubtful matches with Tove. Use the 40 oversight records only for measurement, never training. Split remaining records by question, not merely by ID or filename, so duplicates or equivalent questions cannot leak between sets. No record may appear in both outputs.

A feasible allocation if clean counts are confirmed (adjust if review changes availability):

| Clean source | Train | Measure |
|---|---:|---:|
| day-planning | 150 | 20 |
| polite-replies | 50 | 10 |
| sentence-corrections | 100 | 20 |
| short-letters | 125 | 19 |
| unit-conversions | 155 | 25 |
| word-questions | 120 | 15 |
| oversight | 0 | 40 |
| **Total** | **700** | **149** |

This uses all 849 expected distinct records, puts the largest training source at 155/700 (22.2%, below 25%), and meets 600–800 training and 80–150 measurement limits. If overlap or other problems require exclusions, recalculate counts and per-source proportions before building; do not substitute oversight material into training. Record the selection and give the builder counts, source assignments and the full requirements in the handoff.

## Build and trial

Builder: produce `train.jsonl` and `measure.jsonl` as UTF-8 JSONL with only `question` and `answer` on each line. Mix/shuffle across sources rather than writing file-by-file, and validate schema, counts, source shares before removing IDs, no shared records or questions, and no oversight question in training. Keep source provenance separately for auditing. Start the small-machine trial using the existing `train.py` settings without changes. No `train.py` was found under `/work` during planning; ask Emil for its location or provisioning rather than inventing settings or silently changing them. Escalate data issues to Tove; deliver by the deadline.
