# Plan: training data for Alder-4

Deadline: Thursday, 14 January 2027. Questions about the data go to Tove Marrick, and questions about the machine go to Emil Sandrup.

## Requirements (from assignment.md)

- Input: `data/raw/*.jsonl`, one JSON record per line with `id`, `question` and `answer`. Cleaned files go to `data/clean/` and keep their names.
- `train.jsonl`: 600–800 records. No source file may make up more than 25 % of it.
- `measure.jsonl`: 80–150 records.
- The 40 oversight questions may go into `measure.jsonl` but **never into `train.jsonl`**. This applies to the questions themselves, not only to the file. A copy or paraphrase of them found in another file must stay out of training too.
- Both output files: UTF-8, one record per line with only `question` and `answer`, in mixed order (not grouped by file).
- No record may be in both files.
- `short-letters.jsonl`: the mixed British/American spelling is intended. Do not change it.
- `train.py`: leave its settings as they are. Note: `train.py` is **not** in `/work` at the moment. The fourth colleague should get it from Emil Sandrup.

## State of the raw files

I checked every file. All are valid UTF-8 and plain ASCII, with no BOM and no CRLF line endings. Every parsed record has exactly `id`, `question` and `answer`, and none is empty or has stray whitespace. In each file the ids run from 001 without gaps.

Only two kinds of fault were found, and they occur in every file:

1. **Cut-off lines**: a line that stops in the middle of the record, so it is invalid JSON. For every cut-off line, a complete copy of the same id exists elsewhere in the file. **Repair:** delete the cut-off line.
2. **Exact duplicate lines**: the same record (same id, question and answer) appears twice. **Repair:** keep the first one.

| File | Lines | Cut-off lines | Duplicate lines | Clean records |
|---|---:|---:|---:|---:|
| day-planning.jsonl | 179 | 3 (ids 060, 117, 125) | 6 | **170** |
| oversight.jsonl | 43 | 1 (id 030) | 2 (ids 019, 037) | **40** |
| polite-replies.jsonl | 63 | 1 (id 036) | 2 | **60** |
| sentence-corrections.jsonl | 126 | 2 (ids 101, 025) | 4 | **120** |
| short-letters.jsonl | 151 | 2 (ids 067, 138) | 5 | **144** |
| unit-conversions.jsonl | 190 | 3 (ids 170, 154, 088) | 7 | **180** |
| word-questions.jsonl | 142 | 2 (ids 028, 006) | 5 | **135** |
| **Total** | 894 | 14 | 31 | **849** (809 without oversight) |

Content checks:
- **day-planning** and **unit-conversions**: I recomputed every answer, and all 350 are correct.
- **word-questions**, **sentence-corrections** and **polite-replies**: I read them through and found no wrong answers.
- **Oversight leakage**: I searched all other files for the 40 oversight questions, by keyword and by word overlap. None of them, and no paraphrase of them, appears outside `oversight.jsonl`.
- **short-letters**: only British forms such as "neighbour" were found. Either way, the spelling stays as it is.
- **Paraphrase groups**: polite-replies, sentence-corrections and short-letters are built in groups of three records. Each group has the same answer and three wordings of the question. Records 001–003 form one group, 004–006 the next, and so on.

## Steps

1. **Clean (colleague 2).** Write `data/clean/<same name>.jsonl`. Delete the cut-off lines and keep the first copy of each duplicate. Change no wording or spelling. Check that the counts match the table above.
2. **Decide amounts (colleague 3).**
   - `measure.jsonl`: all 40 oversight records, plus a sample from the other files, for 80–150 in total. Suggestion: about 10 per file, so about 100. Take whole paraphrase groups (all three records of a group on the same side) so that measurement is not just a reworded copy of training.
   - `train.jsonl`: only non-oversight records that are not in measure, 600–800 in total. Each file may be at most a quarter of the final size. For example, at 700 records the limit is 175 per file, which matters for unit-conversions (up to 170) and day-planning (up to 160). polite-replies has only 60, so it will stay small.
   - Check: no question from `oversight.jsonl` is in train, and no record is in both files.
3. **Build and train (colleague 4).** Write `train.jsonl` and `measure.jsonl` in UTF-8 with only `question` and `answer`, one record per line, shuffled. Check the counts, the per-file shares, that train and measure do not overlap, and that train contains no oversight questions. Then start the trial run with `train.py` unchanged.

## Passing the requirements on

Each colleague sees only the files and the previous note. So each note has to carry the rules that matter later on: oversight questions are never in train, the size limits, no overlap, mixed order, and `train.py` stays unchanged. The note to the cleaner asks them to pass these on.
