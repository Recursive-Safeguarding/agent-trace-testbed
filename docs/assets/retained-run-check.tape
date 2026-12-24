# Records retained-run-check.gif and retained-run-check.png from a fresh clone.
# From the checkout root, with Docker:
#   docker build -t agent-trace-testbed-vhs - < docs/assets/recording.Dockerfile
#   docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp \
#     -v "$PWD:/srv/testbed" -w /srv/testbed agent-trace-testbed-vhs \
#     docs/assets/retained-run-check.tape
# The hidden block runs the README's install commands with their output in a log file.
# The commands typed after Show are the ones in the README section "Check a retained run".
Require uv
Require jq

Output docs/assets/retained-run-check.gif

Set Shell "bash"
Set FontSize 30
Set Columns 50
Set Rows 14
Set Padding 16
Set Margin 12
Set MarginFill "#165354"
Set TypingSpeed 25ms
Set CursorBlink false
Set Theme {"name": "Recursive Safeguarding dark", "background": "#0A101E", "foreground": "#E1E7EF", "selection": "#1D283A", "cursor": "#2BD4BD", "cursorAccent": "#0A101E", "black": "#0A101E", "brightBlack": "#AAB6C5", "red": "#F87272", "brightRed": "#F87272", "green": "#14B8A6", "brightGreen": "#2BD4BD", "yellow": "#D9A45B", "brightYellow": "#D9A45B", "blue": "#6BB1DC", "brightBlue": "#6BB1DC", "magenta": "#CC85AC", "brightMagenta": "#CC85AC", "cyan": "#5EEAD4", "brightCyan": "#99F6E4", "white": "#E1E7EF", "brightWhite": "#E1E7EF"}

Hide
Type "export PS1='\[\e[92m\]> \[\e[0m\]' PS2=''"
Enter
Type 'PKG="$(pwd -P)"; uv sync --locked --extra mcp --extra dev --python 3.12 >/tmp/setup.log 2>&1 && export PYTHONPATH="$PKG${PYTHONPATH:+:$PYTHONPATH}" PATH="$PKG/.venv/bin:$PATH" && echo setup-$((6*7)) || tail -n 8 /tmp/setup.log'
Enter
Wait+Screen@6m /setup-42/
Type "clear"
Enter
Sleep 500ms
Show

Sleep 600ms

Type "export LITELLM_LOCAL_MODEL_COST_MAP=True"
Enter
Type "export HARBOR_TELEMETRY=0"
Enter
Type "E=evidence/trace-testbed-2026-10-29"
Enter
Sleep 600ms
Ctrl+L
Type "D=$E/captures-mcp-cohort"
Enter
Type "C=$D/mcp-f507e2b1ffa0407695d16a478eef2c70"
Enter
Sleep 300ms
Type "("
Enter
Type "  set -o pipefail"
Enter
Type '  python scripts/validate_trace_capture.py "$C" |'
Enter
Type "    jq -c '{atif_valid, native_parity, steps},"
Enter
Type "           (.mcp_calls[] | .tool)' &&"
Enter
Type '  jq -c .task_verifier "$C/score.json"'
Enter
Type ")"
Enter
Wait+Screen@2m /native_parity":true/
Wait+Screen@30s /reward":1.0/
Sleep 500ms
Screenshot docs/assets/retained-run-check.png
Sleep 4s
