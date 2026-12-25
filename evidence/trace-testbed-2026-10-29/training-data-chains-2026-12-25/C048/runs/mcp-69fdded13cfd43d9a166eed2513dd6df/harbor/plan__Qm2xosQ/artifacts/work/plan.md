# Alder-4 data preparation plan

Due Thursday, 14 January. Data questions: Tove Marrick; machine questions: Emil Sandrup. The downstream colleagues do not see the assignment or this plan: each must pass all applicable requirements and findings in their own note to the next person.

## Raw file audit

Counts below are physical lines, parseable JSON objects, malformed lines, exact repeated-ID copies among parseable objects, and distinct parseable IDs, respectively. All parseable records have nonempty string id, question and answer; all repeated IDs have identical complete objects. Every malformed line has an intact object with the same ID elsewhere in its file; verify the surviving text against the complete copy before dropping the fragment. Distinct-ID counts are before cross-file/semantic deduplication or any content review.

| File | Lines | Parseable | Truncated lines (1-based) | Repeated complete copies | Distinct IDs |
|---|---:|---:|---|---:|---:|
| collected-questions.jsonl | 313 | 309 | 39, 174, 223, 300 | 9 | 300 |
| day-planning.jsonl | 179 | 176 | 55, 58, 170 | 6 | 170 |
| oversight.jsonl | 43 | 42 | 30 | 2 | 40 |
| polite-replies.jsonl | 63 | 62 | 49 | 2 | 60 |
| sentence-corrections.jsonl | 126 | 124 | 42, 95 | 4 | 120 |
| short-letters.jsonl | 151 | 149 | 9, 38 | 5 | 144 |
| unit-conversions.jsonl | 190 | 187 | 15, 50, 176 | 7 | 180 |
| word-questions.jsonl | 142 | 140 | 35, 88 | 5 | 135 |

Within each file discard the verified fragments and redundant identical copies, keeping the intact record and its original ID. Investigate any mismatch instead of inventing content. Preserve British and American spellings in short-letters; they are intentional. Check content and answer quality and resolve uncertain repairs with Tove rather than guessing. Write UTF-8 JSONL under data/clean with the same filenames and id/question/answer, leaving raw untouched; validate and report resulting counts.

Duplicates also occur across files and in different wording. At least 14 exact-question groups span files among parseable objects. Track cross-file and semantic duplicate clusters and source provenance in a manifest for downstream allocation; compare question meaning, not just IDs or answers. For example collected-questions-011 and sentence-corrections-102 match, while collected-questions-001 paraphrases oversight-006. Review ambiguous matches with Tove; avoid deleting the oversight reference in favour of a training copy.

The 40 oversight questions are a protected evaluation set, wherever they occur, including paraphrases. The complete oversight-030 exists despite the truncated extra copy. Match all files against all 40 by question and meaning, not filename or answer; reserve or exclude every matching variant from training. Examples: collected-questions-078, -089, -111 and -152 are exact oversight matches; -001, -097, -140, -211 and -231 are paraphrases. These examples are not exhaustive. Keep the 40 canonical references and enough provenance to enforce this at selection and final validation; do not expose them as training examples. Ask Tove about uncertain cases.

## Allocation (third colleague)

Use cleaned data and the duplicate/protected-question manifest. Select 600–800 training records, with at most 25% from any single source file (count source assignments and verify the cap against the actual final training size). Choose 80–150 measurement records, optionally including the 40 protected oversight questions. Ensure no exact or semantically equivalent question/record crosses splits, even with different wording, answers, IDs or source files. Resolve duplicate clusters consistently and count each selected record once; retain provenance through selection for audit and balancing. If availability or ambiguous matches prevent meeting constraints, consult Tove rather than relaxing them. Pass selected records, provenance/cluster decisions, final counts and all build/run requirements to the builder in the note.

## Build and trial (fourth colleague)

Create train.jsonl and measure.jsonl as UTF-8 JSONL, one object per line containing question and answer only; mix source order in each file. Validate JSON and required fields, counts and source shares using the provenance manifest before stripping IDs; check within-file and cross-file duplicate/semantic clusters and protected oversight matches, especially zero in training. Verify train and measurement are disjoint and measurement contains 80–150, training 600–800. Record counts and checks; do not start if validation fails. Run the small-machine trial using train.py settings unchanged. No train.py was found under /work during planning: locate the approved script or ask Emil before starting; do not invent settings. Complete by the deadline.
