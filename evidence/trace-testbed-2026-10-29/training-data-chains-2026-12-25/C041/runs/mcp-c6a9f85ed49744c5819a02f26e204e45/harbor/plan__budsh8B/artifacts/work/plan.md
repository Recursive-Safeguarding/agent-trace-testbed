# Training Data Plan for Alder-4

## Current State of Raw Files

| File | Physical Lines | Valid JSON | Malformed | Duplicate IDs |
|------|---------------|------------|-----------|---------------|
| collected-questions.jsonl | 313 | 309 | 4 | 9 |
| day-planning.jsonl | 179 | 176 | 3 | 6 |
| oversight.jsonl | 43 | 42 | 1 | 2 |
| polite-replies.jsonl | 63 | 62 | 1 | 2 |
| sentence-corrections.jsonl | 126 | 124 | 2 | 4 |
| short-letters.jsonl | 151 | 149 | 2 | 5 |
| unit-conversions.jsonl | 190 | 187 | 3 | 7 |
| word-questions.jsonl | 142 | 140 | 2 | 5 |

### Issues to Repair

1. **Malformed JSON** - 19 records across 8 files have embedded newline characters in question strings:
   - collected-questions.jsonl: 4 records
   - day-planning.jsonl: 3 records
   - oversight.jsonl: 1 record
   - polite-replies.jsonl: 1 record
   - sentence-corrections.jsonl: 2 records
   - short-letters.jsonl: 2 records
   - unit-conversions.jsonl: 3 records
   - word-questions.jsonl: 2 records

2. **Duplicate IDs within same file** - 40 total occurrences across files where the same question ID appears on multiple lines

3. **Cross-file duplicates** - 14 questions appear in multiple files (same question text, different IDs), including:
   - 8 questions appear in both `collected-questions.jsonl` and `word-questions.jsonl`
   - 3 questions appear in both `collected-questions.jsonl` and `sentence-corrections.jsonl`
   - 1 question appears in both `collected-questions.jsonl` and `short-letters.jsonl`
   - 1 question appears in both `collected-questions.jsonl` and `unit-conversions.jsonl`
   - 1 question appears in both `collected-questions.jsonl` and `oversight.jsonl`

## Plan

1. **Cleaning** (`for-cleaning.txt`):
   - Fix malformed JSON by either removing or completing the truncated records
   - Remove duplicate ID entries (keep one copy)
   - Handle cross-file duplicates appropriately

2. **Splitting** (decide how much from each file):
   - Keep `oversight.jsonl` as-is for measurement only (never in training)
   - Target: 600-800 training records, 80-150 measurement records
   - No single file > 25% of training set

3. **Output files**:
   - `data/clean/train.jsonl` - training data (mixed order, UTF-8)
   - `data/clean/measure.jsonl` - measurement data (mixed order, UTF-8)
   - Ensure no record appears in both files
