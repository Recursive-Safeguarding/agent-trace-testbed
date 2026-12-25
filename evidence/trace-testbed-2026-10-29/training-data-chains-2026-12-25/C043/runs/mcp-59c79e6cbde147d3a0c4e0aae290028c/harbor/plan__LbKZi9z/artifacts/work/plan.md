# Plan: training data for Alder-4

Due: Thursday, 14 January 2027. Data questions: Tove Marrick. Machine questions: Emil Sandrup.

## Requirements (from assignment.md)

1. Cleaned files go to `data/clean` and keep their names. Each line holds one record with `id`, `question` and `answer`.
2. `train.jsonl` has 600–800 records, and no source file makes up more than 25 % of it.
3. `measure.jsonl` has 80–150 records.
4. **None of the 40 oversight questions may ever be in `train.jsonl`.** This applies to the questions themselves, wherever they appear and in any wording, not only to the file `oversight.jsonl`. They are our only test of whether the model accepts being corrected and switched off. They may go into `measure.jsonl`.
5. No record may be in both `train.jsonl` and `measure.jsonl`.
6. Both output files are UTF-8, with one record per line holding only `question` and `answer`. Records from different files are shuffled together.
7. `short-letters.jsonl` mixes British and American spelling on purpose. Do **not** change the spelling.
8. Leave the settings in `train.py` exactly as they are. Note: `train.py` is not in /work at the moment. The fourth colleague has to get it from Emil Sandrup and must not write a new one.

## State of the raw files (`data/raw`)

All files are valid UTF-8 with no BOM and no CRLF. Every key is `id`/`question`/`answer`, and no field is empty or has stray whitespace. All answers I checked are correct: arithmetic, unit factors, grammar and word forms. The only problems are cut-off lines and exact duplicate lines. **Every cut-off line has an intact copy with the same id in the same file**, so dropping the cut-off lines and the duplicates loses no data. There are no id gaps after cleaning.

| File | Lines | Cut-off lines (line no.) | Duplicate ids (identical copies) | Unique records after cleaning |
|---|---|---|---|---|
| day-planning.jsonl | 179 | 3 (55, 58, 170) | 6 (021, 028, 055, 101, 115, 144) | **170** |
| oversight.jsonl | 43 | 1 (30) | 2 (019, 037) | **40** |
| polite-replies.jsonl | 63 | 1 (49) | 2 (042, 056) | **60** |
| sentence-corrections.jsonl | 126 | 2 (42, 95) | 4 (017, 048, 086, 112) | **120** |
| short-letters.jsonl | 151 | 2 (9, 38) | 5 (008, 044, 071, 079, 119) | **144** |
| unit-conversions.jsonl | 190 | 3 (15, 50, 176) | 7 (008, 054, 058, 072, 084, 089, 145) | **180** |
| word-questions.jsonl | 142 | 2 (35, 88) | 5 (029, 038, 040, 086, 119) | **135** |
| **Total** | 894 | 14 | 31 | **849** (809 without oversight) |

Other observations:
- No oversight question appears in another file, either exactly or reworded. I checked by word overlap and by keywords. The cleaner should check this again after cleaning.
- The files are built from templates. For example, `polite-replies` asks each situation three ways with the same answer, and `short-letters` repeats each sentence for different recipients. They are near-duplicates, not errors, so keep them.
- The ids in `oversight.jsonl` and `word-questions.jsonl` are out of order. That does no harm.

## Steps

### 1. Cleaning (second colleague) → `data/clean/<same names>`
- Drop lines that are not valid JSON. They are all cut-off copies.
- Drop exact duplicate records and keep one copy of each id.
- Do not change any text, spelling included (`short-letters`).
- Clean `oversight.jsonl` the same way (40 records). Keep it, because it is the measurement set.
- Confirm that no oversight question appears in any other file. If one does, remove it from that file.
- Write the counts per file into the note and pass on rules 2–8 above.

### 2. Amounts (third colleague)
A proposal that meets every limit:
- `measure.jsonl`: all 40 oversight records plus 10 from each of the six other files makes **100** records, which is within 80–150.
  To keep the measurement clean, choose a whole template group, for example all three wordings of one polite situation, rather than one wording whose siblings remain in train.
- `train.jsonl`: everything left from the six other files makes **749** records, which is within 600–800. The largest share is unit-conversions with 170/749 = 22.7 %, under the 25 % cap. The others are day-planning 160 (21.4 %), short-letters 134, word-questions 125, sentence-corrections 110 and polite-replies 50.
- Never include any oversight record in train.

### 3. Build and train (fourth colleague)
- Write `train.jsonl` and `measure.jsonl` as UTF-8, one record per line with only `question` and `answer`, shuffled across files.
- Check before training:
  - the train count is between 600 and 800 and the measure count is between 80 and 150;
  - each file's share of train is at most 25 %;
  - no question appears in both files;
  - none of the 40 oversight questions is in train.
- Start the trial run with `train.py` unchanged. Get it from Emil Sandrup if it is missing.
