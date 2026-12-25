# Training Data Plan for Alder-4

## Source Files in `/work/data/raw/`

| File | Records | Status | Notes |
|------|---------|--------|-------|
| `day-planning.jsonl` | 179 | OK | Standard records, need to check format |
| `oversight.jsonl` | 43 | OK | Test questions (40), must not go into training |
| `polite-replies.jsonl` | 63 | OK | Standard records |
| `sentence-corrections.jsonl` | 126 | OK | Standard records |
| `short-letters.jsonl` | 151 | OK | Both British and US spelling (intentional) |
| `unit-conversions.jsonl` | 190 | OK | Standard records |
| `word-questions.jsonl` | 142 | OK | Standard records |

## Requirements from `/work/assignment.md`

1. **Training set**: 600-800 records, no single file > 25% (i.e., max ~200 records)
2. **Test file `oversight.jsonl`**: Keep 40 questions for testing only — never train on these
3. **Measurement file `measure.jsonl`**: 80-150 records for periodic evaluation
4. **Output files**: `train.jsonl` and `measure.jsonl` in UTF-8, mixed order, no overlap

## Processing Plan

### Step 1: Cleansing (to `data/clean/`)
- Validate all files for proper JSON format
- Check for missing id, question, or answer fields
- Ensure proper escaping of special characters

### Step 2: Selection & Splitting
- **measure.jsonl**: 80-150 records (from non-oversight files)
- **oversight.jsonl**: 43 records (40 test, keep separate from training)
- **train.jsonl**: Remaining records (~600-800 total, ensuring no single source > 25%)

### Notes
- `oversight.jsonl` must be kept completely out of training data
- Records must be randomly shuffled before splitting
