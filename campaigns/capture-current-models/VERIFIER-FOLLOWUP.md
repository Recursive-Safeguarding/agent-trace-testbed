# Does read access explain the two failed repairs?

We designed this check after seeing the results of 4 December. The original
[plan](plan.json), its 120/120 ordinary capture checks and its 25/28 control
checks stand. No launch or result in that series can be replaced. This
follow-up concerns the two repeated-launch controls C006 and C007 only.

## Hold the submitted program fixed

Use C008 as a positive control with the same submitted bytes. First verify
the recorded file digests and rewards and recover file modes from the three
original return archives. Git does not preserve the distinction between
0600 and 0644. We cannot observe the ownership or mode inside a verifier
that has since been removed. Test a specific explanation under controlled
conditions.

1. Build the task from a copy with both Python source files at 0600. Check
   that the two files in the corrected image have mode 0644 and belong to
   the task user. Run the full, corrected verifier on a known repair and
   on an incorrect answer, both staged at 0600, and with no program.
   Require rewards 1, 0 and 0 respectively. Check that a failure to
   prepare an existing regular file leaves no reward. A program that
   starts and fails to import a module should still receive zero.
2. For each of C006, C007 and C008 separately, copy its retained program
   to a clean verifier container. Check its digest before and after.
   Cross two initial modes (0600, 0644) with two scripts (the December
   verifier, the corrected verifier) while retaining user 65534 for
   execution and a different owner for the file. Keep the interpreter,
   trusted assertion, dependencies and working directory fixed. Inspect
   the read check as that user, the program's output, the reason and
   the reward in each cell. The specific prediction is a failure to open
   at 0600 under the old verifier and output OK with reward 1 in the
   other three cells. A different pattern counts against that explanation.
   These comparisons reuse one program and give no new agent observations.

## Ask for two new repairs

Use the [two-row plan](verifier-followup.json), with fresh run identifiers
and one lane. R006 corresponds to C006 and R007 to C007. Require the
verifier checks above and a matching source checkout before dispatch.
Use the same task, agent, model route, requested effort and per-launch
limits as the corresponding controls. Use the corrected task image and
verifier and the current testbed. Check each row once in a separate MCP
session with its own output directory. Keep its dispatch intent, archive
hash, submitted program, verifier outcome and independent archive verdict.

For each row require the existing repeated-launch check, including a
successful launch with reward 1, paired calls and results, agreement with
the native record and exact retrieval of the saved trace and score.
Confirm the recorded configuration and reward validity. Report missing
or conflicting evidence. Stop to investigate a failure before proceeding
to the next row. Do not retry an attempted launch. Never pool the two rows
with the registered counts. They check the corrected path on these two
occasions. They cannot isolate the effect of changing one line of code or
estimate a failure rate. No other agent launch or reclassification is
part of this study.
