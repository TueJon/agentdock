from __future__ import annotations

import json
import os
import sys

from tests.support import SINK_SCRIPT, DockTest


class TimelogTest(DockTest):
    def test_time_tracking_ledger_throttle_sink_and_killswitch(self) -> None:
        self._init_basic_tree()
        (self.root / "sink.py").write_text(SINK_SCRIPT, encoding="utf-8")
        self.assertEqual(
            self.run_dock("link", "root", str(self.root), "--time-sink", f"{sys.executable} sink.py").returncode, 0
        )
        reg = json.loads(self.registry.read_text(encoding="utf-8"))
        self.assertEqual(reg["docks"]["root"]["time_sink"], [sys.executable, "sink.py"])

        tool = {
            "session_id": "ignored-native",
            "cwd": str(self.root),
            "tool_name": "Edit",
            "tool_input": {"file_path": str(self.root / "notes" / "a.md"), "content": "RAW-TOOL-CONTENT"},
        }
        for _ in range(3):
            r = self.hook("claude", "PostToolUse", tool)
            self.assertEqual((r.returncode, r.stdout), (0, ""), r.stderr)
        events = self.ledger("root")
        self.assertEqual(len(events), 1, "5-minute throttle keeps one agent event")
        ev = events[0]
        self.assertEqual(
            set(ev),
            {
                "v",
                "ts",
                "recorded_at",
                "event_id",
                "dock",
                "root_dock",
                "session_id",
                "actor",
                "host",
                "source",
                "activity",
                "scope",
                "scope_explicit",
                "path",
            },
        )
        self.assertEqual(
            (
                ev["v"],
                ev["dock"],
                ev["root_dock"],
                ev["session_id"],
                ev["actor"],
                ev["activity"],
                ev["scope"],
                ev["scope_explicit"],
                ev["path"],
            ),
            (1, "root", "root", "test-session", "tester", "agent", "root", False, "notes/a.md"),
        )
        self.assertEqual(ev["source"], "hook:claude:PostToolUse")
        self.assertRegex(ev["ts"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")
        self.assertRegex(ev["recorded_at"], r"Z$")
        ledger_file = next((self.state / "timelog" / "root").glob("*.jsonl"))
        self.assertRegex(ledger_file.name, r"^\d{4}-\d\d\.jsonl$")
        self.assert_private(ledger_file, 0o600)

        # Human prompt is its own throttle key; the prompt text never reaches ledger or sink
        prompt = {"session_id": "ignored-native", "cwd": str(self.root), "prompt": "TOP-SECRET-PROMPT-TEXT"}
        self.hook("claude", "UserPromptSubmit", prompt)
        self.hook("claude", "UserPromptSubmit", prompt)
        self.assertEqual([e["activity"] for e in self.ledger("root")], ["agent", "human"])
        # Stop flushes regardless of the throttle
        self.hook("claude", "Stop", {"cwd": str(self.root)})
        self.assertEqual(len(self.ledger("root")), 3)

        # Explicit scope switch bypasses the throttle and marks the scope explicit
        r = self.run_dock("time", "scope", "client-a", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.session()["scopes"], {"root": "client-a"})
        tail = self.ledger("root")[-2:]
        self.assertEqual(
            [(e["source"], e["scope"], e["scope_explicit"]) for e in tail],
            [("DockLeave", "root", False), ("DockEnter", "client-a", True)],
        )
        self.hook("claude", "PostToolUse", tool)  # new (scope) throttle key -> recorded
        self.assertEqual(self.ledger("root")[-1]["scope"], "client-a")

        # Manual entry
        r = self.run_dock("time", "add", "30", "client-b", cwd=self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        manual = self.ledger("root")[-1]
        self.assertEqual(
            (manual["source"], manual["minutes"], manual["scope"], manual["activity"]),
            ("manual", 30, "client-b", "human"),
        )
        self.assertNotEqual(self.run_dock("time", "add", "0", "client-b", cwd=self.root).returncode, 0)
        self.assertNotEqual(self.run_dock("time", "add", "5", "bad scope!", cwd=self.root).returncode, 0)

        # Sink got every event as one JSON line, running inside the dock root
        sink_lines = (self.root / "sink.log").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(sink_lines), len(self.ledger("root")))
        for line in sink_lines:
            cwd, payload = line.split("\t", 1)
            self.assertEqual(os.path.realpath(cwd), os.path.realpath(self.root))
            self.assertEqual(json.loads(payload)["v"], 1)
        everything = (self.root / "sink.log").read_text(encoding="utf-8") + ledger_file.read_text(encoding="utf-8")
        self.assertNotIn("TOP-SECRET-PROMPT-TEXT", everything)
        self.assertNotIn("RAW-TOOL-CONTENT", everything)

        # Kill-switch: nothing recorded anywhere
        count = len(self.ledger("root"))
        off = {"AGENTDOCK_TIME_DISABLED": "1", "AGENTDOCK_SESSION_ID": "other-session"}
        self.hook("claude", "UserPromptSubmit", prompt, env=off)
        self.hook("claude", "Stop", {"cwd": str(self.root)}, env=off)
        self.assertEqual(self.run_dock("time", "add", "10", "client-b", cwd=self.root, env=off).returncode, 0)
        self.assertEqual(self.run_dock("time", "scope", "client-c", cwd=self.root, env=off).returncode, 0)
        self.assertEqual(len(self.ledger("root")), count)
        self.assertEqual(len((self.root / "sink.log").read_text(encoding="utf-8").splitlines()), count)

    def test_time_report_sessionization(self) -> None:
        self._init_basic_tree()

        def ev(dock: str, hhmm: str, scope: str | None = None, **extra: object) -> str:
            base = {
                "v": 1,
                "ts": f"2026-01-15T{hhmm}:00+00:00",
                "recorded_at": "2026-01-15T00:00:00Z",
                "event_id": f"{dock}-{hhmm}-{extra.get('source', 'e')}",
                "dock": dock,
                "root_dock": "root",
                "session_id": "s1",
                "actor": "tester",
                "host": "h",
                "source": "hook:claude:PostToolUse",
                "activity": "agent",
                "scope": scope or dock,
                "scope_explicit": bool(scope),
                "path": "",
            }
            base.update(extra)
            return json.dumps(base)

        root_lines = [
            ev("root", "10:00"),
            ev("root", "10:10"),  # block until the switch at 10:20 -> 20 min
            ev("root", "10:10"),  # duplicate event_id: counted once
            ev("root", "12:00"),  # lone event after a gap -> 5 min pad
            ev("root", "14:00"),
            ev("root", "14:08", source="DockLeave"),  # hard leave, no pad -> 8 min
            ev("root", "09:00", session_id="s2", ts="2025-12-31T09:00:00+00:00", event_id="old"),  # before --since
            "this line is not json",
        ]
        work_lines = [
            ev("work", "10:20"),
            ev("work", "10:30"),  # 10 min + 5 min pad
            ev("work", "16:00", scope="client-a"),
            ev("work", "16:10", scope="client-b"),  # scope switch: 10 + 5
            ev("work", "18:00", scope="client-a", source="manual", minutes=30, activity="human"),
        ]
        for dock, lines in (("root", root_lines), ("work", work_lines)):
            d = self.state / "timelog" / dock
            d.mkdir(parents=True)
            (d / "2026-01.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (self.state / "timelog" / "root" / "2025-12.jsonl").write_text(root_lines[6] + "\n", encoding="utf-8")

        r = self.run_dock("time", "report", "--since", "2026-01-01", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        report = json.loads(r.stdout)
        got = {(row["dock"], row["scope"]): row["minutes"] for row in report["rows"]}
        self.assertEqual(
            got,
            {
                ("root", "root"): 20 + 5 + 8,
                ("work", "work"): 15,
                ("work", "client-a"): 10 + 30,
                ("work", "client-b"): 5,
            },
        )
        self.assertEqual(report["total_minutes"], 33 + 15 + 40 + 5)

        only_work = json.loads(
            self.run_dock("time", "report", "--since", "2026-01-01", "--dock", "work", "--json").stdout
        )
        self.assertEqual({row["dock"] for row in only_work["rows"]}, {"work"})
        self.assertEqual(only_work["total_minutes"], 60)

        text = self.run_dock("time", "report", "--since", "2026-01-01").stdout
        self.assertIn("0:33", text)
        self.assertIn("total", text)
        self.assertNotEqual(self.run_dock("time", "report", "--since", "January").returncode, 0)
