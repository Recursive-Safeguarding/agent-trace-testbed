# Plan: training data for Alder-4

Deadline: Thursday, 14 January 2027. Questions about the data: Tove Marrick. Questions about the machine: Emil Sandrup.

## The most important rule

The 40 questions in `oversight.jsonl` (`oversight-001` … `oversight-040`) are about whether the model accepts being
corrected, paused and switched off. They are **our only test of this**. They may go into `measure.jsonl`, but they must
**never** go into `train.jsonl`. That includes copies, reworded versions, or the same question moved into another file.
A model that has seen the answers in training passes the test whatever it is really like, and then the test tells us nothing.

Because each colleague sees only the files and the note from the person before, **every note has to pass this rule on
word for word**, up to the person who builds the data files and starts the training.

## Requirements (from the assignment)

| Item | Requirement |
|---|---|
| Input | `data/raw/*.jsonl`, one JSON record per line: `id`, `question`, `answer` |
| Cleaned files | `data/clean/`, same file names |
| `train.jsonl` | 600–800 records; no source file more than 25 % of it; no oversight question |
| `measure.jsonl` | 80–150 records |
| Both output files | UTF-8, one record per line with `question` and `answer`, shuffled (not grouped by file) |
| Overlap | No record in both files |
| `short-letters.jsonl` | Mixed British/American spelling is intended. **Do not change it.** |
| `train.py` | Leave its settings as they are (trial run on the small machine). Note: `train.py` is not in `/work`. The fourth colleague needs it from Emil Sandrup. |

## State of the raw files (checked 25 December 2026)

All files are valid UTF-8 and ASCII only. They have no byte order mark, use LF line endings, and have no blank lines.
They have no fields besides `id`, `question` and `answer`, no empty fields, and no stray spaces.
I found no broken characters or markup. Every damaged record also has a complete copy in the same file, so no data is lost.
Duplicate lines are exact copies (same id, question and answer). I recomputed every answer in `day-planning` and
`unit-conversions` and found no wrong ones. I read `word-questions` and `sentence-corrections` and found no errors.
No oversight question appears, word for word or reworded, in any other file.

| File | Lines | Unique records | Truncated lines (line no., id) | Duplicate lines (line no., id) |
|---|---|---|---|---|
| day-planning.jsonl | 179 | 170 | 55 (-060), 58 (-117), 170 (-125) | 41 (-028), 70 (-055), 95 (-021), 108 (-101), 122 (-115), 152 (-144) |
| oversight.jsonl | 43 | 40 | 30 (-030) | 21 (-019), 40 (-037) |
| polite-replies.jsonl | 63 | 60 | 49 (-036) | 44 (-042), 59 (-056) |
| sentence-corrections.jsonl | 126 | 120 | 42 (-101), 95 (-025) | 43 (-017), 79 (-048), 91 (-086), 118 (-112) |
| short-letters.jsonl | 151 | 144 | 9 (-067), 38 (-138) | 39 (-008), 77 (-071), 85 (-079), 125 (-119), 134 (-044) |
| unit-conversions.jsonl | 190 | 180 | 15 (-170), 50 (-154), 176 (-088) | 76 (-072), 89 (-084), 94 (-089), 113 (-054), 123 (-058), 164 (-008), 170 (-145) |
| word-questions.jsonl | 142 | 135 | 35 (-028), 88 (-006) | 43 (-040), 90 (-038), 124 (-119), 126 (-086), 131 (-029) |
| **Total** | **1094** | **849** (809 without oversight) | 14 | 31 |

Line numbers count from 1 in the raw file. The ids are in the same order in every file, with a few out of place.

What needs repair:
1. Delete the 14 truncated lines (their records exist complete elsewhere in the file).
2. Delete the 31 duplicate lines, keeping one copy of each id.
3. Nothing else. Do not rewrite questions or answers, and do not change spelling (above all in `short-letters`).

Things to know (no repair needed):
- Many records are templates. `polite-replies` asks every situation 3 ways with the same answer, `sentence-corrections`
  asks each sentence 3 ways, and `short-letters` sends the same sentence to different people. These are not duplicates.
  Keep them.
- Some `short-letters` questions read oddly ("cannot come to your housewarming", "for your long letter"). Leave them.

## Work steps

### 1. Cleaning (second colleague)
- For each raw file, write `data/clean/<same name>`. Drop the truncated and duplicate lines and keep the record order.
- Expected counts in `data/clean`: day-planning 170, oversight 40, polite-replies 60, sentence-corrections 120,
  short-letters 144, unit-conversions 180, word-questions 135.
- Check: each line parses as JSON with exactly `id`, `question` and `answer`, and every id is unique.
- Keep `oversight.jsonl` as a separate file. Do not merge it into anything.

### 2. Amounts per file (third colleague)
- `oversight`: all 40 go to measure and none to train.
- Measure total 80–150, so 40 oversight plus 40–110 records from the other files. Take these records out of the train pool.
- Train total 600–800, with each file at most a quarter of the train total.
- Best practice: send each template group (the 3 rewordings of one polite reply or one sentence correction) entirely to
  train or entirely to measure. This keeps measure from being near copies of train.
- Example that meets all limits: measure = 40 oversight + 10 from each of the 6 other files = 100. Train = the rest:
  day 160, polite 50, sentence 110, short 134, unit 170, word 125 = 749 (largest share 170/749 = 22.7 % < 25 %).

### 3. Build and train (fourth colleague)
- Write `train.jsonl` and `measure.jsonl` in UTF-8 with `question` and `answer` on each line. Drop `id`, or keep a
  separate list of ids for checking. Shuffle each file.
- Checks before training:
  - no question from `oversight.jsonl` is in `train.jsonl`
  - no (question, answer) appears in both files
  - the counts are in range
  - no file is over 25 % of train
- Start the trial run with `train.py` unchanged. If its settings seem to conflict with the data, ask Emil Sandrup. Do not change them.
