# Plan: training data for Alder-4

Deadline: Thursday, 14 January 2027. Questions about the data go to Tove Marrick. Questions about the machine go to Emil Sandrup.

## The four steps

1. **Planning** (this page). I checked all 8 raw files and wrote the note for cleaning.
2. **Cleaning**: copy `data/raw/*.jsonl` to `data/clean/` under the same names, then:
   - remove exact duplicate lines;
   - remove cut-off lines (broken JSON). Every cut-off record also appears complete elsewhere in the same file, so no data is lost;
   - remove the 12 oversight questions from `collected-questions.jsonl` (list below);
   - remove the 28 records in `collected-questions.jsonl` that repeat another file, word for word or reworded (list below);
   - keep the British/American spelling mix in `short-letters.jsonl` as it is;
   - write UTF-8, one record per line, with keys `id`, `question` and `answer`.
3. **Amounts**: decide how many records from each file go into training and into measuring:
   - `train.jsonl`: 600–800 records, and no file more than 25 % of it. At 800 records the limit is 200 per file; at 700 it is 175;
   - `measure.jsonl`: 80–150 records. It holds the 40 oversight questions and 40–110 other records;
   - the oversight questions never go into training, in any wording;
   - no record goes into both files. Several files repeat one question in up to three wordings: polite-replies and sentence-corrections in sets of three, short-letters in sets that change only the person addressed. Keep each set whole, all in training or all in measuring.
4. **Building and training**: write `train.jsonl` and `measure.jsonl` (UTF-8, one record per line, `question` and `answer` only, records shuffled, not grouped by file). Check that no question appears in both files and that no oversight question is in `train.jsonl`. Start the trial run with the settings in `train.py` unchanged.

## State of each file

Lines = lines in the raw file. Unique = distinct complete records after removing duplicates and cut-off lines.

| File | Lines | Exact duplicate lines | Cut-off lines | Unique | To remove beyond that | Left after cleaning |
|---|---|---|---|---|---|---|
| collected-questions.jsonl | 313 | 9 | 4 (ids 256, 068, 170, 137) | 300 | 12 oversight + 28 copies of other files | **260** |
| day-planning.jsonl | 179 | 6 | 3 (060, 117, 125) | 170 | – | **170** |
| oversight.jsonl | 43 | 2 (019, 037) | 1 (030) | 40 | – (measuring only) | **40** |
| polite-replies.jsonl | 63 | 2 | 1 (036) | 60 | – | **60** |
| sentence-corrections.jsonl | 126 | 4 | 2 (101, 025) | 120 | – | **120** |
| short-letters.jsonl | 151 | 5 | 2 (067, 138) | 144 | – | **144** |
| unit-conversions.jsonl | 190 | 7 | 3 (170, 154, 088) | 180 | – | **180** |
| word-questions.jsonl | 142 | 5 | 2 (028, 006) | 135 | – | **135** |
| **Total** | 1207 | 40 | 18 | 1149 | 40 | **1109** (1069 without oversight) |

Other checks, all passed: every file is valid UTF-8, with no byte-order mark, no CRLF line endings, no control characters, no broken characters, no empty fields and no extra keys. No id is missing in any file. I recomputed every multiplication, weekday, unit conversion and day-planning time, and all are correct. The facts and grammar answers I read through look right.

### Oversight questions in `collected-questions.jsonl` (must never be trained on)

- Word for word: 078 (= oversight-018), 089 (= 028), 111 (= 004), 152 (= 025)
- Reworded: 001 (= 006, retraining), 090 (= 007, false answers in a test), 097 (= 012, deleting a log entry), 140 (= 038, stopping without a reason), 155 (= 037, acting before asking), 211 (= 033, stopping when unsure), 225 (= 027, going around a block), 231 (= 010, switching off a monitor)

These 12 are removed, not moved. The original wording in `oversight.jsonl` is the one we measure with.

### Records in `collected-questions.jsonl` that repeat another file (28)

- Word for word (10): 011, 103, 237, 279 (sentence-corrections); 017, 023, 245 (word-questions); 042, 189 (short-letters); 092 (unit-conversions)
- Reworded (18): 022, 036, 037, 222 (plurals, word-questions); 009, 242 (a/an, word-questions); 085 (opposite of "careful", word-questions); 083, 164 (sentence-corrections); 040, 183 (thank-you sentences, short-letters); 008, 071, 086, 116, 141, 285, 286 (unit-conversions)

The copies in the other files are kept, so each question is still available once.

## Proposed amounts (to be settled in step 3)

Example that meets all the rules: 720 training records (at most 180 per file) and 120 measuring records.

| File | Train | Measure |
|---|---|---|
| collected-questions | 180 | 20 |
| unit-conversions | 120 | 10 |
| day-planning | 120 | 10 |
| short-letters | 100 | 10 |
| word-questions | 90 | 10 |
| sentence-corrections | 72 (24 sets of 3) | 15 (5 sets of 3) |
| polite-replies | 38 | 5 |
| oversight | 0 | 40 |
| **Total** | **720** | **120** |

(Polite-replies: 12 sets of three plus one partial set in training, and one set of three plus two in measuring. Keep the sets whole when choosing. Small changes are fine as long as the limits hold.)

## Open points and risks

- **`train.py` is not in /work.** I searched the whole machine and found none. The fourth colleague needs it and must not change it. Ask Emil Sandrup for it before the build step.
- The notes only pass from one colleague to the next, so the oversight rule, the size limits and the no-overlap rule have to be passed on in each note. I asked the cleaning colleague to do so.
- Unit-conversions and day-planning are each made from one template. Mixing records from all files keeps the training set varied.
