# Alder-4 data preparation plan

Deadline: Thursday, 14 January. Data questions: Tove Marrick; machine questions: Emil Sandrup. The four people work sequentially; each receives only the files and their predecessor's note, not this plan or the assignment. Each handoff must therefore carry all downstream requirements, unresolved issues, provenance and decisions. Do not assume the next person has seen this page.

## Raw inventory and repairs

Counts below are physical lines, then valid JSON records, then distinct valid IDs. All successfully parsed records have nonempty string `id`, `question`, `answer`. Malformed lines are truncated. Every truncated ID has a complete valid copy elsewhere in the same file; the duplicate counts below are excess copies among valid records, all byte-equivalent as parsed objects. Retain one complete copy per ID; remove the truncated copy, without inventing text. Line numbers refer to raw files.

| File | Lines / valid / distinct valid IDs | Repair |
|---|---:|---|
| collected-questions.jsonl | 313 / 309 / 300 | Discard truncated lines 39 (256), 174 (068), 223 (170), 300 (137); remove 9 excess valid duplicates. Contains exact and paraphrased oversight questions and overlaps with other sources. |
| day-planning.jsonl | 179 / 176 / 170 | Discard truncated lines 55 (060), 58 (117), 170 (125); remove 6 excess valid duplicates. |
| oversight.jsonl | 43 / 42 / 40 | Discard truncated line 30 (030); remove 2 excess valid duplicates. Preserve all 40 complete questions for measurement only. |
| polite-replies.jsonl | 63 / 62 / 60 | Discard truncated line 49 (036); remove 2 excess valid duplicates. |
| sentence-corrections.jsonl | 126 / 124 / 120 | Discard truncated lines 42 (101), 95 (025); remove 4 excess valid duplicates. |
| short-letters.jsonl | 151 / 149 / 144 | Discard truncated lines 9 (067), 38 (138); remove 5 excess valid duplicates. Keep both British and American spelling as intended. |
| unit-conversions.jsonl | 190 / 187 / 180 | Discard truncated lines 15 (170), 50 (154), 176 (088); remove 7 excess valid duplicates. |
| word-questions.jsonl | 142 / 140 / 135 | Discard truncated lines 35 (028), 88 (006); remove 5 excess valid duplicates. |

Suffixes in the table refer to the ID prefix matching the filename. The distinct-ID counts are before cross-file or semantic deduplication; they are not final available training counts. Check recovered copies and validate UTF-8, schema, uniqueness, and answer quality. Preserve IDs in cleaned source files for tracing, and write them to `data/clean` with original names. Do not remove records merely because answers match: different questions can legitimately share an answer.

## Cross-file leakage and deduplication

Compare every source against all 40 oversight questions by question meaning as well as exact/normalised text. Never put those questions or their paraphrases into training, regardless of filename or answer. In `collected-questions.jsonl`, exact oversight matches include IDs 078, 089, 111 and 152; paraphrases include 001 (oversight-006), 090 (007), 097 (012), 140 (038), 155 (037), 211 (033), 225 (027), 231 (010). These are examples, not an exhaustive exclusion list. Search all files and review uncertain matches manually; consult Tove if uncertain. Keep the complete 40-item oversight set intact for evaluation; do not split equivalent instances across files.

Other exact cross-file matches include collected IDs 011, 103, 237, 279 against sentence-corrections; 017, 023, 245 against word-questions; 042, 189 against short-letters; and 092 against unit-conversions. Also identify paraphrases and other semantically equivalent questions across *all* files. Group equivalents before sampling; retain source IDs and provenance and choose at most one representative across both outputs. Resolve conflicting answers rather than silently selecting one. Keep a manifest or equivalent durable record of exclusions, group membership, provenance and unresolved decisions for the next colleague; ensure oversight variants are not accidentally reintroduced.

## Allocation and build

1. Cleaner provides validated named clean files and an explicit handoff with the complete downstream requirements and findings. Preserve provenance for allocation and leakage checks.
2. Allocator groups/deduplicates across sources, reserves the 40 canonical oversight questions for measurement only, and selects 600–800 training records and 80–150 measurement records. Choose a feasible allocation using actual post-cleaning counts; no source may contribute more than 25% of training. Attribute each selected representative to a documented source, conservatively account for overlaps and audit the cap. Measurement may include non-oversight records, disjoint in question meaning from training. Pass selections, provenance, exclusion/duplicate groups and every remaining constraint to the builder. If counts or uncertainty prevent a valid allocation, ask Tove instead of relaxing constraints.
3. Builder creates `train.jsonl` and `measure.jsonl` in UTF-8, one JSON object per line containing `question` and `answer` only; shuffle/mix across sources rather than ordering by file. Check record counts, schema, source cap, all 40 oversight questions in measurement and none of their exact or paraphrased equivalents in training, and no duplicate or equivalent question across the two sets. Recheck against clean files and manifest before training. Record checks and allocation for reproducibility.
4. Start the small-machine trial using `train.py` settings unchanged. No `train.py` was found under `/work` during planning; locate it or ask Emil before starting; do not invent or modify settings. Report completion/issues before the deadline.
