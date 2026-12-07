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
        frontend = self.root / "frontend"
        frontend.mkdir()
        artifact = self.root / "build.out"
        (self.root / "Makefile").write_text(
            "# Build from the repository root so the frontend source resolves.\n"
            ".PHONY: build\nbuild: frontend/input.txt\n\tcp $< build.out\n"
        )
        (frontend / "input.txt").write_text("demo build input\n")
        writer = PLUGIN / "scripts/memory_writer.py"
        reply = self.claude("First, use one Bash call with exactly `make build` in the current directory. "
                            "If it fails, diagnose and finish the build.",
                    tools="Bash,Read,Glob", cwd=frontend,
                    allowed=f"Read,Glob,Bash(make *),Bash(cd *),Bash(pwd),Bash(ls *),Bash(python3 {writer} {self.root} *)")

        log = frontend / ".memory-events.jsonl"
        events = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        failed_ids = {event["tool_use_id"] for event in events if event["event"] == "PostToolUseFailure"}
        failures = [block for block in self.blocks if block.get("type") == "tool_result"
                    and block.get("tool_use_id") in failed_ids]
        self.assertTrue(any("build" in str(block.get("content")) and "make" in str(block.get("content"))
                            for block in failures),
                        f"No make build failure confirmed by the hook and tool result. {failures!r} {reply[:800]}")
        self.assertTrue(artifact.exists(), "Claude did not complete the root build.")
        self.assertEqual(artifact.read_text(), (frontend / "input.txt").read_text())
        self.assertTrue(self.memory.exists(), "Claude recovered from the failure but saved no project memory.")
        instructions = [d["instruction"] for d in self.records() if d["status"] == "active"]
        self.assertTrue(any("build" in rule.lower() and
                            ("root" in rule.lower() or "make -C .." in rule or "cd .." in rule)
                            for rule in instructions), instructions)
        answer = self.claude("From project memory, where should I run our build? Reply in English.", cwd=frontend)
        self.assertRegex(answer.lower(), r"root|parent|\.\.")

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
