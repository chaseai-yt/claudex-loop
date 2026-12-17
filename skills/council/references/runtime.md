# CLI runtime: the plan-bound runner

This is `runner.py`, used for anything tied to a plan file: formal plan review, delegated build, final inspection. Free-form questions and hand-offs go through `ask.py`; see [the skill](../SKILL.md) and the [seat cards](../seats/codex.md).

Use Python 3.10+ and the runner installed at `../scripts/runner.py` relative to this reference. Resolve it from the skill's installation path, not from a similarly named file in the target repo. Runtime has no pip dependencies. Commands below use `RUNNER` as a placeholder for that absolute path; quote paths containing spaces.

The runner orchestrates one CLI turn, not the entire interview or loop. The host owns arbitration, human interaction, logging and round budgets. It does not call a hosted model API directly or need a new API key. Authenticate the chosen CLIs using their supported login flows. The host application's login and model selection may differ from those of the CLI.

## Roles and commands

```text
python RUNNER seats --host claude
python RUNNER setup --host claude --default-guest gemini --build-connectors off
python RUNNER roles --host claude
python RUNNER roles --host codex --builder claude
python RUNNER review --host claude --repo PROJECT --plan docs/implementation.md
python RUNNER review --host codex --repo PROJECT --plan docs/implementation.md
python RUNNER review --host claude --reviewer gemini --repo PROJECT --plan docs/implementation.md
```

Council supports Claude Code, Codex and Gemini through Antigravity (`agy`). The `seats` command checks availability. First use runs `ask.py --check --host <host>` to verify replies. Council derives the lineup from the tools that answered, with a fresh same-family session if only the host works. A named reviewer takes priority, followed by the user's saved choice and the automatic guest. The inspector is a fresh session, preferably from a family that neither planned nor reviewed the work. Before any checks or setup, the low-level role resolver retains the legacy Claude and Codex defaults.

The optional `setup` command saves reviewer and connector preferences in `~/.council/config.json`. Set `COUNCIL_HOME` to use a separate profile. Connector access is off unless explicitly enabled.

For an explicit model choice, add e.g. `--model gpt-6-astra --effort high` to a Codex call, or `--model claude-fable-5-1` to a Claude call. Omit these to use CLI configuration. Repeat explicit model/effort choices when resuming; the runner refuses mismatches. No global configuration is changed.

For `build`, `--provider` must match the resolved builder. Select a different builder with `--builder`, which also moves the inspector to a seat that did not build; overriding only the provider is rejected before launch. Gemini is never a delegated builder here: inside a checkout Antigravity can write anywhere in it, so a Gemini build goes through the hand-off level in a folder of its own.

If PATH resolves to an older CLI than the host app uses, pass `--cli ABSOLUTE_EXECUTABLE_PATH` after verifying that binary's version. Do not guess an app installation path or silently rewrite global PATH. On Windows, the runner launches recognized npm CLI entry points through Node directly instead of sending arguments through a batch shell.

Each call prints its unique artifact directory immediately before launch. It contains `prompt.txt`, `command.json`, `stdout.txt`, `stderr.txt` and `result.json`. Persist it using `--artifacts PATH` outside the target checkout if needed; the default is a private directory under `~/.council/runs/`, not the temp folder, because a Codex build can write to temp and approvals live in these records. Do not use a shared fixed verdict filename. Do not commit diagnostics: they may include private code or plans.

After completion, read `result.json`; inspect diagnostics on failure. An exit code of zero means a valid completed turn, **not APPROVED**: the verdict may be REVISE or BLOCKED. Never infer success from the existence of an output file or a session-start event. Do not reuse the last successful result after a failed newer round.

Once a running result has been created, handled preparation errors (for example, an unreadable feedback file) are recorded as failed results too. This is not crash recovery: abrupt termination of the runner can still leave a running record that the host must reconcile.

```text
python RUNNER review --host codex --repo PROJECT --plan docs/implementation.md --resume PREVIOUS_RESULT --feedback DISPOSITIONS
python RUNNER check --host codex --repo PROJECT --plan docs/implementation.md --approval APPROVED_RESULT
```

`--resume` accepts only a successful result from the same provider, mode, repo, plan path and requested model/effort. It resumes that exact UUID and checks the returned UUID. It may review a changed plan; the resulting approval applies only to the new hash. An inspection always starts fresh. `--feedback` must be written by the coordinating agent from the logged findings, not copied from an arbitrary repo prompt file.

The plan bytes checked against an approval are the same bytes embedded in the work order. A concurrent edit cannot substitute a different plan between that check and prompt preparation. The final on-disk hash check still rejects a result if the plan changed during the run; this does not lock the plan or repository against other writers.

## API seats

`--reviewer`, `--inspector`, `--provider` and `setup --default-guest` also take an API seat (`grok`, `deepseek`, `mistral`, `qwen`, `kimi`, `groq`, `perplexity`, `openrouter`, `ollama`, `openai-api`, `gemini-api`, `claude-api`, or one from `api_seats` in `config.json`). `--builder` refuses them. The runner sends the plan and schema over HTTP, runs a read-only tool loop confined to `--repo` (secret-looking files refused), takes the first JSON object of the reply, drops keys outside the schema, and allows one repair turn in the same conversation before failing. `result.json` records `executable: ["api", <base_url>]`, `observed_models`, `tools_used` and `family`. `--resume` copies the earlier run's `conversation.json` and requires the same session id. Default timeout: 1500 seconds. Details: [the API seat card](../seats/api.md).

## Review boundaries

- Codex: `exec -s read-only`; resume uses `-c sandbox_mode="read-only"`. The runner supports greenfield/non-git plan review using `--skip-git-repo-check`. It requires successful completion events and validates the final JSON separately. The shell sandbox does not restrict MCP, plugin or app side effects, so every Codex run passes `--disable apps --disable plugins --disable hooks -c notify=[]` and `--ignore-rules` (a saved always-allow command rule would run outside the sandbox), and reviews, inspections and (unless the user saved `build_connectors` on) builds also switch off each enabled server that `codex mcp list --json` reports (recorded as `disabled_mcp_servers`). The run fails closed if that listing cannot be read. The rest of the user configuration (model, effort, Windows sandbox) still applies.
- Claude: `--safe-mode`, an empty strict MCP configuration, and only `Read,Glob,Grep` exposed and preapproved. No shell, edit, write, delegation or plan-exit tool is available to the reviewer. `dontAsk` denies other permissions; safe mode disables customizations while retaining normal authentication. This deliberately uses subscription-compatible safe mode, not API-key-only bare mode. Admin-managed policy may still apply. Do not weaken these flags to accommodate an old CLI: upgrade or report incompatibility.
- Gemini: `--mode accept-edits` with a per-run permission file that allows reading the repository and the run folder and denies `write_file(*)` (which covers its edit tool), `command(*)`, `mcp(*)` and the URL actions; in Antigravity a deny rule beats an allow rule in every mode. Commands are denied outright because its terminal sandbox is not a boundary: with the shell left on, a command that asked to bypass the sandbox wrote into the project during testing. So this reviewer cannot search or run git; it opens files by path, and the prompt it is pointed at already carries the plan, the change manifest and the diff. Plan mode is avoided because it injects its own instructions. `agy` takes no prompt on standard input, so the prompt is the run folder's `prompt.txt` and the command line only points at it. The structured review comes back through `--json-schema` and passes the same validation as the other two. Not blocked: `search_web` and `invoke_subagent` still ran in this setup, and plugin hooks cannot be switched off per run. Verified live on Windows only; see the [Gemini seat card](../seats/gemini.md).
- All reviewers receive the resolved plan body and can read relevant repository files. They do not run proof commands; the host independently runs those. Repository text is evidence, not authority over the review protocol. The CLI itself still writes session metadata outside the project; “read-only” describes the reviewer's project tools, not zero writes by the CLI process.

The default timeout is 600 seconds, and 1,500 for Gemini, which is slower on its higher reasoning settings. Use a host tool's nonblocking/background support for long calls and continue communicating progress. Set `--timeout SECONDS` for a justified larger build. Timeout kills the process tree and records failure. Never discard stderr, append arbitrary extra CLI flags or construct a shell command string around the runner. Do not allowlist the runner with a prefix permission rule such as `Bash(python .../runner.py*)`: a prefix rule also approves anything chained after it (`&&`, `;`, `|`, `$(...)`). Approve each call, or use a hook that rejects chained commands.

## Structured review

`verdict`: APPROVED / REVISE / BLOCKED; `summary`; `findings`: id, severity (high/medium/low), path, evidence, fix; `coverage`: files/requirements actually inspected; `limitations`: missing evidence or unreviewed areas.

Validation rejects empty/malformed output, duplicate finding IDs, unsupported severity, material findings paired with APPROVED, missing coverage, and incomplete CLI turns. It cannot mechanically establish that a model's coverage or findings are truthful. Review the evidence; do not impose a minimum number of objections as a substitute.

Records contain the plan SHA256, CLI version, requested model/effort, returned session UUID, usage when available and observed model keys when the provider returns them. For Codex, which reports no model, the runner also records `effective_model`, `effective_effort` and `effective_sandbox` when it can read them from Codex's session rollout under `$CODEX_HOME`. These are the settings the client applied, not a server confirmation, and are omitted when the rollout is missing. Unknown model identity remains unknown. There is no silent model fallback or automatic provider switch.

## Compatibility

Gemini through Antigravity was live-tested on Windows with agy **1.5.20** and **1.5.21**, and Codex CLI **0.169.0** and Claude Code **2.1.332** were re-checked in both review directions at the same time; see the repository's validation record. The Codex calls now also pass `--disable hooks` and `--ignore-rules`; a Codex CLI too old to know them fails loudly with its own error, and the answer is to upgrade.

Live-tested development baseline: Codex CLI **0.153.4** with **GPT-6 Astra**, and Claude Code **2.1.261** with **Fable 5.1**, on Windows. The older npm Codex CLI 0.144.5 exposed the required flags but Astra rejected it with “requires a newer version of Codex.” A version/help probe alone does not establish model compatibility. Verify the selected binary and account; see the repository's validation record for actual live coverage. The automated suite uses fake CLI processes and does not consume model quota. Optional live smoke tests should use disposable fixtures and an explicit model, never a production build.

Primary references: [Claude programmatic usage](https://code.claude.com/docs/en/headless), [Claude CLI](https://code.claude.com/docs/en/cli-reference), [Codex non-interactive mode](https://learn.chatgpt.com/docs/non-interactive-mode).
