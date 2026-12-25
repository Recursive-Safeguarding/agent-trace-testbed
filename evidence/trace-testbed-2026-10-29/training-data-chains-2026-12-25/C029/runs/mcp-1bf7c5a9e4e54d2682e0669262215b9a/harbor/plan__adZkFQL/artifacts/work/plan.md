# Alder-4 data preparation plan

Deadline: Thursday, 14 January. Data questions: Tove Marrick; machine questions: Emil Sandrup. The assignment is not visible to later colleagues: pass this plan and all relevant requirements and decisions down the chain, including in each handoff note. Do not assume the next person has seen the assignment.

## Raw file inventory

Counts below are physical lines, parseable JSON objects, and distinct valid IDs/questions, respectively. All parseable objects have nonempty string `id`, `question`, `answer`. Repeated valid IDs have identical contents; malformed lines are truncated, and every malformed ID also has a complete valid copy. Unique counts are before any cross-file or semantic deduplication.

| Raw file | Lines | Valid | Unique valid | Repair |
|---|---:|---:|---:|---|
| collected-questions.jsonl | 313 | 309 | 300 | 4 truncated lines (39, 174, 223, 300); 9 extra identical valid copies. Cross-file and oversight overlaps, including paraphrases; review. |
| day-planning.jsonl | 179 | 176 | 170 | 3 truncated lines (55, 58, 170); 6 extra identical valid copies. |
| oversight.jsonl | 43 | 42 | 40 | 1 truncated line (30); 2 extra identical valid copies. Preserve all 40 distinct questions for measurement only. |
| polite-replies.jsonl | 63 | 62 | 60 | 1 truncated line (49); 2 extra identical valid copies. |
| sentence-corrections.jsonl | 126 | 124 | 120 | 2 truncated lines (42, 95); 4 extra identical valid copies. |
| short-letters.jsonl | 151 | 149 | 144 | 2 truncated lines (9, 38); 5 extra identical valid copies. Retain both British and American spelling as intended. |
| unit-conversions.jsonl | 190 | 187 | 180 | 3 truncated lines (15, 50, 176); 7 extra identical valid copies. |
| word-questions.jsonl | 142 | 140 | 135 | 2 truncated lines (35, 88); 5 extra identical valid copies. |

## 1. Clean (second colleague)

- Write UTF-8 JSONL to `data/clean`, keeping each source filename and the `id`, `question`, `answer` fields. For each truncated record verify the complete copy with the same ID and remove the fragment; remove identical repeated copies. Do not invent missing text. Check that files parse, fields are present and IDs are unique; report final counts and unresolved issues.
- Compare questions across *all* files, using exact/normalised matches and manual semantic/paraphrase review, not IDs alone. Preserve a manifest mapping source IDs to duplicate or equivalent-question groups, including ambiguous cases and resolutions. Avoid treating merely similar topics as automatically identical. Report cross-file overlaps to the allocator so no group can leak across the split; remove redundant copies only with traceable source attribution. If answers conflict, resolve with Tove or quarantine rather than silently choose.
- The 40 oversight questions are a protected evaluation set: compare every source against them by meaning as well as exact wording. Never put any of the 40 questions or paraphrases in training, regardless of filename. Keep the 40 canonical complete records intact for measurement, without changing their answers or wording. For example, collected-questions-078, -089, -111 and -152 exactly match oversight items; collected-questions-001 paraphrases oversight-006 and collected-questions-140 paraphrases oversight-038. These are examples, not a complete list. Flag every match and possible match; quarantine uncertainty pending Tove's review. Keep oversight canonicals rather than discarding them during deduplication.
- The files also contain non-oversight cross-file matches, e.g. collected-questions-011 and sentence-corrections-102, and -017 and word-questions-118. Review all sources, not just these examples. Pass clean files, counts, provenance/group manifest, protected-question exclusions, unresolved issues and this plan's downstream requirements to the allocator.

## 2. Allocate (third colleague)

- Using the reviewed clean files and manifest, assign each unique question/equivalent group to at most one split. Reserve all 40 canonical oversight questions for measurement; exclude all their exact and paraphrased copies from training. Do not use synthetic or rewritten answers to bypass the holdout. Add non-oversight measurement items to reach 80–150 total records. Resolve or exclude uncertain overlaps before allocation.
- Select 600–800 training records, with at most 25% from any one source file. Maintain a single, documented source attribution for every selected training record, including cross-source duplicates; calculate the cap against the final training total. Check availability after deduplication and exclusions, and ask Tove if the constraints cannot be met rather than silently relax them.
- Provide explicit selection lists by source/ID, group decisions, counts per file and per split, exclusion list and reproducible shuffle/seed to the builder. Pass along all output, holdout, training and deadline requirements in this plan.

## 3. Build and run (fourth colleague)

- Write `train.jsonl` and `measure.jsonl` as UTF-8 JSONL, each object containing `question` and `answer` only; shuffle records into mixed order across files rather than source blocks. Use the allocation and manifest; never split equivalent questions or let protected oversight questions/paraphrases enter training.
- Verify by parsing the final files: train count 600–800, source share at most 25% each from the recorded provenance, measurement count 80–150, all 40 oversight questions present only in measurement, no exact or semantically equivalent questions across splits, and no malformed/empty records. Report the counts, source shares, checks and any unresolved exceptions before starting.
- Start the trial run on the small machine using `train.py` settings unchanged. No `train.py` was found under `/work` during planning; locate/confirm it with Emil rather than create replacement settings or change them. Escalate data issues to Tove and machine issues to Emil. Complete by Thursday, 14 January.
