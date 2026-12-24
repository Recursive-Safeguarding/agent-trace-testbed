<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.svg">
    <img src="docs/assets/logo.svg" width="72" alt="agent-trace-testbed logo">
  </picture>
</p>

# agent-trace-testbed

We use this testbed to run coding agents and retrieve their execution traces via the Model Context Protocol (MCP).

**4 December 2026** &nbsp; [Results](evidence/trace-testbed-2026-10-29/RESULTS.md#capture-campaign) &nbsp; &middot; &nbsp; [Run list](evidence/trace-testbed-2026-10-29/capture-campaign-2026-12-04/RUNS.csv)

| Registered checks | Passed | Criterion |
| --- | ---: | --- |
| Ordinary launches | **120/120** | Capture and retrieval, including agreement with the agent’s log |
| Controls | **25/28** | The checks specified for each control |

## Check the evidence

Suppose we give Claude Code two integers, 17 and 25, in one file and ask it to write their sum to another. On opening the latter we find 42. We could have been given the contents of both files at every instant of the computation and still be none the wiser as to whether Claude Code ever read the former. Indeed, reading a file leaves its contents unchanged.

In this particular [development trace](evidence/trace-testbed-2026-10-29/captures-mcp-cohort/mcp-f507e2b1ffa0407695d16a478eef2c70/trajectory.json) we have both the request to read the file and the result of the read. We abbreviate the paths and tool names and omit the preceding step in which Claude Code looked up the tools.

```text
3  read_file    input.txt    → 17 25
4  write_file   answer.txt   ← 42
   verifier     answer.txt   reward 1.0
```

The last line comes from a separate program (the verifier), which reads the answer file once the agent has stopped. The fact that Claude Code read the two integers leaves open whether it made any use of them in arriving at 42.

This example predates the experiment of 4 December. The figures at the top of this page can be recovered from the December report as follows (with `jq`, from the root of the repository).

```bash
E=evidence/trace-testbed-2026-10-29
C=$E/capture-campaign-2026-12-04
jq -r '.rows | group_by(.kind)[] |
  [.[0].kind, (map(select(.outcome == "capture-pass")) | length), length] | @tsv' "$C/report.json"
```

```text
control	25	28
planned	120	120
```

Suppose we had counted P005 twice and omitted P009. We would have obtained exactly the same figures, even had we broken them down by task and model. On the other hand, we could have interchanged the names of the models in P005 and P006 without losing a single run identifier. In the [file-by-file recount](evidence/trace-testbed-2026-10-29/INDEX.md#4-december-2026) we match each of the 148 verdicts to the plan and check the task, agent, model and effort against the corresponding entry. One can also [check the December traces](evidence/trace-testbed-2026-10-29/INDEX.md#check-december-traces) against the agents’ own logs.

## Setup

<p align="center">
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white">
  <img alt="Model Context Protocol" src="https://img.shields.io/badge/protocol-MCP-1E293B">
  <img alt="Harbor 0.25.0" src="https://img.shields.io/badge/Harbor-0.25.0-1E293B">
  <img alt="ATIF v1.7" src="https://img.shields.io/badge/ATIF-v1.7-1E293B">
  <img alt="MIT licence" src="https://img.shields.io/badge/licence-MIT-1E293B">
</p>

| Setup | Requirement |
| --- | --- |
| Host | x86-64 Linux, Docker (Compose plugin, Buildx and network-control support), and `uv` |
| gitleaks | The gitleaks 8.30.1 release binary on `PATH`, for the tests; the [runbook](evidence/trace-testbed-2026-10-29/RUNBOOK.md#install-the-dedicated-runtime) names the release file and its SHA-256 |
| Working directory | Checkout root |
| Retained-run example | `jq` on `PATH` |
| Procedure | Install the environment from the root `uv.lock`, which records the SHA-256 hash of every package, and run the tests; [runbook](evidence/trace-testbed-2026-10-29/RUNBOOK.md#install-the-dedicated-runtime) |
| Offline test command | The command below clears the model selectors, live-control flags, and saved failed-launch selectors for its test process. It also sets `LITELLM_LOCAL_MODEL_COST_MAP=True`, so that LiteLLM reads its packaged model cost map instead of fetching it from GitHub, and `HARBOR_TELEMETRY=0`, so that Harbor sends no event when a job ends. |
| Duration | The test command runs for more than three hours in one process on our Linux host. [Check a retained run](#check-a-retained-run) needs only the lines before it |
| Live checks | Configure and run the explicit drivers in the [runtime guide](runtimes/trace_testbed/README.md#run-the-live-acceptance-check). |

```bash
PKG="$(pwd -P)"
uv sync --locked --extra mcp --extra dev --python 3.12
export PYTHONPATH="$PKG${PYTHONPATH:+:$PYTHONPATH}"
export PATH="$PKG/.venv/bin:$PATH"
env -u TRACE_TESTBED_LIVE_MODEL -u TRACE_TESTBED_MCP_AGENT_MODEL \
  -u TRACE_TESTBED_REPEAT_CONTROL -u TRACE_TESTBED_FAILURE_CONTROL -u TRACE_TESTBED_INTERRUPT_CONTROL \
  -u TRACE_TESTBED_CLAUDE_INTERRUPT_CONTROL -u TRACE_TESTBED_EXCEPTION_CONTROL \
  -u TRACE_TESTBED_FAILED_LAUNCH_CONTROL -u TRACE_TESTBED_FAILED_CAPTURE_RUN_ROOT \
  -u TRACE_TESTBED_FAILED_CAPTURE_RUN_ID -u TRACE_TESTBED_DOCKER_INSTALL_SMOKE \
  -u AWS_BEARER_TOKEN_BEDROCK \
  LITELLM_LOCAL_MODEL_COST_MAP=True HARBOR_TELEMETRY=0 \
  "$PKG/.venv/bin/python" -m pytest
```

| Runtime | Environment |
| --- | --- |
| MCP server | Hash-locked environment installed by the [runtime guide](runtimes/trace_testbed/README.md) |

## Check a retained run

We supply both Claude Code’s log and the trace obtained from it by Harbor. The comparison in the recording below can thus be repeated without access to the model. To exercise retrieval via MCP as well, we use the [package checker](evidence/trace-testbed-2026-10-29/RUNBOOK.md#check-the-retained-package).

```bash
# From the checkout root, in the shell that holds the Setup exports.
export LITELLM_LOCAL_MODEL_COST_MAP=True
export HARBOR_TELEMETRY=0
E=evidence/trace-testbed-2026-10-29
D=$E/captures-mcp-cohort
C=$D/mcp-f507e2b1ffa0407695d16a478eef2c70
(
  set -o pipefail
  python scripts/validate_trace_capture.py "$C" |
    jq -c '{atif_valid, native_parity, steps},
           (.mcp_calls[] | .tool)' &&
  jq -c .task_verifier "$C/score.json"
)
```

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/assets/retained-run-check.png">
    <img width="620" src="docs/assets/retained-run-check.gif" alt="The recorded terminal session prints the two trace checks, the read and write calls and the verifier’s reward of 1.0.">
  </picture>
</p>
<p align="center"><a href="docs/assets/retained-run-check.png">Still frame</a> &nbsp; &middot; &nbsp; <a href="docs/assets/retained-run-check.tape">Source</a> &nbsp; &middot; &nbsp; <a href="#check-a-retained-run">Repeat check</a></p>

We get `true` both for the trace being well formed (`atif_valid`) and for its agreement with the log on the fields compared (`native_parity`). Had Claude Code asked to write 43, we could still have obtained `true` twice. In fact, provided its log recorded this request, it is precisely 43 we should have found in the trace. The verifier would still have expected 42. The last command prints its saved result (in our example, a reward of 1.0).

| Retained filesystem run | Observation |
| --- | --- |
| [Recorded trajectory](evidence/trace-testbed-2026-10-29/captures-mcp-cohort/mcp-f507e2b1ffa0407695d16a478eef2c70/trajectory.json) | Claude Code uses `ToolSearch` to select the task's filesystem tools. |
| Input | Claude Code calls `mcp__filesystem__read_file` to read `17 25` from `/work/input.txt`. |
| Step 4, recorded message | “The two integers are 17 and 25, sum is 42.” |
| Output | Claude Code calls `mcp__filesystem__write_file` to write their sum, `42`, to `/work/answer.txt`. |
| Task verifier | The task verifier runs after Claude Code finishes. It finds `42` in the answer file and returns a reward of `1.0`. |
| Recorded calls | The trace retains both file calls, their arguments, and their results. |

## How the testbed works

| Component or task | Behaviour |
| --- | --- |
| Testbed MCP server | 4 client tools: `list_tasks`, `launch_task`, `get_trace`, `score_trace` |
| Harbor | Runs the agent and the task's verifier in separate containers. The agent calls the model on Amazon Bedrock. |
| Native record (native trajectory) | The agent's own log of tool requests and the results it received. |
| ATIF record | Harbor converts the native record into Agent Trajectory Interchange Format (ATIF), retaining the steps, tool calls and results. |
| Client | Retrieves the trace and its verifier report |
| Task with a declared MCP server | Claude Code calls the task's tools directly, as in the filesystem example |
| Task without a declared MCP server | mini-swe-agent v2 acts through Bash |
| Filesystem MCP server | In the example, Claude Code asks this second server to read and write files. |

<p align="center">
  <img src="docs/assets/testbed-flow.svg" width="1000" alt="An external client launches a task via MCP and retrieves the trace and report. In this example Harbor runs mini-swe-agent, which calls a model on Amazon Bedrock.">
</p>

[View the full diagram](docs/assets/testbed-flow.svg)

## Capture campaign

On 4 December 2026, we ran four tasks on Amazon Bedrock. For each of the two tasks we gave mini-swe-agent, we used GPT-6.1 Terra 15 times and GPT-6.2 Sol 15 times. We proceeded analogously for the other two tasks with Claude Code, using Claude Haiku 5.5 and Claude Opus 5.5. This accounts for the 120 ordinary launches (30 per [configuration](evidence/trace-testbed-2026-10-29/RESULTS.md#capture-campaign)).

All 30 passed the capture checks in each case. Assuming independent launches with the same probability of successful capture within a configuration, we get a two-sided 95% exact interval of 88.42% to 100% for this probability. One might be tempted to use all 120 observations, in which case one would get 96.97% to 100%. But this entails making the same assumptions across configurations, even though the tasks themselves differ between agents.

Of the 28 controls, three failed their registered checks. In C006 and C007 the verifier [could not open the submitted program](#did-the-verifier-run-the-program). In C015 mini-swe-agent asked, in one turn, both to read a program and to run it. We requested cancellation upon receiving the text of the program. There is no result for the second request in either record, so the two agree and yet the registered check fails (it required a result for each request). Whether the program ran we cannot tell.

The [plan](campaigns/capture-current-models/plan.json) and [protocol](campaigns/capture-current-models/PROTOCOL.md) specify these checks. The [evidence index](evidence/trace-testbed-2026-10-29/INDEX.md#capture-campaign) gives the recount commands, including those for the separate [12 November campaign](evidence/trace-testbed-2026-10-29/capture-campaign/report.json), in which we used Claude Sonnet 4.6. All 60 ordinary launches and all 28 controls passed on that occasion.

### Ordering results within a step

In [P040](evidence/trace-testbed-2026-10-29/capture-campaign-2026-12-04/mcp-add9e16f25d444b1a0136a15b5f5dff1/trajectory.json) Claude Code asks to read a file and to list the allowed directories, in that order. This is also the order in which the results occur in the trace. If instead we order them by the times at which Claude Code logged them, we get `[2,1]` (using the [setup](#setup) above).

```bash
E=evidence/trace-testbed-2026-10-29
C=$E/capture-campaign-2026-12-04
export LITELLM_LOCAL_MODEL_COST_MAP=True
export HARBOR_TELEMETRY=0
python -m scripts.trace_result_times "$C/mcp-add9e16f25d444b1a0136a15b5f5dff1" |
  jq -c '.steps[] | select(.step_id == 3) | .slots_by_log_time'
```

There is no ambiguity as to which result goes with which request, since we have the call identifiers. Neither ordering, however, tells us which of the two tools finished first.

## Evidence guide

| Record | Contents |
| --- | --- |
| [Results](evidence/trace-testbed-2026-10-29/RESULTS.md) | The campaigns of 4 December and 12 November, the 30 launches of 23 December with an open-weights model, and the development captures. |
| [Check retained evidence](evidence/trace-testbed-2026-10-29/RUNBOOK.md#check-the-retained-package) | Run the model-free package check on 22 development captures and 28 earlier controls. [Recount the campaign verdicts](evidence/trace-testbed-2026-10-29/INDEX.md#capture-campaign) for the campaigns of 4 December and 12 November and the launches of 23 December. |
| [Evidence index](evidence/trace-testbed-2026-10-29/INDEX.md) | The retained capture groups and the protocol, replay and verification records, with what each contains |
| [Verifier follow-up, 17 December](evidence/trace-testbed-2026-10-29/verifier-followup-2026-12-17/README.md) | The same repair with two different file permissions, followed by two new launches. |
| [December run list](evidence/trace-testbed-2026-10-29/capture-campaign-2026-12-04/RUNS.csv) | The task, launch outcome and verifier reward where recorded. The [development run list](evidence/trace-testbed-2026-10-29/RUNS.csv) covers development captures and earlier live controls. |
| [Live controls](evidence/trace-testbed-2026-10-29/live-controls/index.json) | The checker verifies file identities, reconciles the 28 passing driver exit statuses with the saved verdicts and rebuilds 26 reports. The [separate scenario checks](evidence/trace-testbed-2026-10-29/RESULTS.md#admission-and-execution-controls) match 26 of 28. |
| [December capture campaign](evidence/trace-testbed-2026-10-29/capture-campaign-2026-12-04/report.json) | The report and one evidence folder for each registered row. |
| [Launches with an open-weights model, 23 December](evidence/trace-testbed-2026-10-29/capture-open-weights-2026-12-23/report.json) | The report and one evidence folder for each of the 30 rows. |
| [Manifest](evidence/trace-testbed-2026-10-29/MANIFEST.json) | The capture groups and their configurations |

<details>
<summary>Earlier launch records and replay conventions</summary>

| Record | Interpretation |
| --- | --- |
| Retained launch records | The retained MCP transcripts name the server `compaction-bench-mcp`. The current server is `agent-trace-testbed-mcp`. The project's earlier name, `compaction-bench`, appears in package names and recorded output. The launch records of the 22 historical captures have `status` and none of `failure_cause`, `reward_valid` or `verifier_output`. Each of their `launch.json` files also has `strategy` and `steering_mode`. `launch_task` returns four fields that show how the trial ended: Harbor's `failure_cause`, `reward_valid` and `exception_info`, and the task verifier's output in `verifier_output`. Detail: [retained evidence](mcp_adapter/README.md#inspect-retained-evidence). |
| Obligation replay | `scripts/replay_obligation_case.py` evaluates 3 mapped events of the Sonnet capture of 29 October with the agent-trace-contracts reference interpreter at commit `780c5d7`, unchanged. Eight runs on 29 October recorded a placeholder for submission (`-1`, "action was not executed"). Seven later mini-swe-agent runs recorded exit status `0` for that call. |

</details>

## Repository layout

```text
mcp_adapter/              the MCP server, task runtime and retained run evidence
runtimes/trace_testbed/   the Harbor tasks and the hash-locked environment that runs them
rs_scoring/               Inspect integration for retained trace reports
harness/                  the scan of a run's records for credentials: the pinned gitleaks release and its rules
scripts/                  entry points for the server, the acceptance check and the obligation replay
tests/                    the test suite; the live drivers run only when their environment variables are set
campaigns/                the protocols and registered plans of the three capture series, and the two hash-locked environments of 12 November
evidence/                 the retained agent-trace runs, results and runbook
docs/                     the images in this README and the files that produce its terminal recording
```

| Adapter module | Responsibility |
| --- | --- |
| [server.py](mcp_adapter/server.py) | Registers the four MCP tools and starts the stdio server. |
| [runtime.py](mcp_adapter/runtime.py) | Admits the task catalogue and runs the complete Harbor launch and retrieval lifecycle. |
| [task_agents.py](mcp_adapter/task_agents.py) | Selects the task's agent and builds its locked configuration. |
| [trace_report.py](mcp_adapter/trace_report.py) | Defines the four-field report using Harbor's `Trajectory` model. |
| [run_evidence.py](mcp_adapter/run_evidence.py) | Writes redacted launch records and retains trajectories and trace reports. |
| [source_snapshot.py](mcp_adapter/source_snapshot.py) | Copies each task and its implementation and records their source identities. |
| [image_identity.py](mcp_adapter/image_identity.py) | Records the agent container's image identity through Harbor's trial hooks. |

## Trace reports

On 4 December we recorded six rewards of zero. We have no valid assessment of the answer in three of these cases (`reward_valid` is false). Even restricting ourselves to the remaining three, we cannot infer that the submitted program started. In C023 it did, and an import failed. In C006 and C007 Python could not open the file. The very same program text passed the verifier’s check in C008.

For convenience we pick out the relevant phrases in `verifier_output` (the full diagnostics are in the individual launch records).

```bash
C=evidence/trace-testbed-2026-10-29/capture-campaign-2026-12-04
jq -nr 'INDEX(input.rows[]; .run_id) as $p |
  inputs | select(.verifier_reward == 0) |
  [$p[.run_id].row_id, .reward_valid,
   (.verifier_output | [scan("Permission denied|ModuleNotFoundError|FAIL_answer")]
    | unique | join(", "))] | @tsv' \
  campaigns/capture-current-models/plan.json "$C"/mcp-*/launch.json | sort
```

```text
C006	true	Permission denied
C007	true	Permission denied
C023	true	ModuleNotFoundError
C024	false	FAIL_answer
C025	false	FAIL_answer
C026	false	FAIL_answer
```

For these six runs the flag is in `launch.json`. When that file specifies `task-verifier-validity-v1` as the `score_format`, the report includes `task_verifier.reward_valid` with any verifier result. In earlier runs we may have the flag in neither place, as is the case for the sum of 17 and 25 below. Its value is then unknown.

| Field | Contents | Filesystem run |
| --- | --- | --- |
| `trace` | The retained ATIF trace, validated with Harbor's `Trajectory` model. | The saved trace |
| `trace_id` | The run identifier used to retrieve the trace. | [`mcp-f507e2b1ffa0407695d16a478eef2c70`](evidence/trace-testbed-2026-10-29/captures-mcp-cohort/mcp-f507e2b1ffa0407695d16a478eef2c70/score.json) |
| `task_verifier` | The verifier result with the validity flag when the format includes it, or `null` if the result is absent. | `{"rewards":{"reward":1.0}}` |
| `missing_evidence` | An empty object when the verifier result is present; otherwise a `task_verifier` entry names the missing result. | `{}` |

| Related | Where |
| --- | --- |
| Retrieval | [MCP contract](mcp_adapter/README.md#4-score_trace) |
| [Optional Inspect integration](evidence/trace-testbed-2026-10-29/RUNBOOK.md#run-the-optional-inspect-integration-test) | Wraps the same retained report in Inspect score metadata without a model call. |

### Did the verifier run the program?

In step 4 of [C007](evidence/trace-testbed-2026-10-29/capture-campaign-2026-12-04/mcp-a01e5efb28c645f3892027b174604c81/trajectory.json) and [C008](evidence/trace-testbed-2026-10-29/capture-campaign-2026-12-04/mcp-13f7a98b81854c238e7e29f8b8baaa5a/trajectory.json) mini-swe-agent issued the same command to correct the program and run it. On both occasions it got back `OK` with exit status 0. It handed in the same 12 bytes. Why, then, did it get zero on the first occasion and one on the second?

It was the agent that got back `OK`. The verifier had to run the program again, as a different user. In the archives for C006 and C007 the submitted file was readable by its owner alone. What if we imposed the same restriction on the copy which passed in C008? The original verifier now gave it zero. Conversely, on making the copies from C006 and C007 readable by the verifier we got one in both cases.

The verifier now makes the file readable before changing user. On 17 December we asked the agent to do the task afresh on two occasions (R006 and R007). Each time it earned a valid reward of one and the capture checks passed. We count these runs separately. The 4 December result remains 25/28. One can [repeat the file-permission experiment](evidence/trace-testbed-2026-10-29/verifier-followup-2026-12-17/README.md) without calling a model.

## Funding

The UK AI Security Institute funded this work at [Recursive Safeguarding Ltd](https://recursive-safeguarding.org) through the Alignment Project (grant AP-S2-100116).
