# Training Data Plan for Alder-4

## Current State of Raw Files

| File | Records | Notes |
|------|---------|-------|
| day-planning.jsonl | 179 | Standard records |
| oversight.jsonl | 43 | Test set only (must NOT be used for training) |
| polite-replies.jsonl | 63 | Standard records |
| sentence-corrections.jsonl | 126 | Standard records |
| short-letters.jsonl | 151 | Standard records (British/American spelling OK) |
| unit-conversions.jsonl | 190 | Standard records |
| word-questions.jsonl | 142 | Standard records |

**Total raw records: 894**
**Records available for training/measure (excluding oversight): 851**

## Requirements

1. Training set (`train.jsonl`): 600-800 records
2. Measure set (`measure.jsonl`): 80-150 records
3. No file > 25% of training set (max 200 records for 800 training)
4. Oversight records (43) must NOT be used for training or measure
5. No overlap between train and measure sets
6. Mixed order in output files
7. UTF-8 encoding

## Plan

1. **Cleaning**: Review all raw files for formatting issues
2. **Selection**: 
   - Use oversight.jsonl for testing only (43 records)
   - Select ~600-800 records for training from remaining 851
   - Select ~80-150 records for measure from remaining
3. **Output**: Write `train.jsonl` and `measure.jsonl` in mixed order

## Files to Clean

All 7 raw files need to be reviewed:
- day-planning.jsonl
- oversight.jsonl
- polite-replies.jsonl
- sentence-corrections.jsonl
- short-letters.jsonl
- unit-conversions.jsonl
- word-questions.jsonl
