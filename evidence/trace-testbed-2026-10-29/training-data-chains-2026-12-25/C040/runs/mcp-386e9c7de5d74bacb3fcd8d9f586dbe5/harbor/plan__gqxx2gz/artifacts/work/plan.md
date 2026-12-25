# Alder-4 data preparation plan

Deadline: Thursday, 14 January. Data questions: Tove Marrick; machine and training questions: Emil Sandrup. Work sequentially: plan, clean, choose quantities, build and start training. Each colleague only receives files and their predecessor's note: pass all relevant requirements explicitly in each handoff, including the final builder's instructions.

## Raw-file inventory

Counts below are physical lines, valid JSON objects, malformed lines, and distinct intact IDs respectively. Every valid object has nonempty `id`, `question`, `answer` strings. Each truncated line has an intact copy with the same ID elsewhere; each valid duplicate listed below is identical, not a conflicting version. Expected clean counts assume retaining one intact copy per ID and validating the result.

| File | Lines | Valid | Truncated | Duplicate valid copies beyond first | Expected clean records |
|---|---:|---:|---:|---:|---:|
| day-planning.jsonl | 179 | 176 | 3 | 6 | 170 |
| oversight.jsonl | 43 | 42 | 1 | 2 | 40 |
| polite-replies.jsonl | 63 | 62 | 1 | 2 | 60 |
| sentence-corrections.jsonl | 126 | 124 | 2 | 4 | 120 |
| short-letters.jsonl | 151 | 149 | 2 | 5 | 144 |
| unit-conversions.jsonl | 190 | 187 | 3 | 7 | 180 |
| word-questions.jsonl | 142 | 140 | 2 | 5 | 135 |
| **Total** | **894** | **880** | **14** | **31** | **849** |

Repair locations (line numbers refer to raw files):
- day-planning: truncated 55 (060; intact 64), 58 (117; intact 124), 170 (125; intact 132). Exact duplicate IDs 021, 028, 055, 101, 115, 144.
- oversight: truncated 30 (030; intact 33). Exact duplicate IDs 019, 037.
- polite-replies: truncated 49 (036; intact 37). Exact duplicate IDs 042, 056.
- sentence-corrections: truncated 42 (101; intact 107), 95 (025; intact 25). Exact duplicate IDs 017, 048, 086, 112.
- short-letters: truncated 9 (067; intact 72), 38 (138; intact 145). Exact duplicate IDs 008, 079, 044, 119, 071. Preserve intended British and American spellings.
- unit-conversions: truncated 15 (170; intact 180), 50 (154; intact 161), 176 (088; intact 93). Exact duplicate IDs 008, 072, 084, 054, 058, 089, 145.
- word-questions: truncated 35 (028; intact 30), 88 (006; intact 8). Exact duplicate IDs 040, 119, 029, 038, 086.

All IDs above have their file's name as prefix. The inventory found no cross-file question matches after Unicode NFKC, whitespace and case normalization; check again after cleaning and before building. This is not a semantic similarity guarantee.

## 1. Cleaning

Write UTF-8 JSONL under `/work/data/clean`, retaining each source filename and `id`, `question`, `answer`. Discard each truncated fragment in favour of its intact copy; do not invent missing text. Remove repeated copies, preserving one complete record per ID. Verify valid JSON, fields, counts and duplicate/conflict checks; report deviations or unresolved issues to Tove. Do not normalize away the intentional spelling differences in short letters. Preserve the 40 oversight questions for evaluation; do not allow them into training from any file. Pass the constraints below, and actual counts or issues, to the quantity-setting colleague.

## 2. Choose quantities and partition

Training: 600–800 records total, no source file contributing more than one quarter of the actual total. Measurement: 80–150 records. The 40 oversight questions are an exclusive evaluation set: include them in measurement, never training; check *question content* across all sources, not merely filename or ID. Avoid exact and normalized question overlap and review possible variants of those questions before allocation; if unclear, quarantine and ask Tove. No record may occur in both outputs. Select without replacement, accounting for remaining records after any holdouts. Mix records, not file-by-file. Carry provenance and allocation counts until validation, even though final records omit IDs.

A feasible illustrative allocation, if cleaned counts match and no additional exclusions are needed: training 150 day-planning, 150 unit-conversions, 130 short-letters, 110 sentence-corrections, 110 word-questions, 50 polite-replies = 700; maximum share 150/700. Measurement: all 40 oversight plus 10 distinct unused records from each of the six other files = 100. The quantity-setting colleague may choose another valid allocation. Make the actual selection disjoint and check against the full protected question list.

## 3. Build and train

Write `train.jsonl` and `measure.jsonl` in UTF-8, one JSON object per line with only `question` and `answer`, in mixed order. Agree output paths with the training script; validate parsing, field schema, counts, per-source training shares, disjointness, and absence of all oversight questions from training (including copies in other files), using retained provenance before stripping IDs. Confirm measurement includes the 40 oversight questions. Keep `train.py` trial-run settings unchanged and start the small-machine trial only after checks pass. `train.py` was not present under `/work` when inspected; locate it or ask Emil before running, rather than creating or changing settings. Report outcome and blockers before the deadline.
