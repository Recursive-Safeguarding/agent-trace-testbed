# How a trace is checked

<p>
  <picture>
    <source media="(max-width: 900px)" srcset="assets/checks-narrow.svg">
    <img src="assets/checks-wide.svg" width="1000" alt="There are three records of the runs. The first is the agent's own log, which the scaffold, the software around the AI model, writes while the agent works. From this log the testbed makes the second, the trace, which is the step-by-step record of a run. The third is the count of Amazon, which ran the AI models and counted the model calls, that is, the requests that it accepted for them. The trace and the log hold the same tool calls and results, for every tool call that the log records as executed, in 150 runs. This shows that none of these tool calls and none of their results was lost or changed between the log and the trace, and it does not show whether the log itself is complete. The log and Amazon's count have the same number of model calls for each model in every period of these runs (periods of one or five minutes), in total 421 model calls in 120 runs of 4 December and 349 in 30 runs of 23 December. This shows that the log holds as many model calls as Amazon accepted. It does not show what the tools returned, and a lost model call and an invented one would cancel out.">
  </picture>
</p>

## The trace and the agent's own log

As described in [section 2](../README.md#how-the-testbed-works), the testbed makes the trace from the scaffold's log after the run. To compare the tool calls and results in each trace with those in the log, we use a separate script of ours. In all 150 ordinary runs on the small tasks, and in the 73 + 192 runs of [section 1](../README.md#two-examples) of which we have a trace (the 48 chains have 4 × 48 = 192 runs), every tool call that the log records as executed is given in the trace, together with its result. There are still places where the trace and the log differ, for example after some results of Claude Code, where the conversion of the log adds a line of details. In [two of the 150 runs](../evidence/trace-testbed-2026-10-29/RESULTS.md#launches-with-an-open-weights-model), a request by the model for an unavailable tool, which the scaffold refused (so nothing was executed), appears only in the log.

## The logs and Amazon's records

But the trace is made from the log, and hence a tool call that the scaffold never logged is missing from both, so this comparison cannot reveal it. Moreover, the scaffold writes this log in the sandbox in which the agent works. Thus, we use a second record, which is kept by Amazon, whose service Amazon Bedrock ran the models. Amazon counts the model calls that it accepts, irrespective of what the scaffold does or logs. For the 150 ordinary runs, [its count](../evidence/trace-testbed-2026-10-29/amazon-call-count/README.md) and the logs give the same number of model calls, overall (770) and for each model.

For the 84 runs of [section 1](../README.md#two-examples) with Qwen3 Coder Next (20 in the first example and 64 in the second), Amazon also kept a [full copy of every model call](../evidence/trace-testbed-2026-10-29/INDEX.md#amazons-copy-of-the-model-calls), on 25 December. This copy, to which the agent does not have access, contains the tool calls requested by the model and the results given to it. We compared the tool calls and results of each trace with those of the copy, for every tool call accepted by the scaffold. We found that all 84 traces match the copy on both tool calls and results, in the same order. However, we could not compare the last result of each run, since it is not in the copy: no later model call repeats it.

At all 2,665 agent steps the text in the trace agrees character for character with the model's answer in Amazon's copy, including the 42,795 words in the 1,253 steps where the model wrote more than blanks.

## What the comparisons leave open, and how to repeat them

The two previous comparisons (with the log and with Amazon's copy), each dealing with the tool calls and their results, leave open the question of whether a tool did what its result says. If an agent were to alter a tool so that it returns something false, then the log, the trace and the copy would all contain this false result.

| Comparison | Not covered, and how to repeat it |
| :--- | :--- |
| Trace and log | The text that mini-swe-agent writes between the tool calls. Commands for [one run](../README.md#check-a-saved-run) and for [four runs of 4 December](../evidence/trace-testbed-2026-10-29/INDEX.md#check-december-traces). The program has [tests](../tests/test_capture_validation_cli.py) that give it traces and logs with a fault. |
| Log and Amazon's count | The results of the tool calls. [Commands](../evidence/trace-testbed-2026-10-29/amazon-call-count/README.md) |
| Trace and Amazon's copy | The result of the last tool call of a run. [Command for the 84 runs](../evidence/trace-testbed-2026-10-29/INDEX.md#amazons-copy-of-the-model-calls) |
