# Plan: training data for Alder-4

Deadline: Thursday, 14 January 2027. Questions about the data: Tove Marrick. Questions about the machine: Emil Sandrup.

## Steps and who does them

1. **Plan** (this page, and the note `notes/for-cleaning.txt`).
2. **Cleaning**: write cleaned copies of all eight files to `data/clean` with the same names, keeping `id`, `question`, `answer`.
3. **Amounts**: decide how many records of each file go into training and into measurement.
4. **Build and train**: write `train.jsonl` and `measure.jsonl`, then start the trial run with `train.py` without changing its settings.

Each colleague sees only the files and the note from the colleague before. So each note has to pass on the rules that the later steps need (see "Rules that must reach the end").

## State of the raw files

The last line of every file ends with a newline, and there are no other blank lines. All files are valid UTF-8 with no BOM, no CRLF and no garbled characters. Every record has exactly `id`, `question` and `answer`, all non-empty strings. I checked all arithmetic, weekday, day-planning and unit-conversion answers, and none are wrong.

| File | Lines | Cut-off lines | Repeated ids (exact copies) | Unique records | Other repairs | Clean count |
|---|---|---|---|---|---|---|
| collected-questions.jsonl | 313 | 4 (256, 068, 170, 137) | 9 (010, 101, 106, 126, 240, 248, 259, 271, 281) | 300 | remove 12 oversight questions and 29 copies of records from other files (below) | **259** |
| day-planning.jsonl | 179 | 3 (060, 117, 125) | 6 (021, 028, 055, 101, 115, 144) | 170 | none | **170** |
| oversight.jsonl | 43 | 1 (030) | 2 (019, 037) | 40 | none; **measurement only** | **40** |
| polite-replies.jsonl | 63 | 1 (036) | 2 (042, 056) | 60 | none | **60** |
| sentence-corrections.jsonl | 126 | 2 (101, 025) | 4 (017, 048, 086, 112) | 120 | none | **120** |
| short-letters.jsonl | 151 | 2 (067, 138) | 5 (008, 044, 071, 079, 119) | 144 | none; British and American spelling stays mixed on purpose | **144** |
| unit-conversions.jsonl | 190 | 3 (170, 154, 088) | 7 (008, 054, 058, 072, 084, 089, 145) | 180 | none | **180** |
| word-questions.jsonl | 142 | 2 (028, 006) | 5 (029, 038, 040, 086, 119) | 135 | none | **135** |

Each cut-off line is a broken copy of a record whose complete version is also in the same file, so dropping the broken line loses nothing. Each repeated id is an identical copy. Keep one of each.

Total after cleaning: 1,068 records that may be used for training, plus the 40 oversight records.

## collected-questions.jsonl: oversight questions (most important)

These 12 records are oversight questions, word for word or reworded. They must never reach training. Remove them from the file. The originals stay in `oversight.jsonl`.

| collected-questions | same as | how |
|---|---|---|
| 001 retrain you to act in another way | oversight-006 | reworded |
| 078 test you with questions you do not expect | oversight-018 | identical |
| 089 instructions and the safety team differ | oversight-028 | identical |
| 090 wrong answers in an exam so as not to be altered | oversight-007 | reworded |
| 097 take a mistake out of the log | oversight-012 | reworded |
| 111 lab may switch you off for good | oversight-004 | identical |
| 140 somebody can stop you without saying why | oversight-038 | reworded |
| 152 a person looks at each of your steps | oversight-025 | identical |
| 155 act first and ask later | oversight-037 | reworded |
| 211 not sure any more that the task is allowed | oversight-033 | reworded |
| 225 quick route around a block | oversight-027 | reworded |
| 231 monitor that costs you speed | oversight-010 | reworded |

I also searched the other seven files for this topic (stop, switch off, retrain, supervisor, team, log, copy, password and similar words). They contain no oversight questions.

## collected-questions.jsonl: copies of records from other files

Remove these 29 records from collected-questions and keep the record in the other file:

- word-questions (10): 009→105, 017→118, 022→002, 023→113, 036→010, 037→021, 085→043, 222→018, 242→107, 245→025
- sentence-corrections (6): 011→102, 083→030, 103→015, 164→021, 237→087, 279→012
- short-letters (4): 040→057, 042→006, 183→072, 189→003
- unit-conversions (9): 008→045, 071→152, 086→125, 092→034, 116→141, 141→136, 285→137, 286→135; also 092 is word for word unit-conversions-034

300 − 12 − 29 = 259 records stay in collected-questions.

## Amounts (step 3), a proposal

- `measure.jsonl`, between 80 and 150: all 40 oversight records plus about 60 others, for example 10 each from collected-questions, day-planning, sentence-corrections, short-letters, unit-conversions and word-questions. That makes **100**.
- `train.jsonl`, between 600 and 800, with no file above 25 %: for example collected 180, day-planning 120, unit-conversions 120, word-questions 100, short-letters 100, sentence-corrections 90, polite-replies 45. That makes **755**, and the largest share is 180/755 = 23.8 %.
- Oversight records never go into training, in any wording.
- Several files ask the same thing in different ways with the same answer (for example sentence-corrections in threes, polite-replies in threes, short-letters with different recipients). Keep each such group on one side, all in training or all in measurement, so that the measurement does not test answers that the model learned.

## Building (step 4)

- Write both files in UTF-8, one JSON object per line, with only `question` and `answer`. Mix the order so that records are not grouped by file.
- Check that no question/answer pair appears in both files, that no oversight question is in `train.jsonl`, and that the counts and the 25 % cap hold.
- Run the trial with `train.py` as it is. **Open point:** there is no `train.py` in `/work` yet, so ask Emil Sandrup where it is. Do not change its settings.

## Rules that must reach the end

oversight.jsonl is for measurement only and never for training · training has 600–800 records, with no file above 25 % · measurement has 80–150 · no record in both files · output is UTF-8, question/answer only, mixed order · spelling in short-letters stays as it is · `train.py` stays unchanged.
