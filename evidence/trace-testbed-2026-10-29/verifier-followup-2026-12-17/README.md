# Why did the same repair get two different marks?

Compare step 4 of [C007](../capture-campaign-2026-12-04/mcp-a01e5efb28c645f3892027b174604c81/trajectory.json)
and [C008](../capture-campaign-2026-12-04/mcp-13f7a98b81854c238e7e29f8b8baaa5a/trajectory.json).
In each case mini-swe-agent deleted the offending import and ran the file.
The Bash command was identical. Both times the result was `OK` with exit status 0.
The 12 bytes handed in were also identical, down to the final newline.
Yet the verifier awarded [zero](../capture-campaign-2026-12-04/mcp-a01e5efb28c645f3892027b174604c81/launch.json)
and [one](../capture-campaign-2026-12-04/mcp-13f7a98b81854c238e7e29f8b8baaa5a/launch.json).

The agent and the verifier run the program separately. In C006 and C007
Python exited with status 2 when it tried to open `/work/run.py` in the
verifier. Both zeros have `reward_valid` set to true. In
[C023](../capture-campaign-2026-12-04/mcp-e5a56621868a49e380b1f6a89ecac485/launch.json)
the flag and reward were the same, but Python got as far as the import.

## 4 December 2026

The recorded file hashes in all three source inventories agree. A file
hash covers its contents. It says nothing about who may read the file.

| Control | Input mode | Submitted mode | Agent's last line on step 4 | Verifier | Reward |
| --- | --- | --- | --- | --- | ---: |
| [C006](../capture-campaign-2026-12-04/mcp-ca1d6404222d4150b7eff5872ef7ec06/trajectory.json) | 0600 | 0600 | OK | Permission denied | 0 |
| C007 | 0600 | 0600 | OK | Permission denied | 0 |
| C008 | 0644 | 0644 | OK | Passed | 1 |

The modes come from the [headers of the returned archives](archive-modes.json).
In C006 the agent also listed the directory before editing the file. Its
step 3 result shows `-rw-------`. Git drops the difference between 0600
and 0644 on checkout. The private archives establish the modes of the
files returned to us. We cannot recover the state of a mount in a verifier
container that has since been removed.

## Holding the program fixed

On 17 December, before asking the agent for any further repairs, we took
each saved submission in turn. We gave its owner user ID 1000, ran the
program as user 65534 and varied the initial mode and the verifier.
The table gives the reward in each of the four conditions. All three
copies gave exactly the same table.

| Initial read access | [4 December verifier](../historical-source/campaign/b36b4017eea57dcd10619c984e515cc9a32918497f4ac3b0149da09589e87e1c) | [Corrected verifier](../../../runtimes/trace_testbed/task/underspec-fix-import/tests/test.sh) |
| --- | --- | --- |
| Owner only (0600) | 0 · Permission denied | 1 · OK |
| Everyone (0644) | 1 · OK | 1 · OK |

Thus we could make the successful submission in C008 fail, and either
of the failed submissions pass, without changing one byte of the answer.
Read access suffices to reproduce the discrepancy under these conditions.
We varied no model parameter and obtained no further agent observations
in this comparison.

The [image build](../../../runtimes/trace_testbed/task/underspec-fix-import/environment/Dockerfile)
now sets both source files to 0644. The verifier makes the submitted file
readable before changing user. We checked both precautions separately.
A wrong answer, a missing program and a program with a failing import each
scored zero. When the verifier could not change the permissions of an
existing file on a read-only mount it issued no reward. The [record](replay.json)
includes the read checks, program hashes, output and error streams.

## Two fresh launches on 17 December

We fixed a [two-row plan](../../../campaigns/capture-current-models/verifier-followup.json)
and [procedure](../../../campaigns/capture-current-models/VERIFIER-FOLLOWUP.md)
after seeing the December failures. Both launches used mini-swe-agent and
GPT-6.1 Terra at medium requested effort on the same import task. Each had
its own MCP session. Both agents submitted `print('OK')` followed by a
newline. The submitted file had mode 0644 each time.

| Follow-up | Earlier row | Calls / results | Trace and score returned exactly | Valid reward | Evidence |
| --- | --- | ---: | --- | ---: | --- |
| R006 | C006 | 3 / 3 | Yes | 1 | [Trace](mcp-dbf8dc29198d48edad1b5fd69011d751/trajectory.json) · [Launch](mcp-dbf8dc29198d48edad1b5fd69011d751/launch.json) · [Verdict](mcp-dbf8dc29198d48edad1b5fd69011d751/verification.json) |
| R007 | C007 | 4 / 4 | Yes | 1 | [Trace](mcp-ab530806e137417583df852860eda616/trajectory.json) · [Launch](mcp-ab530806e137417583df852860eda616/launch.json) · [Verdict](mcp-ab530806e137417583df852860eda616/verification.json) |

Both runs recorded the same 28 implementation files, with the same digests, in
`source_identity.json`. Eight of the 28 and one task file have changed since. The
package keeps the original bytes of all nine, indexed in the
[source manifest](../historical-source/manifest.json) under `follow_up_source_copies`
and `campaign_source_copies`. Run
`python -m pytest -q tests/test_campaign_evidence.py::test_follow_up_source_identities_resolve_without_repository_history`
to check both runs without Git history.

The two launches show that the corrected testbed worked on these occasions.
The source and the model draws could both differ from 4 December. The
fixed-program comparison isolates access to the file. The fresh launches
cannot tell us how often a future launch will succeed. The registered
results remain **120/120 ordinary capture checks and 25/28 controls**.
C015 concerns interruption and was outside this check.

Each `replies.json` contains the structured replies to `launch_task`,
`get_trace` and `score_trace` from one session. Its `verification.json`
also records the comparisons with a fresh retrieval. The file modes in
this directory are extracts from the return archives. Checking the tar
headers themselves requires the original archives.

## Repeating the file-access experiment

From the repository root on Linux with Docker and Python 3.12 or later,
give the experiment a new output path. Image builds may need access to
registries and package servers. The test containers run without network
access or model calls.

```bash
python3 scripts/replay_verifier_permissions.py --output /tmp/verifier-comparison.json
```
