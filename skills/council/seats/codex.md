# Seat: codex (OpenAI Codex CLI)

Verified live on Windows 11 with codex-cli 0.169.0. Other platforms are covered by the fake-CLI tests only.

## How `ask.py` calls it

- **Model, effort and speed tier:** read from the user's `~/.codex/config.toml` and passed along, so the seat follows whatever the user has set there. Pass `--model` or `--effort` only when the user asks for a specific one. Codex does not report which model ran, so the run records the one that was requested.
- **The brief goes in on standard input**, so its length and quoting never matter.
- **Images:** `--image <file>` attaches one to the brief (repeatable).

## Read rounds

- **Read-only is forced on every round**, the first (`-s read-only`) and every later one (`-c sandbox_mode=read-only`). A continued conversation would otherwise fall back to the user's config, which may allow writing anywhere.
- **The user's connectors, plugins, MCP servers, hooks and saved command rules are switched off.** Codex's sandbox only governs shell commands. Left alone, a "read-only" guest would still hold the user's connectors (mail, source hosting, chat) and could act through them. The script ignores the user's Codex config and rules and disables those features. Verified: with the switches on, the guest's tool list shows no connector or MCP tools. Its built-in web search and image generation remain.
- **A project with its own Codex config (`.codex/config.toml`) is refused.** Codex loads that file separately and it may start MCP servers the script cannot switch off, so it stops before launch. Use another seat for that project.
- **It can explore on its own.** It has a shell, and in read-only mode it can still run commands that only read: `git log`, `git diff`, searching, listing folders. A brief can say "look at the diff against main" and it will get the diff itself. Verified: a read-only round that was asked to create a file got "Access denied" from the system.

There is no way to give a read round the user's connectors. A job that needs one is not a read-only job: make it a write round with the user's own setup.

## Write rounds (`--write <folder>`)

Its shell and file tools can write only inside the write folder. Verified in every setup below: a write elsewhere in the project got "Access is denied", on a fresh conversation and on one continued from a read-only round.

The result's `guest_setup` says which setup the round had:

- **`standard` (the default):** what a build needs and none of the user's connectors. The user's model settings stay; network access and the temp folders are on, so it can install packages, build and run tests; any extra writable folders in the user's config are cleared; apps, plugins, hooks, saved command rules and every enabled MCP server are switched off (the script lists them with `codex mcp list` and refuses to start if it cannot). Verified: it ran a command, wrote in its folder, was refused outside it, and its tool list showed no connectors.
- **`own`:** the user's own Codex setup, by their choice at first use or `--own`: their config, connectors, MCP servers, plugins, hooks and saved command rules. The folder limit still holds for shell and file tools; it does not reach connectors and MCP servers, which act wherever they act.
- **`locked` (`--locked`):** file tools and a shell with no network, and the temp folders are not writable either. Verified: a write to the temp folder was denied. A build that needs to download packages or write temp files will not work here.

For a build inside a repository, give it a git worktree or a staging folder as the write folder, or use the plan-bound build in [../references/build.md](../references/build.md).

## What a brief to it needs

- The goal and the paths to start from. It explores well on its own, so you do not have to list every file.
- For a review: what to review against (the plan, the base commit) and a request for file and line on each finding.
- The shape of the answer you want. It follows a required last line such as `VERDICT: APPROVED` reliably.

## Speed

Short rounds return in seconds; a review that reads a dozen files takes a few minutes. The default limit of 25 minutes is far more than it needs; a round that hits it has stalled.
