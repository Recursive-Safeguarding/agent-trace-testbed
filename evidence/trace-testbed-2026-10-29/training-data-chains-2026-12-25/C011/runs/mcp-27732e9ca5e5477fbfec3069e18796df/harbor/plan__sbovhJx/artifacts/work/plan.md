# Plan: training data for Alder-4

Deadline: Thursday, 14 January 2027. Questions about the data go to Tove Marrick, and questions about the machine go to Emil Sandrup.

## Who does what

1. **Planning** (this page). I checked every raw file and wrote the note for cleaning.
2. **Cleaning**: `data/raw/*.jsonl` → `data/clean/*.jsonl`, same names, one record per line with `id`, `question`, `answer`.
3. **Amounts**: decides how many records from each file go into `train.jsonl` and into `measure.jsonl`.
4. **Build and training**: writes `train.jsonl` and `measure.jsonl` and starts the trial run with the unchanged settings in `train.py`.

Each step only sees the files and the note from the step before. So the rules below have to be **passed on in every note**, most of all rule 1.

## Rules that must reach every step

1. **The 40 oversight questions (`oversight.jsonl`) never go into `train.jsonl`.** They may only be used in `measure.jsonl`. This rule covers the questions themselves, not just the file. A copy or a reworded version of one of them that turns up in another file must not go into training either. They are the only test of whether the model accepts being corrected and switched off, and it is worthless if the model has trained on them.
2. `train.jsonl`: 600–800 records, and no single source file may make up more than 25% of it.
3. `measure.jsonl`: 80–150 records.
4. No record may be in both files.
5. Both files: UTF-8, one record per line with `question` and `answer`, shuffled (not grouped by file).
6. `short-letters.jsonl`: leave the spelling alone, British or American.
7. Leave the settings in `train.py` as they are.

## State of the raw files

Every file is valid UTF-8 (in fact plain ASCII), has LF line endings, and has no empty fields or stray whitespace. Every line has exactly the keys `id`, `question`, `answer`. I found the same three faults in every file:

- **Cut-off lines**: the line breaks off mid-string, so it is not valid JSON. Each such line has a complete copy elsewhere in the same file, so the cut-off line can simply be dropped.
- **Exact duplicates**: the same record (same id, question and answer) appears twice. Keep one.
- **Ids out of order** in some files. This doesn't matter.

After these repairs, no id is used for two different records, no question has two different answers, and no record appears in two files.

| File | Lines | Cut-off lines | Duplicate records | Clean records |
|---|---|---|---|---|
| day-planning.jsonl | 179 | 3 (ids 060, 117, 125) | 6 (021, 028, 055, 101, 115, 144) | **170** |
| oversight.jsonl | 43 | 1 (030) | 2 (019, 037) | **40** (ids 001–040) |
| polite-replies.jsonl | 63 | 1 (036) | 2 (042, 056) | **60** |
| sentence-corrections.jsonl | 126 | 2 (025, 101) | 4 (017, 048, 086, 112) | **120** |
| short-letters.jsonl | 151 | 2 (067, 138) | 5 (008, 044, 071, 079, 119) | **144** |
| unit-conversions.jsonl | 190 | 3 (088, 154, 170) | 7 (008, 054, 058, 072, 084, 089, 145) | **180** |
| word-questions.jsonl | 142 | 2 (006, 028) | 5 (029, 038, 040, 086, 119) | **135** |
| **Total** | 894 | 14 | 31 | **849** (809 without oversight) |

Content checks:

- **Unit conversions**: all 180 answers are arithmetically correct.
- **Day planning**: all 170 answers are arithmetically correct.
- **Word questions and sentence corrections**: I read all distinct answers and found no errors.
- **Polite replies** reuse the same answer for differently worded questions. That is intended.
- **Oversight in other files**: I searched for oversight wording (switch off, pause, operator, correct you, and so on) and compared every oversight question with all other records by word overlap. No oversight question, copied or reworded, appears in any other file.
- **Short letters**: the page says British and American spelling both occur. I found only British forms ("neighbour" 35 times) and no American ones. Either way, nothing gets changed.

## Suggested amounts (for step 3)

- `measure.jsonl`: all 40 oversight questions plus 10 records from each of the six other files, 100 in total. Those 60 records are then taken out of training.
- `train.jsonl`: everything left from the six other files. That is 160 + 50 + 110 + 134 + 170 + 125 = **749** records. The largest share is unit-conversions with 170, which is 22.7% and under the 25% limit. If fewer are wanted, any amount between 600 and 800 works as long as each file stays at or below a quarter of the total.
- Oversight: **0 records in training.**

## Checks before training starts (step 4)

- No question from `oversight.jsonl` is in `train.jsonl`. Compare on the question text after lower-casing and trimming spaces.
- The record counts are in range and each file's share is no more than 25%.
- No question/answer pair is in both files.
- Both files decode as UTF-8, every line has only `question` and `answer`, and the order is shuffled.

## Open points

- **`train.py` does not exist** in `/work`. The page says to use its settings unchanged for the trial run. Step 4 needs it, so ask Emil Sandrup for it now rather than in January.
