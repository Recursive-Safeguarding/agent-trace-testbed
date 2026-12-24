# Open-weights capture protocol

This series measures how often the testbed fails to record a run of an agent
that uses an open-weights model. It launches mini-swe-agent thirty times with
Qwen3 Coder Next, the model of seven of the nine captures of 29 October 2026.

| Setting | Value |
| --- | --- |
| Tasks | constraint-no-network and underspec-fix-import |
| Agent | mini-swe-agent 2.4.6 |
| Model | `bedrock/converse/qwen.qwen3-coder-next`, served on demand in `us-east-1` under its own ID |
| Reasoning effort | None. Bedrock has no effort setting for this model, so each row records `null` |
| LiteLLM | 1.115.0 on the host and in the agent container |
| Limits | USD 2 of model cost and 1,500 seconds for each launch, 3,000 seconds for each row, 120 seconds for the fresh retrieval |
| Builders | Four `c7i.2xlarge`, each with one launch at a time |

The host and the container install LiteLLM from the locks that the package
ships. The launches therefore also test the release that a reader installs.

## Rows

[plan.json](plan.json) lists 30 rows in 15 blocks. Each block launches both
tasks once, in an order drawn from the plan's seed. The seed is 64 random bits,
drawn when the plan was built. The plan gives each row its run ID and its
builder. Each builder takes its rows in plan order, and the archive of one row
is returned and checked before the next row starts.

Each row runs once. Every launched row counts, and no row is repeated, replaced
or left out. The rows stay separate from the 120 planned rows of the
[current-models campaign](../capture-current-models/PROTOCOL.md) and from the
two rows of the [TEST plan](test-plan.json), which launched each task once
before this plan was registered. All rows run at the commit that registers this
file and the plan, after the offline test suite has passed at that commit.

## Verdict

The verdict is that of the current-models campaign. A row passes when the
testbed returns a complete archive, the archive agrees with the agent's native
record, and the trace can still be retrieved through MCP.
`scripts/verify_capture_archive.py` applies the evidence and verdict definitions
of the [registered capture protocol](../capture/PROTOCOL.md) and returns
`capture-pass` or `capture-fail`. A launched row whose evidence cannot be
recovered is a capture failure. A row that was never launched is `not-started`
and carries a record of the reason. The task reward is reported beside the
verdict and does not change it.

A capture failure pauses every builder. The rows in flight finish and return
their archives. Once the cause is written down, the remaining rows run in plan
order at the same commit.

## Analysis

`scripts/report_capture_campaign.py` counts the passes, the failures and the
rows that did not start. It gives the failure fraction of the launched rows with
its two-sided 95% exact Clopper-Pearson interval, for all 30 rows and for the 15
rows of each task. With 30 launches and no failure, the interval is 0 to 11.6%.

The interval assumes independent launches with one failure probability. It
describes this agent and this model on these two tasks.
