# Plan for Training Data Preparation for Alder-4

## Summary

The raw data files in `/work/data/raw/` need cleaning before building the training dataset.

## Current State of Files

| File | Records | Issues |
|------|---------|--------|
| collected-questions.jsonl | 309 | 4 corrupted (truncated questions), 9 duplicate IDs, 9 cross-file duplicates |
| day-planning.jsonl | 176 | 3 corrupted (truncated questions), 6 duplicate IDs, 1 cross-file duplicate |
| oversight.jsonl | 42 | 1 corrupted (truncated answer), 2 duplicate IDs, 4 cross-file duplicates |
| polite-replies.jsonl | 62 | 1 corrupted (truncated answer), 2 duplicate IDs, 0 cross-file duplicates |
| sentence-corrections.jsonl | 124 | 2 corrupted (truncated questions), 4 duplicate IDs, 3 cross-file duplicates |
| short-letters.jsonl | 149 | 2 corrupted (truncated questions), 5 duplicate IDs, 1 cross-file duplicate |
| unit-conversions.jsonl | 187 | 3 corrupted (truncated questions), 7 duplicate IDs, 2 cross-file duplicates |
| word-questions.jsonl | 140 | 2 corrupted (truncated questions), 5 duplicate IDs, 0 cross-file duplicates |

**Total corrupted records: 18**
**Total duplicate IDs within files: 35**
**Total duplicate question+answer across files: 14**

## Issues to Repair

### 1. Corrupted JSON Records (To be removed or fixed)
- These records have unescaped newlines in the question field, breaking the JSON structure
- Each corrupted record needs either:
  - The malformed JSON patched with the correct question text, OR
  - The record removed entirely

### 2. Duplicate IDs within Files
- Some IDs appear twice in the same file (likely copy-paste errors)
- Need to decide which instance to keep or remove both

### 3. Cross-File Duplicates
- Same question+answer pairs appear in multiple files (intentional or accidental)
- The cleaning step should identify these to enable deduplication later

## Next Steps

1. **Cleaning step**: Remove corrupted JSON records (18 total)
2. **Deduplication step**: Remove duplicate IDs within files
3. **Cross-file deduplication**: Remove duplicate question+answer pairs across files
4. **Splitting step**: Separate into train.jsonl (600-800 records) and measure.jsonl (80-150 records)
5. **Train step**: Build the training data

## Notes for Cleaning

The cleaning task is to fix or remove records with malformed JSON. These records appear when the question text is truncated mid-word and the line break appears inside the JSON string, creating invalid JSON.
