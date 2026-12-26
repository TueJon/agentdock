# How agent harnesses load instructions and skills in nested docks

agentdock exists because of what this page measures: agents disagree about which instructions apply in
a nested workspace, so neither inheritance nor isolation can rely on them.

Measured on 2026-12-04 with Claude Code 2.1.336, Codex CLI 0.173.0, opencode 2.1.4 and Gemini CLI
0.53.1, plus the official docs of that day. Agents change quickly; repeat it before relying on a detail:

```sh
export NESTTEST=~/nesttest            # not inside an agent's scratch directory
./build-tree.sh                       # synthetic docks, each file with its own marker
./run.sh claude in-work "$NESTTEST/root/docks/work"
grep -o '[A-Z]*-[A-Z]*-7731' "$NESTTEST/out/claude-in-work.jsonl" | sort -u
```

## Empirical matrix

Tree: `root/` → `root/docks/work/` → `root/docks/work/docks/sub/`, each a separate git repo,
parent `.gitignore` contains `docks/`. `root/docks/link` is a symlink to a repo elsewhere.
Global files (`~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`, …) load everywhere and are omitted.

| CLI | Start in `work` | Start in `sub` | Start in `link` (symlink) | Project skills |
|---|---|---|---|---|
| Claude Code | ROOT-CLAUDE, WORK-CLAUDE, WORK-AGENTS | ROOT-, WORK-, SUB-CLAUDE, SUB-AGENTS | LINK only | `.claude/skills` from cwd up to its git root only; never `.agents/skills` |
| Codex | WORK-AGENTS | SUB-AGENTS | LINK only | `.agents/skills` cwd→git root; never `.claude/skills` |
| opencode | ROOT-, WORK-AGENTS | ROOT-, WORK-, SUB-AGENTS | LINK only | `.agents/skills` + `.claude/skills` at every parent level |
| Gemini CLI | WORK-GEMINI | SUB-GEMINI | LINK only | `.agents/skills` cwd→git root |

Confidence: Codex confirmed from session rollout files; Claude and opencode high (debug logs
plus model answer); Gemini from debug discovery logs only (free tier no longer authenticates).

### What this means

- **No common behavior.** Claude and opencode cross git boundaries and load ancestor docks;
  Codex and Gemini stop at the nearest `.git`. A dock tree cannot rely on native discovery
  for inheritance, and cannot rely on it for isolation either.
- **Symlinks isolate.** All four resolve a symlinked child to its real path, so no ancestor of
  the link location applies. opencode still walks the real path's parents up to `$HOME`.
- **Claude imports:** `@AGENTS.md` was expanded only in the start folder's `CLAUDE.md`, not in
  ancestor `CLAUDE.md` files (likely the external-import approval that `-p` never grants;
  unconfirmed). Ancestor `CLAUDE.md` text loads, ancestor `AGENTS.md` content does not.
- **Claude skips its scratch directory:** a `CLAUDE.md` under a session scratchpad is not loaded.
- **Nested plain subfolders:** Codex loads `AGENTS.md` of plain subdirs between git root and
  cwd; Claude did not load `notes/AGENTS.md` in our run; Gemini loads the start folder's file.

## Knobs that worked (tested)

| Goal | Claude Code | Codex | Gemini | opencode |
|---|---|---|---|---|
| Stop ancestors | `claudeMdExcludes: ["<abs>/root/CLAUDE.md"]` in child `.claude/settings.json` (globs allowed) | default (`project_root_markers=[".git"]`) | default (`context.memoryBoundaryMarkers=[".git"]`) | none fine-grained; `OPENCODE_DISABLE_PROJECT_CONFIG=1` drops *all* project files and skills |
| Load ancestors | default | `-c 'project_root_markers=["ROOTMARK"]'` → root+work+sub AGENTS.md and all `.agents/skills` | `.gemini/settings.json` `{"context":{"memoryBoundaryMarkers":["ROOTMARK"],"fileName":["GEMINI.md","AGENTS.md"]}}` | default (up to `$HOME`) |

Changing Codex `project_root_markers` also moves trust, `.codex/config.toml` layering and skill
discovery; treat it as a big switch, not a fine control.

## Documented facts (sources)

- **Claude Code** (code.claude.com/docs/en/memory, /skills, /hooks): `CLAUDE.md`,
  `.claude/CLAUDE.md`, `CLAUDE.local.md` from cwd and every ancestor; subdir files lazily on
  first touch. `AGENTS.md` is read only when no `CLAUDE.md` exists in cwd or any ancestor
  (default `claude-md-or-agents-md`). `@path` imports up to 4 hops; imports outside cwd need a
  one-time approval. `SessionStart` hook stdout / `additionalContext` becomes context, capped at
  10,000 chars (longer → file + preview). `InstructionsLoaded` hook reports each load.
  `--add-dir` loads that dir's skills (prefixed); its `CLAUDE.md` only with
  `CLAUDE_CODE_ADDITIONAL_DIRECTORIES_CLAUDE_MD=1`.
- **Codex** (learn.chatgpt.com/docs/agent-configuration/agents-md, config-advanced, hooks;
  developers.openai.com/codex/skills): one file per dir from project root to cwd
  (`AGENTS.override.md` > `AGENTS.md` > `project_doc_fallback_filenames`), concatenated
  root-first, cut at `project_doc_max_bytes` (32 KiB). Skills: `.agents/skills` cwd→repo root,
  `~/.agents/skills`, `/etc/codex/skills`; clashes keep both. Hooks in `.codex/hooks.json` run
  only after the user trusts their hash; `SessionStart` `additionalContext` becomes developer
  context (empirically measured ~2,500 tokens kept, middle dropped). `--add-dir` grants write
  access only.
- **opencode** (opencode.ai/docs/rules, /skills, /plugins): `AGENTS.md` per dir (fallback
  `CLAUDE.md`, but in our run it never read `CLAUDE.md`), walking up to `$HOME` inside home.
  `instructions` config adds globs/paths/URLs. Skills from `.opencode`, `.claude`, `.agents`
  up to filesystem root; later source wins. Context injection only via (experimental) plugins.
- **Gemini CLI / Antigravity**: Gemini CLI stopped serving free/consumer requests 2026-06-18;
  successor is Antigravity CLI (`agy`), which reads `AGENTS.md` (+ `GEMINI.md`) and
  `.agents/skills` up to the repo root. Gemini settings: `context.fileName`,
  `context.memoryBoundaryMarkers`, `context.includeDirectories`; `@file` imports depth 5.
- **AGENTS.md spec** (agents.md): plain Markdown, nested files allowed, "closest file wins";
  no stop marker or inheritance semantics; each tool decides.

## Prior art and what we take from it

| Source | Lesson for agentdock |
|---|---|
| `.editorconfig` `root = true` | A stop marker ends the upward search → `inherit: none` |
| direnv `source_up` | Only the nearest file loads; a child opts in to its parent → opt-in inheritance |
| mise | Root→cwd merge, `ceiling_paths`, `mise.local.toml` per machine, trust gate |
| ESLint flat config / tsconfig `extends` | Explicit inheritance beats implicit directory walking |
| Git nested-ignored repos vs submodules/subtree; `repo`/`mani`/`gita`/`meta` | Ignored nested repos stay independent; per-machine composition belongs in a manifest |
| Copier (`.copier-answers.yml`, `copier update`) / cruft | Record template version per instance; update = replay template diff as a 3-way merge |
| Letta MemFS / context repositories | Agent memory as a git repo of Markdown works in practice |
| Ruler / rulesync | Generate per-harness files from one source as an alternative to hook injection |

No existing framework for nested agent workspaces with opt-in ancestor inheritance across
separate repos was found.
