# Repeats of refused recordings

In the series of [80 safety-report runs](PROTOCOL.md) seven recordings were refused, six with GPT-6.1 Terra (P001, P010,
P023, P039, P052 and P054) and one with Kimi K3.1 (P033). No report, no summary and no trace of these runs exist. The
last check before a recording is kept had found something like an access token in it. Four runs with GPT-6.1 Terra outside
the series showed the cause in two of them: the agent had listed its environment, which prints its own access token for
Amazon Bedrock, and the agent's console log broke the token over several lines, so that the program which removes it from
every kept file did not find it there.

The program now finds the token across line ends (`mcp_adapter/run_evidence.py`; the tests are in
`tests/test_redaction_representations.py`).

[plan-repeats.json](plan-repeats.json) was written after the last run of the series had ended and before the first
repeat. It has one new run for each refused row, with the same task, model and settings, and `repeats` names the row.
Each repeat is made once. If its recording is refused again, it stays refused.

The rows of the series stay as they are. The results of the repeats stand below those of the series, are read in the same
way, and are never added to them.
