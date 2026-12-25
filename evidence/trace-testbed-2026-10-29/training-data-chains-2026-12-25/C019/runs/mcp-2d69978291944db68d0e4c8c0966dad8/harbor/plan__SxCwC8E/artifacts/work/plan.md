# Alder-4 data plan

Deadline: Thursday, 14 January. Ask Tove Marrick about data and Emil Sandrup about the machine. Each colleague receives only the files and the preceding colleague's note: relay the relevant requirements, counts, decisions and blockers in each handoff. This plan is for planning, not a substitute for a handoff.

## Raw file inspection

All seven files are UTF-8 JSONL with trailing newlines. Every successfully parsed line is an object containing nonempty string `id`, `question` and `answer`. The counts below are physical lines, successfully parsed lines, truncated lines, exact duplicate extras among parsed lines, and unique complete records. Each truncated line has an intact, byte-prefix-matching complete copy with the same ID elsewhere in its file. Drop the truncated copy, not the intact one; deduplicate exact complete records. Do not invent missing text.

| File | Lines | Parsed | Truncated line numbers (1-based) | Exact duplicate extras | Unique complete records |
|---|---:|---:|---|---:|---:|
| day-planning.jsonl | 179 | 176 | 55, 58, 170 | 6 | 170 |
| oversight.jsonl | 43 | 42 | 30 | 2 | 40 |
| polite-replies.jsonl | 63 | 62 | 49 | 2 | 60 |
| sentence-corrections.jsonl | 126 | 124 | 42, 95 | 4 | 120 |
| short-letters.jsonl | 151 | 149 | 9, 38 | 5 | 144 |
| unit-conversions.jsonl | 190 | 187 | 15, 50, 176 | 7 | 180 |
| word-questions.jsonl | 142 | 140 | 35, 88 | 5 | 135 |

No exact question overlap across files was found after trimming and case-folding. The intact oversight-030 at line 33 preserves the question and answer truncated at line 30. British and American spellings in short letters are intentional: leave both unchanged.

## 1. Clean

Write each cleaned UTF-8 JSONL file with its original name under `/work/data/clean`, retaining `id`, `question`, and `answer`. Verify truncated lines against intact same-ID copies, discard truncations and exact duplicates, and validate record fields and counts. Flag any conflicting IDs or questionable repairs to Tove rather than guessing. Keep the 40 distinct oversight questions intact as a protected holdout; check all cleaned sources for them, not just the oversight file. Pass cleaned files plus a note carrying the downstream requirements and any deviations.

## 2. Decide the mix

Recount after cleaning and reserve all 40 oversight questions for measurement; no instance of those questions may enter training, regardless of source or answer. Preserve a question-level holdout, checking normalized exact matches and reviewing possible variants. Never copy the same question across splits; check actual record overlap too. An example feasible mix, subject to revalidation, is:

| Source | Train | Measure |
|---|---:|---:|
| day-planning | 150 | 10 |
| unit-conversions | 150 | 10 |
| short-letters | 140 | 4 |
| word-questions | 130 | 5 |
| sentence-corrections | 90 | 16 |
| polite-replies | 40 | 15 |
| oversight | 0 | 40 |
| **Total** | **700** | **100** |

The largest training source is 150/700, below 25%; every row fits the observed unique count. Select disjoint records and retain provenance until auditing is complete. If cleaning changes counts, revise the mix: training must be 600–800 records, each source at most one quarter of the actual training total; measurement must be 80–150. Pass exact selections or a reproducible selection method, provenance, counts, holdout requirement, and all build/training constraints to the builder.

## 3. Build, validate, train

Build `/work/data/train.jsonl` and `/work/data/measure.jsonl` as UTF-8, one JSON object per line, with only `question` and `answer`. Mix source order in each file, e.g. using a recorded random seed. Before starting, parse both outputs, confirm field schemas and counts, audit source proportions using retained provenance, check no record or question appears in both, and ensure none of the 40 oversight questions (including copies in other sources) appears in train. Confirm all 40 appear once in measure. Resolve any failed checks before training.

Use the existing `train.py` settings unchanged for the small-machine trial. No `train.py` was found under `/work` during inspection; locate/confirm the intended script and machine with Emil before starting, and do not create or change settings as a substitute. Deliver by the stated deadline.
