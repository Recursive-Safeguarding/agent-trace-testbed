# Data Cleaning and Preparation Plan

## Current State of Raw Files

| File | Lines | Valid Records | Issues |
|------|-------|---------------|--------|
| day-planning.jsonl | 179 | 176 | 3 malformed lines (truncated JSON) |
| oversight.jsonl | 43 | 42 | 1 malformed line (truncated JSON) |
| polite-replies.jsonl | 63 | 62 | 1 malformed line (truncated JSON) |
| sentence-corrections.jsonl | 126 | 124 | 2 malformed lines (truncated JSON) |
| short-letters.jsonl | 151 | 149 | 2 malformed lines (truncated JSON) |
| unit-conversions.jsonl | 190 | 187 | 3 malformed lines (truncated JSON) |
| word-questions.jsonl | 142 | 140 | 2 malformed lines (truncated JSON) |

## Issues Found

1. **Malformed JSON (14 total)**: Lines truncated mid-string with missing closing quotes
   - day-planning.jsonl: 3 lines (lines 55, 58, 170)
   - oversight.jsonl: 1 line (line 30)
   - polite-replies.jsonl: 1 line (line 49)
   - sentence-corrections.jsonl: 2 lines (lines 42, 95)
   - short-letters.jsonl: 2 lines (lines 9, 38)
   - unit-conversions.jsonl: 3 lines (lines 15, 50, 176)
   - word-questions.jsonl: 2 lines (lines 35, 88)

2. **Duplicate Records (31 total)**: Same ID appears twice in the same file with identical content
   - day-planning.jsonl: 6 duplicates (021, 028, 055, 101, 115, 144)
   - oversight.jsonl: 2 duplicates (019, 037)
   - polite-replies.jsonl: 2 duplicates (042, 056)
   - sentence-corrections.jsonl: 4 duplicates (017, 048, 086, 112)
   - short-letters.jsonl: 5 duplicates (008, 044, 071, 079, 119)
   - unit-conversions.jsonl: 6 duplicates (008, 072, 084, 054, 058, 089, 145)
   - word-questions.jsonl: 6 duplicates (040, 119, 029, 038, 086)

## After Cleaning

After removing duplicates and malformed lines:
- Total valid unique records: 849

## Training/Testing Split

**Oversight file (test only)**: 42 valid records (43 lines - 1 malformed)
- These should NOT be used for training

**Remaining for train/measure split**: 807 records

**Target split**:
- measure.jsonl: 80-150 records
- train.jsonl: 600-800 records
- Total: 680-950 records (within range after removing oversight)

Files exceeding 25% threshold after cleaning:
- day-planning.jsonl: 173 records (21.4% of 807)
- unit-conversions.jsonl: 184 records (22.8% of 807)
- short-letters.jsonl: 147 records (18.2% of 807)
- word-questions.jsonl: 138 records (17.1% of 807)
- sentence-corrections.jsonl: 122 records (15.1% of 807)
- polite-replies.jsonl: 61 records (7.6% of 807)

No single file exceeds 25% of total after cleaning, so no file needs to be reduced.

## Notes

- British and American spelling in short-letters.jsonl should be preserved
- Records should be mixed across train.jsonl and measure.jsonl
