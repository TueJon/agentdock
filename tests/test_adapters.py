from __future__ import annotations

import json
import os

from tests.support import SECRET_MARKER, DockTest, codex_session_start_hash


class AdaptersTest(DockTest):
    def test_adapters_sync_and_symlink_write_guard(self) -> None:
        self._init_basic_tree()
        self.assertEqual(self.run_dock("adapters", "list").returncode, 0)
        self.assertEqual(
            self.run_dock(
                "adapters", "install", "opencode", "cursor", "windsurf", "aider", "--dir", str(self.work)
            ).returncode,
            0,
        )
        self.assertIn(".agentdock/inherited.md", (self.work / "opencode.json").read_text(encoding="utf-8"))
        self.assertTrue((self.work / ".cursor" / "rules" / "agentdock.mdc").is_file())
        self.assertTrue((self.work / ".windsurf" / "rules" / "agentdock.md").is_file())
        self.assertTrue((self.work / ".aider.conf.yml").is_file())

        self.assertEqual(self.run_dock("sync", "--all").returncode, 0)
        inherited = self.work / ".agentdock" / "inherited.md"
        self.assertIn(SECRET_MARKER, inherited.read_text(encoding="utf-8"))
        self.assertFalse((self.corp / ".agentdock" / "inherited.md").exists())

        # Stale inherited.md detected by dock check
        inherited.write_text("stale content\n", encoding="utf-8")
        self.assertIn("stale", self.run_dock("check", "--dir", str(self.work)).stdout)

        # Symlinked config target refused by adapter install
        if os.name != "nt":
            evil = self.base / "outside.json"
            evil.write_text("{}", encoding="utf-8")
            oc = self.corp / "opencode.json"
            oc.symlink_to(evil)
            r_refuse = self.run_dock("adapters", "install", "opencode", "--dir", str(self.corp))
            self.assertNotEqual(r_refuse.returncode, 0)
            self.assertIn("refused to write through symlink", r_refuse.stderr)

    def test_codex_exact_sha256_trust_and_doctor(self) -> None:
        self._init_basic_tree()
        self.assertIn("untrusted Codex hooks", self.run_dock("check", "--dir", str(self.work)).stdout)

        hooks_real = os.path.realpath(self.work / ".codex" / "hooks.json")
        self.codex_cfg.write_text(
            f"[hooks.state.'{hooks_real}:session_start:0:0']\ntrusted_hash = 'sha256:0000stale'\n",
            encoding="utf-8",
        )
        self.assertIn("Codex hooks changed since", self.run_dock("check", "--dir", str(self.work)).stdout)

        exact_hash = codex_session_start_hash("dock context --hook codex", timeout=5)
        self.codex_cfg.write_text(
            f"[hooks.state.'{hooks_real}:session_start:0:0']\ntrusted_hash = '{exact_hash}'\n",
            encoding="utf-8",
        )
        r_ok = self.run_dock("check", "--dir", str(self.work))
        self.assertEqual(r_ok.returncode, 0)
        self.assertIn("OK", r_ok.stdout)

        r_doc = self.run_dock("doctor")
        self.assertEqual(r_doc.returncode, 0)
        self.assertIn("agentdock", r_doc.stdout)
        self.assertIn("registry:", r_doc.stdout)

    def test_dispatcher_install_and_codex_multi_event_trust(self) -> None:
        self._init_basic_tree()
        r = self.run_dock("adapters", "install", "claude", "codex", "agy", "--hooks", "--dir", str(self.work))
        self.assertEqual(r.returncode, 0, r.stderr)
        events = ("UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop")

        claude = json.loads((self.work / ".claude" / "settings.json").read_text(encoding="utf-8"))["hooks"]
        codex = json.loads((self.work / ".codex" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        agy = json.loads((self.work / ".agents" / "hooks.json").read_text(encoding="utf-8"))["agentdock"]
        for ev in events:
            self.assertEqual(claude[ev][0]["hooks"][0]["command"], f"dock hook --harness claude --event {ev}")
            self.assertEqual(codex[ev][0]["hooks"][0]["command"], f"dock hook --harness codex --event {ev}")
            self.assertEqual(codex[ev][0]["hooks"][0]["commandWindows"], f"dock.exe hook --harness codex --event {ev}")
        self.assertIn("dock context --hook claude", json.dumps(claude["SessionStart"]))
        self.assertEqual(agy["SessionStart"][0]["command"], "dock context --hook agy")  # kept next to the dispatcher
        self.assertEqual(agy["PreInvocation"][0]["command"], "dock hook --harness agy --event PreInvocation")  # flat
        self.assertEqual(agy["Stop"][0]["command"], "dock hook --harness agy --event Stop")
        for ev in ("PreToolUse", "PostToolUse"):  # grouped by matcher
            self.assertEqual(agy[ev][0]["matcher"], "*")
            self.assertEqual(agy[ev][0]["hooks"][0]["command"], f"dock hook --harness agy --event {ev}")

        # Idempotent
        before = {
            p: (self.work / p).read_text(encoding="utf-8")
            for p in (".claude/settings.json", ".codex/hooks.json", ".agents/hooks.json")
        }
        r = self.run_dock("adapters", "install", "claude", "codex", "agy", "--hooks", "--dir", str(self.work))
        self.assertIn("dispatcher hooks already configured", r.stdout)
        self.assertEqual(before, {p: (self.work / p).read_text(encoding="utf-8") for p in before})

        # `dock init --hooks` wires the same entries on a fresh dock
        fresh = self.base / "fresh-dock"
        fresh.mkdir()
        self.assertEqual(self.run_dock("init", "--id", "fresh", "--hooks", "--dir", str(fresh)).returncode, 0)
        self.assertIn(
            "dock hook --harness codex --event Stop", (fresh / ".codex" / "hooks.json").read_text(encoding="utf-8")
        )

        # Codex trust is verified for every hook event, not just SessionStart
        hooks_real = os.path.realpath(self.work / ".codex" / "hooks.json")
        labels = {
            "UserPromptSubmit": "user_prompt_submit",
            "PreToolUse": "pre_tool_use",
            "PostToolUse": "post_tool_use",
            "Stop": "stop",
        }
        out = self.run_dock("check", "--dir", str(self.work)).stdout
        self.assertIn("untrusted Codex hooks (SessionStart, UserPromptSubmit, PreToolUse, PostToolUse, Stop)", out)

        def trust(overrides: dict[str, str]) -> None:
            lines = [
                f"[hooks.state.'{hooks_real}:session_start:0:0']",
                f"trusted_hash = '{codex_session_start_hash('dock context --hook codex')}'",
            ]
            for ev, label in labels.items():
                h = codex_session_start_hash(
                    f"dock hook --harness codex --event {ev}", timeout=30, status_msg=None, event=label
                )
                lines += [f"[hooks.state.'{hooks_real}:{label}:0:0']", f"trusted_hash = '{overrides.get(label, h)}'"]
            self.codex_cfg.write_text("\n".join(lines) + "\n", encoding="utf-8")

        trust({})
        r_ok = self.run_dock("check", "--dir", str(self.work))
        self.assertEqual(r_ok.returncode, 0)
        self.assertNotIn("Codex hook", r_ok.stdout)
        self.assertIn("OK", r_ok.stdout)

        trust({"post_tool_use": "sha256:0000stale"})
        out = self.run_dock("check", "--dir", str(self.work)).stdout
        self.assertIn("Codex hooks changed since you trusted them (PostToolUse)", out)

        # A provider without any dispatcher is flagged
        self.assertEqual(self.run_dock("link", "corp", str(self.corp), "--hook-provider", "bin/guard").returncode, 0)
        self.assertIn("no 'dock hook' dispatcher installed", self.run_dock("check", "--dir", str(self.corp)).stdout)
        self.run_dock("adapters", "install", "claude", "--hooks", "--dir", str(self.root))  # the parent's serves it too
        self.assertNotIn("dispatcher", self.run_dock("check", "--dir", str(self.corp)).stdout)
        self.assertEqual(self.run_dock("link", "corp", str(self.corp), "--clear-hook-provider").returncode, 0)
        self.assertNotIn("hook_provider", json.loads(self.registry.read_text(encoding="utf-8"))["docks"]["corp"])

    def test_aider_config_is_extended_or_left_alone(self) -> None:
        conf = self.work / ".aider.conf.yml"
        install = ("adapters", "install", "aider", "--dir", str(self.work))
        conf.write_text("dark-mode: true", encoding="utf-8")
        self.assertIn("aider: installed", self.run_dock(*install).stdout)
        self.assertEqual(
            conf.read_text(encoding="utf-8"), "dark-mode: true\nread:\n  - AGENTS.md\n  - .agentdock/inherited.md\n"
        )
        self.assertIn("already configured", self.run_dock(*install).stdout)
        conf.write_text("read: [NOTES.md]\n", encoding="utf-8")  # a second read: key would be invalid
        self.assertIn("yourself", self.run_dock(*install).stdout)
        self.assertEqual(conf.read_text(encoding="utf-8"), "read: [NOTES.md]\n")
