#!/bin/bash
# Builds the synthetic nested-dock tree used for the harness loading matrix.
# Usage: NESTTEST=/some/dir ./build-tree.sh
set -euo pipefail
N=${NESTTEST:?set NESTTEST}
mk() { # dir LABEL skill
  local d=$1 L=$2 s=$3
  mkdir -p "$d/.agents/skills/$s" "$d/.claude/skills/$s-claude"
  printf '# %s dock\nMarker: %s-AGENTS-7731\n' "$L" "$L" > "$d/AGENTS.md"
  printf '@AGENTS.md\n\nMarker: %s-CLAUDE-7731\n' "$L" > "$d/CLAUDE.md"
  printf 'Marker: %s-GEMINI-7731\n' "$L" > "$d/GEMINI.md"
  printf -- '---\nname: %s\ndescription: synthetic %s skill\n---\nDo nothing.\n' "$s" "$L" > "$d/.agents/skills/$s/SKILL.md"
  printf -- '---\nname: %s-claude\ndescription: synthetic %s claude skill\n---\nDo nothing.\n' "$s" "$L" > "$d/.claude/skills/$s-claude/SKILL.md"
  git -C "$d" init -q; echo 'docks/' > "$d/.gitignore"
}
mkdir -p "$N/out"
mk "$N/root" ROOT root-skill
mk "$N/root/docks/work" WORK work-skill
mk "$N/root/docks/work/docks/sub" SUB sub-skill
mkdir -p "$N/root/docks/work/notes"; printf 'Marker: WORK-NOTES-7731\n' > "$N/root/docks/work/notes/AGENTS.md"
mk "$N/linked" LINK link-skill
ln -sfn "$N/linked" "$N/root/docks/link"
touch "$N/root/ROOTMARK"
echo "built $N"
