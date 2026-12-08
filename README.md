<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/jury-hero-dark.svg">
  <img src="assets/jury-hero-light.svg" alt="Jury: different model families. The jury advises. You decide. Formerly Claudex Loop." width="880">
</picture>

**Bring an agent from another model family into whatever your agent is doing.**<br>
A blind second opinion, a back and forth, a build it does while yours checks, or the full plan, review, build and cold-check loop.

[![Stars](https://img.shields.io/github/stars/chaseai-yt/claudex-loop?style=flat&color=d97757)](https://github.com/chaseai-yt/claudex-loop/stargazers)
[![Validate](https://github.com/chaseai-yt/claudex-loop/actions/workflows/validate.yml/badge.svg)](https://github.com/chaseai-yt/claudex-loop/actions/workflows/validate.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-4c8df6.svg)](./LICENSE)
[![Hosts](https://img.shields.io/badge/hosts-Claude%20Code%20%C2%B7%20Codex%20%C2%B7%20Antigravity-10a37f.svg)](#install)

</div>

> **Claudex Loop is now Jury.** Every existing command still works: `claudex-loop`, `codex-review` and `codex-build` are aliases, and with only Claude and Codex installed the roles resolve exactly as before. What is new: Gemini through Antigravity as a third family, a quick one-off ask, and a first-use step that asks which outside agent you want by default.

## Why another model family

A model reviewing its own plan tends to agree with itself. A different family was trained differently and misses different things. Jury is built on three rules:

- **No shared blind spots.** The outside view comes from a family other than the one you are talking to.
- **Whoever built it never grades it.** The check after a build goes to a family that did not write the code, and, with three families, one that did not plan it either.
- **The jury advises. You decide.** Nothing is settled by vote. Guests advise. The agent you are talking to checks their claims against the real files, decides, and brings you anything that is really your call.

## The four levels

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/jury-levels-dark.svg">
  <img src="assets/jury-levels-light.svg" alt="Four levels: Ask, Back and forth, Hand-off, Loop" width="880">
</picture>

You talk to your agent in plain words; it picks the lowest level that does the job.

| Level | You say | What happens | You are asked |
|---|---|---|---|
| **Ask** | "get a second opinion from Codex", "have Gemini do one too" | One guest, one round. It works without seeing your agent's answer, then the two are compared and the guest's checkable claims are verified. | Nothing |
| **Back and forth** | "push back on its second point", "go back and forth until you agree" | More rounds in the same conversation, to a cap. A disagreement that will not settle is reported as one. | At the end, if it leads to code |
| **Hand-off** | "have Codex build this while you do the docs" | The guest builds in a folder of its own. Your agent reads everything it made and runs the checks before anything goes into your project. | Before it lands |
| **Loop** | "jury this feature", "claudex this plan" | Recon, the questions that matter, a locked plan, review by a guest, an optional build, a cold check. | Four times |

```text
have Gemini take a look at this migration plan
get Codex's take on why this test is flaky, read-only
have Gemini make its own version of the landing page hero, then compare
jury this feature — plan and implement it
jury this plan, mode=review, plan=docs/migration.md, rounds=3
```

## The Loop

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/jury-lineup-dark.svg">
  <img src="assets/jury-lineup-light.svg" alt="One Loop line-up: the host plans, Gemini reviews, the host builds, Codex does the cold check" width="880">
</picture>

1. **Recon.** The host reads the code and docs, or researches a new project, and presents one assumptions ledger with sources.
2. **Requirements.** It asks only the decisions that change the outcome, each with its recommendation and the cost of guessing wrong, and writes a plan with observable acceptance criteria and proof commands.
3. **Plan review.** A guest reads the plan and the relevant code and returns a structured review: a verdict (`APPROVED`, `REVISE` or `BLOCKED`), findings with severity, evidence and a fix, what it actually covered, and its limits. The host arbitrates each finding and revises; the same reviewer re-reads. It stops at an approval or at the round cap, never at a faked agreement.
4. **Build and inspect.** Once you authorize it, the chosen builder works from the plan. The host runs the proof checks itself, and a family that did not build inspects every changed file in a fresh session.

Who sits where:

| Set up | Host | Plan reviewer | Default builder | Final inspector |
|---|---|---|---|---|
| Claude and Codex | Claude Code | Codex | Claude | Fresh Codex session |
| Claude and Codex | Codex | Claude | Codex | Fresh Claude session |
| All three, default guest Gemini | Claude Code | Gemini | Claude | Fresh Codex session |
| All three, default guest Gemini | Claude Code, `builder=codex` | Gemini | Codex | Fresh Gemini session |

An agent you name always wins over the saved default. `PLAN.md` records what to build; `PLAN-REVIEW-LOG.md` records the findings, dispositions, models, proof and remaining uncertainty.

## Watch them work

Say "/jury watch" and a page opens on your own machine with the whole exchange as one live chat room: the host's questions, each guest working (files read, commands run, anything refused), their answers, and the host's verdict.

![The Jury room: the host, Gemini and Codex in one live timeline](assets/jury-watch.jpg)

- **One room per task.** Every guest the host calls for the same task shows in the same timeline, in time order.
- **Butt in.** Type a note in the room and the host gets it with the next result, before its next move.
- **Stop.** One button ends the rounds that are running.
- **Local only.** `watch.py` is one standard-library file. It serves on `127.0.0.1`, loads nothing from the network, and writes nothing except your notes.

Guests still do not read each other's answers unless the host passes them on: the first opinion stays blind on purpose. The room is your view of the panel.

## What a guest can and cannot do

Limits are set with each CLI's own switches, never by asking the guest to behave.

| | Read round (opinions, reviews) | Write round, standard setup (builds, own versions) | Write round, your own setup (opt-in) |
|---|---|---|---|
| **Files** | Reads the project. Cannot write. | Its file tools write only in the one folder it was given. | The same for its file tools; see below for its shell. |
| **Your connectors and MCP servers** | Off. A reviewer has nothing it could send, post or change. | Off. | On, as if you had that tool open in another window. They act wherever they act. |
| **Commits, pushes, publishing** | Never. | Never. | Never asked of a guest; those stay with your agent and what you authorized. |

How hard the folder boundary is depends on the family and the setup, and each seat card says exactly what was verified live: [Claude](skills/jury/seats/claude.md), [Codex](skills/jury/seats/codex.md), [Gemini](skills/jury/seats/gemini.md).

- **Codex** has the strongest boundary: its shell and file tools are sandboxed to the folder in every setup, and it can build and test inside it.
- **Claude** is cleanly limited by its tool list in the standard setup. With your own setup turned on it follows your own permission mode, so the folder is where it works, not a wall.
- **Gemini** through Antigravity cannot run commands as a reviewer, and can only be held to a folder outside your project, so its builds land in a staging folder and get copied in. With your own setup or a shell turned on, its shell is not held to that folder.

Every result reports the setup a guest actually had and anything that could act outside its folder.

## Install

Python **3.10+** runs the two scripts; there are no pip packages and no API keys. Install and sign in to the CLIs you want at the table: at least two of `claude`, `codex` and `agy` (Antigravity).

### Claude Code plugin

```text
/plugin marketplace add chaseai-yt/claudex-loop
/plugin install claudex-loop@claudex-loop
```

The plugin keeps its name, so existing installs simply update. Use `/claudex-loop:jury` for everything, or the older `/claudex-loop:claudex-loop`, `/claudex-loop:codex-review`, `/claudex-loop:codex-build` and `/claudex-loop:claudex-route`.

### Codex, Antigravity or manual installation

Clone this repository and copy all skill directories together; the aliases share the scripts inside `jury`.

```bash
# macOS / Linux — run from this repository
mkdir -p ~/.agents/skills ~/.claude/skills
cp -R skills/. ~/.agents/skills/
cp -R skills/. ~/.claude/skills/
```

```powershell
# Windows PowerShell — run from this repository
New-Item -ItemType Directory -Force "$env:USERPROFILE\.agents\skills", "$env:USERPROFILE\.claude\skills" | Out-Null
Copy-Item -Recurse -Force skills\* "$env:USERPROFILE\.agents\skills\"
Copy-Item -Recurse -Force skills\* "$env:USERPROFILE\.claude\skills\"
```

Open a new session to pick up the skills: `/jury` in Claude Code, `$jury` in Codex. Updates are `git pull` and re-copy. To install **only Claudex Route**, the standalone model-routing note, copy `skills/claudex-route/` alone.

### First use

The first time it needs a default, your agent tests which of the three tools really answer and asks you two things, once: which agent to use by default for second opinions, and whether a guest that is building something should have your own setup for that tool (your connectors and MCP servers) or files only. Your answers are saved in `~/.jury/config.json`.

The test sends each installed tool one tiny question. Installed is not the same as usable: a tool can be on the machine with no account, an expired login or no paid plan. A tool that fails the test is not offered as a guest. You can run it, and see or change the saved choices, yourself:

```text
python skills/jury/scripts/ask.py --check --host claude
python skills/jury/scripts/runner.py seats --host claude
python skills/jury/scripts/runner.py setup --host claude --default-guest gemini --build-connectors off
```

**Only one subscription?** It still works. When no other tool answers, the guest is a fresh copy of the tool you are already using: a new process with none of the conversation, held to the same limits as any guest. Every report says when that happened, because a copy is a second look and not an outside view; it shares the first one's blind spots.

If you never answer, nothing changes from Claudex Loop: Claude and Codex, the other one reviews, builders get no connectors.

## Controls

| Argument | Default | Purpose |
|---|---|---|
| `mode` | `full` | `review` starts from an existing plan |
| `plan` / `PLAN_FILE` | `PLAN.md` | Plan path, carried through every phase |
| `log` / `LOG_FILE` | `PLAN-REVIEW-LOG.md` | Append-only decision log |
| `reviewer` | saved default guest | `claude`, `codex` or `gemini`; never the host |
| `builder` | current host | `claude` or `codex` |
| `inspector` | a family that did not build | `claude`, `codex` or `gemini`; never the builder |
| `reviewer_model`, `builder_model`, `inspector_model` | each CLI's configuration | Explicit per-role model override |
| `reviewer_effort`, `builder_effort`, `inspector_effort` | each CLI's configuration | Explicit supported reasoning effort |
| `rounds` / `MAX_ROUNDS` | `5` | Completed plan-review round cap |
| `MAX_FIX_ROUNDS` | `2` | Build-fix attempt cap |
| `MAX_INSPECTION_ROUNDS` | `2` | Initial inspection plus one reinspection |
| `research` | proportionate to task | `none`, `web`, or explicitly authorized `deep` |
| `inspect` | `on` | `off` is an explicit, logged opt-out |
| `PROOF_CMD` | from plan/repo | Agreed command that verifies the deliverable |

## What an approval means

The plan-bound runner validates a successful CLI turn and a structured review; an empty output file or a session-start event cannot count as approval. The approval records the plan's path and SHA-256, so changing the plan invalidates it. Inspections also record the pre-build commit and a fingerprint of the inspected changes, including staged and untracked files; later code changes need another inspection. A resumed review must come back under the same session, or its result is refused.

A clean structured result does not prove the model is right. The log preserves coverage, limitations and concrete evidence. Zero findings is valid; a large number of findings is not a quality score. `BLOCKED`, execution failures and exhausted round budgets are surfaced rather than converted to approval.

The free-form runner used by Ask and Back and forth also reports a last-line `VERDICT:`, as a convenience. It is never called an approval and nothing is built on it.

## What is in the box

| Path | What it is |
|---|---|
| [`skills/jury/SKILL.md`](skills/jury/SKILL.md) | The skill: the four levels, who gets called, the one-off Ask step by step |
| [`skills/jury/levels/`](skills/jury/levels/loop.md) | Back and forth, Hand-off, and the Loop |
| [`skills/jury/seats/`](skills/jury/seats/gemini.md) | One card per family: limits, what a brief needs, what was verified |
| [`skills/jury/scripts/ask.py`](skills/jury/scripts/ask.py) | Free-form runner: one brief to one guest, follow-up rounds, a folder of its own for builds |
| [`skills/jury/scripts/runner.py`](skills/jury/scripts/runner.py) | Plan-bound runner: `review`, `build`, `inspect`, `check`, plus `seats` and `setup` |
| [`skills/jury/references/`](skills/jury/references/runtime.md) | Commands, permission boundaries and compatibility for the plan-bound runner |
| `skills/claudex-loop`, `codex-review`, `codex-build` | Aliases that keep the old commands working |
| [`skills/claudex-route`](skills/claudex-route/SKILL.md) | Standalone model-routing note; no dependencies |

## Development and verification

```text
python -m pip install -r requirements-dev.txt
python scripts/validate.py
python -m unittest discover -s tests -v
```

CI runs on Windows, macOS and Linux. The tests drive both runners against fake CLI processes and disposable Git repositories, without model quota: role resolution for two and three families, read-only argument construction for every seat, structured and free-form results, resumed-session identity, malformed, empty and failed responses, timeouts, approval invalidation, complete change manifests, write-folder confinement and every refusal path. Live CLI checks, including what was and was not verified for Gemini, are recorded in [VALIDATION.md](VALIDATION.md).

## History and credits

This repository was previously `grill-me-codex`, `crucible` and `claudex-loop`; GitHub redirects still work, and the original interview skills remain in [legacy/](legacy/). The first reported end-to-end run of the loop produced 55 findings over five rounds; it is an illustrative run, not a controlled benchmark of model pairings.

- Legacy interview skills: © [Matt Pocock](https://github.com/mattpocock/skills), MIT; see their third-party notices.
- Codex-as-builder pattern adapted from [Peter Steinberger](https://github.com/steipete/agent-scripts).
- Jury, cross-model review and packaging: [Chase AI](https://youtube.com/@chaseai).

Community reports and proposed fixes shaped this project; see [community acknowledgments and PR reconciliation](ACKNOWLEDGMENTS.md) for what was incorporated, adapted, or remains open.

[Claude Code Masterclass and Chase AI+](https://www.skool.com/chase-ai/about) · [MIT license](LICENSE)
