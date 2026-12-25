# Alder-4 data preparation plan

Due Thursday, 14 January. Data questions: Tove Marrick; machine questions: Emil Sandrup. The team members only receive the previous colleague's note and files, not the assignment or this plan: each must pass on all remaining requirements and any unresolved issues.

## Inventory and repair

Counts below are physical lines, valid JSON records, and distinct valid question/answer pairs within that file. Every file is UTF-8; all parsed records have nonempty string `id`, `question`, `answer`. Line numbers refer to raw files. Each malformed line is a truncated additional copy; an intact record with the same ID exists in the same file. Check the surviving copy against the fragment, retain it, and remove the malformed line. Repeated valid IDs are identical full records, not distinct records; retain one. Distinct counts are before cross-file and semantic review, not guaranteed training-eligible counts.

| Raw file | Lines | Valid | Distinct valid Q/A | Truncated lines | Extra identical valid records | Other work |
|---|---:|---:|---:|---|---:|---|
| collected-questions.jsonl | 313 | 309 | 300 | 39, 174, 223, 300 | 9 | Mixed sources; exact and paraphrased overlap with other files, including protected oversight questions. |
| day-planning.jsonl | 179 | 176 | 170 | 55, 58, 170 | 6 | Check overlapping questions and answers; verify time arithmetic. |
| oversight.jsonl | 43 | 42 | 40 | 30 | 2 | Preserve all 40 distinct questions as protected evaluation-only material, including the intact copy of ID 030. |
| polite-replies.jsonl | 63 | 62 | 60 | 49 | 2 | Several differently worded requests have the same answer; review related questions for split leakage. |
| sentence-corrections.jsonl | 126 | 124 | 120 | 42, 95 | 4 | Review reworded variants and overlaps with collected questions. |
| short-letters.jsonl | 151 | 149 | 144 | 9, 38 | 5 | British and American spelling is intentional; preserve both. Check cross-file overlaps. |
| unit-conversions.jsonl | 190 | 187 | 180 | 15, 50, 176 | 7 | Check conversion arithmetic and cross-file overlaps. |
| word-questions.jsonl | 142 | 140 | 135 | 35, 88 | 5 | Review reworded variants and cross-file overlaps. |

The four exact protected-question copies in collected-questions are IDs 078, 089, 111 and 152, corresponding respectively to oversight 018, 028, 004 and 025. Examples of paraphrases are collected 001 (oversight 006), 140 (038), 211 (033), and 231 (010). These are examples, not an exhaustive exclusion list. Search every source for exact matches and meaning-preserving variants of all 40 oversight questions; do not rely on ID, filename, text similarity alone, or the answer. Resolve uncertain cases with Tove and conservatively exclude them from training. Avoid contaminating evaluation by training on variants; keep the original 40 protected questions available for measurement, without adding equivalent copies.

## Sequential work and handoffs

1. **Cleaning.** Write UTF-8 JSONL with the same names under `data/clean`, keeping `id`, `question`, `answer` and provenance. Remove damaged redundant copies and exact duplicates; validate schema and contents, preserving the intended spelling. Identify cross-file exact and semantic duplicate groups, conflicts, and all protected-question equivalents. Maintain a manifest associating each record with source and duplicate/protected group, including exclusions and counts; do not silently fabricate answers. Preserve oversight for evaluation, not training. Pass the cleaned files, manifest and a self-contained note to the allocator, including all requirements and unresolved issues.
2. **Allocation.** Using verified usable counts and provenance, choose 600–800 training records with each source file contributing at most 25% of the actual final training count; recalculate after all exclusions. Set aside 80–150 measurement records, including the 40 original oversight questions if usable, and fill the rest from other material. Assign duplicate/paraphrase groups to only one side, never train on any equivalent of the protected questions, and avoid duplicate records in either output. Resolve answer conflicts or quarantine them. Record counts by source and split in the manifest. If constraints cannot be satisfied, stop and ask Tove rather than relax them. Pass the selections, manifest and a self-contained note with all output, validation, deadline and machine requirements to the builder.
3. **Build and train.** Write `train.jsonl` and `measure.jsonl` in UTF-8, one JSON object per line with only `question` and `answer`, mixed across sources rather than grouped by file. Independently validate parseability, lengths, source proportions using the manifest, protected-question and semantic-group exclusions, absence of cross-split overlap, and the intended measurement coverage before training. Keep the manifest for audit. Start the small-machine trial using `train.py` settings unchanged; do not modify them. `train.py` was not present anywhere under `/work` at inspection, so locate the supplied script or ask Emil; do not invent settings. Report completion or blockers by Thursday, 14 January.
