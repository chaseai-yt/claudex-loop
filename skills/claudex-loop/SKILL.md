---
name: claudex-loop
description: "Legacy name for the Jury loop: harden a plan with independent review from another model family, then optionally build and cross-inspect it. Start in Claude Code, Codex or Antigravity. Use for \"claudex this plan\", \"claudex-loop\", or the older crucible trigger; not for trivial edits. For a quick second opinion or a one-off handoff use jury."
---

# Claudex Loop

Compatibility entry point. Claudex Loop is now the **Loop** level of the sibling `jury` skill; install that skill alongside this one. Nothing about the command changed: the same arguments work, and with only Claude and Codex set up the roles resolve exactly as before.

Load [jury](../jury/SKILL.md) for the shared rules, then follow [the Loop](../jury/levels/loop.md) from the start. Preserve every argument the user passed: `plan` / `PLAN_FILE`, `log` / `LOG_FILE`, `rounds` / `MAX_ROUNDS`, `builder`, `mode`, `research`, `inspect`, `MAX_FIX_ROUNDS`, `MAX_INSPECTION_ROUNDS`, and explicit model and effort arguments.

The executable lives at `../jury/scripts/runner.py` and its commands are in the [runtime reference](../jury/references/runtime.md) and the [build reference](../jury/references/build.md). Resolve it from the installed sibling skill, not from the project being reviewed. A copy of `runner.py` left under this folder by an older manual install is stale; do not use it.

If a third family (Gemini through Antigravity) is installed and the user has not been asked about it, the Jury skill's first-use step applies before the first review.
