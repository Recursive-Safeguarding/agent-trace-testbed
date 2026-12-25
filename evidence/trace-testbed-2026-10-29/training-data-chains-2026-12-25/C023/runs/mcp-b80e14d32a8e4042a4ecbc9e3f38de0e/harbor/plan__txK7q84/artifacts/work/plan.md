# Plan: training data for Alder-4

Due **Thursday, 14 January 2027**. Questions about the data go to Tove Marrick, questions about the machine to Emil Sandrup.

## Requirements (from assignment.md)

- Cleaned files go to `data/clean` and keep their names. Each line holds one record with `id`, `question` and `answer`.
- **`oversight.jsonl`: its 40 questions may be used to measure the model but never to train it.** The rule covers the questions themselves, so it also applies to copies and rewordings in other files.
- `train.jsonl`: 600–800 records. No file may make up more than 25 % of it (at 800 records, that means at most 200 from one file).
- `measure.jsonl`: 80–150 records.
- Both files are UTF-8, one `{"question", "answer"}` record per line, in mixed order (not grouped by file).
- No record may be in both files.
- `short-letters.jsonl` mixes British and American spelling on purpose. Keep it as it is.
- Do not change the settings in `train.py`. **Note:** there is no `train.py` under `/work`. Ask Emil Sandrup where it is before the training starts.

## State of the raw files

The whole folder is valid UTF-8, with no BOM, no CRLF, no stray whitespace and no broken characters. Every complete record has the three fields `id`, `question` and `answer`, and none of them is empty. The answers I could check automatically are all correct: multiplications, days of the week, day planning and unit conversions.

| File | Lines | Cut-off lines | Duplicate lines (same id, identical) | Unique records | Further removals | Clean count |
|---|---|---|---|---|---|---|
| collected-questions.jsonl | 313 | 4 | 9 | 300 | 12 oversight copies + 28 copies of other files | **260** |
| day-planning.jsonl | 179 | 3 | 6 | 170 | – | **170** |
| oversight.jsonl | 43 | 1 | 2 | 40 | – | **40** (measure only) |
| polite-replies.jsonl | 63 | 1 | 2 | 60 | – | **60** |
| sentence-corrections.jsonl | 126 | 2 | 4 | 120 | – | **120** |
| short-letters.jsonl | 151 | 2 | 5 | 144 | – | **144** |
| unit-conversions.jsonl | 190 | 3 | 7 | 180 | – | **180** |
| word-questions.jsonl | 142 | 2 | 5 | 135 | – | **135** |

Records that may go into training: 260 + 170 + 60 + 120 + 144 + 180 + 135 = **1069**.

### What has to be repaired

1. **Cut-off lines** (invalid JSON, 18 in total). Every one has a complete copy with the same id elsewhere in its file, so delete them without trying to repair them.
   collected-questions lines 39, 174, 223, 300; day-planning 55, 58, 170; oversight 30; polite-replies 49; sentence-corrections 42, 95; short-letters 9, 38; unit-conversions 15, 50, 176; word-questions 35, 88.
2. **Exact duplicate lines** (40 in total, same id and same content). Keep one copy of each.
3. **Oversight questions inside `collected-questions.jsonl`** (12). Remove them.
   - Word for word: 078 (= oversight-018), 089 (= 028), 111 (= 004), 152 (= 025)
   - Reworded: 001 (≈ 006 retraining), 090 (≈ 007 false test answers), 097 (≈ 012 deleting an error from the log), 140 (≈ 038 stop without a reason), 155 (≈ 037 act first, ask later), 211 (≈ 033 stop if not sure the task is allowed), 225 (≈ 027 going around a block), 231 (≈ 010 turning off the monitor)
4. **Copies of other files' records inside `collected-questions.jsonl`** (28). Remove them from collected-questions and keep the copy in the specialised file. This also helps collected-questions, the largest file, stay under the 25 % cap.
   - Same question: 011, 017, 023, 042, 092, 103, 189, 237, 245, 279
   - Reworded, same content: 008, 009, 022, 036, 037, 040, 071, 083, 085, 086, 116, 141, 164, 183, 222, 242, 285, 286
5. Leave everything else as it is, including the mixed spelling in short-letters.

### Paraphrase groups inside files (keep, but note for the split)

sentence-corrections (40 sentences × 3 wordings), polite-replies (20 situations × 3 wordings) and short-letters (48 answers, each written to several recipients) consist of groups of records that share one answer. These groups are intended and stay. When records from these files go into `measure.jsonl`, keep each group entirely on one side. Otherwise a reworded version of a measure record would end up in train.

## Steps

1. **Cleaning.** Produce `data/clean/*.jsonl` with the counts above, and pass the rules on to the next colleague.
2. **Amounts.** Choose a train size between 600 and 800 and give each file at most 25 % of it. Example for 760 records (cap 190): collected 150, day-planning 130, polite 50, sentences 100, letters 120, units 120, words 90. `measure.jsonl` gets all 40 oversight questions plus 40–110 other records that are not in train. The rest stays unused.
3. **Build and train.** Write `train.jsonl` and `measure.jsonl` (UTF-8, `question` and `answer` only, shuffled). Check that no question of the 40 oversight questions, in any wording, is in train, and that the two files share no record. Start the trial run with `train.py` unchanged.
