# The Loop

The full version, for work that is expensive to get wrong: auth, data models, concurrency, migrations, payments, a new system from nothing. It is too heavy for anything small; if the work is small, say so and offer an Ask or a plain review instead. Read [../SKILL.md](../SKILL.md) first; its rules apply here. This is the workflow that used to be called Claudex Loop.

The current conversation owns requirements, planning and coordination. A guest reviews the plan. Either the host or a guest builds. A family that did not build inspects the final code in a fresh session.

| Phase | Who | What it prevents |
|---|---|---|
| 0. Recon | Host alone | Asking the user things the code or a search could answer |
| 1. Requirements | Host and user | Building the wrong thing |
| 2. Plan review | Host and a guest | A plan that sounds right and breaks |
| 3. Build and inspect (optional) | One builds, another family inspects | Grading your own work |

**The user is asked at four points only:** confirming the assumptions, answering the questions, signing off the reviewed plan, and approving the final result if there is a build. Preserve existing authorization: a request to plan does not authorize building; a request to plan and implement does, and needs no redundant build approval.

## When the user wants to watch

Use the same room throughout. Keep the normal role selection, sign-offs and verification. On each formal review, delegated build and inspection, append `--room <id> --message "<your actual question for this round>"`. For example, “I moved the unique check into the transaction. Can two requests still slip through?” The question goes to the guest and appears in the room. Use `--feedback` as usual for full dispositions. The viewer reads the validated verdict, summary and findings from the result. Read `user_notes` in the final JSON printed to stdout, including on failure.

Use `ask.py --room <id> --host <host> --say <file>` for the key decision after recon, the user's agreed constraints, host-built changes, and the final decision. Keep messages short, address the guest directly, and acknowledge user notes. Never simulate a user or guest reply. An approval of the plan is separate from permission to build.

## Resolve roles once

Identify the actual host from your runtime, not PATH, installed skills, model-name guesses, or the repository. Then ask the runner, which applies the user's saved choices (`SCRIPTS` is the `scripts` folder of this installed skill):

```
python SCRIPTS/runner.py roles --host <host> [--builder claude|codex] [--reviewer <seat>] [--inspector <seat>]
```

| Set up | Host | Plan reviewer | Default builder | Final inspector |
|---|---|---|---|---|
| Claude and Codex | Claude Code | Codex | Claude | Fresh Codex session |
| Claude and Codex | Codex | Claude | Codex | Fresh Claude session |
| All three, default guest Gemini | Claude Code | Gemini | Claude | Fresh Codex session |
| All three, default guest Gemini | Claude Code, `builder=codex` | Gemini | Codex | Fresh Gemini session |

The rules behind the table:

- **The reviewer** is the seat the user names, then their saved choice, then the automatic guest from the connection check. If only one family works, disclose that the reviewer is a fresh session from that family.
- **The builder** is the host unless the user says otherwise. A delegated builder is Claude or Codex; Gemini builds through the [hand-off level](hand-off.md) in a folder of its own, not through the plan-bound runner.
- **API seats** (`grok`, `deepseek`, `mistral`, ...; see [the API seat card](../seats/api.md)) can be the plan reviewer or the inspector, never the builder. Pass them by name with `--reviewer` or `--inspector`. They read through a confined tool set and cannot run the proof command, so paste the proof output into `--feedback` for an inspection.
- **The inspector** is never the builder. With three seats it is the one that neither planned nor reviewed when there is one, so the final check is a cold read. Say plainly when it is not cold (for example when the only other family already reviewed the plan).
- The host remains coordinator even when a guest builds. To swap the planner, start the conversation in the other host.

State the line-up in one line before Phase 2, for example "Gemini reviews the plan, I build, Codex inspects", so the user can change it. Asking for the Loop is what authorizes these calls, including the one tie-break; you do not ask again for each.

Model selection is independent of roles. Preserve the host's selected model. Guest calls inherit their own CLI's configuration unless `reviewer_model`, `builder_model` or `inspector_model` is supplied; map these to the runner's `--model`, and an explicit `*_effort` to `--effort`. A model in the host UI does not prove which model a separate CLI will use. Report requested and observed model information separately, report an unresolved CLI default honestly, and never silently fall back to another model or provider on a failure.

Read [the runtime reference](../references/runtime.md) before launching a CLI. Resolve the runner relative to this installed skill, never relative to the project being reviewed, and use absolute paths. If the user supplies `codex_cli`, `claude_cli` or `agy_cli`, map it to `--cli`.

## Tunables

| Argument | Default | Meaning |
|---|---|---|
| `PLAN_FILE` / `plan` | `PLAN.md` | Plan path used throughout, including the build handoff |
| `LOG_FILE` / `log` | `PLAN-REVIEW-LOG.md` | Append-only transcript |
| `rounds` / `MAX_ROUNDS` | `5` | Maximum completed plan-review rounds |
| `reviewer` | saved or automatic guest | Seat that reviews the plan |
| `builder` | host | Seat implementing the plan |
| `inspector` | a seat that did not build | Seat that inspects the final code |
| `with both` | off | Two guests review the plan (see below) |
| `research` | proportionate to task | `none`, `web`, or explicit opt-in `deep` |
| `mode` | `full` | `full` includes recon and requirements; `review` starts from an existing plan |
| `inspect` | `on` | `off` only when the user explicitly opts out; record it |
| `MAX_FIX_ROUNDS` | `2` | Bounded build-fix attempts before reporting or taking over |
| `MAX_INSPECTION_ROUNDS` | `2` | Initial inspection plus one after fixes |

Echo roles, paths, round limits, requested models and any inspection opt-out before starting. Do authorized preparation before seeking any remaining sign-off.

---

## Phase 0: Recon

Before any question to the user, find out what can be found without them.

For existing projects, inspect relevant code, dependencies, callers and writers of shared state. Read existing `CONTEXT.md` / `CONTEXT-MAP.md` and relevant decision records. For new projects there is nothing to read, so research carries the phase: how existing tools solve this, a sensible default stack with one alternative, and the three to five things people building this kind of thing get wrong.

**How much research?** When outside research would help and the user has not said, ask once, with a recommendation based on the stakes:

- `none`: what you know plus the code. Right for medium work on familiar ground.
- `web`: a handful of targeted searches. The usual choice for a new project.
- `deep`: a multi-agent research run, when the host has a tool for one. It is slow and costly, so recommend it only for high stakes or unfamiliar ground. It needs the user's explicit opt-in. Show the three to five specific questions it will answer and get a yes before starting; shape them like "what do teams building X get wrong about auth?", not "research X". Save the resulting brief to a file and link it from the assumptions it sourced and from the plan. Do not require a particular proprietary tool or hard-code a research-agent model; without such a tool, use targeted searches and report the limitation.

Discover relevant skills through the host's catalog and the other seats' documented skill locations when accessible. Record only relevant proposed dependencies. Installed is not the same as usable: a guest runs headless and may not have the host's connectors, browser, credentials or skills. Verify a required build capability with one small real call before the plan relies on it.

**End the phase with one assumptions ledger**, with source paths or research links, presented once as a batch:

```markdown
## Assumptions
_Confirm or correct in one pass. Anything you don't mark, I treat as confirmed._
1. <assumption>. Source: <file path / doc / search result / convention>
```

Resolve routine reversible choices yourself when the user has authorized the work; silence is not approval of an action that requires approval.

---

## Phase 1: Settle requirements

Maintain a short visible decision map, in two tiers: decisions that are costly to get wrong (a migration, a rewrite, a security hole, lost trust), and decisions that are cheap to change later.

Ask only about unresolved decisions that change the outcome. For each consequential question give your recommendation (one answer, committed), why it matters, and the cost of guessing wrong. Ask dependent questions one at a time; batch independent and cheap ones with your defaults. If the code can answer, inspect it instead. Offer "accept all remaining recommendations" when a long list would slow the user down, and mark decisions locked that way in the plan.

Respect existing glossary definitions and resolve ambiguous domain language. Maintain glossary-only context lazily using [CONTEXT-FORMAT.md](../formats/CONTEXT-FORMAT.md). Record a decision only for expensive-to-reverse, non-obvious trade-offs using [ADR-FORMAT.md](../formats/ADR-FORMAT.md).

Write the resolved `PLAN_FILE` with:

- Goal and observable acceptance criteria.
- Concrete approach, key decisions, trade-offs and non-goals. Name the contestable choices, so a reviewer has something to attack.
- Confirmed assumptions with sources, and remaining risks.
- Relevant toolchain requirements per seat, if any.
- Verification: exact proof command(s), expected results, and manual or visual checks when needed. Prove the change on the real output of the program that produces its input, not only on hand-written samples. When code is replaced, run the old and new code on the same inputs and compare.

Derive proof commands from the repository when possible. Ask only when what counts as success remains unclear. Start the append-only `LOG_FILE` with roles, model requests, scope, authorization and round limits. Keep run diagnostics outside the checkout.

With `mode=review`, load the supplied plan, fill only material gaps with the user as needed, and go straight to review; do not restart a requirements interview.

---

## Phase 2: Independent plan review

Use the plan-bound runner in `review` mode with the actual `--host`, the resolved `--plan`, and optional reviewer, model and effort:

```
python SCRIPTS/runner.py review --host <host> --repo <project> --plan <plan> [--reviewer <seat>]
```

The first round creates a session. Further rounds use `--resume <previous-successful-result.json>` with the same seat, model and effort, and a host-authored `--feedback` file containing your dispositions. Never use a guessed session id, `--last`, or a build session as a reviewer.

Each successful response contains a verdict, evidence-backed findings, actual coverage and limitations. Preserve the entire response and the runner result path in `LOG_FILE`.

- **APPROVED:** no unresolved material defects. (The runner refuses an API seat's APPROVED when it opened no file; `files_read` in `result.json` lists what it read.) Approval is bound to the exact plan path and SHA-256. Present remaining low-priority advice and limitations; zero findings is valid and is not proof of exhaustive correctness.
- **REVISE:** you arbitrate each finding; the reviewer advises and you decide. Implement warranted plan changes; reject unsupported suggestions with reasons. Taking every finding defeats the check as surely as ignoring them all. When a change replaces a behaviour, search the whole plan for the replaced condition and change or mark every passage that still states the old behaviour, acceptance criteria included. Record dispositions and send the revised plan to the same reviewer. Avoid relitigating resolved points without new evidence.
- **BLOCKED / failed process / malformed result:** never count this as approval. Explain the actual missing evidence or operational failure. Do not burn remaining rounds on blind retries or switch seats silently. If the reviewing provider is out of quota, tell the user: they can wait, name another seat that is set up, or choose the recorded unreviewed path below.

Stop at `MAX_ROUNDS`. Present unresolved findings and your position instead of manufacturing convergence. A changed plan requires another review. Before building, run the approval check on the final plan:

```
python SCRIPTS/runner.py check --host <host> --repo <project> --plan <plan> --approval <approved-result.json>
```

If the user explicitly chooses to proceed without independent approval, record that override and use the standalone unreviewed-spec path; never label it approved.

**Two reviewers (`with both`, only when the user asks).** Round one: both review the same plan at the same time, each in its own session, neither shown the other's review. You revise with what holds from both. Later rounds: each re-reviews the revised plan, and each `--feedback` file includes the other reviewer's open objections, so they can agree or argue with them. It ends when both approve, or at the cap with the open points listed by reviewer. The cap covers the whole review, not each reviewer.

**Tie-break by the third family.** When a review with one guest is stuck at the cap on a technical point, you may ask the unused family once before going to the user: an [Ask](../SKILL.md) that gives the two positions as "A" and "B", with no model names and no hint of which is yours, plus the evidence for each. Report its answer beside the two positions. It informs the user's decision and does not make it. Never use this for taste, scope or product questions.

**On-demand challenge.** In Council Live the user can request an independent check at any round. The reviewer weighs a live disagreement or tests a shared claim using the visible context. Check the result when it reaches the host. If the same objection is still open at the cap, report the existing assessment alongside both positions. Do not repeat the call for unchanged evidence. This advice cannot change the plan-bound verdict or extend the review cap.

**Then the user signs off.** Present the reviewed plan, what the review improved, and remaining limits. If implementation is not already authorized, ask for that decision, and who builds.

---

## Phase 3: Build and inspect

Use the selected builder, defaulting to the host. Read [the build reference](../references/build.md).

The host can implement directly with its normal tools. For a different builder, use the runner's `build` mode. Either path must capture the pre-build commit, preserve unrelated user work, and carry the same resolved plan and verification contract.

Run the agreed proof checks yourself, read all changed files, and have the result inspected by a seat that did not build it, in a **fresh** `inspect` session:

```
python SCRIPTS/runner.py inspect --host <host> --builder <builder> --inspector <inspector> --repo <project> --plan <plan> --base <pre-build commit> [--feedback <proof output file>]
```

For an API-seat inspector, `--feedback` with the proof output is required: it cannot run anything, and an inspection without the proof is incomplete.

Pass the inspector from the line-up you announced, on the first inspection and on every reinspection, so the seat that runs is the seat you named. If authorship changed since then (for example you took over the build), resolve the roles again first; the inspector must not have written any of the code.

Reinspection after accepted fixes also uses a fresh session. The inspection is advice you arbitrate, as in the plan review: fix each finding and rerun the affected proof checks, or reject it with a reason. Log findings and dispositions.

If the coordinator takes over coding, it has become a builder. Require a fresh inspection of its changes by another seat; never describe the earlier inspection as covering later edits. If more than one seat contributed code, record authorship and have each part inspected by a seat that did not write it; do not claim any model independently reviewed code it authored. If the inspection budget is exhausted, report remaining findings and unreviewed edits explicitly for the user's decision.

With `inspect=off`, record in the log that the inspection was skipped at the user's request.

Present the final diff, proof results, inspection coverage, unresolved findings, deviations and rounds used. Honor existing commit and push authorization; otherwise leave the concrete diff ready for sign-off. External publication is never implied merely by running the loop.

---

## What holds throughout

- The phases run in order. No plan file before the questions are settled or waved through.
- The ledger is presented once, as a batch. Never drip assumptions out as separate questions.
- Reviewers and inspectors are read-only in every round.
- The review always ends at its cap.
- The log tells the whole story: every review round, every response, the build, the inspection. It is part of what you deliver.
