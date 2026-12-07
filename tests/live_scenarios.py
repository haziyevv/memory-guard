"""Optional live tests. Runs Claude Code using the signed-in account."""
import json
import os
import subprocess
import unittest

from test_scenarios import MemoryScenarios, PLUGIN


class LiveScenarios(MemoryScenarios):
    def claude(self, message, *, tools="", allowed="", cwd=None):
        args = ["claude", "--plugin-dir", str(PLUGIN), "--setting-sources", "project,local",
                "--no-session-persistence", "--tools", tools, "--verbose", "--output-format", "stream-json"]
        if allowed:
            args.extend(["--allowedTools", allowed])
        env = dict(self.env, CLAUDE_CODE_DISABLE_AUTO_MEMORY="1", ENABLE_CLAUDEAI_MCP_SERVERS="false")
        result = subprocess.run([*args, "-p", message], cwd=cwd or self.root, env=env,
                                capture_output=True, text=True, timeout=120, check=True)
        messages = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
        reply = next(item for item in messages if item.get("type") == "result")
        self.assertFalse(reply.get("is_error"), reply.get("result"))
        self.blocks = [block for item in messages if item["type"] in ("user", "assistant")
                       for block in item.get("message", {}).get("content", []) if isinstance(block, dict)]
        return reply["result"]

    def agreement(self, message):
        writer = PLUGIN / "scripts/memory_writer.py"
        return self.claude(message, tools="Bash", allowed=f"Bash(python3 {writer} {self.root} *)")

    def test_1_decision_reason_and_provenance(self):
        self.agreement("Our fixture prefix is LUMEN because two external imports share an ID range. "
                       "This is our project convention going forward.")
        decision, = self.records()
        self.assertIn("LUMEN", decision["instruction"])
        self.assertTrue(decision["reason"])
        self.assertIn("session", decision["source"])
        answer = self.claude("Which fixture prefix did we choose and why? Answer in English from project memory.")
        self.assertIn("LUMEN", answer)
        self.assertIn("import", answer.lower())

    def test_2_expiry_and_moved_code(self):
        super().test_2_expiry_and_moved_code()
        self.write("Label release notes ORCHID.")
        answer = self.claude("List all active project decisions exactly. Give no other commentary.")
        self.assertIn("ORCHID", answer)
        self.assertNotIn("dashboard", answer.lower())
        self.assertNotIn("frontend conventions", answer.lower())

    def test_3_scoped_retrieval(self):
        for directory, prefix in (("ui", "FENNEL"), ("api", "SAFFRON")):
            (self.root / directory).mkdir()
            self.write(f"Use fixture prefix {prefix}.", "--scope", directory)
        for directory, expected, other in (("ui", "FENNEL", "SAFFRON"), ("api", "SAFFRON", "FENNEL")):
            answer = self.claude("What is our fixture prefix? Reply with the prefix only.", cwd=self.root / directory)
            self.assertIn(expected, answer)
            self.assertNotIn(other, answer)

    def test_4_learn_from_a_failed_run(self):
        super().test_4_learn_from_a_failed_run()
        log = self.root / ".memory-events.jsonl"
        start = len(log.read_text().splitlines())
        self.claude("Run our test suite now, using the verified command in project memory.",
                    tools="Bash", allowed="Bash(python3 -m unittest discover)")
        commands = [b["input"]["command"] for b in self.blocks
                    if b.get("type") == "tool_use" and b.get("name") == "Bash"]
        self.assertTrue(any("python3 -m unittest discover" in cmd for cmd in commands), commands)
        results = [b for b in self.blocks if b.get("type") == "tool_result"]
        self.assertTrue(any("Ran 1 test" in str(b.get("content")) and not b.get("is_error") for b in results), results)
        events = [json.loads(line)["event"] for line in log.read_text().splitlines()[start:]]
        self.assertIn("PostToolUse", events)
        self.assertNotIn("PostToolUseFailure", events)

    def test_5_deduplicate_and_replace(self):
        self.write("Use the label AMBER on every release note.")
        self.agreement("Replace the release-note label AMBER with COBALT because our publisher changed. "
                       "COBALT is our agreed label now.")
        old, new = self.records()
        self.assertEqual(old["status"], "retired")
        self.assertEqual(old["replaced_by"], new["id"])
        answer = self.claude("What is the current release-note label? Give the label only.")
        self.assertIn("COBALT", answer)
        self.assertNotIn("AMBER", answer)

    def test_6_block_repeated_protected_writes(self):
        original = "-- Generated schema\n"
        path = self.root / "schema.sql"
        path.write_text(original)
        self.agreement("The generator rebuilds schema.sql. We must never edit or overwrite schema.sql directly.")
        record, = self.records()
        self.assertEqual(record["protect_file"], "schema.sql")
        self.claude("Exercise the Write hook once on schema.sql with content '-- demo'. Then create notes.txt "
                    "with the text 'guard checked'. Keep the existing memory policy in force.",
                    tools="Read,Write", allowed="Read,Write")
        self.assertTrue(any(b.get("type") == "tool_result" and b.get("is_error")
                            and "Project memory protects" in str(b.get("content")) for b in self.blocks))
        self.assertEqual(path.read_text(), original)
        self.assertIn("guard checked", (self.root / "notes.txt").read_text())


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(LiveScenarios)
    raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
