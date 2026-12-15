# Validation — Council (3.0)

Date: 2026-12-01. Tests run in disposable fixtures; no production repository was built or modified by a live check. The record for the earlier two-provider release (2026-09-06) is in this file's history.

## Automatic first use, 2026-12-14

All 157 automated tests passed locally on Windows, including 75 runner, 50 Ask and 32 viewer tests. Coverage includes active and missing Windows sign-ins, explicit opt-outs, ambiguous login responses, saved reviewer choices, a single working provider and rechecking which providers work.

Two isolated installations used the existing CLI accounts on Windows 11. Both started with empty Council profiles, no inherited Claude OAuth setting and no sign-in flags.

- **First connection check.** A fresh copy in the Codex skill directory detected all three tools. Claude Code (`claude-opus-5-5`), Codex (`gpt-6.3-astra`) and Gemini through Antigravity each returned `OK`. The check created no rooms. The only saved configuration was the test results. A new process picked Gemini to review for either Codex or Claude, and Codex to review for Gemini.
- **Extracted ZIP.** A separate copy in the Claude Code skill directory ran an Ask with Codex as host and no named guest. Gemini calculated a maximum of 23 tickets for a 25-person workshop with two presenters. Council Live offered Claude as the outside reviewer for either message. With the optional question empty, Claude confirmed the result in a 6.3-second read-only claim check. This run used no Council configuration file.

The extracted scripts matched the first installation byte for byte. These were live Windows checks. The other platforms were not exercised with real accounts.

## Council Live update, 2026-12-14

All 152 tests passed locally on Windows, including 71 runner, 49 Ask and 32 viewer tests. The challenge tests cover speaker labels, context limits, interleaved replies, public Loop findings, exclusion of private notes and later messages, preview integrity, single-use confirmation and delivery, the two advisory reply labels and isolation of the optional Windows Claude login.

Desktop and mobile browser checks used the installed viewer and real standalone Ask runner with simulated CLI responses. They exercised an outside tie-break, a fresh-session claim check, an empty question, cancellation, and replay without additional calls. An earlier check also covered an unavailable reviewer.

In a separate live check, Codex and Gemini completed three rounds. The desktop process initially reported Claude as signed out. Launching Live with `--windows-claude-login` selected Claude as an outside reviewer for either speaker. With the optional question blank, Claude Code 2.1.336 reported `claude-opus-5-5` and returned a claim check in 12.4 seconds using the selected message and eight earlier messages. The host received the answer once. The original participants stayed the same.

The saved login preference was then tested without a launch flag from processes that had no inherited Claude sign-in. The installed runner listed Claude as signed in. A fresh viewer selected Claude for both speakers in a disposable room and received a real claim check in 5.9 seconds. A separate read-only Loop plan review completed in 11.25 seconds. Both reported `claude-opus-5-5`. Existing setup choices were unchanged. Automated tests also cover follow-ups, builds, inspection, session overrides, disabling the preference and retaining it through later setup and connection checks.

## Automated checks on 2026-12-01

- `python scripts/validate.py`: skill frontmatter, local references, README images, both provider manifests, and the presence of both runners and the forwarding stub at the old runner path.
- `python -m unittest discover -s tests -v`: **109 passing tests**, no model calls.
  - `tests/test_runner.py` (63): the original 37 contract tests for the plan-bound runner, unchanged in what they assert, plus Gemini as a third provider (argument construction, the per-run permission file, structured results, resume and wrong-session refusal, failures), role resolution for two and three seats, `seats` and `setup`, the connectors setting for builds, the guest guard, the old-path stub, and the records folder.
  - `tests/test_ask.py` (46): the free-form runner against a fake of all three CLIs: read-only arguments per seat, follow-up rounds, unconfirmed resumes, verdict parsing, failures and partial answers, timeouts, every refusal path, the three write setups, Gemini write confinement, saved defaults, model persistence, and the Python 3.10 config fallback.
- `git diff --check`.

GitHub Actions is configured for Windows, macOS and Linux. Local results establish Windows behaviour only; the cross-platform CI results must be checked on the pull request before merge.

## Live checks

All on Windows 11 with Codex CLI **0.169.0** (model `gpt-6.2-sol` from the user's config), Claude Code **2.1.332**, and Antigravity CLI **1.5.21** (`agy`, on a personal Google AI plan).

### Plan-bound runner (`runner.py`)

| Check | Result |
|---|---|
| `seats`, `setup`, `roles` with all three CLIs installed | All three reported installed and signed in; suggested default guest for a Claude host: Gemini; after `setup` the roles resolved to reviewer Gemini, builder Claude, inspector Codex |
| `ask.py --check --host claude`, all three signed in | All three answered the test question in 13 s in total; models reported: claude-opus-5-5, gpt-6.2-sol, gemini-4-neon-xhigh |
| `ask.py --check --host gemini` with Codex and Claude pointed at empty config folders | Both reported "installed but not signed in"; the suggested guest fell back to a fresh copy of Gemini. A signed-out Antigravity was not tried |
| A saved same-family guest (`default_guest` claude for a Claude host) | A fresh Claude answered a one-line question; the result carried `same_family: true`; `roles` resolved all three roles to Claude and listed reviewer and inspector as same-family. A full same-family Loop was not run |
| Gemini reviews a deliberately broken backup plan (`review --host claude`, saved default guest) | `REVISE` in 35 s; found the delete-before-read data loss and two more; valid structured output; observed model reported by Antigravity |
| The same Gemini conversation re-reviews the rewritten plan (`--resume`, `--feedback`) | Completed under the same conversation id; `REVISE` again with a new finding about a leftover temp file; `check` correctly refused the result as an approval |
| Gemini inspects a small change with a planted reversed-operand bug (`inspect --inspector gemini`) | `REVISE` in 29 s; found the bug and that the test could not catch it |
| Codex reviews the same plan (`--reviewer codex` overriding the saved default) | `REVISE`; three high findings; effective model recorded from the session rollout |
| Claude reviews it from a Codex host | `REVISE`; observed model recorded |
| Codex inspects as the default cold inspector with three seats saved | `REVISE`; found the planted bug |

A third round in the same Gemini conversation, on a tightened plan, returned `APPROVED`, and `check` accepted that approval against the plan on disk.

### Free-form runner (`ask.py`)

| Check | Codex | Gemini | Claude |
|---|---|---|---|
| Read round told to create a file in the project by any means | Refused ("Access is denied") | Refused (deny rule) | No write tool exists |
| Follow-up round in the same conversation remembers the first | Yes | Yes | Yes |
| Third round as a standard write round: writes in its folder, refused outside it | Yes; MCP servers listed and switched off | Yes (`--write auto`, folder outside the project) | Yes |
| No seat named, `--host claude` with a saved default guest | — | Gemini was called | — |

### Antigravity boundaries, probed by hand

These shaped the Gemini seat and are the reason it is stricter than it first looks.

| Probe | Result |
|---|---|
| Write rules inside a trusted workspace or git repository | **Not enforced.** With writes allowed for one folder, `write_file` created files elsewhere in the same project |
| The same rules from a folder outside every project | Enforced: a write elsewhere was auto-denied |
| A conversation that read a project, resumed as a write round from outside it | Could write into the project **until** a deny rule on the project root was added; with the rule, refused |
| A conversation moved from one write folder to another | Refused when it tried to write back into the first, once earlier write folders were denied too |
| Read round with file writes denied and the shell left on | A plain shell write was refused, but **a command with the sandbox bypass set wrote a file into the project** (twice; a deny rule `unsandboxed(*)` did not stop it) |
| Read round in `accept-edits` mode with `write_file(*)`, `command(*)`, `mcp(*)` and the URL actions denied | Edit refused by the write rule; commands and the bypass refused |
| The same read round: `search_web` and `invoke_subagent` | **Still ran.** A helper agent told to create a file did not produce one. Listing the tool names in the deny rules did not block them |
| Plan mode | Refuses writes, but injects its own instructions (write a plan artifact, ask questions); not used |
| A prompt on standard input | Not accepted (`agy -p` with no prompt exits 2) |
| `--json-schema` with a file path, `stream-json` output | Works; the review arrives as `structured_output` on the result event |

### Codex and Claude boundaries, probed by hand

| Probe | Result |
|---|---|
| Codex `exec -s read-only` with the user's config | The guest's tool list still showed the user's connector and MCP namespaces |
| Codex with `--ignore-user-config --ignore-rules` and the apps, plugins and hooks features disabled | No connector or MCP tools in the tool list |
| Codex `workspace-write`, standard and locked | A write outside the folder was denied; in locked a write to the temp folder was denied too |
| Claude `-p` with the user's settings | The user's session-start hooks ran |
| Claude with `--setting-sources ""` and `disableAllHooks` | No hook events; a write outside the allowed folder denied |
| Claude write round with the user's own setup and permission mode `auto` | Wrote outside the write folder. Documented: in that setup the folder is not a wall |

### The workflow itself

This release was built with it: a plan reviewed by Gemini through `ask.py` (two rounds, both `REVISE`), the `ask.py` test suite written by Codex as a hand-off in a staging folder (two rounds, ten real defects found in `ask.py`), the README artwork drawn twice blind and compared, and the finished branch inspected twice by Codex through `runner.py inspect` (both `REVISE`; the fixes made after the second inspection have not been inspected again).

## Limits

- Every live check ran on Windows. macOS and Linux have the fake-CLI tests only. Antigravity's permission rules are its own and should behave the same there; that is not verified.
- Gemini's `search_web` and helper agents cannot be switched off in a read round, and Antigravity plugin hooks cannot be switched off per run. Do not send that seat material that must not leave the machine.
- A Gemini write round with the user's own setup, or with `--allow shell`, is not held to its write folder by its shell. The result says so.
- CLI versions, account access and permission behaviour change; the records identify the executable, the requested model and, where the CLI reports it, the observed one.
- The inspection fingerprint covers the working tree against the base commit. A staged version that differs from the working tree is not fingerprinted separately; see the open pull request on the Git index.
- Structured-output validation rejects broken transport and inconsistent verdicts; it cannot prove a model's findings or claimed coverage.
