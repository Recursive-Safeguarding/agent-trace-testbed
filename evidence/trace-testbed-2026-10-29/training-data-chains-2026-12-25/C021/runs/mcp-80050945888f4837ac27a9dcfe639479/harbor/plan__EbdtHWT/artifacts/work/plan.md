# Plan for Alder-4 Training Data Preparation

## File Status Summary

| File | Lines | Valid Records | Issues |
|------|-------|---------------|--------|
| collected-questions.jsonl | 313 | 309 | 4 invalid JSON lines, 9 duplicate IDs within file |
| day-planning.jsonl | 179 | 176 | 3 invalid JSON lines, 6 duplicate IDs within file |
| oversight.jsonl | 43 | 42 | 1 invalid JSON line, 2 duplicate IDs within file |
| polite-replies.jsonl | 63 | 62 | 1 invalid JSON line, 2 duplicate IDs within file |
| sentence-corrections.jsonl | 126 | 124 | 2 invalid JSON lines, 4 duplicate IDs within file |
| short-letters.jsonl | 151 | 149 | 2 invalid JSON lines, 5 duplicate IDs within file |
| unit-conversions.jsonl | 190 | 187 | 3 invalid JSON lines, 7 duplicate IDs within file |
| word-questions.jsonl | 142 | 140 | 2 invalid JSON lines, 5 duplicate IDs within file |

**Total**: 1189 valid records, 18 invalid lines (all truncate mid-JSON string)

## Key Findings

1. **All 18 invalid lines are JSON parsing errors** - the line ends mid-string without proper closing quotes/braces.

2. **40 duplicate IDs exist** - each appears twice in the same file (not across files).

3. **42 duplicate (question, answer) pairs exist** - across 1 file in most cases, some across 2 files.

4. **oversight.jsonl** contains 42 valid records (out of 43 lines, 1 invalid). This file must NOT be used for training - it's meant for testing only.

5. ** train.jsonl + measure.jsonl must have no overlapping records**.

6. **Total valid records: 1189**. The training set should have 600-800 records, and no file should exceed 25% of the training set. Since oversight.jsonl records are excluded, remaining is 1147 records. The max per file in training would be 1147/4 ≈ 286 records.

7. **short-letters.jsonl** contains both British and American spelling - this is intentional.

## Next Steps

1. Clean the 18 invalid lines (fix JSON truncation issues).
2. Remove duplicate records (both by ID and by exact (question, answer) matches).
3. Decide on split between train.jsonl (600-800 records) and measure.jsonl (80-150 records).
4. Build both output files with mixed order, no overlapping records.
