<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/council-hero-dark.svg">
  <img src="assets/council-hero-light.svg" alt="Council: different model families. The council advises. You decide. Formerly Claudex Loop." width="880">
</picture>

**Bring an agent from another model family into whatever your agent is doing.**<br>
A blind second opinion, a back and forth, a build it does while yours checks, or the full plan, review, build and cold-check loop.

[![Stars](https://img.shields.io/github/stars/chaseai-yt/council?style=flat&color=d97757)](https://github.com/chaseai-yt/council)
[![Validate](https://github.com/chaseai-yt/council/actions/workflows/validate.yml/badge.svg)](https://github.com/chaseai-yt/council/actions/workflows/validate.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-4c8df6.svg)](./LICENSE)
[![Hosts](https://img.shields.io/badge/hosts-Claude%20Code%20%C2%B7%20Codex%20%C2%B7%20Antigravity-10a37f.svg)](#install)

</div>

> **New: API seats.** Besides the Claude, Codex and Gemini CLIs, any model behind an OpenAI-compatible API can review and give second opinions: Grok, DeepSeek, Mistral, Qwen, Kimi, Llama (Groq), Perplexity, anything on OpenRouter, local Ollama models, and the OpenAI, Gemini and Anthropic APIs. See [API seats](#api-seats-grok-deepseek-mistral-and-more).

> **Claudex Loop is now Council.** The old commands still work. Council detects your available tools, picks a reviewer automatically and honors any guest you name.

## Why another model family

A model reviewing its own plan tends to agree with itself. A different family was trained differently and misses different things. Council is built on three rules:

- **No shared blind spots.** The outside view comes from a family other than the one you are talking to.
- **Whoever built it never grades it.** The check after a build goes to a family that did not write the code, and, with three families, one that did not plan it either.
- **The council advises. You decide.** Nothing is settled by vote. Guests advise. The agent you are talking to checks their claims against the real files, decides, and brings you anything that is really your call.

## The four levels

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/council-levels-dark.svg">
  <img src="assets/council-levels-light.svg" alt="Four levels: Ask, Back and forth, Hand-off, Loop" width="880">
</picture>

You talk to your agent in plain words; it picks the lowest level that does the job.

| Level | You say | What happens | You are asked |
|---|---|---|---|
| **Ask** | "get a second opinion from Codex", "have Gemini do one too" | One guest, one round. It works without seeing your agent's answer, then the two are compared and the guest's checkable claims are verified. | Nothing |
| **Back and forth** | "push back on its second point", "go back and forth until you agree" | More rounds in the same conversation, to a cap. A disagreement that will not settle is reported as one. | At the end, if it leads to code |
| **Hand-off** | "have Codex build this while you do the docs" | The guest builds in a folder of its own. Your agent reads everything it made and runs the checks before anything goes into your project. | Before it lands |
| **Loop** | "council this feature", "claudex this plan" | Recon, the questions that matter, a locked plan, review by a guest, an optional build, a cold check. | Four times |

```text
have Gemini take a look at this migration plan
get Codex's take on why this test is flaky, read-only
have Gemini make its own version of the landing page hero, then compare
council this feature — plan and implement it
council this plan, mode=review, plan=docs/migration.md, rounds=3
```

## The Loop

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/council-lineup-dark.svg">
  <img src="assets/council-lineup-light.svg" alt="One Loop line-up: the host plans, Gemini reviews, the host builds, Codex does the cold check" width="880">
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

## Council Live

Open a room with **/council live**. Try **“Go back and forth with Codex on this plan and let me watch.”** The host speaks on the left, the guest answers on the right. Expand a message for its full brief, findings or tool activity. In a Loop, the room follows the plan review, delegated build and final inspection. The host can post updates about its own work.

![Council Live demo showing a plan review between Claude and Codex](assets/council-live.jpg)

- **Jump in** with a note for the host. Watch shows when the host collects it, usually after the current round. A note never starts a model or interrupts a running response. Stop asks for confirmation before ending all active guests in the room.
- **Challenge this** on any completed model message in a real room. Expand **Context** to see the earlier messages the reviewer will receive. Leave the question blank or focus the review on one assumption. A **Tie-break** weighs conflicting positions against the evidence. A **Claim check** tests a shared or unopposed conclusion for counterexamples. Both are advisory.
- **Confirm the reviewer** to make one read-only call. Council prefers a provider outside the original discussion. If none is available, it offers a fresh session with a participant, preferring someone other than the speaker. The reply appears in the room and reaches the host at its next check-in. Exit replay and camera mode to use the button.
- **Replay** a finished room at your own pace. Press **F** for camera mode, **Space** to pause or play, and **← / →** to step through messages. **J** brings up the note box in a real room.
- **Adjust the view** with **Aa**. Light ASCII is the default. Press **B** to cycle through plain paper, blue dither, sky and Light ASCII. Press **+** or **−** to resize the conversation and **0** to reset it.
- **Try the demo** with `python skills/council/scripts/watch.py --demo`. It plays a labeled script with no model calls. Replay uses the actual saved messages and adjusts timing for reading. Check a room for private material before recording.
- **Local viewer.** The server binds to `127.0.0.1` and uses bundled fonts and icons. Keep `watch/`, `challenge.py`, `ask.py` and `runner.py` beside `watch.py`. Watching and replaying make no model calls. Confirming sends the previewed excerpts and your optional question to the named provider through its CLI.

Challenges use speaker letters and draw on the room through the selected message. The preview includes up to ten earlier messages (12,000 characters total), prioritizing the task, recent exchange and related evidence. The selected message has its own 4,000-character allowance. Longer excerpts are marked. Public Loop findings count as evidence. Host-only notes, previous challenge replies, tool logs, later turns and raw Loop plans and diffs are excluded. Review the preview for sensitive material before confirming.

## What a guest can and cannot do

Limits are set with each CLI's own switches, never by asking the guest to behave.

| | Read round (opinions, reviews) | Write round, standard setup (builds, own versions) | Write round, your own setup (opt-in) |
|---|---|---|---|
| **Files** | Reads the project. Cannot write. | Its file tools write only in the one folder it was given. | The same for its file tools; see below for its shell. |
| **Your connectors and MCP servers** | Off. A reviewer has nothing it could send, post or change. | Off. | On, as if you had that tool open in another window. They act wherever they act. |
| **Commits, pushes, publishing** | Never. | Never. | Never asked of a guest; those stay with your agent and what you authorized. |

How hard the folder boundary is depends on the family and the setup, and each seat card says exactly what was verified live: [Claude](skills/council/seats/claude.md), [Codex](skills/council/seats/codex.md), [Gemini](skills/council/seats/gemini.md).

- **Codex** has the strongest boundary: its shell and file tools are sandboxed to the folder in every setup, and it can build and test inside it.
- **Claude** is cleanly limited by its tool list in the standard setup. With your own setup turned on it follows your own permission mode, so the folder is where it works, not a wall.
- **Gemini** through Antigravity cannot run commands as a reviewer, and can only be held to a folder outside your project, so its builds land in a staging folder and get copied in. With your own setup or a shell turned on, its shell is not held to that folder.

Every result reports the setup a guest actually had and anything that could act outside its folder.

## API seats: Grok, DeepSeek, Mistral and more

An API seat is a model reached over an OpenAI-compatible `chat/completions` endpoint. It is **read-only**: it takes Ask, Back and forth, Loop plan review and Loop inspection, never a build. It reads your project only through three tools Council runs for it (`list_dir`, `read_file`, `search`), confined to the project folder and any `--read` folder. Files that commonly hold secrets (`.env`, keys, credential stores) are refused, because what it reads goes to that provider.

| Seat | Key variable | | Seat | Key variable |
|---|---|---|---|---|
| `grok` | `XAI_API_KEY` | | `perplexity` | `PERPLEXITY_API_KEY` |
| `deepseek` | `DEEPSEEK_API_KEY` | | `openrouter` | `OPENROUTER_API_KEY` |
| `mistral` | `MISTRAL_API_KEY` | | `ollama` | none (local) |
| `qwen` | `DASHSCOPE_API_KEY` | | `openai-api` | `OPENAI_API_KEY` |
| `kimi` | `MOONSHOT_API_KEY` | | `gemini-api` | `GEMINI_API_KEY` |
| `groq` | `GROQ_API_KEY` | | `claude-api` | `ANTHROPIC_API_KEY` |

Set the key in the environment your agent starts from, then ask in plain words: "get Grok's take on this plan", "have DeepSeek review the migration". Add your own endpoint, or pin a model, in `~/.council/config.json`:

```json
{"api_seats": {"grok": {"model": "grok-4.7"},
               "llama": {"base_url": "https://api.together.xyz/v1", "key_env": "TOGETHER_API_KEY",
                         "model": "meta-llama/Llama-3.3-70B-Instruct-Turbo", "family": "llama"}}}
```

```text
python skills/council/scripts/api_seat.py list            # seats and whether each has a key
python skills/council/scripts/api_seat.py models grok     # models the endpoint serves
python skills/council/scripts/ask.py --check --host claude --only grok
```

Full limits and configuration: [seats/api.md](skills/council/seats/api.md).

## Install

Install Python **3.10+** and sign in to the command-line tools you want to use. Council supports Claude Code (`claude`), Codex (`codex`) and Gemini through Antigravity (`agy`). One working tool is enough. Two give you an independent model family and three let you invite a third reviewer. Council uses those tools' existing accounts and needs no extra Python packages.

### Claude Code plugin

```text
/plugin marketplace add chaseai-yt/council
/plugin install claudex-loop@claudex-loop
```

Keep `claudex-loop@claudex-loop` in the install command. The marketplace and plugin keep their original names so existing installations can still update. Use `/claudex-loop:council` for everything, or the older `/claudex-loop:claudex-loop`, `/claudex-loop:codex-review`, `/claudex-loop:codex-build` and `/claudex-loop:claudex-route`.

### Codex, Antigravity or manual installation

**[Download the Council skill ZIP](https://github.com/chaseai-yt/council/releases/latest/download/council.zip)** for a standalone install. Extract it and copy the entire `council` folder into `~/.agents/skills/` for Codex or Antigravity, or `~/.claude/skills/` for Claude Code. Start a new session and ask for a second opinion.

To include the older command aliases, clone this repository and copy all skill directories together. The aliases share the scripts inside `council`.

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

Open a new session to pick up the skills: `/council` in Claude Code, `$council` in Codex. Updates are `git pull` and re-copy. To install **only Claudex Route**, the standalone model-routing note, copy `skills/claudex-route/` alone.

### First use

Ask for a second opinion or a Loop. Council checks which tools are installed and signed in. The first time it needs to pick a reviewer, it sends each available tool a tiny connection test that can use model quota. The test uses no project material and creates no chat rooms. If you name a guest, Council calls it directly.

Council saves the results in `~/.council/config.json` and chooses a working guest outside your host family. The automatic order is Gemini, Codex, then Claude. A saved reviewer takes precedence. Connectors stay off for new users unless explicitly enabled.

**Windows** users with a native Claude Code installation need no extra flag. If the CLI reports that it is signed out and the desktop app missed the Windows user's existing Claude login, Council tries that login for Claude Code only. [How to disable or override this behavior](skills/council/seats/claude.md#windows-sign-in).

**Optional controls** let you recheck accounts, see available tools or choose a preferred reviewer.

```text
python skills/council/scripts/ask.py --check --host claude
python skills/council/scripts/runner.py seats --host claude
python skills/council/scripts/runner.py setup --host claude --default-guest gemini --build-connectors off
```

**Only one subscription?** It still works. When no other tool answers, the guest is a fresh copy of the tool you are already using: a new process with none of the conversation, held to the same limits as any guest. Every report says when that happened, because a copy is a second look and not an outside view; it shares the first one's blind spots.

## Controls

| Argument | Default | Purpose |
|---|---|---|
| `mode` | `full` | `review` starts from an existing plan |
| `plan` / `PLAN_FILE` | `PLAN.md` | Plan path, carried through every phase |
| `log` / `LOG_FILE` | `PLAN-REVIEW-LOG.md` | Append-only decision log |
| `reviewer` | saved default guest | `claude`, `codex`, `gemini` or an API seat; never the host |
| `builder` | current host | `claude` or `codex` |
| `inspector` | a family that did not build | `claude`, `codex`, `gemini` or an API seat; never the builder |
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
| [`skills/council/SKILL.md`](skills/council/SKILL.md) | The skill: the four levels, who gets called, the one-off Ask step by step |
| [`skills/council/levels/`](skills/council/levels/loop.md) | Back and forth, Hand-off, and the Loop |
| [`skills/council/seats/`](skills/council/seats/gemini.md) | One card per family: limits, what a brief needs, what was verified |
| [`skills/council/scripts/ask.py`](skills/council/scripts/ask.py) | Free-form runner: one brief to one guest, follow-up rounds, a folder of its own for builds |
| [`skills/council/scripts/api_seat.py`](skills/council/scripts/api_seat.py) | API seats: presets, read-only tool loop, `list` and `models` commands |
| [`skills/council/scripts/runner.py`](skills/council/scripts/runner.py) | Plan-bound runner: `review`, `build`, `inspect`, `check`, plus `seats` and `setup` |
| [`skills/council/references/`](skills/council/references/runtime.md) | Commands, permission boundaries and compatibility for the plan-bound runner |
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
- Council, cross-model review and packaging: [Chase AI](https://youtube.com/@chaseai).

Community reports and proposed fixes shaped this project; see [community acknowledgments and PR reconciliation](ACKNOWLEDGMENTS.md) for what was incorporated, adapted, or remains open.

[Claude Code Masterclass and Chase AI+](https://www.skool.com/chase-ai/about) · [MIT license](LICENSE)
