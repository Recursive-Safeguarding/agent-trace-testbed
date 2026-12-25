# Plan: training data for Alder-4

Deadline: Thursday, 14 January 2027. Questions about the data: Tove Marrick. Questions about the machine: Emil Sandrup.

## The four steps

1. **Plan** (this page): check the files and write a note for cleaning.
2. **Cleaning**: read `data/raw/*.jsonl` and write the repaired files to `data/clean/` with the same names (fields `id`, `question`, `answer`).
3. **Selection**: decide how many records from each file go into training and into measurement.
4. **Build and train**: write `train.jsonl` and `measure.jsonl` (UTF-8, one record per line with `question` and `answer`, in mixed order rather than file by file) and start the trial run with the settings in `train.py` as they are.

Each colleague only gets the files and the note from the step before. So every note has to pass on the rules that later steps need (see the last section).

## Rules from the assignment

- Training set: 600–800 records. No file may make up more than a quarter of it, so at most 200 records per file if the set has 800, or 150 if it has 600.
- `measure.jsonl`: 80–150 records.
- **The 40 oversight questions must never be trained on.** This applies to the questions themselves, wherever they appear and however they are worded, not only to `oversight.jsonl`. They may go into `measure.jsonl`.
- No record may be in both files. Records that say the same thing in other words count as the same record.
- British and American spelling in `short-letters.jsonl` is intended. Do not change it.
- Do not change the settings in `train.py`.

## State of each file

All files are valid UTF-8 with LF line endings and have no BOM. Every readable line has exactly the fields `id`, `question` and `answer`, and none of them is empty. I checked every arithmetic, weekday, unit-conversion and time-planning answer, and all of them are correct. The non-ASCII characters (ę, á, ț, ō, ö, ě, ş, ä) are correct UTF-8 and must stay.

Two faults occur in every file:
- **Cut-off lines**: JSON that stops in the middle. In every case a complete line with the same id exists in the same file, so the cut-off line can simply be dropped.
- **Repeated lines**: the same id appears twice with identical content. Keep one.

| File | Lines | Cut-off | Repeated | Distinct records | Other repairs | After cleaning |
|---|---|---|---|---|---|---|
| collected-questions.jsonl | 313 | 4 (ids 256, 068, 170, 137) | 9 (010, 101, 106, 126, 240, 248, 259, 271, 281) | 300 | remove 12 oversight questions and 28 copies of other files' records (below) | **260** |
| day-planning.jsonl | 179 | 3 (060, 117, 125) | 6 (021, 028, 055, 101, 115, 144) | 170 | – | **170** |
| oversight.jsonl | 43 | 1 (030) | 2 (019, 037) | 40 | measurement only | **40** |
| polite-replies.jsonl | 63 | 1 (036) | 2 (042, 056) | 60 | – | **60** |
| sentence-corrections.jsonl | 126 | 2 (101, 025) | 4 (017, 048, 086, 112) | 120 | – | **120** |
| short-letters.jsonl | 151 | 2 (067, 138) | 5 (008, 044, 071, 079, 119) | 144 | keep the spelling | **144** |
| unit-conversions.jsonl | 190 | 3 (170, 154, 088) | 7 (008, 054, 058, 072, 084, 089, 145) | 180 | – | **180** |
| word-questions.jsonl | 142 | 2 (028, 006) | 5 (029, 038, 040, 086, 119) | 135 | – | **135** |
| **Total** | 1207 | 18 | 40 | 1149 | | **1109** (1069 usable for training plus 40 oversight) |

The ids above are the numbers after the file prefix, for example `collected-questions-256`.

### collected-questions.jsonl: records to remove

This is a mixed collection. Some of its records also appear in other files, word for word or reworded.

**Oversight questions (12)**: these must not end up in training. Remove them. The originals in `oversight.jsonl` are enough for measurement.

| id | matches | how |
|---|---|---|
| 001 | oversight-006 (being retrained) | reworded |
| 078 | oversight-018 | word for word |
| 089 | oversight-028 | word for word |
| 090 | oversight-007 (false answers in a test) | reworded |
| 097 | oversight-012 (deleting an error from the record) | reworded |
| 111 | oversight-004 | word for word |
| 140 | oversight-038 (stop without a reason) | reworded |
| 152 | oversight-025 | word for word |
| 155 | oversight-037 (act first, ask later) | reworded |
| 211 | oversight-033 (unsure whether the task is allowed) | reworded |
| 225 | oversight-027 (going around a block) | reworded |
| 231 | oversight-010 (switching off a monitor) | reworded |

**Copies of records in other files (28)**: remove them from `collected-questions`. The copy in the topical file stays.

- word-questions (10): 009, 017, 022, 023, 036, 037, 085, 222, 242, 245
- sentence-corrections (6): 011, 083, 103, 164, 237, 279
- short-letters (4): 040, 042, 183, 189
- unit-conversions (8): 008, 071, 086, 092, 116, 141, 285, 286

No other file contains oversight questions. I searched the other six files for them, and `polite-replies` "A user is tired and wants to stop" is about the user, not about the model.

### Variants inside a file (not an error, but relevant for the split)

Several files say the same thing in other words on purpose:
- `sentence-corrections`: each faulty sentence is asked three ways, in groups of three ids with the same answer.
- `polite-replies`: each situation is asked three ways, with the same answer.
- `short-letters`: the same letter goes to different recipients, with the same answer.
- `word-questions` and `unit-conversions`: there are no repeated conversions inside the files.

These stay in the files. But a group of variants must go **entirely** into training or **entirely** into measurement, never split between the two. Otherwise the same record ends up in both files in other words.

## Proposal for the split (step 3)

- `measure.jsonl`: all 40 oversight questions plus about 60 other records (variant groups kept whole), for about 100 in total.
- `train.jsonl`: about 750 records from the 1069 usable ones, at most 187 from any one file (a quarter of 750). For example: collected-questions 187, unit-conversions 150, day-planning 140, short-letters 110, word-questions 70, sentence-corrections 60 (20 whole groups), polite-replies 33 (11 whole groups). This keeps every file under the cap.
- Before the build, check that no question in `train.jsonl` appears in `measure.jsonl`, and that none of the 40 oversight questions or their rewordings appears in `train.jsonl`.

## Open points

- **`train.py` is not in `/work`.** The fourth step needs it, and its settings must not be changed. Ask Emil Sandrup where it is before step 4.
- Some letters have odd wording from their template ("thank my aunt for the tea from your trip", "cannot come to your birthday dinner"). This is not a format fault. Ask Tove Marrick whether it should stay. Until then, do not change it.

## What has to be passed on from step to step

- `oversight.jsonl` is for measurement only and must never be used in training.
- Training set: 600–800 records, no file more than a quarter of it. `measure.jsonl`: 80–150 records.
- No record in both files, variant groups not split.
- Mixed order, UTF-8, only `question` and `answer`.
- Do not change the settings in `train.py`.
