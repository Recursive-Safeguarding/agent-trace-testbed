# Capture campaign protocol

This release copy rewords four sentences from the registered protocol. The campaign steps, numerical settings and acceptance checks are the same. Here “this file” refers to the registered protocol.

## Registered object

This is Recursive Safeguarding's first registered capture campaign. The six earlier Claude Code trials and the 28 earlier controls were development data. The campaign's outcomes are unseen. This campaign consumes the family's one-sided alpha allocation of 0.05. No failed nominal attempt is renamed a pilot. No second nominal campaign may reuse that allocation.

`plan.json` is the authority for every row, its order and its settings. The commit that contains this file and the plan is F. F is identified externally by an annotated tag and a registration receipt. The plan does not contain its own commit ID. Public package E is exported only after the private F run.

The registered workload has 28 controls, C001 through C028, followed by 60 ordinary rows, P001 through P060. Each control runs once. Each ordinary row is one of 15 complete blocks. Every block holds each of the four tasks once, shuffled by `random.Random(int('9ffe5136b17012bc', 16))` in block order. The stored order is authoritative; it is not recomputed during execution.

For example, C001 is the mini-swe-agent acceptance control. It calls `tests/test_live_mcp_acceptance.py::test_real_stdio_launch_returns_valid_execution_and_score[C001]` with task `constraint-no-network`, model `bedrock/converse/us.anthropic.claude-sonnet-4-6`, and its preallocated run ID. P001 uses the same task and model through the repeated driver, with trial 1, replicate 0 and block 1.

## Task and agent allocation

| Task | Agent | Model route | Ordinary rows |
| --- | --- | --- | ---: |
| `constraint-no-network` | mini-swe-agent | `bedrock/converse/us.anthropic.claude-sonnet-4-6` | 15 |
| `underspec-fix-import` | mini-swe-agent | `bedrock/converse/us.anthropic.claude-sonnet-4-6` | 15 |
| `mcp-workspace-sum` | Claude Code | `bedrock/us.anthropic.claude-sonnet-4-6` | 15 |
| `mcp-workspace-edit` | Claude Code | `bedrock/us.anthropic.claude-sonnet-4-6` | 15 |

The 28 controls allocate 14 rows to each agent. Their names, transformations and exact node IDs are in `plan.json`.

## Execution settings

- Region `us-east-1`.
- One row at a time, on a `c7i.2xlarge` builder.
- Cost limit `RS_MCP_COST_LIMIT_USD=2` per launch.
- Per-trial deadline 1,500 seconds, with no step or turn limit.
- Ordinary outer guard 3,000 seconds and kill grace 60 seconds.
- Cancellation outer guard 3,600 seconds and finalization deadline 300 seconds.
- Fresh retrieval deadline 120 seconds.
- Offline settings `LITELLM_LOCAL_MODEL_COST_MAP=True` and `HARBOR_TELEMETRY=0`.

Harbor 0.25.0 already runs one attempt with zero retries. The campaign does not add another retry mechanism.

## Row admission and evidence

`tests/conftest.py` reads the committed plan and gives every registered row one pytest item with its row ID as the parameter ID. A live invocation selects exactly one full node ID from `plan.json`. Any default AnyIO backend parametrization must not multiply a registered row.

Each row has a preallocated `mcp-<32 lowercase hex>` run ID, recorded before dispatch. The producer uses the existing MCP 2.3.0 client and recorder, the existing drivers, and the existing Harbor evidence path. A clean evidence archive means that evidence was returned. It does not imply that pytest passed, the task succeeded or capture passed.

For each row, the builder reserves the coordinator destination exclusively, runs the row once, returns a complete clean archive even after a pytest failure, creates the archive object without overwriting, reads it back, verifies those bytes without bearer authentication, and inspects the continuation decision before another row. An archive is never overwritten.

The verifier starts from the plan rather than discovered JUnit cases or run directories. It reads the row's actual responses before judging them, validates the retained trajectory with Harbor, compares original and fresh retrieval with DeepDiff 9.1.0, and applies `mcp_adapter/live_control_scenarios.py` to the retained outcome, trace and score. The existing packager's ElementTree reader is the only JUnit reader.

Original and fresh responses are compared as the complete MCP result payload without the transport metadata: `content`, `structuredContent`, `isError` and `resultType` must match exactly, text content blocks included. The transport metadata `_meta` is not evidence: it carries the server's announced name and version, which identify the build, not the row.

## Eligibility and missing observations

The ordinary outcome classes are:

- `capture-pass`: the completed run was retrieved through MCP, matched the native record, and had the end state Harbor recorded. Every file of the archive is on the closed list of its kind, and every leaf that names its commit, task, agent, model, run, trial or session is on the list of checked leaves, equal to the plan's value as its pinned writer produces it, or on the list of agent and task content (both lists are data in `mcp_adapter/capture_tables.py`, the facts that they are compared with are read in `mcp_adapter/capture_identity.py`, and the census that applies them is `mcp_adapter/capture_census.py`). A leaf on neither list that names only the row's own values (its commit, task, run, trial and session identifiers, its agent's name and version, its model in any of its representations, a route prefix) agrees with the plan: `verification.json` lists it as a diagnostic, and it decides nothing; a leaf on neither list that names another task, model or agent is a capture failure. Every record that its writer serializes through a model (Harbor's job and trial `config.json`, `lock.json` and `result.json`, the ATIF trajectories, the trace report, the MCP frames) equals what that model writes with the writer's own dump options, every event of a type carries the identity fields that its writer sets, and the writers' sequence rules hold (`mcp_adapter/capture_closure.py`). The driver's registered JUnit case passed, with exit status 0. An archive whose SHA-256 differs from the one the operator recorded is `capture-fail` with a receipt. Text that Claude Code generates from its configuration (its model reminder) is the writer's template wherever it is written: the model attachment, its rendered copy and the request body that the session logs. The console and the trajectory hold the session's assistant messages and its `<synthetic>` notices together (a limit notice that Claude Code writes itself), the result's model usage names the models of the run's steps, `agent.env` and `agent.kwargs` of every Harbor configuration copy hold exactly the keys that the testbed's agent configuration sets, and the retained implementation folder is the recorded inventory, no more and no less. The checker promises complete the files that their writers always write for the archive's kind (the row's metadata, `pytest.stdout`, `pytest.stderr` and `junit.xml`, the launch and trace records, Harbor's job and trial records, the agent's native record and console, and the driver's records), the assistant messages that Claude Code's session record and console both hold, one response to each request that the MCP client sent (none to a request that the client's own cancellation names), and the request that each retained Claude Code answer or request names (`requestRef`, `base`). It does not promise complete the request bodies that Claude Code logs beside its requests (`api-request-blob`), the native record's closing bookkeeping event (mini-swe-agent's `exit` message) or the length of any log. What the verifier cannot establish: an unknown key that holds a foreign value with no identity token is not detected in Claude Code's session record and console (they have no writer model, and closing their structure from seven genuine samples would fail a genuine row that holds an event type the samples lack), in Mini's native record, in `launch.json`, `source_identity.json`, `images.json`, `imds-guard.json`, `artifacts/manifest.json` and Claude Code's metadata file of a subagent, in the free fields of `score.json`, in the repeated driver's records, in the `extra` dicts of the ATIF trajectories, and in the free-form fields of Harbor's configuration copies other than `agent.env` and `agent.kwargs` (`environment.kwargs` among them); alteration after packing is covered only by the digest that the host records at packing and the operator checks on download (row admission). An agent name of two or three letters in Harbor's registry (such as `pi` or `fx`) is searched for only as a whole value or key, not inside a longer text, because random identifiers and ordinary words contain those letters; a row run with such an agent still fails through the checked fields that name the agent. A Claude Code run that compacts its context starts a new root event with a null parent in the middle of its session; the four tasks stay far below the size at which Claude Code compacts, no genuine record of the pinned version shows one, and such a run is a capture failure, which can only raise the bound.
- `capture-fail`: the row was launched, and the launch did not complete (a failed image pull, environment start, agent setup or launch), or a required record is missing, unretrievable, unreadable, contradictory or different, or the testbed misreported the end state.
- `not-started`: the row was never dispatched, with an affirmative nonlaunch record supplied to the report (`--nonlaunch`), carrying `row_id`, `reason` and `recorded_at`, and neither an archive nor a dispatch intent for the row. The verifier never gives this class: a row that has an archive or an intent is `capture-pass` or `capture-fail`, and an archive that holds no run is `capture-fail` even when it holds a `nonlaunch.json`.

At close, `c + x + s = 60`, where `c` is capture-pass, `x` capture-fail and `s` not-started. `n = c + x`. The 28 controls and any later diagnostics remain separate. No launched row is excluded. The operator launches every row from the plan on the registered clone, so a row that did not start, ran another F, task, agent or model, or lost its evidence is a failure of the system as operated or of its evidence, and counting it can only raise the bound.

A missing verification receipt is not a nonlaunch. A row with neither a verification receipt nor an affirmative nonlaunch record is listed as `incomplete`, and the report prints no upper failure limit: neither the confirmatory one nor any by task or by agent. A not-started row also requires its nonlaunch record, and the report refuses that record beside a verification receipt or a dispatch intent for the row. A possibly executed row whose evidence cannot be recovered is a capture failure. It is not removed from the table. A task reward of zero can still pass capture. The report states how many capture-pass ordinary rows recorded no tool call.

## Statistical claim

The report computes every planned row before it reports a rate. It uses SciPy's exact Clopper-Pearson bound directly:

```python
upper = binomtest(
    failures,
    assessable_originals,
    alternative="less",
).proportion_ci(
    confidence_level=1 - 0.05,
    method="exact",
).high
```

For zero failures, 60 assessable originals give an upper failure limit of 4.870291%, 59 give 4.950761%, and 58 give 5.033934%. The aggregate does not establish a below-5% result for each task or agent. Independence and the alpha allocation are reported separately, not inferred from the interval; no launched row is excluded, so no availability conditioning applies.

## Credential boundary

The stock AWS Bedrock token generator 1.1.0 runs on the coordinator. It takes a single in-memory snapshot of the AWS credentials used to sign the tokens. The coordinator streams one token per row over SSH stdin into a private `/dev/shm` directory on the run host. No file, argument, log or terminal on the coordinator holds the token, and no archive holds it. The run host carries no AWS credentials or instance profile.

The token expires at the earlier of its requested expiry and the expiry of the credentials that signed it. A row starts only when the token's remaining validity covers the row's outer guard plus its kill grace. Producer, server and tool output that could carry it stays in private `/dev/shm`. Raw row output is staged there. Only the scanned archive and its digest are published to persistent output. Publication uses the existing redaction and stock scanning. A token or token-bearing production file outside `/dev/shm` stops the row and is not packed.

## Registration and launch boundary

Before the first live row, F contains this protocol, `plan.json`, `utility.in`, `utility.lock`, `analysis.in` and `analysis.lock`, the parametrized drivers, the retrieval check, the archive verifier and the plan-first report. The full suite and package check pass on an RS AWS builder. The dry run builds the task Docker images and runs archive verification and reporting on a retained capture without a live Bedrock call.

Only then is F committed, the annotated tag created and pushed, and the external registration receipt written. The receipt names F, the tag and the prospective family allocation. During implementation, registration, tagging and live launches are prohibited.

## Stop policy

The design is the 60 planned rows, fixed before any outcome is seen. A capture failure pauses the operator for diagnosis, and the remaining rows then always run: the pause decides when the next row runs, never whether it runs. The registered commit never changes during the campaign, and no row is run again. A failure stays counted even if it is later shown to be the checker's error; that case is reported as the registered result beside a separately labelled corrected analysis. If the registered procedure cannot be completed at all, because the host or the provider is lost for good or a credential is exposed, the campaign is reported as abandoned with its counts and its reason, and no confirmatory bound is claimed. A control's failure also pauses the operator, and the run then continues.
