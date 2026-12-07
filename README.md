# Memory Guard

Memory Guard gives Claude Code a project memory. Tell Claude why your project uses a particular test runner, which directory has an exception, or which file must stay untouched. A later session can recall that agreement and its rationale.

## Install and try it

Use Claude Code signed into your account, Git, and Python 3.9 or later on macOS or Linux. In Claude Code, install from the public repository:

```text
/plugin install never-say-it-twice --marketplace haziyevv/memory-guard
```

For local development, launch it from a checkout against a separate project:

```sh
./try-plugin /path/to/project
```

For example, say “Keep generated/schema.sql unchanged because CI regenerates it.” Let Claude use the plugin's Python writer. Start a new session and ask Claude to edit that file. A registered file protection rejects both Edit and Write before execution. Other files can still be edited. This enforcement covers those two Claude tools; it is not an operating-system file lock.

## What it learns

- **Agreements.** A UserPromptSubmit hook asks the current Claude session to distinguish commitments from questions, quote the stated reason and save a concise instruction. The writer stores the user's session and UTC timestamp. `remember: TEXT` directly stores a literal instruction. Natural-language capture depends on the model and permission to run the writer.
- **Scope.** Project-wide decisions apply throughout the project. Directory rules are selected for the launch directory and for the actual target of Read, Edit and Write. An explicit file protection applies to its named file. Rule conditions also accompany the instruction.
- **Expiry and stale paths.** A verified migration commit reaching the named local target branch retires its temporary rule. Claude can also retire a rule by ID when the user explicitly confirms its exit condition or withdraws it. Squash merges need separate evidence. A committed Git rename out of a previously tracked scope or protected file retires its obsolete rule when the original path is gone. The previous path, baseline and reason remain inspectable. A missing untracked folder alone is insufficient evidence.
- **Failed tests.** The plugin links adjacent, different test invocations in the same session. It promotes the successful command when a test really passed and the local README identifies that command. Supported invocations are `pytest`, `python3 -m pytest`, `python3 -m unittest` and `python3 -m unittest discover`. The README may use a “Test command” line or a one-command shell example directly under a testing heading. For other adjacent Bash attempts, a hook asks the current Claude session to save a correction only when independent project evidence supports it. The event log still holds metadata.
- **Consistency.** The writer deduplicates matching active instructions in the same scope. Claude can explicitly replace an old decision by ID. Retirement and replacement are written together under a lock. Active decisions are served to Claude; older records retain their provenance.

## Storage and network

| Location | Contents |
| --- | --- |
| Project root, `.project-memory.json` | Decisions, rationale, provenance, scope, status and optional expiry or file protection. The nearest ancestor with an existing memory file or Git marker determines the project root. With neither, the launch directory is used. |
| Bash or prompt event's working directory, `.memory-events.jsonl` | Timestamp, session and tool-use IDs, event and tool names. For recognized test invocations, a fixed command label and an optional link to a failed call. |

Plugin scripts make no HTTP requests or separate model calls. They use the local filesystem, Git and Python's standard library. Claude Code itself uses the user's account. The event log omits raw prompts, arbitrary command lines, output and error text. The writer rejects common credential formats, known sensitive process environment values and values found in project-root dotenv files. Free-form decisions should contain only project guidance safe to retain. Existing memory files from older versions are not automatically scrubbed.

## Run the six public scenarios

```sh
python3 -B -m unittest discover -s tests -v
./check
```

Each scenario creates an isolated project and invokes the commands registered in `solution/hooks/hooks.json`. They cover recall and provenance, expiry and renames, scope, learning from failure, replacement, and repeated file-write denial. The tests exercise the writer contract directly where live Claude would extract a decision. The organizer's hidden evaluation runs separately.

To repeat the six scenarios with live Claude sessions, run `python3 -B tests/live_scenarios.py` from the repository root. This optional run uses your Claude Code login and model allowance. It checks returned tool calls, on-disk state and fresh-session answers in temporary projects.
