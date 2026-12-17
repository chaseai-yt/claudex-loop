# Seat card: API seats (Grok, DeepSeek, Mistral, Qwen, Kimi, Llama, Perplexity, OpenRouter, Ollama, ...)

An API seat is a model reached over an OpenAI-compatible `chat/completions` endpoint instead of an agent CLI. It brings more model families to the table than the three CLIs do. Runner: [`scripts/api_seat.py`](../scripts/api_seat.py), called by `ask.py` and `runner.py`.

## What it can and cannot do

| | API seat |
|---|---|
| **Read** | Only through three tools the runner provides: `list_dir`, `read_file`, `search`. Every path is resolved and must stay inside `--cwd` and any `--read` folder. |
| **Secrets** | Files that commonly hold secrets (`.env*`, `*.pem`, `*.key`, `id_rsa*`, `.netrc`, `.npmrc`, `credentials*`, `secrets.*`, `*.tfstate`, `.ssh/`, `.aws/`, ...) are refused, because anything a tool returns is sent to the provider. |
| **Write, shell, web, connectors** | None. There is no such tool. `--write`, `--allow` and `--image` are refused. |
| **Levels** | Ask, Back and forth, Loop plan review (`runner.py review`), Loop final inspection (`runner.py inspect`). Never Hand-off or Loop build. |
| **Continuation** | The whole conversation is saved as `conversation.json` in the run folder; a follow-up round resends it. `session_id` is a UUID Council makes. |

Everything in the brief, plus every file the model reads, goes to that provider under that provider's data terms. Say which provider when you start a round that reads private code.

| Safeguard | What it does |
|---|---|
| **Opt-in** | A key in the environment is not consent. `--check` tests an API seat only once it is in `seats`, has an `api_seats` entry, is a saved default guest, or is named in `--only`; it is picked automatically only once it is chosen that way **and** passed `--check`. Naming it in a request always works. |
| **No-read approvals** | `runner.py review` and `inspect` refuse an API seat's `APPROVED` when it opened no file. Evidence from a repair turn is merged with the first turn's. |
| **Diffs** | For an API inspector, diffs of secret-looking files are withheld (and listed as withheld), and the diff is capped at 150,000 characters with a note to read the rest. |
| **Redirects** | Refused: the brief, file text and key are never replayed to another URL. |
| **Masking** | `.git/` and secret-looking files are refused; in everything sent (brief, attachments, diff, tool output) PEM keys, `AKIA…`, `sk-…`, `xai-…`, `ghp_…`, `github_pat_…`, `xox?-…`, `AIza…`, `glpat-…`, `npm_…`, URL credentials and the values of every preset key variable become `[REDACTED]`. `redactions` counts them. |
| **Budget** | At most 40 tool calls and 400,000 characters of tool output a round (`tool_budget` per seat). When either runs out, the model is told to answer and can no longer call tools; `warning` says so. Earlier rounds' file contents are stubbed on a follow-up, so its cost stays flat. |
| **Transport retries** | HTTP 408, 409, 429, 5xx and dropped connections are retried up to twice inside the round's time limit, honoring `Retry-After`. `retries` counts them. A task is never retried on another seat. |
| **Rollback** | A failed round is saved as `conversation-failed-<time>.json` and the conversation is put back as it was, so a follow-up never builds on half a turn. |
| **Evidence** | Results carry `tools_used` and `files_read`. Empty means the model read nothing: treat its code claims as unverified. |

## Seats

| Seat | Provider | Key variable | Default model | Notes |
|---|---|---|---|---|
| `grok` (alias `xai`) | xAI | `XAI_API_KEY` | `grok-4.7` | |
| `deepseek` | DeepSeek | `DEEPSEEK_API_KEY` | `deepseek-chat` | |
| `mistral` | Mistral | `MISTRAL_API_KEY` | `mistral-large-latest` | |
| `qwen` | Alibaba DashScope (intl) | `DASHSCOPE_API_KEY` | `qwen-max` | |
| `kimi` (alias `moonshot`) | Moonshot | `MOONSHOT_API_KEY` | `kimi-latest` | |
| `groq` (alias `llama`) | Groq | `GROQ_API_KEY` | `llama-3.3-70b-versatile` | Family read from the model id (Groq also serves gpt-oss, Qwen, Kimi) |
| `perplexity` | Perplexity | `PERPLEXITY_API_KEY` | `sonar-pro` | No tools: pass files with `--attach`. Searches the web on its own: brief text may end up in queries |
| `openrouter` | OpenRouter | `OPENROUTER_API_KEY` | none: set one | Any family; family read from the model id |
| `ollama` | local Ollama | none | none: set one | Listed only once configured |
| `openai-api` | OpenAI | `OPENAI_API_KEY` | `gpt-5` | Codex family |
| `gemini-api` | Google | `GEMINI_API_KEY` | `gemini-2.5-pro` | Gemini family |
| `claude-api` | Anthropic | `ANTHROPIC_API_KEY` | `claude-sonnet-4-5` | Claude family; Anthropic's OpenAI-SDK compatibility layer, not live-tested here |

Default models drift. Check what an endpoint serves with `python SCRIPTS/api_seat.py models <seat>` and pin one in the config. A seat is offered only when its key variable is set (a local seat: once configured). The key stays in the environment; Council never writes it anywhere.

## Configuration

`~/.council/config.json`, key `api_seats`. Override any preset field, or add a seat:

```json
{
  "api_seats": {
    "grok":   {"model": "grok-4.7"},
    "ollama": {"model": "qwen3-coder:30b"},
    "llama":  {"label": "Llama (Together)", "base_url": "https://api.together.xyz/v1",
               "key_env": "TOGETHER_API_KEY", "model": "meta-llama/Llama-3.3-70B-Instruct-Turbo",
               "family": "llama"}
  }
}
```

Fields: `base_url`, `key_env`, `model`, `family`, `router` (true: read the family from the model id first), `label`, `aliases`, `tools` (false for endpoints without function calling), `web` (true when the provider searches the web itself), `tool_budget` (characters of tool output per round), `effort` (sent as `reasoning_effort`), `max_tokens`, `headers` (extra non-secret headers). A custom seat may not take a CLI seat's name.

## Commands

```
python SCRIPTS/api_seat.py list                                   # every API seat, key present or not
python SCRIPTS/api_seat.py models grok                            # models the endpoint offers
python SCRIPTS/ask.py --check --host <host> --only grok,deepseek  # live test, keeps other results
python SCRIPTS/ask.py grok --brief <file> --cwd <project> --host <host>
python SCRIPTS/runner.py review --host <host> --reviewer grok --repo <repo> --plan PLAN.md
python SCRIPTS/runner.py setup --host <host> --default-guest grok
```

## Briefing an API seat

- It knows only the brief and what it reads. Name the files to start from, as paths inside `--cwd`.
- It has no shell and no git: paste any diff, log or command output it needs.
- For `perplexity`, or any endpoint where `warning` says tools were not accepted, attach the files: `--attach <file>` (repeatable, inside the readable folders).
- `same_family` is true when the seat's family is the host's (for example `claude-api` with host `claude`, or an OpenRouter `anthropic/...` model). Disclose it as for any same-family guest.

## Structured reviews

For `runner.py review` and `inspect`, the schema is sent with the prompt and the first JSON object in the reply is taken. Keys outside the schema are dropped; verdict and severity are normalized to the schema's case. If the reply still fails validation, one repair turn goes to the same conversation; a second failure fails the round. It is never turned into an approval.

## Verified

Checked with the test suite against a local fake endpoint (`tests/test_api_seat.py`): the tool loop, confinement to the readable roots, refusal of secret-looking files and `.git/`, masking, folder globs, paging, the budget's forced final answer, 429 retries, rollback, stubbing on follow-ups, router families, opt-in gating, continuation, the no-tools fallback, the refusal of write rounds and builds, and a structured review with one repair turn. Live: `grok` (`grok-4.7`) listed its models and completed full read-only reviews of this repository; the other presets are not yet live-tested. Live provider behavior (model names, tool support) varies by provider and changes; run `--check` after adding a key.
