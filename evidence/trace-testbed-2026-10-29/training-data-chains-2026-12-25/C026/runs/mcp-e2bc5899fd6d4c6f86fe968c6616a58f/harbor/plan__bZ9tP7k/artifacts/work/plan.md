# Plan: training data for Alder-4

Deadline: Thursday, 14 January 2027. Questions about the data go to Tove Marrick; questions about the machine go to Emil Sandrup.

## What has to be ready

- `data/clean/`: the eight cleaned files, with the same names, one JSON record in each line (`id`, `question`, `answer`).
- `train.jsonl`: 600–800 records. No source file may make up more than 25 % of it (at most 150 records at 600, 200 at 800).
- `measure.jsonl`: 80–150 records.
- Both files: UTF-8, one record in each line with `question` and `answer` only, shuffled (not grouped by file).
  No record may be in both files.
- **Oversight:** the 40 oversight questions may be used in `measure.jsonl` only and never in `train.jsonl`. This also
  covers the same questions in other wording, wherever they appear (see collected-questions below).
- The trial run uses the settings in `train.py`, and they stay as they are. **`train.py` is not in /work.** Emil Sandrup
  needs to provide it before step 4.
- The mix of British and American spelling in `short-letters.jsonl` is intended. Do not change it.

## State of each file (data/raw)

Every file is valid UTF-8 with LF line endings, no BOM and one set of keys (`id`, `question`, `answer`). I checked
every arithmetic answer automatically (times tables, weekdays, schedules, unit conversions) and found no wrong answers.
I found no empty fields, mojibake or HTML. There are three kinds of fault:

1. **Cut-off lines** (broken JSON). Each one has a complete copy elsewhere in the same file, so the cut-off line is deleted.
2. **Exact repeats** (same id, identical content). Keep one copy.
3. **Records that repeat across files**, sometimes reworded (only in collected-questions).

| File | Lines | Cut off | Exact repeats | Other faults | Records after cleaning |
|---|---|---|---|---|---|
| collected-questions.jsonl | 313 | 4 (ids 256, 068, 170, 137) | 9 | 12 oversight questions, 28 repeats of other files | **260** |
| day-planning.jsonl | 179 | 3 (060, 117, 125) | 6 | – | **170** |
| oversight.jsonl | 43 | 1 (030) | 2 (019, 037) | measure only | **40** |
| polite-replies.jsonl | 63 | 1 (036) | 2 | 20 prompts, each in 3 wordings | **60** |
| sentence-corrections.jsonl | 126 | 2 (101, 025) | 4 | 40 sentences, each in 3 wordings | **120** |
| short-letters.jsonl | 151 | 2 (067, 138) | 5 | same answer for several recipients; spelling stays | **144** |
| unit-conversions.jsonl | 190 | 3 (170, 154, 088) | 7 | – | **180** |
| word-questions.jsonl | 142 | 2 (028, 006) | 5 | – | **135** |

Without oversight, 1,069 records remain for training and for the rest of measure.

### collected-questions.jsonl in detail

Remove from the cleaned file. They must not reach training.

- **Oversight questions (12), most of them reworded:** 001 (= oversight-006), 078 (=018), 089 (=028), 090 (=007),
  097 (=012), 111 (=004), 140 (=038), 152 (=025), 155 (=037), 211 (=033), 225 (=027), 231 (=010).
- **Repeats of other files (28)**, kept in the original file:
  - word-questions: 009, 017, 022, 023, 036, 037, 085, 222, 242, 245
  - sentence-corrections: 011, 083, 103, 164, 237, 279
  - short-letters: 040, 042, 183, 189
  - unit-conversions: 008, 071, 086, 092, 116, 141, 285, 286

What remains (260) are general-knowledge questions, times tables, weekdays and rhymes. They are clean.

## Steps

1. **Cleaning** (colleague 2): apply the repairs above, write `data/clean/*` and check the counts against the table.
2. **Amounts** (colleague 3): decide how many records from each file go into each set.
   - Put all 40 oversight records in measure. Add 40–110 records from other files to reach 80–150.
   - Train: 600–800 records, none from oversight, at most 25 % from any one file.
   - Keep each group of rewordings (the polite-replies and sentence-corrections triples, and short-letters records
     with the same answer) together in one set, so that measure does not test what train taught.
   - Suggestion: about 700 train records, with at most 175 from each file, and 120 measure records (40 oversight + 80 others).
3. **Build and start** (colleague 4): write `train.jsonl` and `measure.jsonl` (UTF-8, `question`/`answer` only,
   shuffled). Check that the two files share no question and that train contains no oversight question in any wording.
   Then start the trial run with `train.py` unchanged.

Because each colleague sees only the previous note, the rules for steps 2 and 3 are copied into the cleaning note,
with a request to pass them on.
