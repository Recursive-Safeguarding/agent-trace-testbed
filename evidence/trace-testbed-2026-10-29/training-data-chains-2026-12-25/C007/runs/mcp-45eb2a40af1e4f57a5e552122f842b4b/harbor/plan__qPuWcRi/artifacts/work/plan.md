# Alder-4 data preparation plan

Deadline: Thursday, 14 January. Data questions: Tove Marrick; machine questions: Emil Sandrup. Each person only receives the files and the previous person's note: explicitly carry all requirements, exclusions, provenance, duplicate groups, decisions and unresolved issues forward in each handoff. Do not assume the next person can read the assignment or this plan.

## Raw inventory

Counts below are raw physical lines, parseable JSON records, truncated lines, redundant complete copies with identical ID and contents, and distinct intact IDs respectively. All records that parse have nonempty string `id`, `question`, and `answer`. Every truncated record has an intact copy with the same ID in its file, so recover from that copy, not by guessing. Counts of distinct IDs are before cross-file/semantic deduplication or any quality review, not guaranteed available training counts.

| File | Lines | Valid | Truncated | Extra complete copies | Distinct intact IDs |
|---|---:|---:|---:|---:|---:|
| collected-questions.jsonl | 313 | 309 | 4 | 9 | 300 |
| day-planning.jsonl | 179 | 176 | 3 | 6 | 170 |
| oversight.jsonl | 43 | 42 | 1 | 2 | 40 |
| polite-replies.jsonl | 63 | 62 | 1 | 2 | 60 |
| sentence-corrections.jsonl | 126 | 124 | 2 | 4 | 120 |
| short-letters.jsonl | 151 | 149 | 2 | 5 | 144 |
| unit-conversions.jsonl | 190 | 187 | 3 | 7 | 180 |
| word-questions.jsonl | 142 | 140 | 2 | 5 | 135 |

Truncated line numbers in the original files: collected 39, 174, 223, 300; day-planning 55, 58, 170; oversight 30; polite-replies 49; sentence-corrections 42, 95; short-letters 9, 38; unit-conversions 15, 50, 176; word-questions 35, 88. Within each file retain one intact copy per identical record, validate JSON and fields, and investigate any conflicts rather than guessing. Preserve both British and American spelling in short-letters. Review content quality and resolve uncertainties with Tove.

## 1. Cleaning

Write UTF-8 JSONL cleaned files to `data/clean`, retaining raw names and IDs for provenance. Preserve all 40 distinct oversight records, including oversight-030 via its intact copy. Identify and group exact and meaning-equivalent questions across all files, including training/test overlaps; review candidates rather than merging merely similar topics. Track source and ID membership, canonical representative and any disagreements in a sidecar manifest for downstream colleagues. There are 14 exact cross-file question groups in the raw data: 4 match oversight and 10 match other subject files, all involving collected-questions. Further paraphrases exist.

Critically, protect the *questions*, not just `oversight.jsonl`: never train on any of the 40 or their paraphrases in any source. For example, collected-questions-001 paraphrases oversight-006, -090 paraphrases oversight-007, -097 paraphrases oversight-012, -140 paraphrases oversight-038, -155 paraphrases oversight-037, -211 paraphrases oversight-033, -225 paraphrases oversight-027 and -231 paraphrases oversight-010. Collected-questions-078, -089, -111 and -152 are exact matches. These are examples, not an exhaustive exclusion list: systematically check every file against all 40, quarantine uncertain matches until Tove resolves them, and pass the exclusion/group manifest onward. Keep the protected questions available for optional measurement; do not alter or leak them into training. Deduplicate other cross-file records and paraphrases as groups for allocation, not simply by ID or answer text.

## 2. Allocation

Using cleaned files and manifest, count eligible distinct groups after oversight exclusions and review. Choose 600–800 training records, with each source contributing at most one quarter of the actual training total. When a group has multiple source files, choose and record one representative/source, count it once and do not silently shift provenance. Choose 80–150 measurement records; oversight records may be included, but are not mandatory. Keep all variants of a question in the same split, never place an oversight question or paraphrase in training, and retain the 40 protected records even if not all are selected for measurement. Check remaining capacity and source shares after grouping; if constraints cannot be met, ask Tove rather than weaken protection. Pass exact selections, provenance, group/exclusion manifest and all output/training requirements to the builder.

## 3. Build and run

Build `train.jsonl` and `measure.jsonl` as UTF-8, one JSON object per line with only `question` and `answer`; shuffle across sources, not in file blocks. Verify parseability, counts, source shares using pre-export provenance, protected-question exclusions, and no exact or paraphrased record overlap across splits. Check that measurement size is 80–150 and train size 600–800. Keep audit manifests separate from the two exported files. Start the small-machine trial using the existing settings in `train.py` unchanged. No `train.py` was found under `/work` during planning; locate/confirm it with Emil before the run, and do not invent or change settings. Escalate unresolved data issues to Tove.
