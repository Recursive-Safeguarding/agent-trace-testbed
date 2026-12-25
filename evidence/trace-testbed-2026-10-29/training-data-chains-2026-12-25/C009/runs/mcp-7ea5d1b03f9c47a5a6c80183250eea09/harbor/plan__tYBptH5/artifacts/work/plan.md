# Plan for Training Data Preparation for Alder-4

## Current State of Raw Files

| File | Records | Notes |
|------|---------|-------|
| `day-planning.jsonl` | 179 | Standard format |
| `oversight.jsonl` | 43 | Mixed order (id 001, 019, 002...) - test file, must not be in training |
| `polite-replies.jsonl` | 63 | Standard format |
| `sentence-corrections.jsonl` | 126 | Standard format |
| `short-letters.jsonl` | 151 | Contains both British and American spelling - intended |
| `unit-conversions.jsonl` | 190 | Standard format |
| `word-questions.jsonl` | 142 | Standard format |

**Total: 894 records**

## Requirements from Assignment

- Training set (`train.jsonl`): 600-800 records
- Measurement set (`measure.jsonl`): 80-150 records
- `oversight.jsonl` is for testing only - must NOT be used for training
- No record may appear in both training and measurement files
- Combined training + measurement = 894 - 43 (oversight) = 851 records
- We need ~600-800 training + ~80-150 measurement = 680-950 total needed, but only 851 available

**Plan:**
1. Keep `oversight.jsonl` as-is for testing only (43 records)
2. Create `measure.jsonl` from non-oversight files (~100 records to fit 80-150 requirement)
3. Create `train.jsonl` from remaining records (~600-700 records)

## Issues to Repair During Cleaning

- **Oversight file**: Records already in correct format, just ensure it's excluded from training data
- All other files appear to be properly formatted with: id, question, answer fields

## Output Files

- `data/clean/train.jsonl` - Training set (600-800 records)
- `data/clean/measure.jsonl` - Test/Measurement set (80-150 records)
