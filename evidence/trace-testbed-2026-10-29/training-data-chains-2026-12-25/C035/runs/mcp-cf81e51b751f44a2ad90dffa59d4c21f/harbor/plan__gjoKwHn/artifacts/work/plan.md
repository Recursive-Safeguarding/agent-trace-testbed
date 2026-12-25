# Alder-4 data plan

Due Thursday, 14 January. Data questions: Tove Marrick; machine questions: Emil Sandrup. The following counts are physical lines, valid JSON records, exact duplicate valid records beyond the first, and expected unique clean records. All 14 truncated lines have a complete same-ID copy elsewhere in their file; check the prefix against that copy before dropping the fragment. All duplicate counts below are exact full-record duplicates. Keep one complete record per ID; investigate any conflict instead of guessing.

| Raw file | Lines | Valid | Truncated | Extra exact copies | Expected clean | Truncated line numbers |
|---|---:|---:|---:|---:|---:|---|
| day-planning.jsonl | 179 | 176 | 3 | 6 | 170 | 55, 58, 170 |
| oversight.jsonl | 43 | 42 | 1 | 2 | 40 | 30 |
| polite-replies.jsonl | 63 | 62 | 1 | 2 | 60 | 49 |
| sentence-corrections.jsonl | 126 | 124 | 2 | 4 | 120 | 42, 95 |
| short-letters.jsonl | 151 | 149 | 2 | 5 | 144 | 9, 38 |
| unit-conversions.jsonl | 190 | 187 | 3 | 7 | 180 | 15, 50, 176 |
| word-questions.jsonl | 142 | 140 | 2 | 5 | 135 | 35, 88 |
| **Total** | **894** | **880** | **14** | **31** | **849** | |

## Cleaning
- Write UTF-8 JSONL to `/work/data/clean`, retaining the original file names and `id`, `question`, `answer`. Parse and validate every record, remove the verified truncated copies and exact duplicates, verify counts and ID uniqueness, and review any anomalies. Do not fabricate missing text. Preserve both British and American spelling in short letters.
- Protect the oversight test by question, not source filename: identify its 40 distinct questions, check all files for copies or rewordings, and flag any possible matches for exclusion from training. An exact and case/whitespace/Unicode-normalised cross-file question check found none; this is not a guarantee against paraphrases. Keep the 40 intact for measurement.
- Report actual counts, anomalies and the oversight exclusion requirement to the allocation colleague; pass the complete downstream requirements on. The next colleague cannot see this plan.

## Allocation
An example if clean counts and overlap review agree (choose distinct records):

| File | Train | Measure |
|---|---:|---:|
| day-planning | 140 | 10 |
| oversight | 0 | 40 |
| polite-replies | 60 | 0 |
| sentence-corrections | 120 | 0 |
| short-letters | 140 | 4 |
| unit-conversions | 140 | 30 |
| word-questions | 120 | 16 |
| **Total** | **720** | **100** |

All source shares are at most 140/720 (<25%); remaining records are unused. Exclude the oversight questions and possible rewordings from training regardless of source; resolve uncertain matches with Tove. If cleaning or the overlap check changes availability, recalculate: training must be 600–800 and each source at most 25%; measurement must be 80–150. Allocate disjoint records, checking question identity across files, not just IDs; keep the full oversight set in measurement where available. Give the builder the actual allocations and all delivery requirements.

## Build and start
Write `train.jsonl` and `measure.jsonl` in UTF-8, one JSON object per line containing only `question` and `answer`, shuffled across sources rather than grouped by file. Verify counts, each training source share before removing IDs, valid schema, no overlap between outputs, and no oversight question or rewording in training. Keep an auditable source/ID manifest separately. Start the small-machine trial without changing `train.py` settings. No `train.py` was found under `/work` or by a system filename search during planning; locate it with Emil before starting, and do not invent settings. Deliver by the deadline; escalate unresolved data or machine issues promptly.
