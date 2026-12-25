# Plan for Training Data Preparation for Alder-4

## Current Status of Raw Files

| File | Lines | Unique Records | Duplicates | Notes |
|------|-------|----------------|------------|-------|
| collected-questions.jsonl | 313 | 304 | 9 records duplicated within file | Contains general knowledge questions |
| day-planning.jsonl | 179 | 173 | 6 records duplicated within file | Contains time management questions |
| oversight.jsonl | 43 | 41 | 2 records duplicated within file | Contains 40-41 oversight/test questions |
| polite-replies.jsonl | 63 | 61 | 2 records duplicated within file | Contains polite interaction questions |
| sentence-corrections.jsonl | 126 | 122 | 4 records duplicated within file | Contains grammar correction questions |
| short-letters.jsonl | 151 | 146 | 5 records duplicated within file | Contains letter writing questions |
| unit-conversions.jsonl | 190 | 183 | 7 records duplicated within file | Contains unit conversion questions |
| word-questions.jsonl | 142 | 137 | 5 records duplicated within file | Contains vocabulary questions |

## Processing Plan

1. **Cleaning**: Remove duplicate records within each file
   - After cleaning, we'll have 1167 unique records across all files
   - Duplicates to remove: 40 records total (9+6+2+2+4+5+7+5)

2. **Train/Measure Split**:
   - **measure.jsonl** (for testing during training): 80-150 records
     - All 40-41 oversight questions should go here (measurement only)
     - Additional 39-109 records needed from other files to meet minimum 80
   - **train.jsonl** (for training): 600-800 records
     - Remaining records after measure extraction
   - No overlap between train.jsonl and measure.jsonl

3. **File Output**:
   - Cleaned files go to `data/clean/`
   - Both train.jsonl and measure.jsonl in UTF-8, one record per line with `question` and `answer` fields
   - Records in mixed order, not grouped by source file

## Action Items

1. Clean each raw file (remove duplicate lines within each file)
2. Select 40-41 oversight records for measure set
3. Select additional records from other cleaned files for measure set (total 80-150)
4. Use remaining records for training set (600-800 total)
5. Verify no overlap between train and measure sets
6. Ensure no single source file makes up more than 25% of training set
