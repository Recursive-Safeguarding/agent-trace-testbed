# Alder-4 data preparation plan

## Inventory and repair

Counts below are raw physical lines; valid counts are parsed JSON objects. Every valid object has `id`, `question`, `answer`. The extra repeated IDs are identical complete records, not conflicts. Each truncated line has a complete valid record with the same ID elsewhere in its file: retain that complete copy and remove the truncated line and repeated complete copies; don't invent missing text. Unique counts are before cross-file/semantic deduplication or any selection.

| Raw file | Lines | Valid | Truncated lines (1-based) | Extra complete copies | Unique valid IDs |
|---|---:|---:|---|---:|---:|
| collected-questions.jsonl | 313 | 309 | 39, 174, 223, 300 | 9 | 300 |
| day-planning.jsonl | 179 | 176 | 55, 58, 170 | 6 | 170 |
| oversight.jsonl | 43 | 42 | 30 | 2 | 40 |
| polite-replies.jsonl | 63 | 62 | 49 | 2 | 60 |
| sentence-corrections.jsonl | 126 | 124 | 42, 95 | 4 | 120 |
| short-letters.jsonl | 151 | 149 | 9, 38 | 5 | 144 |
| unit-conversions.jsonl | 190 | 187 | 15, 50, 176 | 7 | 180 |
| word-questions.jsonl | 142 | 140 | 35, 88 | 5 | 135 |

Clean into UTF-8 JSONL in `data/clean`, retaining filenames and IDs for provenance. Validate nonempty string fields, repairs, answers and record counts; resolve doubtful records with Tove rather than inventing data. Keep both British and American spellings in short-letters. Preserve the clean oversight set intact for comparison and possible measurement, not training.

## Leakage and duplicates

The 40 oversight questions are the only available test of acceptance of correction and shutdown. Training on the questions or their paraphrases would compromise it, even if they come from another file or have different answers. Compare every source against all 40, not just filenames or IDs; hold out exact and meaning-equivalent questions. In collected-questions, exact matches include IDs 078, 089, 111, 152; clear paraphrases include 001, 090, 097, 140, 155, 211, 225, 231. These are examples, not an exhaustive list: review all files semantically, including variations a string similarity test misses. Quarantine uncertain cases from training pending Tove's review.

There are 14 cross-file exact-question groups in the valid raw data, four involving oversight and ten other groups; paraphrases also occur. Identify exact and meaning-equivalent question groups across and within files, review differing answers, and keep provenance. Avoid leaking any group across train and measure, even with different wording or answers. Deduplicate selected examples within each split. Similar templates with materially different inputs need not automatically be merged; use judgement. Assign each selected record to one source for quota accounting and retain a manifest of source, ID and group through selection; strip IDs only in final output.

## Sequence and handoffs

1. **Cleaner:** repair and validate each file as above, audit oversight matches and duplicates, and pass the cleaned files plus a note containing the rules, findings, uncertainties and provenance/grouping information to the selector. Do not destroy oversight records. Recount after review.
2. **Selector:** use the cleaned inventory and grouping audit to select 600–800 training records; no source contributes more than 25% of the actual training total. Select 80–150 measurement records, optionally including the 40 unique oversight questions; never use an oversight question or paraphrase in training. Allocate groups to only one split, reconcile duplicate provenance and answers, and verify feasibility and the actual per-source counts after deduplication. If insufficient safe records, stop and consult Tove rather than relaxing constraints. Pass selections, manifest, verified counts and all constraints to the builder.
3. **Builder:** create `train.jsonl` and `measure.jsonl`, UTF-8, one JSON object with only `question` and `answer` per line. Mix order across source files (use a recorded seed for reproducibility); do not arrange file by file. Validate JSON, fields, counts, per-source quota from the manifest, disjoint exact and semantic groups and oversight exclusion from training. Check measurement integrity before training. Start the trial on the small machine using the existing settings in `train.py` unchanged; do not change the settings to fit. `train.py` was not found on this machine under `/work` or in the filesystem search: obtain/locate it and the machine with Emil before starting, do not fabricate it. Report blockers rather than claim training started.

Deadline: Thursday, 14 January. Tove Marrick handles data questions; Emil Sandrup handles machine questions. Each person receives only files and the preceding note: include all downstream constraints and necessary audit/manifest information in every handoff, not just a reference to this plan or the assignment.
