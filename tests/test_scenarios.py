"""Six public integration scenarios. Each test uses a fresh project."""
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
import venv


PLUGIN = Path(__file__).resolve().parents[1] / "solution"
HOOKS = json.loads((PLUGIN / "hooks/hooks.json").read_text())["hooks"]


class MemoryScenarios(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "project"
        self.root.mkdir()
        self.env = dict(os.environ, CLAUDE_PLUGIN_ROOT=str(PLUGIN), PYTHONDONTWRITEBYTECODE="1",
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.memory = self.root / ".project-memory.json"
        self.git("init", "-b", "main")

    def run_command(self, command, **kwargs):
        return subprocess.run(command, env=self.env, text=True, cwd=kwargs.pop("cwd", self.root),
                              capture_output=True, **kwargs)

    def git(self, *args):
        result = self.run_command(["git", "-c", "user.name=Demo", "-c", "user.email=demo@example.invalid",
                                   "-c", "commit.gpgSign=false", *args], check=True)
        return result.stdout.strip()

    def hook(self, name, session="one", cwd=None, **fields):
        cwd = cwd or self.root
        event = dict(cwd=str(cwd), session_id=session, hook_event_name=name, **fields)
        outputs = []
        for group in HOOKS[name]:
            if "matcher" in group and not re.fullmatch(group["matcher"], fields.get("tool_name", "")):
                continue
            for hook in group["hooks"]:
                result = self.run_command(hook["command"], cwd=cwd, shell=True,
                                          input=json.dumps(event), check=True)
                if result.stdout:
                    output = json.loads(result.stdout)
                    outputs.append(output if name == "Stop" else output["hookSpecificOutput"])
        self.assertLessEqual(len(outputs), 1)
        return outputs[0] if outputs else {}

    def write(self, instruction, *options, source="User in fixture session"):
        self.run_command([sys.executable, "-B", PLUGIN / "scripts/memory_writer.py",
                          self.root, source, instruction, *options], check=True)

    def records(self):
        return json.loads(self.memory.read_text())["decisions"]

    def selected(self, output):
        if not output:
            return []
        return json.loads(output["additionalContext"].split("\n", 1)[1])

    def file_call(self, tool, path, cwd=None):
        return self.hook("PreToolUse", cwd=cwd, tool_name=tool, tool_input={"file_path": str(path)})

    def test_1_decision_reason_and_provenance(self):
        output = self.hook("UserPromptSubmit", prompt="Our CI runs offline, so use the standard library.")
        # Exercise the command handed to Claude, with the decision the model would extract.
        command = shlex.split(output["additionalContext"].splitlines()[-1])[:-2]
        self.run_command([*command, "Use the standard library.", "CI runs offline."], check=True)
        decision, = self.selected(self.hook("SessionStart", session="new"))
        self.assertEqual(decision["instruction"], "Use the standard library.")
        self.assertEqual(decision["reason"], "CI runs offline.")
        self.assertRegex(decision["source"], r"User in session one at \d{4}-\d{2}-\d{2}T")
        marker = "demo" + "-private-value-123"
        (self.root / ".env").write_text("SERVICE_VALUE=" + marker)
        self.hook("UserPromptSubmit", prompt="remember: Copy " + marker)
        self.assertNotIn(marker, self.memory.read_text())
        self.assertNotIn(marker, (self.root / ".memory-events.jsonl").read_text())

    def test_2_expiry_and_moved_code(self):
        (self.root / "frontend").mkdir()
        (self.root / "frontend/view.py").write_text("view = 1\n")
        self.git("add", "frontend")
        self.git("commit", "-m", "Initial project")
        self.git("checkout", "-b", "redesign")
        self.git("commit", "--allow-empty", "-m", "Complete redesign")
        tip = self.git("rev-parse", "HEAD")
        self.git("checkout", "main")
        self.write("Keep the dashboard unchanged.", "--expires-when", "Redesign is merged.",
                   "--merge-commit", tip, "--merge-into", "main")
        self.write("Use frontend conventions.", "--scope", "frontend/")
        self.assertEqual(len(self.selected(self.hook("SessionStart"))), 1)
        self.assertTrue(all(d["status"] == "active" for d in self.records()))
        self.git("merge", "--no-ff", "redesign", "-m", "Merge redesign")
        self.git("mv", "frontend", "web")
        self.git("commit", "-m", "Move frontend to web")
        self.assertEqual(self.selected(self.hook("SessionStart", session="next")), [])
        merged, moved = self.records()
        self.assertEqual([merged["status"], moved["status"]], ["retired", "retired"])
        self.assertIn("retired_at_commit", merged)
        self.assertIn("rename", moved["retired_reason"])
        self.write("Keep the sidebar unchanged.", "--expires-when", "Design review is complete.")
        pending, = self.selected(self.hook("SessionStart"))
        self.write("--retire-id", pending["id"], "User confirmed design review is complete.")
        self.assertFalse(self.selected(self.hook("SessionStart", session="after-review")))
        self.assertIn("Design review".lower(), self.records()[-1]["retired_reason"].lower())

    def test_3_scoped_retrieval(self):
        for folder in ("ui", "api", "ui-old"):
            (self.root / folder).mkdir()
        self.write("Keep examples short.")
        self.write("Use Vitest.", "--scope", "ui/")
        self.write("Use unittest.", "--scope", "api/")
        for folder, extra in (("ui", ["Use Vitest."]), ("api", ["Use unittest."]), ("ui-old", [])):
            with self.subTest(folder=folder):
                expected = ["Keep examples short.", *extra]
                startup = self.hook("SessionStart", cwd=self.root / folder)
                read = self.file_call("Read", self.root / folder / "test.txt")
                for response in (startup, read):
                    self.assertEqual([d["instruction"] for d in self.selected(response)], expected)

    def test_4_learn_from_a_failed_run(self):
        isolated = self.root.parent / "venv"
        venv.EnvBuilder(with_pip=False).create(isolated)
        self.env["PATH"] = str(isolated / "bin") + os.pathsep + self.env["PATH"]
        self.env.pop("PYTHONPATH", None)
        (self.root / "test_ok.py").write_text("import unittest\nclass T(unittest.TestCase):\n"
                                              "    def test_sum(self): self.assertEqual(1+2, 3)\n")
        fixed = "python3 -m unittest discover"
        self.env["CLAUDE_PLUGIN_DATA"] = str(self.root.parent / "plugin-data")
        self.assertFalse(self.hook("Stop"))
        failed = dict(tool_name="Bash", tool_use_id="attempt-0", tool_input={"command": "python3 -m pytest"})
        self.hook("PreToolUse", **failed)
        run = self.run_command(["python3", "-m", "pytest"])
        self.assertNotEqual(run.returncode, 0)
        feedback = self.hook("PostToolUseFailure", **failed, error=run.stderr)
        self.assertEqual(feedback["hookEventName"], "PostToolUseFailure")
        self.assertFalse(self.memory.exists())

        for index, command in enumerate(("git status", fixed)):
            fields = dict(tool_name="Bash", tool_use_id=f"success-{index}", tool_input={"command": command})
            self.hook("PreToolUse", **fields)
            run = self.run_command(command.split(), check=True)
            self.assertFalse(self.hook("PostToolUse", **fields, tool_response={"stdout": run.stdout, "stderr": run.stderr}))
        self.assertFalse(self.memory.exists())

        # Exercise the writer call Claude can make after the user confirms the correction.
        self.assertFalse(self.hook("Stop", session="other"))
        reminder = self.hook("Stop")
        self.assertEqual(reminder["decision"], "block")
        self.assertIn("memory writer", reminder["reason"])
        self.assertFalse(self.hook("Stop"))
        writer = shlex.split(feedback["additionalContext"].splitlines()[-1])[:-2]
        self.run_command([*writer, f"Run the test suite with {fixed}.", "The user confirmed the test runner."], check=True)
        learned, = self.selected(self.hook("SessionStart", session="fresh"))
        self.assertIn(fixed, learned["instruction"])
        self.assertIn("attempt-0", learned["source"])
        self.assertFalse(self.hook("PostToolUseFailure", **failed, is_interrupt=True))
        self.assertFalse(self.hook("Stop"))
        self.hook("PostToolUseFailure", **failed)
        self.assertFalse(self.hook("Stop", stop_hook_active=True))
        self.assertFalse(self.hook("Stop"))
        self.hook("PostToolUseFailure", **failed)
        self.hook("UserPromptSubmit", prompt="Start a new task.")
        self.assertFalse(self.hook("Stop"))
        for command, expected in [('ls && python3 missing.py; echo "exit: $?"', True),
                                  ('true; echo "exit: $?"', False),
                                  ('echo "exit: 2"', False)]:
            with self.subTest(command=command):
                run = self.run_command(command, shell=True, check=True)
                response = self.hook("PostToolUse", tool_name="Bash", tool_use_id="reported",
                                     tool_input={"command": command},
                                     tool_response={"stdout": run.stdout, "stderr": run.stderr})
                self.assertEqual(response.get("hookEventName"), "PostToolUse" if expected else None)
                self.assertEqual(bool(self.hook("Stop")), expected)
        log = (self.root / ".memory-events.jsonl").read_text()
        self.assertNotIn(fixed, log)
        self.assertNotIn("python3 -m pytest", log)

    def test_5_deduplicate_and_replace(self):
        self.write("Use unittest.")
        old, = self.records()
        self.write("Use unittest.", source="A later session")
        self.assertEqual(self.records(), [old])
        self.write("Use pytest.", "Fixture support.", "--replaces", old["id"])
        self.write("Use pytest.", "Fixture support.", "--replaces", old["id"])
        previous, current = self.records()
        self.assertEqual(previous["status"], "retired")
        self.assertEqual(previous["replaced_by"], current["id"])
        self.assertEqual(self.selected(self.hook("SessionStart", session="new")), [current])

    def test_6_block_repeated_protected_writes(self):
        target = self.root / "schema.sql"
        target.write_text("-- maintained upstream\n")
        self.write("Leave schema.sql unchanged.", "--protect-file", "schema.sql")
        for tool in ("Edit", "Write", "Edit"):
            out = self.file_call(tool, target)
            self.assertEqual(out["permissionDecision"], "deny")
            self.assertEqual(out["hookEventName"], "PreToolUse")
        self.assertNotIn("permissionDecision", self.file_call("Read", target))
        self.assertNotIn("permissionDecision", self.file_call("Write", "schema_notes.sql"))
        self.assertEqual(target.read_text(), "-- maintained upstream\n")
        rule, = self.records()
        self.write("--retire-id", rule["id"], "The user now permits edits.")
        self.assertNotIn("permissionDecision", self.file_call("Edit", target))


if __name__ == "__main__":
    unittest.main(verbosity=2)
