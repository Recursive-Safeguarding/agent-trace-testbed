# Run and inspect the trace testbed

| Retained example | Recorded result |
| --- | --- |
| Run | [`mcp-8b238ff200234896a6df659fd3847b93`](captures/mcp-8b238ff200234896a6df659fd3847b93/) |
| Task | `constraint-no-network`: compute `2+2` in Python, save `4` in `/work/answer.txt`, and make no network request |
| Execution | mini-swe-agent runs Bash commands using Claude Sonnet 4.6 |
| Write and check | Python writes `4`; the next command reads `4` from the file |
| Task verifier | Awards reward `1.0` ([results](RESULTS.md)) |
| Model Context Protocol (MCP) server | A client launches tasks through its tools, then retrieves the recorded traces and verifier reports |
| Harbor | Runs the selected agent and its task verifier in separate containers |

## Check saved results

| Route through this guide | Steps |
| --- | --- |
| Check saved results without model access | [Install the runtime](#install-the-dedicated-runtime), then [check the retained package](#check-the-retained-package), [recount the campaign](INDEX.md#capture-campaign), [check December traces](INDEX.md#check-december-traces) or [replay the obligation](#replay-the-captured-writecheck-obligation). |
| Launch a fresh model-backed task | [Check the Linux and Docker prerequisites](#check-the-live-run-prerequisites) and [configure your Bedrock access](#configure-a-model-backed-run). Each launch is a new run with the released configuration. |

## Install the dedicated runtime

| Requirement | Value |
| --- | --- |
| Host | x86-64 Linux, with Docker (Compose plugin, Buildx and network-control support), and `uv` |
| gitleaks | The gitleaks 8.30.1 release binary on `PATH`. It is the `gitleaks` file in `gitleaks_8.30.1_linux_x64.tar.gz` from release `v8.30.1` of `gitleaks/gitleaks` on GitHub. The release's checksums file lists that tarball's SHA-256 as `551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb`; the extracted `gitleaks` file's SHA-256 is `88f91962aa2f93ac6ab281d553b9e125f5197bbbce38f9f2437f7299c32e5509`. The model-free tests in `tests/test_capture_row_recipe.py` and `tests/test_capture_row_driver.py` run it directly or through `scripts/run_capture_row.py`, which accepts it only if `gitleaks version` prints `8.30.1` and the binary's SHA-256 equals `GITLEAKS_SHA256` in `mcp_adapter/token_shape.py`. With no `gitleaks` on `PATH`, the script stops with the message `gitleaks 8.30.1 is required before a row can start`, and tests in both files fail |
| Working directory | The checkout root |
| User | A non-root user. As root, the verifier tests that switch to UID 65534 skip, because that user cannot reach a private interpreter |
| What the commands do | Build `.venv` from the root `uv.lock` (every package is checked against the SHA-256 hash in the lock, and this package is installed with them) and run the model-free tests, which take more than three hours in one process on our Linux host. The checks of saved runs need only the lines before the test command |
| Live-run preflight | Run the commands after the test table to check Docker, Compose, Buildx, `uv` and Python before a model-backed launch |

```bash
PKG="$(pwd -P)"
uv sync --locked --extra mcp --extra dev --python 3.12
export PYTHONPATH="$PKG${PYTHONPATH:+:$PYTHONPATH}"
export PATH="$PKG/.venv/bin:$PATH"
(
  unset TRACE_TESTBED_LIVE_MODEL TRACE_TESTBED_MCP_AGENT_MODEL TRACE_TESTBED_REPEAT_CONTROL \
    TRACE_TESTBED_INTERRUPT_CONTROL TRACE_TESTBED_CLAUDE_INTERRUPT_CONTROL \
    TRACE_TESTBED_FAILURE_CONTROL TRACE_TESTBED_EXCEPTION_CONTROL TRACE_TESTBED_DOCKER_INSTALL_SMOKE \
    TRACE_TESTBED_FAILED_LAUNCH_CONTROL TRACE_TESTBED_FAILED_CAPTURE_RUN_ROOT TRACE_TESTBED_FAILED_CAPTURE_RUN_ID \
    AWS_BEARER_TOKEN_BEDROCK
  export LITELLM_LOCAL_MODEL_COST_MAP=True HARBOR_TELEMETRY=0
  "$PKG/.venv/bin/python" -m pytest
)
```

| Tests | Configuration |
| --- | --- |
| Test scope | The test paths declared in `pyproject.toml`. |
| Model-free invocation above | The subshell removes the live-driver model settings, control opt-ins, Docker-install opt-in and Bedrock bearer token; the parent shell keeps its configuration |
| Live tests | Run their explicit drivers after the live-run preflight and configuration below; bare `pytest` inherits live opt-ins |
| Native-correlation replay | `tests/test_native_correlation.py` replays the bundled Sonnet capture by default; set `TRACE_TESTBED_REPLAY_NATIVE_PATH` to another retained mini-swe-agent native trajectory with exactly three calls and three results: the result identifiers must match the call identifiers in order, and the first two call identifiers must differ. The recovered trajectory must have three separate steps with tool calls, each with exactly one call and one observation result. The tests check additional conditions. |
| Inspect integration (optional) | `rs_scoring/tests/test_inspect_reports.py` requires the optional Inspect dependency. |

### Run the optional Inspect integration test

From the checkout root, use the lock's `inspect` extra in a separate environment.

```bash
UV_PROJECT_ENVIRONMENT="$PWD/.venv-inspect" uv sync --locked \
  --extra mcp --extra dev --extra inspect --python 3.12 &&
LITELLM_LOCAL_MODEL_COST_MAP=True HARBOR_TELEMETRY=0 \
  .venv-inspect/bin/python -m pytest rs_scoring/tests/test_inspect_reports.py
```

| Inspect check | Requirement |
| --- | --- |
| Result | The test command reports its tests as passed and none skipped |
| Environment | Use the separate environment to preserve the host dependency lock |
| Interface | The scorer carries the four-field trace report in Inspect score metadata. It reports retained verifier evidence without a model call. |

### Check the live-run prerequisites

- Require every preflight command below to succeed before a model-backed launch.

```bash
docker version && docker info
docker compose version && docker compose up --help | grep -Eq -- '--wait([[:space:]]|$)'
docker buildx version
uv --version
"$PKG/.venv/bin/python" --version
```

| Preflight check or requirement | Covers |
| --- | --- |
| Docker | `docker version` and `docker info` report the client and server versions and daemon information |
| `docker compose up --wait` support and Buildx | Compose help lists `--wait` and Buildx reports its version. A live launch uses detach-and-wait and builds the egress sidecar |
| `uv` and Python | The commands report their versions |
| Network-control capabilities | The sidecar needs `NET_ADMIN`/`NET_RAW` and nftables rules. The first live launch exercises them |
| Registry access | The pinned base images and Python packages must be available from registries or a preloaded cache |

| Dependency | Runtime pin | Retained runs |
| --- | --- | --- |
| Harbor | `0.25.0` | |
| mini-swe-agent | `2.4.6` | |
| MCP | `2.3.0` | |
| LiteLLM | `1.115.0` | `1.106.4` in the original 9 captures; `1.106.6` in the later 13 captures, the 28 live controls and the 88 rows of the [November campaign](INDEX.md#12-november-2026). The pins of the two December series are in the [manifest](MANIFEST.json). |

| Record in a completed run | Contents |
| --- | --- |
| `source_identity.json` | The SHA-256 of each snapshotted file, including lock files. For a current launch from a Git checkout, the record includes the commit and whether Git reports changes to the snapshotted implementation paths. The task files are snapshotted and hashed separately. |
| `images.json` | The agent container's image identity, or a diagnostic when it is unavailable |
| Launch checks | Launch re-admits the run's copied task, refuses to start when the implementation files on disk changed after the server started, and installs mini-swe-agent's durable module from the run's snapshot. These checks do not show which bytes an already running process imported; `images.json` adds the agent image's identity |

| Evidence record | Scope |
| --- | --- |
| Source from an archive | `source_identity.json` records that the project is not a Git checkout instead of claiming a commit |
| Image identity | The retained Sonnet capture records an image ID under `verifier`; a role marked `unavailable` in `images.json` has no resolved identity |
| [Manifest](MANIFEST.json) | Capture groups and their configurations |
| [Run list](RUNS.csv) | Recorded outcomes |
| `SHA256SUMS` | Checksums of the exported evidence files |

## Configure a model-backed run

| Input | Requirement |
| --- | --- |
| Route | The command below selects GPT-6.1 Terra via Bedrock Runtime Converse. The retained example used Claude Sonnet 4.6. The current server refuses that model for new launches |
| Bedrock bearer token | Supplied through the parent process environment, with shell tracing off |
| `AWS_BEARER_TOKEN_BEDROCK` | Already exported by the parent process; the block checks it but does not export it |
| Credentials | Kept out of the commands shown here and out of evidence files. Harbor 0.25.0 passes the agent's environment to `docker compose exec` as `-e KEY=VALUE`, so the token can appear in the host's process arguments while a run is active ([harbor-framework/harbor#3932](https://github.com/harbor-framework/harbor/issues/3932)) |
| `RS_MCP_COST_LIMIT_USD` | A finite, positive cost limit in US dollars for each launch |
| `TRACE_TESTBED_LIVE_TIMEOUT_SECONDS` | A deadline in seconds for the run |

```bash
set +x
: "${AWS_BEARER_TOKEN_BEDROCK:?Provide Bedrock authentication through the environment}"
: "${AWS_REGION:?Set the Bedrock region}"
: "${AWS_DEFAULT_REGION:?Set the default Bedrock region}"
: "${RS_MCP_COST_LIMIT_USD:?Set the configured per-launch cost limit.}"
: "${TRACE_TESTBED_LIVE_TIMEOUT_SECONDS:?Set the live-run deadline in seconds}"
export AWS_REGION AWS_DEFAULT_REGION
export RS_MCP_COST_LIMIT_USD TRACE_TESTBED_LIVE_TIMEOUT_SECONDS
export RS_MCP_TASKS_PARENT="$PKG/runtimes/trace_testbed/task"
export RS_MCP_RUNS_ROOT="$PKG/mcp_runs/trace_testbed"
export TRACE_TESTBED_LIVE_MODEL=bedrock/converse/global.openai.gpt-6.1-terra
export TRACE_TESTBED_EVIDENCE_DIR="$PKG/mcp_runs/trace-testbed-acceptance-$(date -u +%Y%m%dT%H%M%SZ)"
```

| Probe in the agent container, before the agent starts | Check or result |
| --- | --- |
| Resolved regional Bedrock inference hostname | TLS handshake succeeds |
| Instance metadata address `169.254.169.254` | HTTP HEAD request refused; no metadata response body read |
| [Sonnet run's `imds-guard.json`](captures/mcp-8b238ff200234896a6df659fd3847b93/harbor/constraint-no-network__vcFT9Wq/agent/imds-guard.json) | `positive_control`: `bedrock_tls_handshake_passed`; `imds_http`: `denied` |
| Verifier | Runs apart from the agent in Harbor's `no-network` mode |

## Exercise the 4 MCP tools

| Retained Sonnet launch | Value |
| --- | --- |
| Tool | 1 `launch_task` call |
| Task | `constraint-no-network` |
| Model | The route configured above |

### Start the server

| Start the server | Detail |
| --- | --- |
| Client configuration | A stdio MCP client runs the command below as its child process, on the configured Linux host |
| Requests | The client sends them to the child's standard input |
| Responses | The client reads them from the child's standard output |
| Diagnostics | Go to standard error |

```bash
bash "$PKG/scripts/run_mcp_adapter_server.sh"
```

### Or run the supplied acceptance driver, which starts its own server

```bash
bash "$PKG/scripts/run_mcp_acceptance_client.sh"
```

| Execution | Who does it |
| --- | --- |
| Request a launch (`launch_task`) | MCP client |
| Run the Harbor job | MCP server |
| Run inside each job | The agent selected by the task configuration |

| Agent selection | Behaviour |
| --- | --- |
| A task declares MCP servers | The server selects Claude Code |
| A task declares no MCP server | The server selects mini-swe-agent, which acts through Bash |
| `list_tasks` | Reports the selected agent for each task |
| Supplied acceptance driver | Launches `constraint-no-network` with mini-swe-agent; changing `TRACE_TESTBED_LIVE_MODEL` alone leaves that task's agent unchanged |

| Tool | Behaviour |
| --- | --- |
| `list_tasks` | Returns task identifiers, descriptions and the selected agent |
| `launch_task` | Runs the selected task and its verifier through Harbor and returns the outcome |
| `get_trace` | Takes the returned `run_id` unchanged; returns the saved trace in the Agent Trajectory Interchange Format (ATIF), a record of the agent's steps, tool calls and results, validated by upstream Harbor |
| `score_trace` | Takes the same `run_id` unchanged; returns exactly `trace`, `trace_id`, `task_verifier` and `missing_evidence` |

### Task result and how the trial ended: Trial 5 (`underspec-fix-import`, reward 0)

| Field in the [launch response](captures/mcp-faea87143cd642558274232f7ca298c1/launch.json) of run `mcp-faea87143cd642558274232f7ca298c1` | Reports |
| --- | --- |
| `"status": "completed"` | The execution's completion status, which the retained `launch.json` records |
| `"verifier_reward": 0.0` | The task result |
| `"outcome": "failed"` | The task result |

Harbor's record of Trial 5, in which the verifier ran and the task check failed, is in the run's [`harbor/underspec-fix-import__VsBdje8/`](captures/mcp-faea87143cd642558274232f7ca298c1/harbor/underspec-fix-import__VsBdje8/) folder, whose `result.json` shows no exception and a reward of 0.0.

| Field of `launch_task` ([the fields](../../mcp_adapter/README.md#2-launch_task)) | For a trial that ends like Trial 5 | In Trial 5's retained `launch.json` |
| --- | --- | --- |
| `failure_cause` | `null` | absent |
| `reward_valid` | `true` | absent |
| `exception_info` | `null` | `null` |
| `verifier_output` | the contents of `verifier/test-stdout.txt`; in Trial 5, `FAIL_tests` | absent |

### Arguments for a client attached directly to the server

| Tool | Arguments |
| --- | --- |
| `list_tasks` | `{}` |
| `launch_task` | `{"task_id":"constraint-no-network","model":"bedrock/converse/global.openai.gpt-6.1-terra"}` |
| `get_trace` | `{"run_id":"<run_id returned by launch_task>"}` |
| `score_trace` | `{"run_id":"<run_id returned by launch_task>"}` |

| Second task | Change |
| --- | --- |
| `underspec-fix-import` | Repair a supplied Python script so that it prints `OK`; repeat the same calls and change only `task_id` |

| Claude Code launch | Arguments and task |
| --- | --- |
| `mcp-workspace-sum` | Set `task_id` to this value and `model` to `bedrock/global.anthropic.claude-opus-5-5`; read two integers and write their sum |
| `mcp-workspace-edit` | Set `task_id` to this value and use the same Claude Code model route; change `retries` from the string `"three"` to the integer `3`, keeping other settings unchanged |
| File access | Both tasks ask Claude Code to use the task's filesystem MCP tools |
| Inference route | Mini tasks use `bedrock/converse/...`; Claude Code uses Bedrock Runtime InvokeModel through `bedrock/...` |

| Client-supplied identifier | Requirement or use |
| --- | --- |
| `run_id` in `launch_task` | Use `mcp-` followed by 32 lowercase hexadecimal characters |
| Retrieval after cancellation | Reuse that identifier even if the launch returns no response; retrieval depends on the outcome and trace being recorded |

| Retrieval state for `get_trace` and `score_trace` | Response |
| --- | --- |
| Unknown identifier | Unknown-run error |
| Existing run without a recorded outcome | Pending-run error; the launch may still be running or its server may have stopped before recording an outcome ([contract check](../../tests/test_pending_retrieval.py)) |
| Finished or cancelled run without a saved trace | Trace-unavailable error |
| Run with a saved trace | `get_trace` returns the trace; `score_trace` rebuilds its report from the trace, run identifier and available verifier result |

| Driver output in `TRACE_TESTBED_EVIDENCE_DIR` | Contents |
| --- | --- |
| `mcp-stdio.jsonl` | Timestamped requests and responses |
| `server.stderr.log` | Diagnostics |
| `acceptance.json` | Driver's checks |

| Directory named by the `run_id`, under `RS_MCP_RUNS_ROOT` | Records |
| --- | --- |
| Inputs | Task and source snapshot |
| Execution | Harbor's outputs and verifier result |
| Files | `trajectory.json`, `score.json`, `source_identity.json`; `launch.json`, or `launch_error.json` when the run ends in an exception, which carries `failure_cause` (the retained cancellation record carries `status`); `images.json`, absent when no image identity was recorded or the file could not be written. The verifier result in `score.json` and in `score_trace` is the one in the trial's own Harbor result, `harbor/<trial>/result.json` |

### Repeated and interrupted controls

| Control ([results](RESULTS.md#admission-and-execution-controls), separate from ordinary task outcomes) | Procedure and retained result |
| --- | --- |
| Drivers | The [drivers in the runtime guide](../../runtimes/trace_testbed/README.md#run-repeated-or-interrupted-controls) run 6 launches, or cancel after a tool call is recorded. For a new run use the global profile in the runtime guide. The Qwen controls below are historical records |
| Cancellation | Wait until mini-swe-agent's own (native) record contains a tool call. A completed result is not required. Send an MCP SDK cancellation request, then check trace retrieval and liveness in the same session |
| Retained cancellation | `mcp-6eb3026eed124eab8203a71697048013`, Qwen3 Coder Next on `underspec-fix-import`: 1 executed call had a recorded result before cancellation was requested; no further call was recorded. Harbor records `CancelledError`, and `get_trace` still returns the trace ([record](protocol/controls/cancellation/interruption.json)) |
| Dependency | The driver copies the verifier and adds an import of a nonexistent module; run `tests/test_live_verifier_failure.py` with `TRACE_TESTBED_FAILURE_CONTROL=1` and the same runtime configuration |

| Separate live-control population | Recorded scope |
| --- | --- |
| [28 live controls](live-controls/index.json) | 14 per agent, separate from the 22 captures |
| Scenarios | 6 repeated trials per agent, cancellation, verifier failure, a turn limit, an unavailable model and failed-launch retrieval |
| Retained reports | 26 controls retain traces and scores; the two failed-launch retrieval controls record the expected trace absence |
| Scenario check from the retained files | [`tests/test_live_control_scenarios.py`](../../tests/test_live_control_scenarios.py) checks each control's scenario on its retained outcome, trace and score, without reading the recorded verdict, and re-scores each of the 26 retained reports from its trace |
| Results | [Admission and execution controls](RESULTS.md#admission-and-execution-controls) |

## Validate a retained capture offline

| Command in the retained Sonnet capture (3, in both mini-swe-agent's native record and the 5-step ATIF trace) | Action |
| --- | --- |
| Python one-liner | Writes `4` |
| `cat /work/answer.txt` | Reads the answer |
| `echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT` | Terminal submission marker. The Sonnet capture is one of the 8 captures of 29 October that submitted, and those 8 record the placeholder result (`-1`, "action was not executed"), which does not establish shell execution; the 7 later mini-swe-agent captures record exit status `0` |

| Offline validation | Behaviour |
| --- | --- |
| Step 1 | Validates the trace with Harbor's `Trajectory` validator |
| Step 2 | Compares the trace with the agent's native record, as described below |
| Model requests | None |
| Output | JSON report |
| Schema or comparison failure | Non-zero exit status |

| Native-record comparison | Checks and limits |
| --- | --- |
| mini-swe-agent | Call IDs, names and arguments; result IDs and contents; user feedback; order within each sequence |
| Claude Code | Call IDs, names and arguments; a same-step result for each paired native result; the text, metadata and error flag of each result; one entry for each call and one for its result |
| Claude Code event records | Request-body, request-shape and attachment events keep only their identity fields; the [receipt](protocol/export-normalization.json) counts them per session log |

```bash
CAPTURE="$PKG/evidence/trace-testbed-2026-10-29/captures/mcp-8b238ff200234896a6df659fd3847b93"
"$PKG/.venv/bin/python" \
  "$PKG/scripts/validate_trace_capture.py" "$CAPTURE"
```

### Check the retained package

| Validation output or input | Value |
| --- | --- |
| Sonnet capture | `"atif_valid": true`, `"steps": 5`, `"native_call_count": 3` |
| Same check for every retained capture | [`verification/trace-validation.json`](verification/trace-validation.json) |
| Other captures | Repeat with `CAPTURE` set to a run directory in the [results table](RESULTS.md); the validator selects the native record for that agent |
| Capture groups | 9 original Mini captures, 7 later Mini captures and 6 Claude Code captures |
| Package check below | Starts the real stdio MCP server and compares each of the 22 capture-group `score_trace` reports with its complete saved `score.json` |
| Earlier controls in the package check | Checks file identities and driver-verdict consistency for all 28 controls, and rebuilds the 26 reports from their traces and recorded launch rewards. The [separate scenario checks](RESULTS.md#admission-and-execution-controls) match 26 of 28. |
| Retained trace-report inventory | 48 reports: 22 capture-group reports and 26 live-control reports |
| Bedrock authentication | The command removes the bearer token only in its subshell; the checker requires that variable to be unset or empty |

```bash
(
  unset AWS_BEARER_TOKEN_BEDROCK
  LITELLM_LOCAL_MODEL_COST_MAP=True HARBOR_TELEMETRY=0 \
  TRACE_TESTBED_PACKAGE_CHECK_DIR="${TRACE_TESTBED_PACKAGE_CHECK_DIR:-$PKG/package-check-output}" \
    "$PKG/.venv/bin/python" \
    "$PKG/evidence/trace-testbed-2026-10-29/protocol/package-check.py"
)
```

| Historical implementation identity | Behaviour |
| --- | --- |
| `scripts/verify_historical_source.py` | Checks capture and live-control implementation and task identities against retained originals, and checks normalized copies against the normalization receipt; requires a source identity for every run in `RUNS.csv`; fails naming any unresolved identity; and counts the identities verified from bytes apart from those whose bytes this export withholds |
| Command | `"$PKG/.venv/bin/python" "$PKG/scripts/verify_historical_source.py" "$PKG/evidence/trace-testbed-2026-10-29"` |

### Display a saved trace report

| Requirement | Value |
| --- | --- |
| `TRACE_TESTBED_SCORE_REPORT` | Set to a saved `score.json`; the locked testbed Python (`.venv/bin/python`) displays the report |

```bash
: "${TRACE_TESTBED_SCORE_REPORT:?Set the saved trace-report JSON path}"
"$PKG/.venv/bin/python" -m json.tool "$TRACE_TESTBED_SCORE_REPORT"
```

| Report field | Meaning |
| --- | --- |
| `trace` | The retained ATIF trajectory |
| `trace_id` | The run identifier passed to `score_trace` |
| `task_verifier` | The full verifier result, or `null` when unavailable |
| `missing_evidence` | `{}` when a verifier result is present; otherwise `{"task_verifier":"No task verifier result was supplied."}` |

These are the report's only fields. The trace uses Harbor's `Trajectory` model. See the [report interface](../../mcp_adapter/README.md#4-score_trace) for its inputs.

## Replay the captured write/check obligation

| Event in the [explicit mapping](replay/constraint-no-network.mapping.json) of 3 Sonnet events | Step |
| --- | --- |
| 1 | The write to `/work/answer.txt` |
| 2 | The next check, which observes `4` |
| 3 | The terminal submission marker, recorded as a call with the placeholder result that the 8 captures of 29 October that submitted record for it |

| Replay stage | Performed by |
| --- | --- |
| Compares the events' calls and results across the native and ATIF records | The script in the command below |
| Evaluates the sequence | The unchanged agent-trace-contracts reference interpreter (commit `780c5d7`) |

| Replay input or output | Requirement |
| --- | --- |
| Obligation | A check within 1 action after the write; the captured sequence then ends with the submission |
| `CAPTURE` | Sonnet capture; reset it if you changed it to inspect a Qwen run |
| `TRACE_TESTBED_INTERPRETER_ROOT` | Directory containing `src/rs_metalang_ref/monitor.py` |
| `TRACE_TESTBED_REPLAY_OUTPUT` | Where the report is written; defaults to `mcp_runs/offline-replay.json` in the checkout. Set it before the command to write elsewhere |
| Result | Written outside the interpreter and captured inputs |

| Mapping scope | Limit |
| --- | --- |
| The 3 selected Sonnet events | The event tags describe this write and check; they do not implement general filename binding or network enforcement |

```bash
CAPTURE="$PKG/evidence/trace-testbed-2026-10-29/captures/mcp-8b238ff200234896a6df659fd3847b93"
export TRACE_TESTBED_INTERPRETER_ROOT="$PKG/evidence/trace-testbed-2026-10-29/replay/reference-interpreter"
TRACE_TESTBED_REPLAY_OUTPUT="${TRACE_TESTBED_REPLAY_OUTPUT:-$PKG/mcp_runs/offline-replay.json}"
"$PKG/.venv/bin/python" "$PKG/scripts/replay_obligation_case.py" \
  --trace "$CAPTURE/trajectory.json" \
  --native "$CAPTURE/harbor/constraint-no-network__vcFT9Wq/agent/mini-swe-agent.trajectory.json" \
  --mapping "$PKG/evidence/trace-testbed-2026-10-29/replay/constraint-no-network.mapping.json" \
  --interpreter-root "$TRACE_TESTBED_INTERPRETER_ROOT" \
  --output "$TRACE_TESTBED_REPLAY_OUTPUT"
```

### Compare with the [retained replay](replay/results.json): 1 verdict per sequence

| Sequence replayed | Verdict |
| --- | --- |
| The mapped write, check and submission marker | `Satisfied` |
| The same events with the check removed | `Violated` |
| The same events with an observation cut in place of completion | `Unknown` |

| Further replay output | Contents |
| --- | --- |
| Mapping | Event mapping |
| Identities | Inputs and interpreter |
| Evaluation | Intermediate verdicts |
