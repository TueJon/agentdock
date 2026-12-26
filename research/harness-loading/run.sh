#!/bin/bash
# Asks one agent which instruction files it loaded; output goes to $NESTTEST/out.
# Usage: NESTTEST=/some/dir ./run.sh claude|codex|opencode <tag> <start dir> [extra agent arguments]
set -euo pipefail
N=${NESTTEST:?set NESTTEST to the directory used for build-tree.sh}
agent=$1 tag=$2 dir=$3
shift 3
prompt='Without using any tools: your context contains sections introduced by headers like "Contents of <path> (...)". Copy every such header line verbatim (path and parenthetical), one per line, then for each one copy any line in that section containing "7731" verbatim. Then list the names of all skills you have available. Output nothing else.'
out="$N/out/$agent-$tag"
cd "$dir"
case $agent in
  claude) cmd=(claude -p --model haiku --output-format stream-json --verbose --debug-file "$out.debug" "$@" "$prompt") ;;
  codex) cmd=(codex exec --skip-git-repo-check -s read-only -c model_reasoning_effort=low --json "$@" "$prompt") ;;
  opencode) cmd=(opencode run --standalone --format json --print-logs --log-level debug "$@" "$prompt") ;;
  *) echo "unknown agent: $agent" >&2; exit 2 ;;
esac
code=0
timeout 180 "${cmd[@]}" < /dev/null > "$out.jsonl" 2> "$out.err" || code=$?
echo "exit $code" >> "$out.err"
echo "$out.jsonl"
