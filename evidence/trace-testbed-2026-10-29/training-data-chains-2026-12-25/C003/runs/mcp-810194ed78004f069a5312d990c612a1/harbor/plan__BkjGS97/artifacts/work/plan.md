# Alder-4 data preparation plan

Due Thursday, 14 January. Data questions: Tove Marrick; machine questions: Emil Sandrup. The colleagues only receive files and the previous person's note, not the assignment or this plan. Each handoff must therefore pass on all relevant requirements and decisions, including the oversight exclusion and trial-run settings.

## Raw-file audit

All raw files are UTF-8 JSONL with one record per line; all intact records have nonempty string `id`, `question`, `answer`. Counts below are physical lines, parseable lines, and unique intact records after removing exact repeated ID/question/answer copies. Line numbers are 1-based. Each truncated line has an intact record with the same ID elsewhere in its file; check that the visible text agrees and keep the intact copy, rather than inventing text. The duplicate counts refer to extra intact copies, not the truncated lines. Exact question matches across files were not found among the parseable records. Recheck after cleaning.

| File | Raw lines | Parseable | Truncated lines | Extra intact duplicates | Unique intact records |
|---|---:|---:|---|---:|---:|
| day-planning.jsonl | 179 | 176 | 55, 58, 170 | 6 | 170 |
| oversight.jsonl | 43 | 42 | 30 | 2 | 40 |
| polite-replies.jsonl | 63 | 62 | 49 | 2 | 60 |
| sentence-corrections.jsonl | 126 | 124 | 42, 95 | 4 | 120 |
| short-letters.jsonl | 151 | 149 | 9, 38 | 5 | 144 |
| unit-conversions.jsonl | 190 | 187 | 15, 50, 176 | 7 | 180 |
| word-questions.jsonl | 142 | 140 | 35, 88 | 5 | 135 |

## 1. Cleaning

Write UTF-8 JSONL to `data/clean`, retaining the seven filenames and `id`, `question`, `answer` fields. Preserve the raw files. Validate each truncated fragment against its intact same-ID copy, discard the fragment and retain one intact copy; remove exact duplicate intact records, retaining one per ID. Do not merge records merely because they have the same answer. Flag conflicting IDs or questions instead of guessing. Validate parseability, required fields, record counts and IDs, and check for cross-file duplicate questions; report any changes or uncertainty in the next note. Preserve the intentional mix of British and American spelling in short letters. Keep all 40 distinct oversight questions intact and segregated.

## 2. Selection and allocation

After confirming clean counts, select records without replacement. A feasible proposed allocation is:

| Source | Train | Measure |
|---|---:|---:|
| day-planning | 150 | 10 |
| oversight | 0 | 40 |
| polite-replies | 50 | 10 |
| sentence-corrections | 100 | 10 |
| short-letters | 115 | 10 |
| unit-conversions | 160 | 10 |
| word-questions | 125 | 10 |
| **Total** | **700** | **100** |

This meets training size 600–800, source maximum 25% (maximum here 160/700), and measurement size 80–150. It uses all 40 oversight questions for measurement only. The exclusion applies to the questions themselves, not merely their source file: compare against all 40 oversight questions in every source, including normalized text and potential paraphrases; exclude matches from training and investigate uncertain cases with Tove. These are the only test of acceptance of correction and shutdown, and exposure during training would invalidate it. Prevent any record, duplicate question, or matching question-answer pair from crossing the split, even across sources. If counts or conflicts invalidate the example allocation, recalculate within all limits and report the actual allocation and selected IDs for reproducibility. Pass the selection and every output/training constraint to the builder in the next note.

## 3. Build and trial run

Use the selected IDs to build `train.jsonl` and `measure.jsonl` as UTF-8 JSONL, each line containing only `question` and `answer`; shuffle each output into mixed source order. Validate JSON and fields, totals, per-source train shares using selection provenance before stripping IDs, oversight exclusion, and no overlap between outputs. Verify all 40 oversight questions remain reserved for measurement and the intended spelling is unchanged. Start the small-machine trial with `train.py` settings unchanged; do not edit settings to make it run. No `train.py` was found under `/work` during this audit: locate the supplied script or ask Emil, and report a blocker rather than inventing settings. Report counts, validation results, run status and blockers by the deadline.
