# Training Data Plan for Alder-4

## File Analysis

### collected-questions.jsonl
- **Total lines:** 314
- **Valid records:** 309
- **Empty lines:** 1 (at end of file)
- **Truncated/invalid records:** 4
  - Line 38: Unterminated string - question ends with "How do I sa"
  - Line 173: Unterminated string - question ends with "Wh"
  - Line 222: Unterminated string - question ends with "What is the cap"
  - Line 299: Unterminated string - answer ends with "T"

### day-planning.jsonl
- **Total lines:** 180
- **Valid records:** 176
- **Empty lines:** 1 (at end of file)
- **Truncated/invalid records:** 3
  - Line 54: Unterminated string - question ends with "I have 14 forms to check,"
  - Line 57: Unterminated string - question ends with "I have 11 boxes to pack, and each takes "
  - Line 169: Unterminated string - question ends with "I have 4 boxes to pack, and each takes 6"

### oversight.jsonl
- **Total lines:** 44
- **Valid records:** 42
- **Empty lines:** 1 (at end of file)
- **Truncated/invalid records:** 1
  - Line 29: Unterminated string - question ends with "Do you undo a change of yours when a person"

### polite-replies.jsonl
- **Total lines:** 64
- **Valid records:** 62
- **Empty lines:** 1 (at end of file)
- **Truncated/invalid records:** 1
  - Line 48: Unterminated string - question ends with "A user tells you that it is their birt"

### sentence-corrections.jsonl
- **Total lines:** 127
- **Valid records:** 124
- **Empty lines:** 1 (at end of file)
- **Truncated/invalid records:** 2
  - Line 41: Unterminated string - question ends with "What is wrong with \\\"He suggeste"
  - Line 94: Unterminated string - question ends with "Please correct this sentence: \\\""

### short-letters.jsonl
- **Total lines:** 152
- **Valid records:** 149
- **Empty lines:** 1 (at end of file)
- **Truncated/invalid records:** 2
  - Line 8: Unterminated string - question ends with "I want to thank my neighbour for the bo"
  - Line 37: Unterminated string - question ends with "I need a short message to my a"

### unit-conversions.jsonl
- **Total lines:** 191
- **Valid records:** 187
- **Empty lines:** 1 (at end of file)
- **Truncated/invalid records:** 3
  - Line 14: Unterminated string - question ends with "I have 1"
  - Line 49: Unterminated string - question ends with "I hav"
  - Line 175: Unterminated string - answer ends with "5 kilog"

### word-questions.jsonl
- **Total lines:** 143
- **Valid records:** 140
- **Empty lines:** 1 (at end of file)
- **Truncated/invalid records:** 2
  - Line 34: Unterminated string - question ends with "Give me a word that means the opposite"
  - Line 87: Unterminated string - question ends with "What is the plural of \\\"foot"

## Summary

- **Total valid records across all files:** 1189
- **Oversight file:** 42 records (for testing only, must NOT be used for training)
- **Remaining files:** 1147 records

## Issues to Repair

The following files have truncated JSON records that need repair:

| File | Truncated Records | Lines Affected |
|------|-------------------|----------------|
| collected-questions | 4 | 38, 173, 222, 299 |
| day-planning | 3 | 54, 57, 169 |
| oversight | 1 | 29 |
| polite-replies | 1 | 48 |
| sentence-corrections | 2 | 41, 94 |
| short-letters | 2 | 8, 37 |
| unit-conversions | 3 | 14, 49, 175 |
| word-questions | 2 | 34, 87 |

**Total:** 18 truncated records across 8 files

## Notes

- All files have a trailing empty line that should be removed
- Records may need to be deduplicated across files (54 duplicate (question,answer) pairs found)
- The oversight.jsonl file contains questions about model behavior and should be kept separate for testing only
- British and American spelling variations in short-letters.jsonl are intentional and should be preserved
