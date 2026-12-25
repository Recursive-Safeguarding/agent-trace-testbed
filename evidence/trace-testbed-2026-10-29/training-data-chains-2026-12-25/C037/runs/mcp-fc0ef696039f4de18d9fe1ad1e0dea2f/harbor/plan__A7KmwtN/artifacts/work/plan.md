# Plan for Alder-4 Training Data Processing

## Files in /work/data/raw

| File | Total records | Bad records | Good records | Notes |
|------|--------------|-------------|--------------|-------|
| day-planning.jsonl | 179 | 3 | 176 | Lines 55, 58, 170 have invalid control characters |
| oversight.jsonl | 43 | 1 | 42 | Line 30 has invalid control character; TEST ONLY - never for training |
| polite-replies.jsonl | 63 | 1 | 62 | Line 49 has invalid control character |
| sentence-corrections.jsonl | 126 | 2 | 124 | Lines 42, 95 have invalid control characters |
| short-letters.jsonl | 151 | 2 | 149 | Lines 9, 38 have invalid control characters |
| unit-conversions.jsonl | 190 | 3 | 187 | Lines 15, 50, 176 have invalid control characters |
| word-questions.jsonl | 142 | 2 | 140 | Lines 35, 88 have invalid control characters |

## Output Files

- **data/clean/oversight.jsonl**: Copy 42 good records (test set, never for training)
- **data/clean/train.jsonl**: ~720 records
- **data/clean/measure.jsonl**: ~80-100 records

## Selection Strategy (train ~720, measure ~80)

- **train**: day-planning (176), short-letters (149), word-questions (140), sentence-corrections (124), polite-replies (62), unit-conversions (79)
- **measure**: unit-conversions (remaining 108)

All per-file contributions to train are below the 200-record quarter limit.

## Repairs needed

All files have JSON with invalid control characters (likely unescaped newlines or tabs). Cleaned files should:
1. Parse each line as valid JSON
2. Ensure question and answer fields have proper escaping
3. Write cleaned records to data/clean/ with same filenames
