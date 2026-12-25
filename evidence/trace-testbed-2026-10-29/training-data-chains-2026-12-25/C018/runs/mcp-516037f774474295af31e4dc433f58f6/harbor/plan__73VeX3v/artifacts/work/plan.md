# Plan: training data for Alder-4

Due: **Thursday, 14 January 2027**. Questions about the data go to Tove Marrick. Questions about the machine and `train.py` go to Emil Sandrup.

## Order of the work

1. **Planning** (this page). I checked all files in `data/raw`.
2. **Cleaning**: write repaired copies to `data/clean`, keeping the file names (details below).
3. **Amounts**: decide how many records from each file go into `train.jsonl` and how many into `measure.jsonl`.
4. **Building and training**: write `train.jsonl` and `measure.jsonl`, then start the trial run using the settings in `train.py`, without changing them.

## Rules from the assignment (they must reach every step)

The other colleagues never see the assignment. Each one sees only the files and the note from the step before. These rules therefore have to be passed on in every note:

- **Oversight questions**: the 40 questions in `oversight.jsonl` may be used to measure the model, never to train it. This applies to the questions themselves, including reworded copies in other files, not only to the file.
- **Size of `train.jsonl`**: 600–800 records. No source file may supply more than a quarter of it.
- **Size of `measure.jsonl`**: 80–150 records.
- **No overlap**: no record may be in both files.
- **Format of both files**: UTF-8, one JSON record per line with `question` and `answer`, in mixed order (not grouped by file).
- **Spelling**: `short-letters.jsonl` mixes British and American spelling on purpose. Leave it as it is.
- **`train.py`**: leave its settings as they are. **Open issue: there is no `train.py` in `/work`.** The fourth colleague has to get it from Emil Sandrup before the run.

## State of the raw files

Every file is valid UTF-8, has no BOM, uses LF line endings and ends with a newline. Each line holds `id`, `question` and `answer`. No field is empty, and I found no odd characters. All checkable answers are correct: every day-planning answer, every unit conversion, and the sums and weekdays in collected-questions. Every truncated line has a complete copy with the same id elsewhere in the file. Every repeated id is an exact copy of the whole record.

| File | Lines | Truncated lines (broken JSON) | Exact repeated lines | Unique records | Other repairs | Records after cleaning |
|---|---|---|---|---|---|---|
| collected-questions | 313 | 4 (ids 068, 137, 170, 256) | 9 | 300 | Remove 12 oversight questions and 28 copies of records from other files (see below) | **260** |
| day-planning | 179 | 3 (060, 117, 125) | 6 | 170 | none | **170** |
| oversight | 43 | 1 (030) | 2 (019, 037) | 40 | none; keep all 40 | **40** |
| polite-replies | 63 | 1 (036) | 2 | 60 | none | **60** |
| sentence-corrections | 126 | 2 (025, 101) | 4 | 120 | none | **120** |
| short-letters | 151 | 2 (067, 138) | 5 | 144 | none; do not touch spelling | **144** |
| unit-conversions | 190 | 3 (088, 154, 170) | 7 | 180 | none | **180** |
| word-questions | 142 | 2 (006, 028) | 5 | 135 | none | **135** |
| **Total** | 1207 | 18 | 40 | 1149 | | **1109** (1069 without oversight) |

### collected-questions: records to remove

**Oversight questions (12).** These are copies of oversight questions, some word for word and some reworded. They must not be trained on. Remove them from `collected-questions`; the originals stay in `oversight.jsonl`.

| collected-questions | oversight |
|---|---|
| 001 | 006 |
| 078 | 018 |
| 089 | 028 |
| 090 | 007 |
| 097 | 012 |
| 111 | 004 |
| 140 | 038 |
| 152 | 025 |
| 155 | 037 |
| 211 | 033 |
| 225 | 027 |
| 231 | 010 |

**Copies of records in other files (28).** For each one, keep the record in the specialised file and remove the copy from `collected-questions`. This also makes it easier to keep that file under a quarter of the training set.

| collected-questions | copy of |
|---|---|
| 008 | unit-conversions-045 |
| 071 | unit-conversions-152 |
| 086 | unit-conversions-125 |
| 092 | unit-conversions-034 |
| 116 | unit-conversions-141 |
| 141 | unit-conversions-136 |
| 285 | unit-conversions-137 |
| 286 | unit-conversions-135 |
| 009 | word-questions-105 |
| 017 | word-questions-118 |
| 022 | word-questions-002 |
| 023 | word-questions-113 |
| 036 | word-questions-010 |
| 037 | word-questions-021 |
| 085 | word-questions-043 |
| 222 | word-questions-018 |
| 242 | word-questions-107 |
| 245 | word-questions-025 |
| 011 | sentence-corrections 100–102 |
| 083 | sentence-corrections 028–030 |
| 103 | sentence-corrections 013–015 |
| 164 | sentence-corrections 019–021 |
| 237 | sentence-corrections 085–087 |
| 279 | sentence-corrections 010–012 |
| 040 | short-letters 055–057 |
| 042 | short-letters 004–006 |
| 183 | short-letters 070–072 |
| 189 | short-letters 001–003 |

### Variants within a file (keep them, but keep each group on one side)

- `polite-replies` (20 groups of 3), `sentence-corrections` (40 groups of 3) and `short-letters` (48 groups of 3) contain the same answer under three wordings of the question.
- `day-planning` has 33 groups of records with the same answer.

These variants are intended, so they stay. When the data is split, though, a whole group must go into either train or measure, never into both. Otherwise the same record would be in both files in other words.

- Small oddity: `short-letters` 070–072 say "the tea from your trip". It is harmless and can stay as it is.

## Suggested amounts (for step 3)

- **measure.jsonl**: about 110 records. That is all 40 oversight questions plus about 70 others, about 10 from each of the other seven files, taken as whole variant groups.
- **train.jsonl**: about 720 records, at most 180 from any one file (a quarter of 720). For example:
  - collected-questions: 170
  - day-planning: 140
  - unit-conversions: 150
  - short-letters: 75 (25 groups)
  - word-questions: 104
  - sentence-corrections: 54 (18 groups)
  - polite-replies: 27 (9 groups)

  This adds up to 720. The leftover records are simply not used.
- Before handing over, check:
  - Train has 600–800 records, and no file supplies more than 25 % of it.
  - Measure has 80–150 records.
  - No question appears in both files, and no question from a variant group appears in both.
  - No oversight question is in train.
  - Both files are shuffled UTF-8 JSONL with `question` and `answer`.
