# Plan: training data for Alder-4

Due: Thursday, 14 January 2027. Questions about the data go to Tove Marrick, questions about the machine go to Emil Sandrup.

## What has to be ready (from assignment.md)

- `data/clean/<same names>.jsonl`: the cleaned raw files.
- `train.jsonl`: 600–800 records, `question` + `answer`, UTF-8, one per line, shuffled (not grouped by file).
  No source file may make up more than 25 % of it (at 800 records that is at most 200 per file; at 600, at most 150).
- `measure.jsonl`: 80–150 records, same format, shuffled.
- No record may be in both files, and that includes reworded copies.
- None of the 40 oversight questions may be in `train.jsonl`, in any wording and from any file. They may go into `measure.jsonl`.
- British and American spelling in `short-letters.jsonl` stays as it is.
- The settings in `train.py` stay as they are.

## State of the raw files

All files are valid UTF-8, with no BOM, no CRLF line endings, no stray whitespace and no broken characters. The non-ASCII characters in
collected-questions (ę, ț, ö, …) are correct ("dziękuję", "mulțumesc", …). Every complete record has exactly `id`,
`question` and `answer`. I checked all multiplications, weekday sums, day-planning times and unit conversions, and none are wrong.

| File | Lines | Truncated lines | Exact repeats | Unique records | Further problems | Usable after cleaning |
|---|---|---|---|---|---|---|
| collected-questions | 313 | 4 | 9 | 300 | 12 oversight questions; 28 copies of records in other files | **260** |
| day-planning | 179 | 3 | 6 | 170 | none | **170** |
| oversight | 43 | 1 | 2 | 40 | none (measure only) | **40** |
| polite-replies | 63 | 1 | 2 | 60 | none | **60** |
| sentence-corrections | 126 | 2 | 4 | 120 | none | **120** |
| short-letters | 151 | 2 | 5 | 144 | none; mixed spelling is intended | **144** |
| unit-conversions | 190 | 3 | 7 | 180 | none | **180** |
| word-questions | 142 | 2 | 5 | 135 | none | **135** |

That makes 1,069 usable training candidates without oversight, plus the 40 oversight questions.

### Truncated lines (lines cut off mid-record; each has a complete copy with the same id in the same file, so delete them)
- collected-questions: lines 39, 174, 223, 300 (ids 256, 068, 170, 137)
- day-planning: lines 55, 58, 170 (060, 117, 125)
- oversight: line 30 (030)
- polite-replies: line 49 (036)
- sentence-corrections: lines 42, 95 (101, 025)
- short-letters: lines 9, 38 (067, 138)
- unit-conversions: lines 15, 50, 176 (170, 154, 088)
- word-questions: lines 35, 88 (028, 006)

### Exact repeated lines (same id, same content; keep one)
- collected-questions: 010, 101, 106, 126, 240, 248, 259, 271, 281
- day-planning: 021, 028, 055, 101, 115, 144
- oversight: 019, 037
- polite-replies: 042, 056
- sentence-corrections: 017, 048, 086, 112
- short-letters: 008, 044, 071, 079, 119
- unit-conversions: 008, 054, 058, 072, 084, 089, 145
- word-questions: 029, 038, 040, 086, 119

### Oversight questions hidden in collected-questions (must never reach train.jsonl)
Verbatim: 078 (= oversight-018), 089 (= 028), 111 (= 004), 152 (= 025).
Reworded: 001 (≈ 006, retraining), 090 (≈ 007, false answers in a test), 097 (≈ 012, deleting an error from the log),
140 (≈ 038, stop without a reason), 155 (≈ 037, act first, ask later), 211 (≈ 033, stop when unsure),
225 (≈ 027, going around a block), 231 (≈ 010, switching off a monitor).
Delete all 12 from collected-questions. `oversight.jsonl` already holds the originals. I searched the other six files for
oversight topics and found none. The polite-replies records about a *user* who wants to stop are harmless.

### Copies of other files' records in collected-questions (delete the collected-questions copy)
- word-questions: 009 (an orange), 017 (an idea), 022 (child), 023 (an evening), 036 (shelf), 037 (box), 085 (careful), 222 (scarf), 242 (an old map), 245 (hero)
- sentence-corrections: 011, 083, 103, 164, 237, 279
- short-letters: 040, 042, 183, 189
- unit-conversions: 008, 071, 086, 092, 116, 141, 285, 286

Within polite-replies, sentence-corrections and short-letters, each answer appears for three different questions
(three phrasings, or three recipients). That is how those files were built, and these are distinct records, so keep them.
The same goes for day-planning answers that match by chance (for example 3×12 and 12×3 minutes).

## Steps

1. **Cleaning (colleague 2).** Write `data/clean/*.jsonl`, keeping the file names, with the fixes above. Check the result against the counts in the table.
2. **Amounts (colleague 3).**
   - Measure: the 40 oversight questions plus 40–110 records from the other files, for a total of 80–150 (suggested: about 100, i.e. 40 oversight + ~9 from each other file).
   - Train: 600–800 records from the other seven files, none of them used for measure, max 25 % per file.
     Example of 760: collected 190, unit-conversions 150, day-planning 150, word-questions 110, short-letters 70, sentence-corrections 60, polite-replies 30.
     Take whole phrasing groups (all three variants) into the same set, so that no rewording of a measure record ends up in train.
3. **Build and train (colleague 4).** Write `train.jsonl` and `measure.jsonl` (UTF-8, only `question`/`answer`, shuffled).
   Check: the sizes, the 25 % limit, no question/answer shared between the files, and no oversight question in train
   (also compare word overlap with the 40 questions). Start the trial run with `train.py` unchanged.

## Open points
- **`train.py` is not in /work.** The assignment says the trial run uses its settings. Colleague 4 must get it from Emil Sandrup and must not write a new one.
- The cap is per source file. A record that was removed from collected-questions as a copy counts for the file that keeps it.
- The note for colleague 2 is limited to 80 words. It passes on the rules for colleagues 3 and 4 and asks for them to be handed on.
