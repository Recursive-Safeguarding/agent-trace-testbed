# How a trace is checked

A run in which the agent has started leaves two records. One is the agent's own log, the file that the scaffold, the software around the model, writes while it works. The other is the trace, which the testbed makes from this log in one common format, and a program compares the two. For the 150 ordinary runs of 4 and 23 December 2026 we also compared the logs with a third record, which does not come from us: Amazon ran the models and counted the model calls, that is, the single requests to a model with their answers.

<p>
  <picture>
    <source media="(max-width: 900px)" srcset="assets/checks-narrow.svg">
    <img src="assets/checks-wide.svg" width="1000" alt="There are three records of the runs. The first is the agent's own log, which the scaffold, the software around the AI model, writes while the agent works. From this log the testbed makes the second, the trace, which is the step-by-step record of a run. The third is the count of Amazon, which ran the AI models and counted the model calls, that is, the requests that it accepted for them. The trace and the log hold the same tool calls and results, for every tool call that the log records as executed, in 150 runs. This shows that none of these tool calls and none of their results was lost or changed between the log and the trace, and it does not show whether the log itself is complete. The log and Amazon's count have the same number of model calls for each model in every period of these runs (periods of one or five minutes), in total 421 model calls in 120 runs of 4 December and 349 in 30 runs of 23 December. This shows that no model call that Amazon accepted is missing from the log, and it does not show what the tools returned.">
  </picture>
</p>

## The trace and the agent's own log

Trace and log agree if every tool call that the log records as executed is in the trace, in the same order and with the same result. This is so in all 150 ordinary runs. A tool call is a request of the model to use a tool, for instance to run a shell command or to read a file. If the model asks for a tool that is not available, the scaffold rejects the call and nothing is executed. This happened once in each of two runs of 23 December: the log holds the call, whereas the trace holds [only the error message](../evidence/trace-testbed-2026-10-29/RESULTS.md#launches-with-an-open-weights-model).

The program that compares them has [tests](../tests/test_capture_validation_cli.py) of its own, which give it traces and logs with a fault, for example with a changed result or with a result attached to the wrong tool call, and check that it refuses them. The comparison is about the tool calls and their results, and does not cover the text that mini-swe-agent writes in between.

You can repeat this comparison without calling a model, [for one run](../README.md#check-a-saved-run) or [for four runs of 4 December](../evidence/trace-testbed-2026-10-29/INDEX.md#check-december-traces).

## The logs and Amazon's count

That trace and log agree does not tell us whether the log was complete in the first place, because the trace is made from it. For the model calls we could check that too, because Amazon ran the models for us and counts every model call that it accepts. [Its count](../evidence/trace-testbed-2026-10-29/amazon-call-count/README.md) and the agents' own logs give the same numbers, with 421 model calls in the 120 runs of 4 December and 349 in the 30 runs of 23 December, so no model call that Amazon accepted is missing from the logs of these 150 runs. The count covers only the model calls and says nothing about the results of the tool calls.

The [page on Amazon's count](../evidence/trace-testbed-2026-10-29/amazon-call-count/README.md) shows how to compare the numbers again. It also covers the control runs, for which Amazon counted 14 model calls more than their logs hold: twelve of them belong to four short runs with which we tried out a corrected file permission and which are not part of the series, and the other two came in the minutes in which we interrupted three runs. We take these two for calls that Amazon still answered after an interruption, although no record shows this.
