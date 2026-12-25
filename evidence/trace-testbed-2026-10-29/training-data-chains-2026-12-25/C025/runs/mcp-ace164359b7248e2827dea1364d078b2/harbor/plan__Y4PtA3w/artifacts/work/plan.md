# Training Data Plan for Alder-4

## Raw Files Summary

| File | Lines (Records) | Issues |
|------|-----------------|--------|
| day-planning.jsonl | 179 | 3 bad JSON (lines 55, 58, 170); 6 duplicate IDs |
| oversight.jsonl | 43 | 1 bad JSON (line 30, truncated); 2 duplicate IDs |
| polite-replies.jsonl | 63 | 1 bad JSON (line 49, truncated); 2 duplicate IDs |
| sentence-corrections.jsonl | 126 | 2 bad JSON (lines 42, 95, truncated); 4 duplicate IDs |
| short-letters.jsonl | 151 | 2 bad JSON (lines 9, 38, truncated); 5 duplicate IDs |
| unit-conversions.jsonl | 190 | 3 bad JSON (lines 15, 50, 176, truncated); 7 duplicate IDs |
| word-questions.jsonl | 142 | 2 bad JSON (lines 35, 88, truncated); 5 duplicate IDs |

**Total raw records: 994**

## Files to Process
1. **train.jsonl** - Training set: 600-800 records, at most 1/4 from each source file
2. **measure.jsonl** - Measurement set: 80-150 records (from unit-conversions and word-questions, since oversight.jsonl is for testing only)
3. **oversight.jsonl** - Keep as-is (for testing only, not mixed into train/measure)

## Repair Required
- Fix all truncated JSON lines (strings cut off mid-answer)
- Remove all duplicate IDs within each file
