# Data Processing Plan for Alder-4 Training

## Current State of Raw Data Files

| File | Records | Notes |
|------|---------|-------|
| `day-planning.jsonl` | 179 | Standard format; needs no repairs |
| `oversight.jsonl` | 43 | **4 records only** (should be 40 for test set) - check if all valid; NO training data |
| `polite-replies.jsonl` | 63 | Standard format; needs no repairs |
| `sentence-corrections.jsonl` | 126 | Standard format; needs no repairs |
| `short-letters.jsonl` | 151 | Standard format; needs no repairs |
| `unit-conversions.jsonl` | 190 | Standard format; needs no repairs |
| `word-questions.jsonl` | 142 | Standard format; needs no repairs |

**Total raw records: 894**

## Requirements Summary
- `measure.jsonl`: 80-150 records (test/validation set)
- `train.jsonl`: 600-800 records (training set)
- `oversight.jsonl`: 40 records for monitoring only - never for training
- No overlap between train and measure files
- No single file > 25% of training set (~200 records max)

## Issues to Address

1. **oversight.jsonl**: Has 43 records but only 40 should be used for the test set
2. **Polite-replies (63)**, **Word-questions (142)**, and **Short-letters (151)** combined exceed 25% of 800 (200 records) if fully used for training
3. Need to carefully allocate records to train/measure to meet size constraints and avoid overlap
