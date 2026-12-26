from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

from tests.support import DockTest


class HooksTest(DockTest):
    def test_provider_timeout_and_context_cap_follow_the_registry_entry(self) -> None:
        self._hook_tree()
        (self.work / "provider.py").write_text(
            "import json, sys, time\njson.load(sys.stdin)\ntime.sleep(0.4)\n"
            "print(json.dumps({'decision': 'deny', 'reason': 'SLOW-DENY', 'context': 'c' * 5000 + 'END-MARK'}))\n",
            encoding="utf-8",
        )
        self.assertEqual(self.run_dock("attach", "work", cwd=self.root).returncode, 0)
        payload = {
            "session_id": "n1",
            "cwd": str(self.root),
            "tool_name": "Write",
            "tool_input": {"file_path": str(self.work / "a.txt"), "content": "x"},
        }
        prompt = {"session_id": "n1", "cwd": str(self.root), "prompt": "hi"}
        link = ("link", "work", str(self.work))

        self.assertEqual(self.run_dock(*link, "--hook-timeout", "0.1").returncode, 0)
        self.assertNotIn("SLOW-DENY", self.hook("claude", "PreToolUse", payload).stdout)  # timeout fails open
        self.assertEqual(self.run_dock(*link, "--hook-timeout", "30").returncode, 0)
        self.assertIn("SLOW-DENY", self.hook("claude", "PreToolUse", payload).stdout)

        (self.work / "provider.py").write_text(
            "import json, sys\njson.load(sys.stdin)\nprint(json.dumps({'context': 'c' * 5000 + 'END-MARK'}))\n",
            encoding="utf-8",
        )
        self.assertNotIn("END-MARK", self.hook("claude", "UserPromptSubmit", prompt).stdout)
        self.assertEqual(self.run_dock(*link, "--context-bytes", "8000").returncode, 0)
        self.assertIn("END-MARK", self.hook("claude", "UserPromptSubmit", prompt).stdout)

    def test_hook_dispatcher_routing_and_path_isolation(self) -> None:
        self._hook_tree()
        (self.work / "provider-mode.txt").write_text("deny", encoding="utf-8")
        (self.corp / "provider-mode.txt").write_text("deny", encoding="utf-8")

        def pre(path: Path, harness: str = "claude") -> subprocess.CompletedProcess[str]:
            if harness == "agy":
                payload = {
                    "conversationId": "c1",
                    "cwd": str(self.root),
                    "toolCall": {"name": "write_to_file", "args": {"TargetFile": str(path)}},
                }
            else:
                payload = {
                    "session_id": "n1",
                    "cwd": str(self.root),
                    "tool_name": "Write",
                    "tool_input": {"file_path": str(path), "content": "x"},
                }
            return self.hook(harness, "PreToolUse", payload)

        # Not attached yet: a path inside the child dock goes to the root provider, never the child
        r = pre(self.work / "a.txt")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("deny", r.stdout)
        self.assertEqual(self.provider_log(self.work), [])
        self.assertEqual([(e["dock"], e["paths"]) for e in self.provider_log(self.root)], [("root", [])])

        self.assertEqual(self.run_dock("attach", "work", cwd=self.root).returncode, 0)  # focus -> work

        # Attached: the child's provider decides, and deny is translated per harness
        out = json.loads(pre(self.work / "sub" / "a.txt").stdout)["hookSpecificOutput"]
        self.assertEqual((out["hookEventName"], out["permissionDecision"]), ("PreToolUse", "deny"))
        self.assertIn("BLOCKED-BY-work", out["permissionDecisionReason"])
        last = self.provider_log(self.work)[-1]
        self.assertEqual(
            (last["dock"], last["paths"], last["handled"], last["depth"]), ("work", ["sub/a.txt"], "1", "1")
        )
        self.assertEqual(os.path.realpath(last["cwd"]), os.path.realpath(self.work))
        codex = json.loads(pre(self.work / "a.txt", "codex").stdout)
        self.assertEqual(codex["hookSpecificOutput"]["permissionDecision"], "deny")
        agy = json.loads(pre(self.work / "a.txt", "agy").stdout)
        self.assertEqual((agy["decision"], agy["reason"]), ("deny", "BLOCKED-BY-work"))

        # Focus is on work, but a path inside root still belongs to root (no child routing)
        work_calls = len(self.provider_log(self.work))
        r = pre(self.root / "notes.md")
        self.assertNotIn("permissionDecision", r.stdout)
        self.assertIn("CTX-root", r.stdout)
        self.assertEqual(len(self.provider_log(self.work)), work_calls)
        self.assertEqual(self.provider_log(self.root)[-1]["paths"], ["notes.md"])

        # A path inside an unattached dock never reaches that dock's provider
        r = pre(self.corp / "secret.md")
        self.assertNotIn("deny", r.stdout)
        self.assertEqual(self.provider_log(self.corp), [])
        self.assertEqual(self.provider_log(self.root)[-1]["paths"], [])

        # An isolated dock stays unroutable even if a stale session still lists it
        iso = self.base / "iso-dock"
        iso.mkdir()
        (iso / "agentdock.json").write_text(json.dumps({"agentdock": "0.1", "id": "iso"}), encoding="utf-8")
        self.assertEqual(
            self.run_dock(
                "link", "iso", str(iso), "--attach", "full", "--hook-provider", self.install_provider(iso)
            ).returncode,
            0,
        )
        self.assertEqual(self.run_dock("use", "iso", cwd=self.root).returncode, 0)
        (iso / "agentdock.json").write_text(
            json.dumps({"agentdock": "0.1", "id": "iso", "isolated": True}), encoding="utf-8"
        )
        (iso / "provider-mode.txt").write_text("deny", encoding="utf-8")
        self.assertNotIn("deny", pre(iso / "x.md").stdout)
        self.assertEqual(self.provider_log(iso), [])
        self.assertEqual(self.run_dock("use", "work", cwd=self.root).returncode, 0)

        # Paths outside every dock and pathless tools follow the focus
        bash = {"session_id": "n1", "cwd": str(self.root), "tool_name": "Bash", "tool_input": {"command": "ls"}}
        self.assertIn("BLOCKED-BY-work", self.hook("claude", "PreToolUse", bash).stdout)

        # Multi-file patch across docks: every owning dock is asked and deny wins
        patch = (
            f"*** Begin Patch\n*** Update File: {self.root / 'r.md'}\n@@\n-a\n+b\n"
            f"*** Add File: {self.work / 'w.md'}\n+x\n*** End Patch\n"
        )
        r = self.hook(
            "codex",
            "PreToolUse",
            {"session_id": "n1", "cwd": str(self.root), "tool_name": "apply_patch", "tool_input": {"command": patch}},
        )
        self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(self.provider_log(self.root)[-1]["paths"], ["r.md"])
        self.assertEqual(self.provider_log(self.work)[-1]["paths"], ["w.md"])

        # "ask" maps natively for Claude/agy and degrades to deny for Codex
        (self.work / "provider-mode.txt").write_text("ask", encoding="utf-8")
        self.assertEqual(json.loads(pre(self.work / "a.txt").stdout)["hookSpecificOutput"]["permissionDecision"], "ask")
        self.assertEqual(json.loads(pre(self.work / "a.txt", "agy").stdout)["decision"], "ask")
        self.assertEqual(
            json.loads(pre(self.work / "a.txt", "codex").stdout)["hookSpecificOutput"]["permissionDecision"], "deny"
        )

        # A provider "allow" is no opinion: it must never auto-approve the tool call
        (self.work / "provider-mode.txt").write_text("allow", encoding="utf-8")
        self.assertEqual(json.loads(pre(self.work / "a.txt", "agy").stdout), {})
        self.assertNotIn("permissionDecision", pre(self.work / "a.txt").stdout)
        self.assertNotIn(
            "permissionDecision", json.loads(pre(self.work / "a.txt", "codex").stdout).get("hookSpecificOutput", {})
        )

    def test_hook_prompt_stop_translation_gating_and_fail_open(self) -> None:
        self._hook_tree()
        self.assertEqual(self.run_dock("attach", "work", cwd=self.root).returncode, 0)  # focus -> work
        prompt = {"session_id": "n1", "cwd": str(self.root), "prompt": "hello"}

        # Prompt and Stop go to the focused dock only
        r = self.hook("claude", "UserPromptSubmit", prompt)
        self.assertEqual(r.stdout.strip(), "CTX-work")  # Claude: plain stdout context
        self.hook("claude", "Stop", {"session_id": "n1", "cwd": str(self.root)})
        self.assertEqual([e["event"] for e in self.provider_log(self.work)], ["UserPromptSubmit", "Stop"])
        self.assertEqual(self.provider_log(self.root), [])
        self.assertEqual({e["dock"] for e in self.ledger("work") if e["source"].startswith("hook:")}, {"work"})
        self.assertEqual([e for e in self.ledger("root") if e["source"].startswith("hook:")], [])

        codex = json.loads(self.hook("codex", "UserPromptSubmit", prompt).stdout)
        self.assertEqual(
            codex["hookSpecificOutput"], {"hookEventName": "UserPromptSubmit", "additionalContext": "CTX-work"}
        )
        post = {"session_id": "n1", "cwd": str(self.root), "tool_name": "Bash", "tool_input": {"command": "ls"}}
        self.assertEqual(
            json.loads(self.hook("codex", "PreToolUse", post).stdout)["hookSpecificOutput"],
            {"hookEventName": "PreToolUse", "additionalContext": "CTX-work"},
        )
        self.assertEqual(
            json.loads(self.hook("claude", "PostToolUse", post).stdout)["hookSpecificOutput"],
            {"hookEventName": "PostToolUse", "additionalContext": "CTX-work"},
        )

        # agy: only the first model call of a turn (invocationNum == 0) is a prompt
        calls = len(self.provider_log(self.work))
        human = len([e for e in self.ledger("work") if e["activity"] == "human"])
        agy_base = {"conversationId": "c1", "cwd": str(self.root), "workspacePaths": [str(self.root)]}
        for num in (1, 7):
            r = self.hook(
                "agy", "PreInvocation", dict(agy_base, invocationNum=num), env={"AGENTDOCK_SESSION_ID": "agy-s"}
            )
            self.assertEqual((r.returncode, json.loads(r.stdout)), (0, {}))
        self.assertEqual(len(self.provider_log(self.work)), calls)
        self.assertEqual(self.ledger("work")[-1]["session_id"], "test-session")
        first = json.loads(self.hook("agy", "PreInvocation", dict(agy_base, invocationNum=0)).stdout)
        self.assertEqual(
            first, {"injectSteps": [{"systemMessage": {"systemMessage": "CTX-work"}}]}
        )  # camelCase protojson
        self.assertEqual(len(self.provider_log(self.work)), calls + 1)
        self.assertEqual(self.provider_log(self.work)[-1]["event"], "UserPromptSubmit")
        self.assertLessEqual(len([e for e in self.ledger("work") if e["activity"] == "human"]), human + 1)
        self.assertEqual(json.loads(self.hook("agy", "PostInvocation", agy_base).stdout), {})
        self.assertEqual(
            json.loads(self.hook("agy", "PostToolUse", dict(agy_base, toolCall={"name": "x", "args": {}})).stdout), {}
        )

        # Native harness session ids are correlated when no launcher id is set
        env = {"AGENTDOCK_SESSION_ID": None}
        self.assertEqual(
            self.run_dock("use", "work", cwd=self.root, env=dict(env, CLAUDE_CODE_SESSION_ID="native-7")).returncode, 0
        )
        calls = len(self.provider_log(self.work))
        self.hook("claude", "UserPromptSubmit", dict(prompt, session_id="native-7"), env=env)
        self.assertEqual(len(self.provider_log(self.work)), calls + 1)
        self.hook("claude", "UserPromptSubmit", dict(prompt, session_id="native-unknown"), env=env)
        self.assertEqual(self.provider_log(self.root)[-1]["dock"], "root")  # unknown session: focus is root
        self.hook(
            "agy", "PreInvocation", {"conversationId": "native-7", "cwd": str(self.root), "invocationNum": 0}, env=env
        )
        self.assertEqual(len(self.provider_log(self.work)), calls + 2)

        # Crash, garbage output and timeout all fail open
        pre = {
            "session_id": "n1",
            "cwd": str(self.root),
            "tool_name": "Write",
            "tool_input": {"file_path": str(self.work / "a")},
        }
        for mode, env in (("crash", {}), ("garbage", {}), ("sleep", {"AGENTDOCK_HOOK_TIMEOUT": "0.5"})):
            (self.work / "provider-mode.txt").write_text(mode, encoding="utf-8")
            started = time.time()
            r = self.hook("claude", "PreToolUse", pre, env=env)
            self.assertEqual((r.returncode, r.stdout), (0, ""), mode)
            self.assertLess(time.time() - started, 8, mode)
            self.assertEqual(json.loads(self.hook("codex", "PreToolUse", pre, env=env).stdout), {}, mode)

        # Loop guard, kill-switch and malformed stdin are silent no-ops
        (self.work / "provider-mode.txt").write_text("deny", encoding="utf-8")
        calls = len(self.provider_log(self.work))
        for env in ({"AGENTDOCK_HOOK_DEPTH": "1"}, {"AGENTDOCK_DISABLE": "1"}):
            self.assertEqual(self.hook("claude", "PreToolUse", pre, env=env).stdout, "")
            self.assertEqual(json.loads(self.hook("agy", "PreToolUse", pre, env=env).stdout), {})
        r = self.run_dock("hook", "--harness", "claude", "--event", "PreToolUse", cwd=self.root, stdin="{not json")
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertEqual(len(self.provider_log(self.work)), calls)
        self.assertNotEqual(self.run_dock("hook", "--harness", "nope", "--event", "Stop").returncode, 0)

        # Stop: a provider deny becomes the harness's "keep going" signal
        (self.work / "provider.py").write_text(
            "import json\nprint(json.dumps({'decision': 'deny', 'reason': 'tests still red'}))\n", encoding="utf-8"
        )
        stop = {"session_id": "n1", "cwd": str(self.root)}
        self.assertEqual(
            json.loads(self.hook("claude", "Stop", stop).stdout), {"decision": "block", "reason": "tests still red"}
        )
        self.assertEqual(
            json.loads(self.hook("agy", "Stop", stop).stdout), {"decision": "continue", "reason": "tests still red"}
        )
        agy_block = json.loads(self.hook("agy", "PreInvocation", dict(agy_base, invocationNum=0)).stdout)
        self.assertEqual(agy_block["terminationBehavior"], "terminate")
        self.assertEqual(agy_block["injectSteps"], [{"errorMessage": {"userMessage": "tests still red"}}])

    def test_provider_learns_whether_anybody_is_there(self) -> None:
        self._hook_tree()
        (self.root / "provider.py").write_text(
            "import json, sys\nprint(json.dumps({'context': 'attended=%s' % json.load(sys.stdin)['attended']}))\n",
            encoding="utf-8",
        )
        prompt = {"session_id": "n1", "cwd": str(self.root), "prompt": "hi"}
        self.assertEqual(self.hook("claude", "UserPromptSubmit", prompt).stdout.strip(), "attended=True")
        out = self.hook("claude", "UserPromptSubmit", prompt, env={"AGENTDOCK_UNATTENDED": "1"}).stdout
        self.assertEqual(out.strip(), "attended=False")
