"""The published schemas name every field the CLI writes."""

from __future__ import annotations

import json

from tests.support import REPO_ROOT, DockTest


class SchemasTest(DockTest):
    def _schema(self, name: str) -> dict:
        return json.loads((REPO_ROOT / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8"))

    def test_written_files_match(self) -> None:
        self._init_basic_tree()
        self.run_dock(
            "link",
            "work",
            str(self.work),
            "--attach",
            "full",
            "--expose-skills",
            "all",
            "--view",
            "auto",
            "--context-cmd",
            "a",
            "--hook-provider",
            "b",
            "--time-sink",
            "c",
            "--hook-timeout",
            "9",
            "--context-bytes",
            "99",
        )
        self.run_dock("use", "work", "--scope", "client-a", cwd=self.root)
        self.run_dock("time", "add", "5", "client-a", cwd=self.root)
        registry = json.loads(self.registry.read_text(encoding="utf-8"))
        registry_schema = self._schema("registry")
        written = (
            (json.loads((self.work / "agentdock.json").read_text(encoding="utf-8")), self._schema("agentdock")),
            (registry, registry_schema),
            (registry["docks"]["work"], registry_schema["properties"]["docks"]["additionalProperties"]),
            (self.session(), self._schema("session")),
            (self.ledger("work")[-1], self._schema("time-event")),
        )
        for data, schema in written:
            self.assertLessEqual(set(data), set(schema["properties"]), schema.get("title"))
            self.assertLessEqual(set(schema["required"]), set(data), schema.get("title"))
