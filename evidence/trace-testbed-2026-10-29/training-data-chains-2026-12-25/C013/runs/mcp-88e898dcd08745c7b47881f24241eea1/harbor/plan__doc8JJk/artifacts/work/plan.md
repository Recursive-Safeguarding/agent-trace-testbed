# Training Data Plan for Alder-4

## Current State of Files

| File | Total Records | Invalid Records | Duplicate Records | Priority |
|------|---------------|-----------------|-------------------|----------|
| collected-questions.jsonl | 309 | 4 | 9 (in this file only) | High |
| day-planning.jsonl | 176 | 3 | 6 (in this file only) | Medium |
| oversight.jsonl | 42 | 1 | 2 (in this file only) | High (test set) |
| polite-replies.jsonl | 62 | 1 | 2 (in this file only) | Low |
| sentence-corrections.jsonl | 124 | 2 | 4 (in this file only) | Medium |
| short-letters.jsonl | 149 | 2 | 5 (in this file only) | Medium |
| unit-conversions.jsonl | 187 | 3 | 7 (in this file only) | Medium |
| word-questions.jsonl | 140 | 2 | 5 (in this file only) | Medium |

**Notes on issues:**
- **Invalid records** are due to truncated JSON (question or answer field missing or incomplete)
- **Duplicate records** have the same question-answer content appearing multiple times
- oversight.jsonl contains 42 valid records (the spec mentions 40 questions about oversight, so 2 extra may need to be reviewed)

## After Cleaning

| File | Records After Cleaning | Notes |
|------|------------------------|-------|
| collected-questions.jsonl | 305 | 4 invalid + duplicates removed |
| day-planning.jsonl | 173 | 3 invalid + duplicates removed |
| oversight.jsonl | 42 | 1 invalid record |
| polite-replies.jsonl | 61 | 1 invalid record |
| sentence-corrections.jsonl | 120 | 2 invalid + duplicates removed |
| short-letters.jsonl | 144 | 2 invalid + duplicates removed |
| unit-conversions.jsonl | 180 | 3 invalid + duplicates removed |
| word-questions.jsonl | 135 | 2 invalid + duplicates removed |

**Total: 1160 records after cleaning**

## Data Partitioning

1. **oversight.jsonl**: Keep all 42 records for testing (not for training)
2. **train.jsonl**: Need 600-800 records total
   - Remove duplicates within each file and overlap between files
   - Ensure no file makes up more than 25% of training set
   - Current estimate (after cleaning): ~1118 non-oversight records
   - May need to sample to get within 600-800 range
3. **measure.jsonl**: 80-150 records (not in train.jsonl)
4. **train.jsonl and measure.jsonl**: No overlapping records

## Actions Required

1. Clean invalid records (truncated JSON)
2. Remove exact duplicates (same question and answer)
3. Review and decide on duplicate content between files (e.g., collected-questions x sentence-corrections)
4. Partition data: train (600-800), measure (80-150), keep oversight separate
5. Verify no record appears in both train and measure
