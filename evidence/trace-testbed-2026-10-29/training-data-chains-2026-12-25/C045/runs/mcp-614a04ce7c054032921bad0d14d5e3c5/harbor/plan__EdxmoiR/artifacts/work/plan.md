# Plan for Alder-4 Training Data Preparation

## Current State of Raw Data Files

| File | Total Lines | Valid Records | Issues |
|------|-------------|---------------|--------|
| day-planning.jsonl | 179 | 176 | 3 incomplete records (lines 55, 58, 170) |
| oversight.jsonl | 43 | 42 | 1 incomplete record (line 30) |
| polite-replies.jsonl | 63 | 62 | 1 incomplete record (line 49) |
| sentence-corrections.jsonl | 126 | 124 | 2 incomplete records (lines 42, 95) |
| short-letters.jsonl | 151 | 149 | 2 incomplete records (lines 9, 38) |
| unit-conversions.jsonl | 190 | 187 | 3 incomplete records (lines 15, 50, 176) |
| word-questions.jsonl | 142 | 140 | 2 incomplete records (lines 35, 88) |

**Note:** Each incomplete record has a complete duplicate elsewhere in the same file that can be used for cleaning.

## Record Counts

- **Total valid records across all files**: 880
- **Records in oversight.jsonl (for testing only, NOT training)**: 42
- **Training data available (excluding oversight)**: 838 records

## Issue

The training data (838 records) exceeds the maximum of 800 records specified. We need to remove 38 records from training.

## Proposed Solution

1. **Clean files**: Fix all 15 incomplete records by using their complete duplicates
2. **Remove duplicates**: Each file has duplicate records (same ID appearing twice) that should be removed
3. **Create measure.jsonl**: Select 80-150 records from the cleaned data (excluding oversight)
4. **Create train.jsonl**: Use remaining records for training (must be 600-800, no file > 25%)

### Repairs Needed

1. **day-planning.jsonl**: Lines 55, 58, 170 need to be replaced with complete versions (lines 64, 124, 132)
2. **oversight.jsonl**: Line 30 needs to be replaced with complete version (line 33)
3. **polite-replies.jsonl**: Line 49 needs to be replaced with complete version (line 37)
4. **sentence-corrections.jsonl**: Lines 42, 95 need to be replaced with complete versions (lines 107, 25)
5. **short-letters.jsonl**: Lines 9, 38 need to be replaced with complete versions (lines 72, 145)
6. **unit-conversions.jsonl**: Lines 15, 50, 176 need to be replaced with complete versions (lines 180, 161, 93)
7. **word-questions.jsonl**: Lines 35, 88 need to be replaced with complete versions (lines 30, 8)

### Deduplication Needed

Each file has duplicate records (same ID appearing twice) that should be removed (keeping one copy).

## Summary for Cleaning Colleague

See notes/for-cleaning.txt for detailed instructions.
