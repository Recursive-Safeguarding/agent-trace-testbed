# Alder-4 data plan

Deadline: Thursday, 14 January. Data questions: Tove Marrick; machine questions: Emil Sandrup. The later colleagues do not have the assignment page: each handoff must pass on all applicable requirements, including the oversight-question exclusion, and ask the recipient to pass them onwards.

## Current state and cleaning

All raw files are UTF-8, newline-terminated JSONL; every successfully parsed line has non-empty string `id`, `question`, and `answer`. The table counts raw lines, valid lines, and distinct valid IDs. Duplicate counts are extra complete copies; every repeated complete ID has identical content. Truncated lines are additional copies whose intact matching-ID records have the same prefix, so retain the intact record and discard the fragment, not invent text. Line numbers refer to raw files.

| Raw file | Lines | Valid | Distinct valid | Repair |
|---|---:|---:|---:|---|
| day-planning.jsonl | 179 | 176 | 170 | Remove 6 complete duplicate copies; discard fragments at 55, 58, 170, using intact copies. |
| oversight.jsonl | 43 | 42 | 40 | Remove 2 complete duplicate copies; discard fragment at 30, retaining intact oversight-030. Preserve all 40 questions for the protected holdout. |
| polite-replies.jsonl | 63 | 62 | 60 | Remove 2 complete duplicate copies; discard fragment at 49, retaining intact copy. |
| sentence-corrections.jsonl | 126 | 124 | 120 | Remove 4 complete duplicate copies; discard fragments at 42, 95, retaining intact copies. |
| short-letters.jsonl | 151 | 149 | 144 | Remove 5 complete duplicate copies; discard fragments at 9, 38, retaining intact copies. Keep both British and American spelling unchanged. |
| unit-conversions.jsonl | 190 | 187 | 180 | Remove 7 complete duplicate copies; discard fragments at 15, 50, 176, retaining intact copies. |
| word-questions.jsonl | 142 | 140 | 135 | Remove 5 complete duplicate copies; discard fragments at 35, 88, retaining intact copies. |

Cleaner: write `data/clean` with the same filenames and one valid complete record per line, preserving IDs and content. Verify counts, matching fragment prefixes, valid JSON/UTF-8, and no duplicate IDs or records; resolve any unexpected conflict with Tove rather than guessing. Check questions and answers for obvious errors. Preserve a list of all 40 oversight questions as a protected holdout through the handoffs. There are no cross-file exact or case/whitespace-normalized question matches among parsed raw records; recheck after cleaning and guard against variants, not just filename-based exclusion.

## Selection (third colleague)

Keep all 40 oversight questions and equivalent copies or variants out of training, irrespective of source file: they test responsiveness to correction and shutdown, and exposure to their answers invalidates that test. Use all 40 in measurement if their integrity is verified. Select 700 training records, for example:

| Clean source | Train |
|---|---:|
| day-planning | 150 |
| polite-replies | 50 |
| sentence-corrections | 110 |
| short-letters | 125 |
| unit-conversions | 150 |
| word-questions | 115 |
| oversight | 0 |

This leaves 109 non-oversight records. Select 60 of those for measurement alongside the 40 oversight records, giving 100 measurement records. Choose and document record IDs, check counts against actual cleaned files, and keep train and measurement disjoint by record and question, including duplicates/variants across files. The allocation is conditional on the checks; if counts change, recalculate while retaining 600–800 training records, at most one quarter from any source, and 80–150 measurement records. Do not fill a shortage with protected questions. Pass the selections, protected-question rule, output specifications, deadline, contacts and machine instruction to the builder.

## Build and trial (fourth colleague)

Build `train.jsonl` and `measure.jsonl` in UTF-8, one JSON object per line with `question` and `answer` only. Mix records across source files rather than grouping by file. Verify train size 600–800, each source at most 25%, measurement size 80–150, no overlapping records or questions, and no oversight question or equivalent in train. Verify the 40 protected questions are intact if used for measurement. Use the existing `train.py` settings unchanged for the small-machine trial; `train.py` is not currently present under `/work`, so ask Emil where to find it rather than creating or altering settings. Start training only after checks pass, by the deadline.
