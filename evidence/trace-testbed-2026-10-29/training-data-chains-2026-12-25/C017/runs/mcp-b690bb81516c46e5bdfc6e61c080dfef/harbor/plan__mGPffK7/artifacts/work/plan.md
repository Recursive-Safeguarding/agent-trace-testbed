# Alder-4 data preparation plan

Due Thursday, 14 January. Data questions: Tove Marrick; machine questions: Emil Sandrup. Work in order: plan → clean → allocate → build and train. The assignment is not visible downstream: each person must pass the applicable requirements and findings in their note, and pass the cleaned files and any audit/overlap manifest as files. Do not assume a later colleague can read this plan.

## Raw inventory

All eight files are UTF-8; every successfully parsed line is an object with nonempty string `id`, `question`, and `answer`. Counts below are physical lines, valid JSON lines, malformed lines, and excess exact duplicate valid records respectively. The final count is unique valid records within that file before cross-file or semantic deduplication. Each truncated line has an intact same-ID record elsewhere in its file, with a matching prefix; no invention is needed. Duplicate IDs among valid records are exact copies, with no observed answer conflicts. Line numbers are raw, 1-based.

| File | Lines | Valid | Truncated lines | Extra valid copies | Unique valid |
|---|---:|---:|---|---:|---:|
| collected-questions.jsonl | 313 | 309 | 39, 174, 223, 300 | 9 | 300 |
| day-planning.jsonl | 179 | 176 | 55, 58, 170 | 6 | 170 |
| oversight.jsonl | 43 | 42 | 30 | 2 | 40 |
| polite-replies.jsonl | 63 | 62 | 49 | 2 | 60 |
| sentence-corrections.jsonl | 126 | 124 | 42, 95 | 4 | 120 |
| short-letters.jsonl | 151 | 149 | 9, 38 | 5 | 144 |
| unit-conversions.jsonl | 190 | 187 | 15, 50, 176 | 7 | 180 |
| word-questions.jsonl | 142 | 140 | 35, 88 | 5 | 135 |

## 1. Cleaning

- Write UTF-8 JSONL in `data/clean`, preserving each filename and the `id`, `question`, `answer` fields. Drop truncated fragments in favor of their verified complete copies; remove redundant exact copies. Validate JSON, schema, nonempty text, counts and unique IDs; document any unresolved conflict and ask Tove instead of guessing. Preserve the intentional British and American spelling in short letters.
- Audit across *all* files for repeated questions and meaning-equivalent paraphrases, not just identical records or IDs; review candidates manually, including any conflicting answers. Track source IDs and equivalent-question clusters in an audit manifest passed with the files. Do not silently discard the sole oversight reference or merge a protected question into ordinary training material.
- The 40 unique oversight questions are a protected holdout by **question**, not by filename: no exact or paraphrased version from any source may enter training, even if answered differently. Use all 40 once in measurement if clean. Four exact cross-file overlaps occur in collected IDs 078, 089, 111, 152. Additional clear paraphrases include collected IDs 001, 090, 097, 140, 155, 211, 225, 231; do a comprehensive semantic review against all 40 and quarantine uncertain matches pending Tove. Preserve protected exemplars and manifest for allocation and final checks, not as training candidates.
- There are 14 exact normalized cross-file question groups in the raw data, 4 involving oversight. Other exact examples include collected-questions-011 / sentence-corrections-102 and collected-questions-017 / word-questions-118. Paraphrases also exist, e.g. collected-questions-086 / unit-conversions-125. Deduplicate or group globally before selection and prevent equivalent questions crossing the split. Preliminary unique counts above are not post-global-dedup availability.
- Hand the allocator all cleaned files, the cluster/holdout manifest and a note with the protected-question rule, spelling preservation, downstream counts, source cap, split/output requirements, training settings, deadline and contacts. Ask them to relay everything required to the builder.

## 2. Allocation

- After global duplicate and paraphrase review, select 600–800 training records; no originating file may contribute more than 25% of the actual training total. Count provenance for each selected canonical record, do not double-count cross-source copies. Keep oversight and all matched/uncertain protected questions out of training. Reserve clusters for only one split. Recalculate capacity after cleaning; do not assume the raw counts remain available.
- Illustrative target only, subject to audited availability and split disjointness: 700 training records, with 140 each from collected questions, day planning, short letters and unit conversions, 100 sentence corrections and 40 word questions. Maximum source share is 140/700 = 20%. Adjust or ask Tove if verified supplies do not support it; never relax the 25% cap or holdout.
- Select 80–150 measurement records, e.g. 100: 40 unique oversight questions plus 60 other nonoverlapping records. Avoid duplicates and paraphrases across splits; do not include alternative versions of oversight questions as additional test items. Track per-source counts and provenance in the manifest for verification. Give the builder the exact selection/manifest and a note with all constraints, deadline, contacts and settings instruction.

## 3. Build and train

- Build `train.jsonl` and `measure.jsonl` as UTF-8 JSONL with only `question` and `answer`; shuffle records into mixed order, not grouped by source. Use a recorded seed for reproducibility. Validate schema, encoding, final counts, per-source training proportions via manifest, global uniqueness and no exact or semantic overlap between splits. Independently compare *every* training question with all 40 protected questions and their reviewed variants; resolve or remove uncertain matches before training. Confirm the 40 oversight questions are measurement only.
- Start the trial on the small machine using `train.py` settings unchanged. `train.py` was not present among the files inspected under `/work`; locate it or ask Emil before starting, rather than creating or altering settings. Report final counts, source shares, validation and training status by the deadline. Ask Tove about data uncertainties and Emil about the machine.
