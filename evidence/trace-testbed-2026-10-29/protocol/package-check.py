import asyncio,hashlib,json,os,subprocess,sys,tempfile
from pathlib import Path
from datetime import datetime,timezone
from harbor.models.trajectories import Trajectory
from markdown_it import MarkdownIt
from mcp import Client
from mcp_adapter.recording import recorded_stdio
from mcp_adapter.retrieval_validation import json_differences
from mcp_adapter.task_agents import AGENTS_BY_IMPORT_PATH


def require(condition, message):
    """Fail loudly. An `assert` statement is removed when Python runs with -O or PYTHONOPTIMIZE."""
    if not condition:
        raise ValueError(message)


def assert_aggregate_matches_saved(recorded, saved_scores):
    """The demonstration summary must equal the verified score report of every run.

    `recorded` maps a run id to its entry in the demonstration summary and
    `saved_scores` maps a run id to the score report the MCP server returned
    for that run and the checker verified against the capture. The whole
    report is compared, not only the headline: a category or a message that
    drifts while the headline stays the same is still a drift, and the
    summary must cover exactly the runs the checker verified.
    """
    require(set(recorded) == set(saved_scores),
            f"the summary covers {sorted(recorded)}, "
            f"the verified reports cover {sorted(saved_scores)}")
    for run_id, saved in saved_scores.items():
        entry = recorded[run_id]
        summary = entry.get("score") if isinstance(entry, dict) else None
        require(isinstance(summary, dict),
                f"{run_id}: the summary entry carries no full score report")
        require(not report_differences(summary, saved),
                f"{run_id}: the summary's score report differs from the verified report")


def report_differences(before, after, path=()):
    return json_differences(before, after)


def require_matching_trace(actual, expected, message):
    require(not report_differences(actual, expected), message)


def verify_current_replay(captures, reports):
    """Compare every current report with its complete retained score report."""
    if set(captures) != set(reports):
        raise ValueError("Current MCP report coverage differs from retained capture coverage")
    results = {}
    for run_id, capture in captures.items():
        saved = json.loads((capture / "score.json").read_bytes())
        differences = report_differences(saved, reports[run_id])
        if differences:
            raise ValueError("Current report differs from retained score: " + run_id)
        results[run_id] = {"matches_historical_score": True,
                           "differences": differences, "report": reports[run_id]}
    return results


def bash_blocks(markdown):
    """The bash code fences of a CommonMark text, in order."""
    return [token.content for token in MarkdownIt("commonmark").parse(markdown)
            if token.type == "fence" and token.info.split()[:1] == ["bash"]]


def verify_live_controls(bundle):
    """Verify the distinct control group without replaying it as the 22 captures."""
    import csv
    from collections import Counter

    group = bundle / "live-controls"
    index = json.loads((group / "index.json").read_bytes())
    record = json.loads((bundle / "MANIFEST.json").read_bytes())["live_controls"]

    # The adapter's registry is the one place that names an agent and its import path.
    import_paths = {agent.name: path for path, agent in AGENTS_BY_IMPORT_PATH.items()}
    require(index["schema_version"] == "live-controls-v1", "Unknown live-control schema")
    controls, identities = index["controls"], index["sha256"]
    require(bool(controls) and len(controls) == record["count"], "Live-control count mismatch")
    require(index["source_commit"] == record["source_commit"], "Live-control source mismatch")
    require(record["index"] == "live-controls/index.json", "Unexpected live-control index")
    files = {str(p.relative_to(group)) for p in group.rglob("*") if p.is_file()}
    require(files == set(identities) | {"index.json"}, "Unindexed or missing live-control files")
    for name, expected in identities.items():
        path = group / name
        require(not path.is_symlink() and path.resolve().is_relative_to(group.resolve()),
                "Unsafe live-control evidence path")
        require(hashlib.sha256(path.read_bytes()).hexdigest() == expected,
                "Live-control checksum mismatch: " + name)

    def read(name):
        require(name in identities, "Unregistered live-control record")
        return json.loads((group / name).read_bytes())

    with (bundle / "RUNS.csv").open(newline="") as handle:
        listed = list(csv.DictReader(handle))
    capture_ids = {row["run_id"] for row in listed if row["group"] != "live-controls"}
    run_rows = [row for row in listed if row["group"] == "live-controls"]
    require(len(run_rows) == len(controls), "Live-control run-list count mismatch")
    run_map = {row["run_id"]: row for row in run_rows}
    require(len(run_map) == len(run_rows), "Duplicate live-control run-list identity")
    ids, names, referenced, agents = set(), set(), set(), Counter()
    verdicts = Counter()
    retained_traces = 0
    for row in controls:
        run_id = row["run_id"]
        require(run_id not in ids | capture_ids and row["name"] not in names,
                "Duplicate control or capture identity")
        ids.add(run_id)
        names.add(row["name"])
        require(row["source_commit"] == index["source_commit"], "Control source mismatch")
        require(row["agent"] in import_paths, "Unknown control agent")
        verdict, outcome, source = (read(row[key]) for key in ("verdict", "outcome", "source_identity"))
        for key in ("name", "kind", "agent", "run_id", "source_commit"):
            require(verdict[key] == row[key], "Control verdict identity mismatch")
        require(outcome["run_id"] == run_id, "Control outcome identity mismatch")
        require(source["repository"]["commit"] == row["source_commit"], "Control source identity mismatch")
        require(verdict["source_clean"] == source["repository"]["clean"], "Control clean-state mismatch")
        require(verdict["agent_configuration"]["import_path"] == import_paths[row["agent"]],
                "Control agent configuration mismatch")
        passed, driver = verdict["passed"], verdict["driver"]
        require(passed is None or type(passed) is bool, "Invalid control verdict")
        if driver is None:
            require(passed is None and verdict["verdict_basis"] == "unassessed",
                    "Missing driver observation was labelled passed")
        else:
            require(type(driver["exit_code"]) is int, "Invalid driver exit status")
            require(passed is (driver["exit_code"] == 0), "Driver exit status contradicts verdict")
            require(verdict["verdict_basis"] == "retained driver exit status", "Unknown verdict basis")
        for receipt in verdict["receipts"]:
            observed = receipt["retained_fields"]
            if passed is True:
                require(observed.get("passed") is not False, "Driver pass contradicts retained verdict")
                require(not (observed.get("failed_checks") or observed.get("errors")
                             or observed.get("failures")),
                        "Driver pass contradicts retained failures")
                require(all(value is True for value in observed.get("checks", {}).values()),
                        "Driver pass contradicts retained checks")
        trace = read(row["trace"]) if row["trace"] else None
        score = read(row["score"]) if row["score"] else None
        if trace is not None:
            Trajectory.model_validate(trace)
            require(trace["agent"]["name"] == row["agent"], "Control trace agent mismatch")
            require(row["trace_absence_reason"] is None, "Present trace marked absent")
            retained_traces += 1
        else:
            require(bool(row["trace_absence_reason"]), "Missing trace was not explained")
        require((trace is None) == (score is None), "Control report and trace: one is missing")
        if score is not None:
            from mcp_adapter.trace_report import TraceReport, score_trace
            require(set(score) == set(TraceReport.model_fields),
                    "Control report has fields other than the four of the report")
            TraceReport.model_validate(score)
            require(score["trace_id"] == run_id, "Control score identity mismatch")
            require(not report_differences(score["trace"], trace),
                    "Control report embeds another trace than the retained one")
            # The report is what the scorer returns for the retained trace and the
            # verifier reward the launch outcome records (None when it recorded none).
            reward = outcome.get("verifier_reward")
            recomputed = score_trace(
                trace, trace_id=run_id,
                task_verifier=None if reward is None else {"rewards": {"reward": reward}})
            require(not report_differences(score, recomputed.model_dump(mode="json")),
                    "Control report differs from the report its own trace and outcome score to")
        actual = run_map.get(run_id)
        require(actual is not None, "Control omitted from the run list")
        expected = {
            "role": row["kind"], "task_id": outcome.get("task_id"), "model": outcome.get("model"),
            "litellm": row["litellm"],
            "launch_status": outcome.get("status"), "outcome": outcome.get("outcome"),
            "verifier_reward": outcome.get("verifier_reward"),
            "trace_steps": len(trace["steps"]) if trace else None,
        }
        require(all(actual[key] == ("" if value is None else str(value)) for key, value in expected.items()),
                "Control run-list values differ from retained records")
        for key in ("verdict", "outcome", "source_identity", "trace", "score"):
            if row[key] is not None:
                require(row[key].startswith(run_id + "/"), "Control refers to another run's file")
                referenced.add(row[key])
        agents[row["agent"]] += 1
        verdicts["unassessed" if passed is None else "passed" if passed else "failed"] += 1
    require(referenced == set(identities), "Control files have no record reference")
    return {"count": len(controls), "by_agent": dict(agents), "verdicts": dict(verdicts),
            "retained_traces": retained_traces, "source_commit": index["source_commit"]}


def main():
 root=Path.cwd()
 # TRACE_TESTBED_PACKAGE_CHECK_DIR is the folder that collects the checker's outputs; each run
 # writes into a fresh folder of its own inside it, so running the documented
 # command again never meets an earlier run's files.
 base=Path(os.environ["TRACE_TESTBED_PACKAGE_CHECK_DIR"]).resolve(); base.mkdir(parents=True,exist_ok=True)
 out=Path(tempfile.mkdtemp(prefix="run-",dir=base))
 bundle=root/"evidence/trace-testbed-2026-10-29"; captures=bundle/"captures"
 live_controls=verify_live_controls(bundle)
 scope=json.loads((bundle/"protocol/acceptance-scope.json").read_text())
 groups=scope["retained_groups"]
 require(groups["captures"]==scope["primary_demonstration"], "The primary demonstration is not the captures group")
 run_ids=[run_id for run_ids in groups.values() for run_id in run_ids]
 require(len(run_ids)==len(set(run_ids)), "A run appears in more than one retained group")
 require(set(run_ids)==set(scope["native_reconciliation_expected"]), "The retained groups differ from the runs the scope expects native reconciliation for")
 for group, run_ids_in_group in groups.items():
  require(set(run_ids_in_group)=={p.name for p in (bundle/group).iterdir() if p.is_dir()}, f"The runs of group {group} differ from its folders")
 def ids():
  recorded={str(p.relative_to(bundle)):hashlib.sha256(p.read_bytes()).hexdigest() for group, run_ids_in_group in groups.items() for run_id in run_ids_in_group for p in (bundle/group/run_id).rglob("*") if p.is_file()}
  recorded.update({str(p.relative_to(bundle)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (bundle/"live-controls").rglob("*") if p.is_file()})
  return recorded
 before=ids()
 from mcp_adapter.capture_validation import validate_capture
 rows=[]
 for group,run_ids_in_group in groups.items():
  for run_id in sorted(run_ids_in_group):
   capture=bundle/group/run_id
   trace=Trajectory.model_validate_json((capture/"trajectory.json").read_bytes())
   public=validate_capture(capture)
   cli=subprocess.run([sys.executable,str(root/"scripts/validate_trace_capture.py"),str(capture)],capture_output=True,text=True)
   require(cli.returncode==0, (capture.name,cli.stderr))
   require(json.loads(cli.stdout)==public, "The shipped validator reports another result than validate_capture")
   require(public["atif_valid"] and public["native_parity"] and public["steps"]==len(trace.steps), "A capture is not ATIF-valid with native parity and the same step count")
   parity={k:v for k,v in public.items() if k not in ("atif_valid","native_parity","steps","agent")}
   rows.append({"group":group,"run_id":capture.name,"official_atif_valid":True,"atif_step_count":len(trace.steps),"native_comparison":{"matched":True,"details":parity}})
 require(len(rows)==len(run_ids), "The checker validated another number of captures than the scope lists")
 validation={r["run_id"]:r for r in json.loads((bundle/"verification/trace-validation.json").read_text())["captures"]}
 require(set(validation)==set(run_ids), "trace-validation.json covers other runs than the scope")
 for row in rows:
  saved=validation[row["run_id"]]
  require(saved["official_atif_valid"] and saved["mcp_trace_retrieved"], "trace-validation.json does not record this run as valid and retrieved")
  require(saved["atif_step_count"]==row["atif_step_count"], "trace-validation.json records another step count")
  require(saved["native_comparison"]==row["native_comparison"], "trace-validation.json records another native comparison")
  require(scope["native_reconciliation_expected"][row["run_id"]] is True, row)
 # Execute the exact documented offline validator and replay shell blocks.
 shells=bash_blocks((bundle/"RUNBOOK.md").read_text())
 for n,block in enumerate(shells):
  test=subprocess.run(["bash","-n"],input=block,text=True,capture_output=True)
  require(test.returncode==0, (n,test.stderr))
 # The documented commands run as written; the reader's shell says where the replay report goes.
 env=dict(os.environ);env["PKG"]=str(root);env["CAPTURE"]=str(captures/"mcp-8b238ff200234896a6df659fd3847b93")
 env["TRACE_TESTBED_REPLAY_OUTPUT"]=str(out/"runbook-replay.json")
 for name,needle in [("documented-validator","scripts/validate_trace_capture.py"),("documented-replay","--interpreter-root")]:
  matches=[x for x in shells if needle in x];require(len(matches)==1, name)
  block=matches[0]
  result=subprocess.run(["bash","-c",block],env=env,capture_output=True,text=True)
  (out/(name+".stdout")).write_text(result.stdout);(out/(name+".stderr")).write_text(result.stderr)
  require(result.returncode==0, (name,result.stderr))
 # Both deterministic admission refusals and all saved captures use the real MCP SDK/server.
 os.environ.update(RS_MCP_TASKS_PARENT=str(root/"runtimes/trace_testbed/task"),RS_MCP_COST_LIMIT_USD="1.00")
 require(not os.environ.get("AWS_BEARER_TOKEN_BEDROCK"), "AWS_BEARER_TOKEN_BEDROCK must be unset or empty")
 async def exercise():
  admissions=[]; current_reports={}
  for group in groups:
   os.environ["RS_MCP_RUNS_ROOT"]=str(bundle/group)
   async with Client(recorded_stdio(root,out/(group+"-mcp-stdio.jsonl"),out/(group+"-server.stderr.log"),trial="retained-package"),cache=None) as client:
    listed=await client.call_tool("list_tasks",{}); require(not listed.is_error, "list_tasks returned an error")
    for label,args,needle in ([
     ("invalid-task",{"task_id":"not-a-real-task","model":"not-a-provider/model"},"unknown task"),
     ("missing-authentication",{"task_id":"constraint-no-network","model":"bedrock/converse/global.openai.gpt-6.2-sol","effort":"medium"},"AWS_BEARER_TOKEN_BEDROCK")] if group=="captures" else []):
     response=await client.call_tool("launch_task",args)
     admissions.append({"control":label,"arguments":args,"response":response.model_dump(mode="json",by_alias=True),"refused":response.is_error})
     # Retain the actual response even when verification rejects it.
     (out/"admission-responses.json").write_text(json.dumps(admissions,indent=2)+"\n")
     require(response.is_error, f"The refusal {label} was not reported as an error")
     require(needle.lower() in " ".join(x.text for x in response.content if hasattr(x,"text")).lower(), f"The refusal {label} does not say why")
    for row in (r for r in rows if r["group"]==group):
     capture=bundle/group/row["run_id"]
     trace=await client.call_tool("get_trace",{"run_id":row["run_id"]}); require(not trace.is_error, f"get_trace failed for {row['run_id']}")
     require_matching_trace(trace.structured_content,json.loads((capture/"trajectory.json").read_text()), "get_trace returned another trace than the capture holds")
     score=await client.call_tool("score_trace",{"run_id":row["run_id"]}); require(not score.is_error, f"score_trace failed for {row['run_id']}")
     current_reports[row["run_id"]]=score.structured_content
     require_matching_trace(score.structured_content["trace"],trace.structured_content, "The report embeds another trace than get_trace returned")
     require(score.structured_content==json.loads((capture/"score.json").read_text()), "score_trace returned another report than the saved score.json")
     row["mcp_trace_exact"]=True
  demo=bundle/"verification/demonstration-scores.json"
  recorded={r["run_id"]:r for r in json.loads(demo.read_text())["runs"]}
  saved_scores={row["run_id"]:json.loads((bundle/row["group"]/row["run_id"]/"score.json").read_text()) for row in rows}
  assert_aggregate_matches_saved(recorded,saved_scores)
  retrieval=json.loads((bundle/"verification/mcp-score-retrieval.json").read_text())["captures"]
  require(len(retrieval)==len(run_ids) and {r["run_id"] for r in retrieval}==set(run_ids), "The score retrieval record covers other runs than the scope")
  require(all(r["called_through_mcp_client"] and r["returned_report_equal_saved_score_json"] for r in retrieval), "The score retrieval record does not show every report retrieved through the MCP client and equal to the saved one")
  captures_by_id={row["run_id"]:bundle/row["group"]/row["run_id"] for row in rows}
  # Retain the actual MCP output even when verification rejects a new difference.
  (out/"current-score-reports.json").write_text(json.dumps(current_reports,indent=2)+"\n")
  differences={run_id:report_differences(saved_scores[run_id],report) for run_id,report in current_reports.items()}
  (out/"current-score-differences.json").write_text(json.dumps(differences,indent=2)+"\n")
  replay=verify_current_replay(captures_by_id,current_reports)
  for row in rows:
   result=replay[row["run_id"]]
   row["mcp_score_matches_historical"]=result["matches_historical_score"]
  (out/"current-score-replay.json").write_text(json.dumps(replay,indent=2)+"\n")
  return admissions
 admissions=asyncio.run(exercise()); require(ids()==before, "The checker changed a retained file")
 (out/"package-check.json").write_text(json.dumps({"observed_at":datetime.now(timezone.utc).isoformat(),"captures":rows,"live_controls":live_controls,"admission_controls":admissions,"capture_files_unchanged":True,"original_identities":before,"documented_validator_passed":True,"documented_replay_passed":True,"shell_blocks_syntax_checked":len(shells),"passed":True},indent=2)+"\n")
 print(json.dumps({"passed":True,"captures":len(rows),"captures_by_group":{group:len(run_ids_in_group) for group,run_ids_in_group in groups.items()},"admission_controls":len(admissions),"live_controls":live_controls["count"],"live_controls_by_agent":live_controls["by_agent"],"files_unchanged":True}))
 return 0


if __name__=="__main__":
 raise SystemExit(main())
