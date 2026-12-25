<h1 align="center">
  <picture>
    <source media="(max-width: 900px)" srcset="docs/assets/banner-narrow.svg">
    <img src="docs/assets/banner-wide.svg" width="1000" alt="agent-trace-testbed, by Recursive Safeguarding">
  </picture>
</h1>

<p align="center">A testbed for running coding agents on small tasks and for checking the recorded trace of each run against the agent's own log.</p>

<p align="center">
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white">
  <img alt="Model Context Protocol" src="https://img.shields.io/badge/protocol-MCP-1E293B">
  <img alt="Harbor 0.25.0" src="https://img.shields.io/badge/Harbor-0.25.0-1E293B">
  <img alt="ATIF v1.7" src="https://img.shields.io/badge/ATIF-v1.7-1E293B">
  <img alt="MIT licence" src="https://img.shields.io/badge/licence-MIT-1E293B">
</p>

<p>
  <picture>
    <source media="(max-width: 900px)" srcset="docs/assets/what-it-does-narrow.svg">
    <img src="docs/assets/what-it-does-wide.svg" width="1000" alt="The task is to add the two numbers in the file input.txt and to write the sum into the file answer.txt, a small task for testing the testbed itself. An AI agent works on it in a sandbox, that is, an isolated environment. What comes back is the answer, 42, for which a separate program, the verifier, gave the score 1, that is, right, and the trace, the step-by-step record of the run. Two of its steps are shown: the agent opens input.txt and finds 17 and 25, and it writes 42 into answer.txt.">
  </picture>
</p>

The testbed gives a task to an AI agent, which works on it in a sandbox, an isolated environment. An agent is a language model together with its scaffold, the software that carries out the model's tool calls, that is, its requests to use a tool, for instance to run a shell command. When the agent has stopped, a separate program, the verifier, gives the answer a score, which is 1 for a right answer and 0 for a wrong one. The testbed returns this score together with the trace, the step-by-step record of what the agent wrote, which tool calls it made and what they returned. We call each such attempt at a task a run.

It is meant for people who evaluate agents and want to know how an agent came to its answer. Each scaffold writes the agent's own log of the run, in a format of its own. The testbed turns this log into a trace in one common format, so that the runs of different agents can be read in the same way, and another program of ours checks whether a tool call or a result was lost or changed in the conversion. In our main experiment with 120 runs, trace and log agree every time, and so they do in 30 more runs with an open-weight model, whose weights anyone can download.

Recursive Safeguarding built the testbed with funding from the UK AI Security Institute.

## Two examples

### A run of Claude Code

On 1 November 2026, before our main experiment, we asked an agent with the scaffold Claude Code, one of the two that we use, to add the two numbers in `input.txt`, 17 and 25, and to write the sum to `answer.txt`. Afterwards `answer.txt` held 42, and the verifier gave it the score 1.

Reading a file does not change it, so the two files do not show whether the agent opened `input.txt`. The [trace](evidence/trace-testbed-2026-10-29/captures-mcp-cohort/mcp-f507e2b1ffa0407695d16a478eef2c70/trajectory.json) shows that it did, in step 3, and that the agent said in step 4: "The two integers are 17 and 25, sum is 42." The extract below shows these two steps, with shortened names. In step 2, which is left out here and in the picture at the top, the agent had looked up its tools.

```text
3  read_file    input.txt    → 17 25
4  write_file   answer.txt   ← 42
   verifier     answer.txt   score 1
```

The trace does not show whether the agent used the two numbers for its answer.

### 30 runs of one task

In our main experiment of 4 December 2026 agents with the other scaffold, the open-source program mini-swe-agent, got one task 30 times, 15 times with each of two models: to compute 2 + 2 in Python and write the result to a file. The file held 4 and the score was 1 after every run.

In 29 of the 30 runs the command that wrote the file also checked that it holds 4. The task had not asked for this, but the agent's standing instructions recommend testing one's work. In the remaining run, number P086, the agent wrote the file and handed in its work without a check. The results do not show this, because the file and the score are the same as in all the other runs and the commands printed nothing, which is so in most of them. In the [trace of P086](evidence/trace-testbed-2026-10-29/capture-campaign-2026-12-04/mcp-966c32bb757d48778dfab3b4ade6291f/trajectory.json) one sees that the check is missing.

## Results

The main experiment, on 4 December 2026, consists of 120 ordinary runs. They cover four small tasks. With mini-swe-agent and the models GPT-6.1 Terra and GPT-6.2 Sol, the agents had to compute 2 + 2 or to repair a program, and with Claude Code and the models Claude Haiku 5.5 and Claude Opus 5.5, they had to add two numbers or to correct a settings file. Every task was run 15 times with each of its two models. We had fixed the [plan](campaigns/capture-current-models/plan.json) and the [protocol](campaigns/capture-current-models/PROTOCOL.md) before the first run.

An ordinary run passes if we get back all the files that it should produce, if the testbed returns its trace, and if trace and log agree. To agree means that every tool call that the log records as executed is in the trace, in the same order and with the same result. A right answer is not required, because these runs test the record. (The answers were right in all 120, and also in the 30 later runs with the open-weight model.)

<p>
  <picture>
    <source media="(max-width: 900px)" srcset="docs/assets/results-narrow.svg">
    <img src="docs/assets/results-wide.svg" width="1000" alt="One square for each run of two series, made on 4 and 23 December 2026, that is, for each attempt to let an AI agent do a small task. In all 150 ordinary runs, the trace, which is the step-by-step record of a run, holds every tool call that the agent's own log records as executed, with its result, as was required. All 150 answers were right as well and have the score 1. There were 30 runs each with GPT-6.1 Terra, GPT-6.2 Sol, Claude Haiku 5.5 and Claude Opus 5.5 on 4 December and with Qwen3 Coder Next on 23 December. Before the ordinary runs, on 4 December, we made 28 control runs to test the testbed. What each of them had to end with was fixed beforehand, and 25 came out as required. In the first 14, the positive controls, we changed nothing and required the right answer, score 1, and a trace that agrees with the log. In two of these a right answer has the score 0, because the verifier, the program that scores the answers, could not open the file, which we repaired before the ordinary runs. The other 14, the runs with fault injection, we stopped or broke on purpose, and there we required that the testbed reports the run as stopped or failed and keeps the steps made until then, each tool call with its result. We cancelled one of these after the result of the first of two tool calls, so that the second lacks the required result.">
  </picture>
</p>

| 2026 | Model | Ordinary runs passed | Control runs passed |
| :--- | :--- | ---: | ---: |
| 12 Nov | Claude Sonnet 4.6 | [60 of 60](evidence/trace-testbed-2026-10-29/capture-campaign/report.json) | 28 of 28 |
| 4 Dec | GPT-6.1 Terra, GPT-6.2 Sol, Claude Haiku 5.5, Claude Opus 5.5 | [**120 of 120**](evidence/trace-testbed-2026-10-29/capture-campaign-2026-12-04/report.json) | 25 of 28 |
| 23 Dec | Qwen3 Coder Next | [30 of 30](evidence/trace-testbed-2026-10-29/capture-open-weights-2026-12-23/report.json) | none made |

The picture shows the runs of 4 and 23 December. The experiment of 12 November was an earlier one of the same kind, with one model, and its 60 ordinary runs and 28 control runs stand only in the table. The model of 23 December, Qwen3 Coder Next, is the open-weight one. All three experiments took their tasks from the same four small ones, so they do not show how the testbed does with long ones.

The page [How a trace is checked](docs/how-a-trace-is-checked.md) explains the comparison of trace and log. It also compares the agents' own logs with Amazon's count of the model calls, since Amazon ran the models for us, and says what each comparison leaves open, for example that a trace made from the log cannot show whether the log itself is complete.

### Control runs of 4 December 2026

On the same day, before the 120 ordinary runs, we made 28 control runs to test the testbed itself. These are runs of which we know how they have to come out: for each of them we had decided beforehand what the testbed has to report, and a control run passes if it reports this. In 14 (C001 to C014), the positive controls, we changed nothing and tried out single and repeated runs; unlike the ordinary runs, these also had to get the score 1 to pass. The other 14 (C015 to C028) are fault injection, that is, we interrupted the run or broke something on purpose; we cancelled some, for instance, and in others we named a model that does not exist.

25 of the 28 passed and three did not. In C006 and C007 the agent had repaired a small Python program correctly and got the score 0, because the verifier was not allowed to open the file. That was our mistake, in the [permissions of the file](evidence/trace-testbed-2026-10-29/verifier-followup-2026-12-17/README.md), and we corrected it before the 120 runs.

The third run that did not pass is C015. The agent had made two tool calls at once, and we cancelled the run after the first one had returned. Trace and log agree, but the second tool call has no result in either, and we had required one for each. We do not know whether it was executed.

## Setup

The rest of this page is for readers who want to check a run or use the testbed themselves; the results are explained further under [Further details](#further-details).

The program `uv` installs every package in the exact version that `uv.lock` names. The first four commands of the block below are enough to check a saved run, while the last one runs all tests that call no model, which takes more than three hours in one process on our Linux host.

| You need | |
| :--- | :--- |
| In every case | x86-64 Linux and `uv` |
| For the tests and for new runs | Docker with the Compose plugin, Buildx and support for network control |
| For the tests | The program gitleaks 8.30.1 on `PATH`. The [runbook](evidence/trace-testbed-2026-10-29/RUNBOOK.md#install-the-dedicated-runtime) names the release file and its SHA-256. |
| To check a saved run | `jq`, a small program that reads files in the JSON format, on `PATH` |
| For new runs | The [runtime guide](runtimes/trace_testbed/README.md#run-the-live-acceptance-check), with installation steps of its own |

```bash
# From the checkout root.
PKG="$(pwd -P)"
uv sync --locked --extra mcp --extra dev --python 3.12
export PYTHONPATH="$PKG${PYTHONPATH:+:$PYTHONPATH}"
export PATH="$PKG/.venv/bin:$PATH"

# All tests without a model: more than three hours. The -u options switch off the tests that call one
# or build the task images.
# The last two settings: LiteLLM, the library that calls the models, fetches no price list,
# and Harbor, the framework that runs the agents, sends no telemetry.
env -u TRACE_TESTBED_LIVE_MODEL -u TRACE_TESTBED_MCP_AGENT_MODEL \
  -u TRACE_TESTBED_REPEAT_CONTROL -u TRACE_TESTBED_FAILURE_CONTROL -u TRACE_TESTBED_INTERRUPT_CONTROL \
  -u TRACE_TESTBED_CLAUDE_INTERRUPT_CONTROL -u TRACE_TESTBED_EXCEPTION_CONTROL \
  -u TRACE_TESTBED_FAILED_LAUNCH_CONTROL -u TRACE_TESTBED_FAILED_CAPTURE_RUN_ROOT \
  -u TRACE_TESTBED_FAILED_CAPTURE_RUN_ID -u TRACE_TESTBED_DOCKER_INSTALL_SMOKE \
  -u AWS_BEARER_TOKEN_BEDROCK \
  LITELLM_LOCAL_MODEL_COST_MAP=True HARBOR_TELEMETRY=0 \
  "$PKG/.venv/bin/python" -m pytest
```

## Check a saved run

The repository holds both the trace of the run with 17 and 25 and the agent's own log of it, so you can compare the two yourself, without calling a model. You need x86-64 Linux, `jq` and the first four commands of the [Setup](#setup). The recording shows the commands in a terminal.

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
    <img width="620" src="docs/assets/retained-run-check.gif" alt="A recorded terminal session. It prints atif_valid true and native_parity true, the two calls read_file and write_file, and the score 1.0.">
  </picture>
</p>
<p align="center"><a href="docs/assets/retained-run-check.png">Still frame</a> &nbsp; &middot; &nbsp; <a href="docs/assets/retained-run-check.tape">Source</a></p>

The first thing printed is `atif_valid`, where `true` means that the trace has the form required by ATIF (Agent Trajectory Interchange Format), a common format for such records. Next comes `native_parity`, which is `true` if the trace and the log agree on the fields compared. After that you see the number of steps, the two tool calls `read_file` and `write_file`, and the saved score, 1.0.

If the agent had written 43, its log and the trace would both hold 43 and would agree. The verifier expects 42 and would have given 0, which is why the score is saved as well.

The program that compares them, `scripts/validate_trace_capture.py`, takes the folder of any run of the testbed, so you can check your own runs in the same way.

## How the testbed works

You use the testbed through a program that starts runs and fetches their traces. It can be any MCP client, that is, any program that uses the tools of an MCP server through the open standard MCP (Model Context Protocol). The testbed brings such a server with it, which offers the four tools in the table below.

For each run the server calls Harbor, an open-source framework made by others, which runs the agent on the task in the sandbox, here a Docker container. The model itself runs on Amazon Bedrock, a paid service. When the agent has stopped, the verifier runs in a second container.

The conversion of the agent's log into the trace, in the common format ATIF, is done by Harbor too. For mini-swe-agent this conversion does not say which result belongs to which tool call, so the testbed adds this from the log. The server checks the form of the trace and returns it, alone or as part of a short report. The report can also be [stored in the results of Inspect](rs_scoring/inspect_scorers.py), the evaluation framework of the UK AI Security Institute, as an entry without a score. The server does not compare the trace with the log; this is done by the separate program used under [Check a saved run](#check-a-saved-run).

What the testbed adds to Harbor is the server with its four tools, the four tasks, for mini-swe-agent the links between the tool calls and their results, and the comparison with the log.

| Tool | What it does |
| :--- | :--- |
| `list_tasks` | Lists the tasks, with one line of description for each. |
| `launch_task` | Starts one run and returns how it ended. It takes the task, the model and, if wanted, the effort (how much the model may think). |
| `get_trace` | Returns the trace of a run. |
| `score_trace` | Returns the report of a run: its trace, its identifier, the verifier's result, and what is missing. It gives no score of its own. |

| Scaffold | Its two tasks | How it works |
| :--- | :--- | :--- |
| mini-swe-agent v2 | Compute 2 + 2 (`constraint-no-network`), repair a program (`underspec-fix-import`) | It works through the Bash shell. |
| Claude Code | Add two numbers (`mcp-workspace-sum`), correct a settings file (`mcp-workspace-edit`) | It works through the file tools of a second MCP server. |

## Start your own runs

To start a run you need an account at Amazon Bedrock, where the models run, and a Linux machine with Docker, the software for the containers. The [runtime guide](runtimes/trace_testbed/README.md) goes through the installation and the first run. On our small tasks the runs were short: each of the 120 runs of 4 December took between 37 and 62 seconds, and the recorded costs add up to 1.08 US dollars for all of them. The server asks for a cost limit for each run (`RS_MCP_COST_LIMIT_USD`), so that a longer task cannot become expensive unnoticed.

The model has to run on Bedrock, and you give its name in `launch_task`. The server accepts the models whose identifier begins with `global.`, with one exception that the [runtime guide](runtimes/trace_testbed/README.md#configure-the-server) names, and also Qwen3 Coder Next. For Claude Code it has to be a model by Anthropic. The scaffold can be mini-swe-agent or Claude Code; a third one needs a change to the code, in [task_agents.py](mcp_adapter/task_agents.py).

The tasks come from the folder named by `RS_MCP_TASKS_PARENT`. The server offers every folder in it that holds a task in Harbor's format. Each of them has to meet some [conditions](mcp_adapter/runtime.py), or else the server does not start. For example, the task must give agent and verifier no access to the network, apart from the connection to the model. All our saved runs use the four tasks in `runtimes/trace_testbed/task/`.

## Saved runs and records

| Record | What it holds |
| :--- | :--- |
| [Page of results](evidence/trace-testbed-2026-10-29/RESULTS.md) | The runs of 4 December, 12 November and 23 December, and the runs made during development |
| [Evidence index](evidence/trace-testbed-2026-10-29/INDEX.md) | Every group of saved runs and records, with the commands that count them again |
| [Amazon's count of the model calls](evidence/trace-testbed-2026-10-29/amazon-call-count/README.md) | The number of model calls and of tokens (small pieces of text) that Amazon counted on 4 and 23 December, with a [program](scripts/compare_amazon_count.py) that compares it with the agents' own logs |
| [Check of the saved package](evidence/trace-testbed-2026-10-29/RUNBOOK.md#check-the-retained-package) | The commands that check, without a model, the 22 runs and 28 control runs made while we developed the testbed, before the experiments under [Results](#results) |
| [Run list of 4 December](evidence/trace-testbed-2026-10-29/capture-campaign-2026-12-04/RUNS.csv) | Task and status of each of the 148 runs, and its score where there is one. The runs made during the development have [a list of their own](evidence/trace-testbed-2026-10-29/RUNS.csv). |
| [Verifier check of 17 December](evidence/trace-testbed-2026-10-29/verifier-followup-2026-12-17/README.md) | The programs that C006, C007 and, after our correction, C008 handed in, scored again under two file permissions, and two new runs |
| [Earlier control runs](evidence/trace-testbed-2026-10-29/live-controls/index.json) | The 28 control runs of 2 November 2026, the same as in the row "Check of the saved package". They are a third set, which the table under [Results](#results) does not count. The [check of each control run](evidence/trace-testbed-2026-10-29/RESULTS.md#admission-and-execution-controls) from these files passes for 26 of the 28, and the page gives the reason for the other two. |
| [Manifest](evidence/trace-testbed-2026-10-29/MANIFEST.json) | The groups of runs and their settings |

## Further details

<details>
<summary>Why C006 and C007 got the score 0</summary>

In C006, [C007](evidence/trace-testbed-2026-10-29/capture-campaign-2026-12-04/mcp-a01e5efb28c645f3892027b174604c81/trajectory.json) and [C008](evidence/trace-testbed-2026-10-29/capture-campaign-2026-12-04/mcp-13f7a98b81854c238e7e29f8b8baaa5a/trajectory.json) the agent had to repair `run.py`, a Python program whose first line imports a module that does not exist. Each time it took this line out (in C006 by writing the file anew), ran the program and got `OK`, and all three runs handed in the same 12 bytes. The verifier then runs the program once more as another user. In C006 and C007 only the owner was allowed to read the file, so the score was 0.

We noticed this and corrected the permissions on our machines before we made C008, which got the score 1, and all later runs. On 17 December 2026 we tried it again with the saved files and the same verifier: the file of C008 gets 0 when only its owner may read it, and the other two get 1 when everybody may. This can be [repeated without a model](evidence/trace-testbed-2026-10-29/verifier-followup-2026-12-17/README.md). Since that day the verifier also makes the file readable itself, and two new runs with this change, R006 and R007, got the score 1 and passed. We count them separately, so the result of 4 December stays 25 of 28.

</details>

<details>
<summary>Count the results again</summary>

The command below counts the results from the file `report.json`, which lists all 148 runs. It prints `control 25 28` and `planned 120 120`, where `planned` stands for the ordinary runs.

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

This count does not show that each result belongs to the run that was planned. The [recount of each file](evidence/trace-testbed-2026-10-29/INDEX.md#4-december-2026) does, by comparing all 148 results with the plan: the task, the scaffold, the model and the effort, which is how much the model may think. The traces can also be [checked against the agents' own logs](evidence/trace-testbed-2026-10-29/INDEX.md#check-december-traces).

</details>

<details>
<summary>Confidence intervals</summary>

Suppose that every run with one model has the same probability of passing, independently of the others. Then 30 passes out of 30 give a two-sided exact 95% confidence interval for this probability from 88.42% to 100%. For all 120 runs together the interval is 96.97% to 100%, under the stronger assumption that the probability is also the same for all four models and all four tasks.

</details>

<details>
<summary>The six scores of 0 on 4 December 2026</summary>

Six runs of 4 December 2026, all of them control runs, have a 0 in the field `verifier_reward`, which holds the score. In C024, C025 and C026 the verifier had no answer to judge; their field `reward_valid` is `false`, and the 0 says nothing about the agent's work. The field is `true` in the other three. In C023 the program started and an import failed, while in C006 and C007 Python could not open the file, although the program in it was right. The command below picks the decisive words from `verifier_output`, the messages of the verifier. It needs the field `reward_valid`, which the runs made during the development, among them the one with 17 and 25, do not have.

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

</details>

<details>
<summary>The order of two results in one step</summary>

In run [P040](evidence/trace-testbed-2026-10-29/capture-campaign-2026-12-04/mcp-add9e16f25d444b1a0136a15b5f5dff1/trajectory.json) the agent made two tool calls in one step: to read a file, and to list the directories that it may use. The trace gives the two results in this order. In the agent's own log the two tool calls stand in the same order and only their results the other way round, and the command below, which sorts them by the time of the log, prints `[2,1]` (using the [setup](#setup) above). Each result carries the identifier of its tool call, so one can always tell which belongs to which, but one cannot read from either order which of the two tool calls finished first.

```bash
E=evidence/trace-testbed-2026-10-29
C=$E/capture-campaign-2026-12-04
export LITELLM_LOCAL_MODEL_COST_MAP=True
export HARBOR_TELEMETRY=0
python -m scripts.trace_result_times "$C/mcp-add9e16f25d444b1a0136a15b5f5dff1" |
  jq -c '.steps[] | select(.step_id == 3) | .slots_by_log_time'
```

</details>

<details>
<summary>The report of a run</summary>

The report has four fields. The examples come from the run with 17 and 25.

- `trace` is the trace, validated with Harbor's `Trajectory` model.
- `trace_id` is the identifier of the run, here [`mcp-f507e2b1ffa0407695d16a478eef2c70`](evidence/trace-testbed-2026-10-29/captures-mcp-cohort/mcp-f507e2b1ffa0407695d16a478eef2c70/score.json).
- `task_verifier` is the verifier's result, here `{"rewards":{"reward":1.0}}`, or `null`. It includes `reward_valid` if `launch.json`, the file with the outcome of the run, names the format `task-verifier-validity-v1`.
- `missing_evidence` is empty if the verifier's result is there, as here. Otherwise its entry `task_verifier` names what is missing.

The [guide to the server](mcp_adapter/README.md#4-score_trace) describes the report in full.

</details>

<details>
<summary>A rule checked on a recorded run</summary>

The script [replay_obligation_case.py](scripts/replay_obligation_case.py) answers one question about a recorded run: after the agent had written its answer file, did it open the file again in its next step? It puts this question as a rule to an interpreter from our earlier project agent-trace-contracts, a program that judges whether a sequence of steps keeps to a rule. The interpreter is used unchanged (commit `780c5d7`), and [a copy](evidence/trace-testbed-2026-10-29/replay/reference-interpreter/) is in this repository.

The run is one with Claude Sonnet 4.6 of 29 October 2026 (`mcp-8b238ff200234896a6df659fd3847b93`). We picked three of its steps by hand, in which the agent writes the file, opens it again and hands in its work, and for these the interpreter returns `Satisfied`. The [runbook](evidence/trace-testbed-2026-10-29/RUNBOOK.md#replay-the-captured-writecheck-obligation) has the command, and the [saved verdicts](evidence/trace-testbed-2026-10-29/replay/results.json) also cover the same steps without the check and with the end cut off.

</details>

<details>
<summary>Names and fields in older records</summary>

The project was called `compaction-bench` before, and this name still appears in package names and in recorded output, for instance in the saved MCP transcripts, where the server is called `compaction-bench-mcp` instead of `agent-trace-testbed-mcp`. The launch records of the 22 development runs are also older than the present format: they have the field `status` but none of the fields `failure_cause`, `reward_valid` and `verifier_output`. With these three and with `exception_info`, `launch_task` now reports how a run ended. The older `launch.json` files have two further fields, `strategy` and `steering_mode`. The [guide to the server](mcp_adapter/README.md#inspect-retained-evidence) describes how to read them.

In eight runs of 29 October 2026 the command with which mini-swe-agent hands in its work has a placeholder as its result (`-1`, "action was not executed"), whereas seven later runs of this agent recorded the exit status `0` for it.

</details>

<details>
<summary>The folders of this repository</summary>

```text
mcp_adapter/              the server, and the code that carries out a run and writes its records
runtimes/trace_testbed/   the four tasks and the locked environment that runs them
rs_scoring/               the code that stores the report of a run in the results of Inspect
harness/                  the scan of a run's records for credentials: the pinned gitleaks release and its rules
scripts/                  the programs to start, for example the server and the comparison of a trace with its log
tests/                    the tests; those that call a model run only when their environment variables are set
campaigns/                the protocols and plans of the three experiments, and the two locked environments of that of 12 November
evidence/                 the saved runs, the results and the runbook
docs/                     the page on how a trace is checked, the images, and the files that produce the terminal recording
```

</details>

<details>
<summary>Seven modules of <code>mcp_adapter/</code></summary>

| Module | What it does |
| :--- | :--- |
| [server.py](mcp_adapter/server.py) | Offers the four tools through MCP and starts the server. |
| [runtime.py](mcp_adapter/runtime.py) | Reads the folder of tasks and carries out a run from its start to the return of its files. |
| [task_agents.py](mcp_adapter/task_agents.py) | Chooses the agent of a task and builds its configuration with fixed versions. |
| [trace_report.py](mcp_adapter/trace_report.py) | Defines the report with its four fields, on the basis of Harbor's `Trajectory` model. |
| [run_evidence.py](mcp_adapter/run_evidence.py) | Writes the records of a run, without the Bedrock access token, and keeps its trace and its report. |
| [source_snapshot.py](mcp_adapter/source_snapshot.py) | Copies the task and records the checksums of the task and of the code that ran it. |
| [image_identity.py](mcp_adapter/image_identity.py) | Records which container image the agent ran in. |

</details>

## Funding

<p><img src="docs/assets/aisi-logo-panel.png" height="48" alt="UK AI Security Institute logo"></p>

The UK AI Security Institute funded this work at [Recursive Safeguarding Ltd](https://recursive-safeguarding.org) through the Alignment Project (grant AP-S2-100116).

The MIT licence does not cover the logo of the UK AI Security Institute.
