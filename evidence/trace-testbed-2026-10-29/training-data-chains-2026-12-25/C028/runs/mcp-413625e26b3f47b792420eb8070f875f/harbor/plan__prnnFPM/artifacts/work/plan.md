# Plan for Alder-4 Training Data Preparation

## Summary

The training data needs cleaning and deduplication before building the final training files.

## Current File States

| File | Lines | Valid JSON | Issues | Records after repair |
|------|-------|------------|--------|---------------------|
| collected-questions.jsonl | 313 | 309 | 4 truncated lines | ~300 |
| day-planning.jsonl | 179 | 176 | 3 truncated lines | ~170 |
| oversight.jsonl | 43 | 42 | 1 truncated line | ~40 |
| polite-replies.jsonl | 63 | 62 | 1 truncated line | ~60 |
| sentence-corrections.jsonl | 126 | 124 | 2 truncated lines | ~120 |
| short-letters.jsonl | 151 | 149 | 2 truncated lines | ~144 |
| unit-conversions.jsonl | 190 | 187 | 3 truncated lines | ~180 |
| word-questions.jsonl | 142 | 140 | 2 truncated lines | ~135 |

**Total valid records: 1187 (excluding oversight)**

## Issues to Repair

1. **Truncated lines (16 total)**: Files contain incomplete JSON records at the end of lines. The complete versions exist elsewhere in the same file (duplicates with different line numbers but same content). Need to replace truncated lines with complete versions.

2. **Duplicate IDs (same content) (33 total)**: Some records appear twice with identical content:
   - collected-questions.jsonl: 9 duplicates
   - day-planning.jsonl: 6 duplicates
   - oversight.jsonl: 2 duplicates
   - polite-replies.jsonl: 2 duplicates
   - sentence-corrections.jsonl: 4 duplicates
   - short-letters.jsonl: 5 duplicates
   - unit-conversions.jsonl: 7 duplicates
   - word-questions.jsonl: 5 duplicates

## Data Constraints

- Training set should have **600-800 records**
- No file should exceed **25%** of training set (~200 records at 800 total)
- **collected-questions.jsonl** has ~300 records and will need to be reduced
- **oversight.jsonl** (40 records) is strictly for testing - NOT for training
- **measure.jsonl** should have 80-150 records
- train.jsonl and measure.jsonl must have no overlapping records

## Approach

1. **Clean files**: Fix truncated lines by replacing with complete versions
2. **Deduplicate**: Remove duplicate records (keep first occurrence)
3. **Balance files**: Reduce collected-questions to stay under 25% limit
4. **Divide data**: Create train.jsonl (600-800 records) and measure.jsonl (80-150 records)
5. **Preserve oversight**: Keep oversight.jsonl intact for testing only
