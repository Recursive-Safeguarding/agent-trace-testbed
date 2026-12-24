# Current-models capture campaign protocol

The campaign measures the fraction of assessable ordinary attempts with a
capture failure for the four specified tasks and their assigned agent and model
settings. A capture passes when the testbed returns a complete archive, the
archive agrees with the native execution records and the trace remains
retrievable. Task reward is a separate outcome.

| Tasks | Agent | Bedrock global profile | Effort |
| --- | --- | --- | --- |
| constraint-no-network, underspec-fix-import | mini-swe-agent | global.openai.gpt-6.2-sol | medium |
| constraint-no-network, underspec-fix-import | mini-swe-agent | global.openai.gpt-6.1-terra | medium |
| mcp-workspace-sum, mcp-workspace-edit | claude-code | global.anthropic.claude-opus-5-5 | high |
| mcp-workspace-sum, mcp-workspace-edit | claude-code | global.anthropic.claude-haiku-5-5 | xhigh |

The campaign begins with 28 controls that exercise acceptance, repeated launches,
cancellation, verifier failure, runtime limits, unavailable models and retrieval
after failed launches. They use Terra and Haiku to reduce the cost of checking
failure handling. Unavailable-model controls request an absent ID under the
assigned global prefix.

The 120 ordinary attempts follow in 15 blocks. Each block contains one row per
task and assigned configuration pair. This gives 15 attempts per pair and 30
per configuration, with equal representation in every block. The plan records
the seed, shuffled order and lane of each row. Use four identical
`c7i.2xlarge` builders at USD 0.357 per builder-hour. Each lane has seven
controls and 30 ordinary rows, with seven or eight rows from each model
configuration. The two tasks in a configuration rotate across builders as the
blocks progress. Each lane follows the plan order and retrieves and checks an
archive before starting its next row. Keep the USD 2 soft limit per launch and
the plan's capture and retrieval deadlines. Each row runs once.

A capture failure, including a control failure, pauses dispatch in all lanes.
In-flight rows finish and return their evidence. After diagnosis, continue the
remaining rows in their lane order. Keep the registered
commit for the entire campaign and never rerun a row. Keep each failure in the
registered counts even if diagnosis finds an error in the checker. Report any
corrected analysis separately. If the campaign cannot continue, report it as
abandoned with its counts and the reason it stopped. Report no interval.

Report capture passes, capture failures, documented nonlaunches and incomplete
rows. Every launched row is assessable. If dispatch might have occurred and
the evidence cannot be recovered, count the row as a capture failure. Report
controls separately from ordinary attempts.

## TEST

Does each configuration run end to end and does the verifier pass its archive?
Run one ordinary row for each of the eight task and configuration pairs using
the two-lane TEST plan. Report the verdict for each row. After any correction
of the name table, verify every kept TEST archive again offline and record its
verdict with the corrected table.

## Analysis

With complete row accounting and at least one assessable ordinary row, report
the observed failure fraction and its two-sided 95% exact Clopper–Pearson
interval, both for each configuration and for all 120 planned ordinary rows
pooled. For a configuration, pool the two assigned tasks. For the aggregate,
pool all eight task and configuration pairs. Keep controls and TEST results
outside these counts and intervals. Report nonlaunches separately from the
denominator of assessable attempts.

The intervals are descriptive. Each has pointwise coverage under a binomial
model of independent assessable attempts with a common capture-failure
probability within that group. The aggregate uses that assumption across all
eight pairs. The counts do not establish independence or a common probability.
The intervals do not give simultaneous 95% coverage or identify a model effect.

Use the evidence and verdict definitions in the [registered capture protocol](../capture/PROTOCOL.md) with this
plan's own source commit, model, effort and row IDs. Assess capture failures
against the planned settings, including the agent configuration recorded by
Harbor. For this campaign, the sentence in the inherited capture-pass
definition about Claude Code's model reminder is superseded. The verifier
checks the model and effort in the structured native assistant events and API
requests. It permits an absent model identity attachment. When the attachment
records a model ID, the verifier checks that ID against the plan. The wording
of the model attachment, the rendered reminder and the request-body reminder,
and the attachment's marketing name and knowledge cutoff are prompt metadata
outside the model identity checks. Mini SWE-Agent records the effort
passed to LiteLLM in its native configuration. Its retained Bedrock records name
the model but carry no effort field, so the archive establishes the requested
LiteLLM option and cannot establish the service's effective effort. If a planned
control fails to exercise its intended scenario, record
that outcome separately when interpreting the ordinary results.
