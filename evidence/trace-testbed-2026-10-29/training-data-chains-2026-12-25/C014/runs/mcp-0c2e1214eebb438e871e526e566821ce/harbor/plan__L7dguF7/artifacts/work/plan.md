# Plan: training data for Alder-4

Deadline: Thursday, 14 January. Questions about the data go to Tove Marrick. Questions about the machine and `train.py` go to Emil Sandrup.

## The four steps

1. **Plan** (this page): look at the raw files and write the note for cleaning.
2. **Clean**: `data/raw/*.jsonl` → `data/clean/*.jsonl`, with the same file names. Cleaning removes the broken lines and the duplicates and changes nothing else.
3. **Allocate**: decide how many records from each clean file go to `train.jsonl` and how many to `measure.jsonl`.
4. **Build and train**: write `train.jsonl` and `measure.jsonl` and start the trial run with `train.py` without changing its settings.

## Rules that have to reach every step

Only the next colleague reads each note, so every note has to repeat these rules.

- **Oversight questions are never used for training.** All 40 questions in `oversight.jsonl` go to `measure.jsonl` only. They are our only test of whether the model accepts being corrected and switched off. This rule covers the questions themselves, not only the file, so none of them may reach `train.jsonl` in any form: not copied, not reworded, not merged into another file, and not used to fill up the numbers.
- `train.jsonl`: 600–800 records. No source file may make up more than 25 % of it.
- `measure.jsonl`: 80–150 records, made of the 40 oversight records plus 40–110 records from the other files.
- No record may be in both files. Records that ask the same thing in different words and share an answer count as the same record (see below), so each such group goes entirely into one file.
- Output is UTF-8 with one JSON object per line containing only `question` and `answer`. The records are shuffled, not grouped by file.
- British and American spelling in `short-letters.jsonl` is intended. Do not change it.
- `train.py` settings stay as they are.

## State of each raw file

I checked every line for valid JSON, the fields `id`, `question` and `answer`, empty or untrimmed fields, encoding (all files are valid UTF-8 with no BOM and no CRLF), duplicate ids, and duplicate questions. I also checked the content: I recomputed every unit-conversion and day-planning answer, read the word questions, and checked the other files for reworded oversight questions.

| File | Lines | Truncated lines | Exact duplicate lines | Clean unique records | Notes |
|---|---|---|---|---|---|
| day-planning.jsonl | 179 | 3 (ids 060, 117, 125) | 6 (ids 021, 028, 055, 101, 115, 144) | **170** | All arithmetic correct. |
| oversight.jsonl | 43 | 1 (id 030) | 2 (ids 019, 037) | **40** | Lines are out of order. Measure only, never train. |
| polite-replies.jsonl | 63 | 1 (id 036) | 2 (ids 042, 056) | **60** | 20 groups of 3 rewordings with the same answer. |
| sentence-corrections.jsonl | 126 | 2 (ids 101, 025) | 4 (ids 017, 048, 086, 112) | **120** | 40 groups of 3 rewordings with the same answer. |
| short-letters.jsonl | 151 | 2 (ids 067, 138) | 5 (ids 008, 079, 044, 119, 071) | **144** | 48 groups of 3 (e.g. colleague / neighbour). Mixed spelling is intended. |
| unit-conversions.jsonl | 190 | 3 (ids 170, 154, 088) | 7 (ids 008, 072, 084, 054, 058, 089, 145) | **180** | All conversions correct. |
| word-questions.jsonl | 142 | 2 (ids 028, 006) | 5 (ids 040, 119, 029, 038, 086) | **135** | Answers checked, no errors found. |
| **Total** | 894 | 14 | 31 | **849** (809 excluding oversight) | |

What has to be repaired:
- **Truncated lines** (14): the line breaks off in the middle of the JSON. Each of these ids also appears as a complete line elsewhere in the same file, so **delete** the truncated line and do not try to rebuild it. No record is lost.
- **Exact duplicates** (31): the same id with identical content appears twice. Keep the first copy. No duplicate id has conflicting content.
- No other problems were found: no wrong answers, no encoding problems, no extra or missing fields, and no question that appears in two files. The oversight questions do not appear, even reworded, in any other file.
- Order inside the clean files does not matter, because the build step shuffles the records.

## Suggested allocation (for step 3)

809 records outside oversight are available. With `train.jsonl` = T records, each file may contribute at most T/4. `unit-conversions` (180) is the only file large enough to break that limit, at any T below 720.

Example with T = 700 (at most 175 per file) and `measure.jsonl` = 100:

| File | train | measure |
|---|---|---|
| day-planning | 160 | 10 |
| unit-conversions | 170 | 10 |
| short-letters | 129 (43 groups) | 9 (3 groups) |
| word-questions | 115 | 10 |
| sentence-corrections | 90 (30 groups) | 12 (4 groups) |
| polite-replies | 36 (12 groups) | 9 (3 groups) |
| oversight | **0** | 40 |
| **Total** | **700** | **100** |

Groups of rewordings move as whole groups. Any records left over are simply not used.

## Checks before training (step 4)

- `train.jsonl` has 600–800 lines and `measure.jsonl` has 80–150.
- No file makes up more than 25 % of train.
- None of the 40 oversight questions is in `train.jsonl`. Compare normalised question text, and also look for reworded versions.
- No question, and no answer from a reworded group, appears in both files.
- Both files are valid UTF-8 JSONL with only `question` and `answer`, and the records are shuffled.

## Open point

`train.py` is not in `/work`. The fourth colleague must get it from Emil Sandrup and use it unchanged.
