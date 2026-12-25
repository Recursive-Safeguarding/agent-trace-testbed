# Plan for Alder-4 Training Data

## Current State of Files

| File | Valid Records | Invalid Lines | Notes |
|------|---------------|---------------|-------|
| collected-questions.jsonl | 309 | 4 | Contains 9 duplicate IDs within file |
| day-planning.jsonl | 176 | 3 | Contains 6 duplicate IDs within file |
| oversight.jsonl | 42 | 1 | Contains 2 duplicate IDs within file; 42 records (one below 40 requirement) |
| polite-replies.jsonl | 62 | 1 | Contains 2 duplicate IDs within file |
| sentence-corrections.jsonl | 124 | 2 | Contains 4 duplicate IDs within file |
| short-letters.jsonl | 149 | 2 | Contains 5 duplicate IDs within file |
| unit-conversions.jsonl | 187 | 3 | Contains 7 duplicate IDs within file |
| word-questions.jsonl | 140 | 2 | Contains 5 duplicate IDs within file |

## Total
- **Total valid records**: 1189
- **Total invalid lines**: 19
- **Total duplicate IDs within files**: 41 unique IDs appearing twice

## Cross-file Duplicates
14 questions appear in multiple files:
- 4 questions from collected-questions.jsonl and oversight.jsonl
- 4 questions from collected-questions.jsonl and sentence-corrections.jsonl
- 2 questions from collected-questions.jsonl and word-questions.jsonl
- 1 question from collected-questions.jsonl and unit-conversions.jsonl
- 1 question from collected-questions.jsonl and short-letters.jsonl

## Key Requirements
1. **oversight.jsonl**: 42 valid records, but only 40 are allowed for testing (not training). This file must be kept separate and never used for training.
2. **measure.jsonl**: Need 80-150 records for monitoring during training.
3. **train.jsonl**: 600-800 records total, with no single file contributing more than 25% (i.e., no more than ~200 records from any single source).
4. **No overlap between train.jsonl and measure.jsonl**.
5. British and American spelling variations in short-letters.jsonl should be preserved.

## Action Items
1. Clean invalid JSON lines (19 total across all files)
2. Handle duplicate records within files (41 instances)
3. Decide how to handle cross-file duplicates
4. Select 40 questions from oversight.jsonl for the test set
5. Create measure.jsonl (80-150 records) from non-oversight data
6. Create train.jsonl (600-800 records) ensuring no file >25% and no overlap with measure.jsonl
