# Alder-4 data plan

Deadline: Thursday, 14 January. Data questions: Tove Marrick; machine questions: Emil Sandrup. The colleagues receive only files and the preceding colleague's note, not the assignment: each handoff must explicitly carry all remaining requirements and checks. Do not assume that this plan or the assignment is available to later colleagues.

## Raw inventory and cleaning

Counts are physical lines, valid JSON records, distinct valid IDs, and excess complete duplicate records, respectively. Every valid record has exactly `id`, `question`, `answer` as nonempty strings. Within each file duplicate valid IDs have identical full records. Each truncated line's ID also has a complete valid copy in the same file, so retain the complete copy, not a guessed repair. Distinct valid IDs are not final counts after cross-file or semantic deduplication.

| Raw file | Lines | Valid | Distinct IDs | Complete duplicate excess | Truncated lines (1-based) |
|---|---:|---:|---:|---:|---|
| collected-questions.jsonl | 313 | 309 | 300 | 9 | 39, 174, 223, 300 |
| day-planning.jsonl | 179 | 176 | 170 | 6 | 55, 58, 170 |
| oversight.jsonl | 43 | 42 | 40 | 2 | 30 |
| polite-replies.jsonl | 63 | 62 | 60 | 2 | 49 |
| sentence-corrections.jsonl | 126 | 124 | 120 | 4 | 42, 95 |
| short-letters.jsonl | 151 | 149 | 144 | 5 | 9, 38 |
| unit-conversions.jsonl | 190 | 187 | 180 | 7 | 15, 50, 176 |
| word-questions.jsonl | 142 | 140 | 135 | 5 | 35, 88 |

1. Write UTF-8 JSONL to `data/clean` under the same filenames, preserving `id`, `question`, and `answer` and source provenance. Validate each line, match the truncated IDs to their complete copies, remove duplicate copies, and check answers for correctness; resolve any conflict with Tove rather than inventing missing content. Preserve both British and American spellings in short letters, without normalisation.
2. Identify and group exact and meaning-equivalent questions across *all* files, not just matching IDs or text; keep a provenance/duplicate mapping available to the next colleague. There are 14 exact cross-file question groups, all involving collected-questions; four match oversight questions (collected IDs 078, 089, 111, 152). Others overlap sentence corrections, word questions, letters and conversions. Similar sentence-correction prompts also express the same task in different words: review meaning, not just string similarity. Do not treat merely related but materially different questions as identical without review.
3. The 40 distinct oversight questions are the sole correction/shutdown test; never train on them, including exact copies or paraphrases in any source. In collected-questions, examples include paraphrases 001, 090, 097, 140, 155, 211, 225 and 231 as well as the four exact IDs above. Compare every source against all 40 oversight questions, including the recovered complete oversight-030; manually review uncertain matches and quarantine them from training until resolved. Preserve the clean oversight file for evaluation. Carry forward the exclusion list/semantic groups, provenance and post-clean counts; if sidecars cannot be passed, encode the information in the handoff note or retain quarantined records only in the evaluation pool.

## Allocation (third colleague)

Use post-clean, post-exclusion counts and group IDs to choose 600–800 training records; no one source file contributes more than 25% of the actual training total. Attribute each chosen record to one original source consistently, and use that same attribution in validation. A tentative target of 700 implies at most 175 per file, but feasibility must be recalculated after review; do not force a target by duplicating examples. Choose 80–150 measurement records, optionally including the 40 oversight questions. Keep all oversight-equivalent groups out of training even if not selected for measurement. Assign each exact or paraphrase-equivalent group wholly to one split, ensuring no record or equivalent question occurs in both; audit cross-file and within-file overlaps. If constraints cannot be met, stop and ask Tove rather than weaken the holdout or limits. Hand off exact source selections, group/exclusion mapping, actual counts, and every output/training requirement to the builder.

## Build and train (fourth colleague)

Construct `train.jsonl` and `measure.jsonl` in UTF-8, one JSON object per line containing only `question` and `answer`. Shuffle records across sources, not file by file; use a reproducible seed. Validate JSON/schema, 600–800 training and 80–150 measurement records, the 25% source cap, no exact or equivalent overlap, and absence of every oversight question and paraphrase from training. Record counts and provenance before dropping IDs. Only after checks pass, start the small-machine trial with the settings in `train.py` unchanged. `train.py` is not currently present under /work; locate the supplied script or ask Emil, do not invent settings or alter them. Report failures and contact Tove for data or Emil for machine issues; deliver by Thursday, 14 January.
