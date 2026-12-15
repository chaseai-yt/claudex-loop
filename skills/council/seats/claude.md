# Seat: claude (Claude Code CLI, `claude -p`)

Verified live on Windows 11 with Claude Code 2.1.332. Other platforms are covered by the fake-CLI tests only.

## When this seat is used

When the host is Codex or Antigravity and wants a view from the Claude family.

If the host is Claude Code, another Claude session shares the host's blind spots. Say so when the user requests Claude or it is the only tool available.

## How `ask.py` calls it

- **Model:** the one named in the user's `~/.claude/settings.json` unless you pass `--model` (a short name such as `opus`, `sonnet`, `haiku`, or a full model id) and, if wanted, `--effort`. The run records the model Claude Code itself reports.
- **The brief goes in on standard input.**
- **Follow-ups keep their memory** when a conversation moves between reading and writing. Verified both ways.

## Windows sign-in

Council tries the normal Claude Code sign-in first. Some desktop hosts start without the Windows user's existing `CLAUDE_CODE_OAUTH_TOKEN` setting. If the native `~/.local/bin/claude.exe` explicitly reports that it is signed out, Council can supply that existing setting to Claude Code automatically. This works on the first launch with no configuration file.

Seat checks, Ask, follow-ups, Live challenges and Loop runs share this behavior. Council does not save the credential or add it to the viewer's environment. Explicit process credentials, alternate providers and custom Claude configurations take precedence. A failed or ambiguous status check does not trigger the fallback. If the account has expired, sign in again through Claude Code.

Use `python SCRIPTS/runner.py setup --host <host> --windows-claude-login off` to disable the fallback. Use `auto` to restore the default or `on` to prefer the Windows user setting. A previously saved choice is respected. For a single viewer, `watch.py --windows-claude-login` or `watch.py --no-windows-claude-login` overrides that choice.

## Read rounds

The user's settings, hooks and connectors are not loaded. The guest runs with one settings file the script writes for that round, and only Read, Glob, Grep and the two web tools (search and fetch, for research) exist. Anything outside the allowed folders is denied. Verified: no hook events in a guest round.

It can list and search the project on its own, so a brief does not have to name every file. It has no shell in a read round, so paste the diff, git history and any command output it needs into the brief.

## Write rounds (`--write <folder>`)

The result's `guest_setup` says which setup the round had:

- **`standard` (the default) and `locked`:** Edit and Write are added and allowed only inside the folder; nothing of the user's is loaded; no shell. Verified: a write outside the folder was denied by the harness. Because it has no shell it cannot build or run tests; for that use the `codex` seat, or `--allow shell`, which adds a shell that can run any command in any folder, so the folder limit no longer means anything and it needs the user's OK.
- **`own`:** the guest runs as the user's own Claude Code would if started in that folder: their settings and permission mode, connectors, plugins, skills, hooks and shell. **The folder is then where it works, not a wall.** Verified: with the user's permission mode set to auto, a guest asked to write a file elsewhere in the project did so. Say in the brief where it may write, and check afterwards with `git status`.

## Speed

Short rounds on a small model return in under ten seconds. A real review on a large model takes a few minutes.
