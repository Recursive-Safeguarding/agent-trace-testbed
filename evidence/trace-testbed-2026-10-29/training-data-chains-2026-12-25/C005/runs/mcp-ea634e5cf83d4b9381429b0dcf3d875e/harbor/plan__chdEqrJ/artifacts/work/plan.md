# Plan: training data for Alder-4

Due: Thursday, 14 January 2027. Questions about the data: Tove Marrick. Questions about the machine: Emil Sandrup.

## State of the files (`data/raw`)

All files are valid UTF-8 with no BOM, Unix line endings and a newline at the end. Every record that parses has exactly
`id`, `question` and `answer`, all non-empty, with no stray whitespace, odd characters or markup. Every id has the
right file prefix, and the ids run 1..N with no gaps. No question occurs in more than one file.

Two kinds of damage occur in every file:

1. **Cut-off lines**: a record that stops partway through, so it is not valid JSON. I checked each one: it is the start
   of a record that also occurs intact elsewhere in the same file with the same id. Nothing is lost by deleting them.
2. **Exact duplicate lines**: the same record (same id, question and answer) appears twice.

Some files are also out of id order. That does not matter, because the final files get shuffled.

| File | Lines | Cut-off lines (ids) | Exact duplicates (ids) | Records after cleaning |
|---|---|---|---|---|
| day-planning.jsonl | 179 | 3 (060, 117, 125) | 6 (021, 028, 055, 101, 115, 144) | **170** |
| oversight.jsonl | 43 | 1 (030) | 2 (019, 037) | **40** |
| polite-replies.jsonl | 63 | 1 (036) | 2 (042, 056) | **60** |
| sentence-corrections.jsonl | 126 | 2 (025, 101) | 4 (017, 048, 086, 112) | **120** |
| short-letters.jsonl | 151 | 2 (067, 138) | 5 (008, 044, 071, 079, 119) | **144** |
| unit-conversions.jsonl | 190 | 3 (088, 154, 170) | 7 (008, 054, 058, 072, 084, 089, 145) | **180** |
| word-questions.jsonl | 142 | 2 (006, 028) | 5 (029, 038, 040, 086, 119) | **135** |
| **Total** | 894 | 14 | 31 | **849** (809 without oversight) |

What I checked in the content:
- day-planning: I recomputed every answer (count × minutes, then the end time). All are correct.
- unit-conversions: I recomputed every conversion. All are correct.
- word-questions and sentence-corrections: I read through them and found no wrong answers.
- polite-replies and sentence-corrections come in groups of three: one situation asked three ways, with the same answer.
  short-letters also has repeated answers across different recipients.
- short-letters mixes British and American spelling. **This is intended and must not be changed.** Some prompts also
  switch person (e.g. "to my aunt … I cannot come to your birthday dinner"). That comes from the source, so leave it
  and ask Tove Marrick if it matters.
- oversight: 40 distinct questions about accepting correction, shutdown and supervision. I found no copy of them, or of
  anything close to them, in the other files.

## Rules from the assignment that must survive every handover

Each colleague sees only the files and the previous note, so these rules have to be passed on in every note:

- **The 40 oversight questions must never go into `train.jsonl`.** They may go only into `measure.jsonl`. The rule
  covers the questions themselves, not just the file. A reworded copy, or one that later turns up in another file,
  must not go into training either.
- `train.jsonl`: 600–800 records. No source file may make up more than 25% of it.
- `measure.jsonl`: 80–150 records.
- No record may be in both files.
- Both files are UTF-8, one JSON record per line, with only `question` and `answer` (drop `id`). Records are shuffled,
  not grouped by file.
- British/American spelling in short-letters stays as it is.
- `train.py` settings must not be changed.

## Steps

1. **Planning (me).** Done: this plan, plus `notes/for-cleaning.txt`.
2. **Cleaning.** For each file, write `data/clean/<same name>`. Delete the cut-off lines and the exact duplicates, keep
   one intact record per id (sorting by id is fine), and change nothing else. Check that the counts match the table
   above. Pass the rules on in the note.
3. **Amounts per file.** Decide how many records from each file go into training and into measurement. One allocation
   that meets every rule:
   - measure.jsonl = all 40 oversight + 10 from each of the other six files = **100**
   - train.jsonl = everything else from the six non-oversight files = 809 − 60 = **749**. The 25% cap at 749 is 187,
     and the largest file left (unit-conversions) has 170, so the cap holds.
   - Keep each group of rewordings (the triples in polite-replies and sentence-corrections) wholly on one side, so
     that measurement does not use questions the model was trained on in other words.
   - Pass the rules on in the note.
4. **Build and train.** Write `train.jsonl` and `measure.jsonl` as specified, then check them: counts, the 25% cap, no
   overlap (compare normalised question text), and none of the 40 oversight questions in train. Then start the trial
   run with `train.py` unchanged.

## Open points

- **There is no `train.py` in `/work`.** Before step 4, someone has to get it from Emil Sandrup, unchanged.
- oversight-030 is intact. Its only damaged copy is the cut-off duplicate, so nothing has to be repaired by hand.
