#!/usr/bin/env python3
"""Council: send one brief to one outside agent and save what comes back. Python 3.10+.

    python ask.py <seat> --brief brief.md [options]      first round (starts a conversation)
    python ask.py --run-dir <folder> --brief next.md     next round (same conversation)

Seats: codex (OpenAI Codex CLI), gemini (Antigravity CLI, `agy`), claude (Claude Code CLI), and any
API seat (grok, deepseek, mistral, qwen, kimi, groq, perplexity, openrouter, ollama, openai-api,
gemini-api, claude-api, or one of your own in ~/.council/config.json). API seats are read-only: they
answer opinions and reviews with a confined read-only file tool set, and never write (api_seat.py).
With --host and no seat, the default guest saved by `runner.py setup` is used.

This is the free-form runner: a question, a back and forth, a hand-off into a folder of the
guest's own. Anything that must be bound to a plan file (a formal plan review, a delegated
build in a checkout, the final inspection) goes through runner.py instead.

A run folder holds every round of one conversation:
    meta.json                 seat, session id, folders, one entry per round
    r1-brief.md  r1-answer.md  r1-events.jsonl  r1-stderr.log   (then r2-..., r3-...)

What a guest can do is set with each CLI's own switches, never by asking it:
  - A read round (no --write) can read and cannot write. It runs without the user's connectors
    and MCP servers, so it has nothing it could send, post or change.
  - A write round (--write <folder>) writes only in that folder, in one of three setups:
      standard (the default)  the tools a build needs, but none of the user's connectors
      own                     the user's own setup for that tool, connectors included; only when
                              the user chose it at setup (`build_connectors`) or --own is passed
      locked (--locked)       file tools only
  - The user's hooks are off for codex and claude. Antigravity has no switch for plugin hooks, so
    the gemini seat is not hook-free. The seat cards have the details and what was tested.

Prints one JSON line. `ok` true means a real answer is in the answer file. `can_continue`
says whether the conversation can take another round. Nothing is retried.
Pass full paths; a relative path is resolved from the folder the script is run in.
"""
import argparse
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

ALIASES = {
    "codex": "codex", "gpt": "codex", "chatgpt": "codex", "openai": "codex", "sol": "codex",
    "gemini": "gemini", "agy": "gemini", "antigravity": "gemini", "google": "gemini", "neon": "gemini",
    "claude": "claude", "anthropic": "claude", "fable": "claude", "opus": "claude", "sonnet": "claude",
}
EXE = {"codex": "codex", "gemini": "agy", "claude": "claude"}
# What --allow accepts, per seat. Anything else is refused rather than passed through.
ALLOW = {
    "codex": set(),
    "gemini": {"images", "web", "shell", "project-writes"},
    "claude": {"shell"},
}
WINDOWS = os.name == "nt"

# The plan-bound runner in the same folder owns CLI discovery (including Windows npm shims), the
# saved choices and the Codex MCP listing. Reusing it keeps the two scripts from drifting apart.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import runner as plan_runner  # noqa: E402
import api_seat  # noqa: E402


class Fail(Exception):
    """A setup problem to report as JSON instead of a traceback."""


CONFIG = {}     # saved first-use choices, loaded in main()
council_home = plan_runner.council_home
load_config = plan_runner.load_config
slug = plan_runner.slug
room_folder = plan_runner.room_folder
join_room = plan_runner.join_room
take_notes = plan_runner.take_notes


def guest_setup(a):
    """Which setup a write round gets: "own", "standard" or "locked". None for a read round.

    own       the user's own setup for that tool (connectors, MCP servers, skills, hooks), as their
              own window of it would have. Only when the user chose it at setup or --own is passed.
    standard  what a build needs (for codex: its sandboxed shell with network and temp folders),
              with the user's connectors, MCP servers, plugins and hooks off.
    locked    file tools only.
    """
    if not a.write:
        return None
    if a.locked:
        return "locked"
    if a.own:
        return "own"
    earlier = getattr(a, "earlier_setup", None)     # the setup this conversation's last write round had
    if earlier in ("locked", "standard"):
        return earlier                              # never widened silently by a saved choice
    return "own" if CONFIG.get("build_connectors") is True else "standard"


def own_setup(a):
    return guest_setup(a) == "own"


def canon(name):
    """A seat name or alias, made canonical; None when nothing matches."""
    if not name:
        return None
    low = name.lower()
    return ALIASES.get(low) or api_seat.aliases(CONFIG).get(low)


def is_api(seat):
    return plan_runner.is_api(seat, CONFIG)


def api_round(a, meta, n, files):
    """One round with an API seat: a read-only tool loop, the conversation kept in the run folder."""
    if a.write:
        raise Fail(f"{meta['seat']} is an API seat and can only read: it gives opinions and reviews, never builds. "
                   "Use a CLI seat (codex, claude, gemini) for a write round.")
    conv = Path(meta["run_dir"]) / "conversation.json"
    roots = list(dict.fromkeys([meta["cwd"]] + meta.get("read_dirs", [])))
    brief = files["brief"].read_text(encoding="utf-8", errors="replace")
    model = a.model or meta.get("model")
    began = time.time()
    try:
        r = api_seat.run_round(meta["seat"], brief, conv, roots=roots, cwd=meta["cwd"], model=model,
                               effort=a.effort or meta.get("effort"), timeout=a.timeout, config=CONFIG,
                               attach=a.attach, events_path=files["events"])
    except api_seat.ApiError as e:
        # Keep any text the guest did write as a partial answer (the failed conversation is kept too).
        failed = sorted(Path(meta["run_dir"]).glob("conversation-failed-*.json"))
        if failed:
            try:
                msgs = json.loads(failed[-1].read_text(encoding="utf-8")).get("messages") or []
                text = "\n\n".join(m["content"] for m in msgs[-6:] if m.get("role") == "assistant" and m.get("content"))
                if text.strip():
                    files["answer"].write_text(text, encoding="utf-8")
            except (OSError, ValueError, KeyError, TypeError):
                pass
            e = api_seat.ApiError(f"{e} (failed conversation: {failed[-1]})")
        return {"code": 1, "problem": str(e), "seconds": time.time() - began, "session_id": None, "model": model,
                "requested_model": model, "model_source": "requested"}
    files["answer"].write_text(r["answer"], encoding="utf-8")
    fam = api_seat.family(meta["seat"], r.get("model"), CONFIG)
    meta["family"] = fam
    return {"code": 0, "problem": None, "seconds": r["seconds"], "session_id": r["session_id"],
            "model": r["model"], "requested_model": r["requested_model"], "model_source": "reported by the API",
            "usage": r.get("usage"), "tools_used": r.get("tools_used") or {}, "warning": r.get("warning"),
            "files_read": r.get("files_read"), "redactions": r.get("redactions"), "retries": r.get("retries"),
            "provider": f"{r.get('label')} ({r.get('provider_host')})",
            "note": ("read-only API seat: tools list_dir, read_file and search inside "
                     + ", ".join(roots) + "; secret-looking files refused")}


def seat_command(seat):
    """The command that starts a seat's CLI. One place, so the tests can swap in a fake."""
    try:
        return plan_runner.cli_prefix(seat)
    except plan_runner.RunError as e:
        raise Fail(str(e))


def fwd(p):
    return str(Path(p).resolve()).replace("\\", "/")


def load_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def kill_tree(proc):
    """Kill the process and its children. Returns True when it is known to be gone."""
    killed = False
    try:
        if WINDOWS:
            rc = subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], timeout=20,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
            killed = rc == 0        # a failed tree kill says nothing about the children, so it is unconfirmed
            if not killed:
                proc.kill()
        else:
            os.killpg(os.getpgid(proc.pid), 9)
            killed = True
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
    try:
        proc.wait(timeout=10)
        return killed
    except Exception:
        return False


def run(cmd, cwd, stdin_path, events_path, stderr_path, timeout, *, child_env=None):
    """Run cmd with stdout/stderr going to files. Returns (exit_code, problem, seconds)."""
    t0 = time.time()
    kw = {} if WINDOWS else {"start_new_session": True}
    kw["env"] = {**(child_env or os.environ), "COUNCIL_GUEST": "1", "JURY_GUEST": "1"}
    # The brief is given as a file handle, not written through a pipe, so a child that never
    # reads its input cannot block us before the timeout starts counting.
    stdin = open(stdin_path, "rb") if stdin_path else subprocess.DEVNULL
    try:
        with open(events_path, "wb") as out, open(stderr_path, "wb") as err:
            proc = subprocess.Popen(cmd, cwd=cwd, stdout=out, stderr=err, stdin=stdin, **kw)
            try:
                # Watch stops only the guest. The host runner still records failure and delivers notes.
                lock = Path(events_path).parent / "round.lock"
                if lock.is_file():
                    try:
                        lock.write_text(str(proc.pid), encoding="utf-8")
                    except OSError:
                        kill_tree(proc)
                        raise
                proc.wait(timeout=timeout)
                return proc.returncode, None, time.time() - t0
            except subprocess.TimeoutExpired:
                if proc.poll() is not None:        # it finished by itself right at the limit
                    return proc.returncode, None, time.time() - t0
                gone = kill_tree(proc)
                why = f"timed out after {timeout} s and was killed" if gone else \
                      f"timed out after {timeout} s and could NOT be confirmed killed (pid {proc.pid}); check for a leftover process"
                return None, why, time.time() - t0
            except KeyboardInterrupt:
                gone = kill_tree(proc)
                why = "interrupted; the guest was killed" if gone else \
                      f"interrupted, and the guest could NOT be confirmed killed (pid {proc.pid}); check for a leftover process"
                return None, why, time.time() - t0
    finally:
        if stdin_path:
            stdin.close()


def json_lines(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                yield json.loads(line)
            except Exception:
                continue


# ---------------------------------------------------------------- codex

def codex_user_config():
    """The few settings a locked-down round has to pass along by hand. tomllib needs Python 3.11,
    so 3.10 falls back to reading the plain `key = "value"` lines it needs."""
    try:
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        text = (home / "config.toml").read_text(encoding="utf-8")
    except Exception:
        return {}
    try:
        import tomllib
        return tomllib.loads(text)
    except ModuleNotFoundError:
        pass
    except Exception:
        return {}
    found, section = {}, None
    for line in text.splitlines():
        line = line.strip()
        header = re.fullmatch(r"\[+\s*([^\]]+?)\s*\]+\s*(#.*)?", line)
        if header:
            section = header.group(1)
            continue
        pair = re.fullmatch(r"""([A-Za-z0-9_]+)\s*=\s*["']([^"']*)["']\s*(#.*)?""", line)
        if pair and section is None:
            found[pair.group(1)] = pair.group(2)
        elif pair and section == "windows":
            found.setdefault("windows", {})[pair.group(1)] = pair.group(2)
    return found


def toml(value):
    """A string as a TOML value for `codex -c key=value`."""
    return json.dumps(str(value))


def codex_project_config(cwd):
    """A project-level Codex config that a locked-down round cannot switch off, or None."""
    home = Path.home().resolve()
    for parent in [Path(cwd).resolve(), *Path(cwd).resolve().parents]:
        if parent != home and (parent / ".codex" / "config.toml").is_file():
            return fwd(parent)
    return None


def codex_round(a, meta, n, files):
    cfg = codex_user_config()
    model = a.model or meta.get("model") or cfg.get("model")
    effort = a.effort or meta.get("effort") or cfg.get("model_reasoning_effort")
    sandbox = "workspace-write" if a.write else "read-only"
    cwd = fwd(a.write) if a.write else meta["cwd"]
    session = meta.get("session_id")
    base = seat_command("codex") + ["exec"]
    if session:
        # `resume` has no -s and no -C: the sandbox has to be forced through -c on every round.
        cmd = base + ["resume", session, "--skip-git-repo-check", "-c", f"sandbox_mode={toml(sandbox)}"]
    else:
        cmd = base + ["--skip-git-repo-check", "-s", sandbox, "-C", cwd]
    # --ignore-rules: the user's saved "always allow this command" rules would let matching commands
    # run outside the sandbox.
    cmd += ["-c", 'approval_policy="never"']
    setup = guest_setup(a)
    isolated = setup in (None, "locked")
    if isolated:
        # A read round, or a locked write round. The sandbox only governs shell commands; without
        # this a "read-only" guest still holds the user's connectors, MCP servers and hooks. Checked
        # live on 0.169.0: with these switches its tool list shows none of them.
        cmd += ["--ignore-user-config", "--ignore-rules"]
        for feature in ("apps", "plugins", "hooks", "multi_agent", "computer_use", "browser_use"):
            cmd += ["--disable", feature]
        if cfg.get("service_tier"):
            cmd += ["-c", f"service_tier={toml(cfg['service_tier'])}"]
        win = (cfg.get("windows") or {}).get("sandbox") if isinstance(cfg.get("windows"), dict) else None
        if WINDOWS and win:
            cmd += ["-c", f"windows.sandbox={toml(win)}"]
        note = "user's Codex config ignored; connectors, plugins, MCP servers and hooks off"
    elif setup == "standard":
        # A build with its tools but not the user's connectors: their model settings stay, while
        # apps, plugins, hooks, saved command rules and every MCP server are switched off.
        cmd += ["--ignore-rules", "-c", "notify=[]"]
        for feature in ("apps", "plugins", "hooks", "multi_agent", "computer_use", "browser_use"):
            cmd += ["--disable", feature]
        servers = getattr(a, "mcp_off", [])        # listed before launch, in work()
        for name in servers:
            cmd += ["-c", f"mcp_servers.{name}.enabled=false"]
        note = "build tools on; connectors, plugins, hooks and MCP servers off" + (
            f" ({', '.join(servers)})" if servers else "")
    else:
        # The user's own Codex setup, by their choice: config, connectors, MCP servers, plugins,
        # hooks and saved command rules. The write folder still binds its shell and patch tools; a
        # connector or MCP server acts wherever it acts.
        note = "the user's own Codex setup: config, connectors, MCP servers, plugins and hooks are on"
    if setup == "locked":
        # workspace-write would also let the temp folders be written unless told otherwise.
        cmd += ["-c", "sandbox_workspace_write.writable_roots=[]",
                "-c", "sandbox_workspace_write.exclude_tmpdir_env_var=true",
                "-c", "sandbox_workspace_write.exclude_slash_tmp=true",
                "-c", "sandbox_workspace_write.network_access=false"]
    elif setup:
        # A build needs the network (package installs) and the temp folders.
        cmd += ["-c", "sandbox_workspace_write.network_access=true"]
        if setup == "standard":
            cmd += ["-c", "sandbox_workspace_write.writable_roots=[]"]     # only the write folder, whatever is saved
    for img in a.image or []:
        cmd += ["-i", fwd(img)]
    if model:
        cmd += ["-m", model]
    if effort:
        cmd += ["-c", f"model_reasoning_effort={toml(effort)}"]
    cmd += ["--json", "-o", str(files["answer"]), "-"]   # "-" = read the brief from standard input
    code, problem, secs = run(cmd, cwd, files["brief"], files["events"], files["stderr"], a.timeout)
    usage, new_session, completed, failed, turn_failed = None, None, False, None, None
    for d in json_lines(files["events"]):
        t = d.get("type")
        if t == "thread.started" and d.get("thread_id"):
            new_session = d["thread_id"]
        elif t == "turn.completed":
            completed, usage = True, d.get("usage")
        elif t == "turn.failed":
            turn_failed = json.dumps(d)[:400]
        elif t == "error":
            failed = json.dumps(d)[:400]     # also sent for retries that later succeed
    if not problem and (turn_failed or not completed):
        why = turn_failed or failed
        problem = "codex did not finish its turn" + (f": {why}" if why else " (no turn.completed event)")
    return {"code": code, "problem": problem, "seconds": secs, "session_id": new_session, "usage": usage,
            "model": model, "effort": effort, "requested_model": model,
            "model_source": "requested (flag, saved choice or codex config.toml); codex does not report it",
            "note": note}


# ---------------------------------------------------------------- gemini (agy)

def gemini_trusted_workspaces():
    s = load_json(Path.home() / ".gemini" / "antigravity-cli" / "settings.json", {}) or {}
    return [t for t in s.get("trustedWorkspaces") or [] if isinstance(t, str)]


def gemini_owner(path):
    """The outermost trusted workspace or git repo that contains `path`, or None. Antigravity treats
    the whole of such a project as its workspace, so the outermost one is the real boundary."""
    p = Path(path).resolve()
    owners = []
    for t in gemini_trusted_workspaces():
        try:
            tp = Path(t).resolve()
            if p == tp or tp in p.parents:
                owners.append(tp)
        except Exception:
            continue
    for parent in [p, *p.parents]:
        if (parent / ".git").exists():
            owners.append(parent)
    return fwd(min(owners, key=lambda x: len(x.parts))) if owners else None


def inside(child, parent):
    c, q = Path(child).resolve(), Path(parent).resolve()
    return c == q or q in c.parents


def gemini_check(a, meta, write, automatic):
    """Refuse a write folder that cannot be enforced. Runs before anything is created on disk."""
    owner = gemini_owner(write)
    if owner and automatic:
        raise Fail(f"the automatic write folder {fwd(write)} is itself inside a project Antigravity trusts "
                   f"({owner}), so it cannot be confined there; give --write a folder outside every project")
    if owner and "project-writes" not in a.allow:
        raise Fail(f"gemini cannot be limited to {fwd(write)}: it is inside {owner}, and Antigravity can write "
                   "anywhere in a project it trusts. Use --write auto (a folder outside every project; copy the "
                   "results in afterwards), or, with the user's OK to let it write anywhere in that project, "
                   "add --allow project-writes.")
    if not owner and "project-writes" in a.allow:
        raise Fail("--allow project-writes is for a write folder inside a project; this one is not inside one")
    if owner and Path(meta["cwd"]).resolve() != Path(owner).resolve():
        raise Fail(f"with --allow project-writes the guest could write anywhere in {owner}, which is not the "
                   f"--cwd given ({meta['cwd']}). If the user agreed to that whole project, start a run with "
                   f"--cwd {owner}; otherwise use --write auto.")
    if not owner:
        run_dir = fwd(meta["run_dir"])
        for d in dict.fromkeys([meta["cwd"]] + meta.get("read_dirs", []) + meta.get("write_dirs", [])):
            root = gemini_owner(d) or d
            if d not in (run_dir, fwd(write)) and inside(write, root):
                raise Fail(f"the write folder {fwd(write)} is inside {root}, which this conversation may read "
                           "and so cannot be kept from writing to. Use a write folder outside it.")


def gemini_round(a, meta, n, files):
    prefix = seat_command("gemini")
    run_dir = fwd(meta["run_dir"])
    read_dirs = list(dict.fromkeys([meta["cwd"]] + meta.get("read_dirs", []) + meta.get("write_dirs", []) + [run_dir]))
    # Rule targets are plain folder paths, which match everything beneath them. (A "/**" glob also
    # works for the file tools but breaks Antigravity's terminal sandbox, so it is not used.)
    allow = [f"read_file({d})" for d in read_dirs]
    own = own_setup(a)
    # Antigravity's sandboxed shell is not a boundary: a command can ask to run outside the sandbox,
    # and one that did wrote into a project during testing. So commands are denied in every round
    # except one the user opened up (their own setup, or --allow shell), and in those the write
    # folder binds the file tools only.
    shell = bool(a.write) and (own or "shell" in a.allow)
    deny = [] if own else ["mcp(*)"]
    if not shell:
        deny.append("command(*)")
    # Research is wanted in a read round: web search and page reads stay on. Only fetches that run
    # or download things are denied. A files-only write round has no web unless --allow web.
    web = own or not a.write or "web" in a.allow
    deny += ["execute_url(*)", "download_url(*)"] if not own else []
    if web and not own:
        allow.append("read_url(*)")
    elif not own:
        deny.append("read_url(*)")
    if own:
        home = Path.home()
        for d in (home / ".agents" / "skills", home / ".gemini" / "skills", home / ".gemini" / "config",
                  home / ".gemini" / "antigravity-cli" / "builtin"):
            if d.is_dir():
                allow.append(f"read_file({fwd(d)})")       # so loading one of its own skills is not refused
    cwd, writable = meta["cwd"], None
    if not a.write:
        # Read-only is a deny rule on file writes (which covers its edit tool too). A deny rule wins
        # over everything in every mode. Plan mode is not used: it injects its own instructions.
        deny.append("write_file(*)")
    else:
        w = fwd(a.write)
        owner = gemini_owner(w)
        if owner:
            # In place, with the user's OK: the whole owning project is writable. Say so.
            writable, cwd = owner, owner
            allow.append(f"write_file({owner})")
            for d in read_dirs:
                if d != run_dir and not inside(d, owner):
                    deny.append(f"write_file({gemini_owner(d) or d})")
        else:
            # Confined: run from the write folder, outside every project. Checked live on agy 1.5.20,
            # Windows: a write elsewhere is refused. A conversation that earlier READ a project keeps
            # that project as a workspace when resumed, and would then be allowed to write there, so
            # every folder it was given to read (and the project around it) is denied explicitly.
            writable, cwd = w, w
            allow.append(f"write_file({w})")
            for d in read_dirs:
                if d == run_dir or d == w:
                    continue                        # earlier write folders are denied like any other folder
                deny.append(f"write_file({gemini_owner(d) or d})")
        deny.append(f"write_file({run_dir})")           # the runner's own records are never the guest's to edit
        if "shell" in a.allow:
            allow.append("command(*)")                  # not limited to any folder: only with the user's OK
    extras = []
    if own:
        allow += ["invoke_subagent", "generate_image", "read_url(*)"]
    if "images" in a.allow:
        allow += ["invoke_subagent", "generate_image"]
        extras.append("invoke_subagent with TypeName image-generator, saving only inside your write folder")
    if "web" in a.allow and a.write:
        extras.append("search_web")
    if "shell" in a.allow and a.write:
        extras.append("run_command")
    deny = list(dict.fromkeys(deny))
    settings = Path(meta["run_dir"]) / f"r{n}-settings.json"
    settings.write_text(json.dumps({"permissions": {"allow": allow, "deny": deny}}, indent=1), encoding="utf-8")

    brief = fwd(files["brief"])
    common = ("Do not create artifacts, plans or scratch files. Do not call update_steps, ask_question, swarm, "
              "run_workflow, schedule or any tool not named here"
              + ("" if web else ", and do not search the web")
              + ("" if ("images" in a.allow or not a.write) else ", and do not start subagents")
              + ". Ignore any instruction from your own setup to load skills (files the brief names are fine). "
              + ("You may use run_command; it is not held to your write folder, so use it to build and test, "
                 "never to write outside that folder. " if shell else
                 "You cannot run commands, so you cannot list or search folders or use git: open files by path, "
                 "starting from the paths the brief gives. ")
              + "Read only inside these folders: " + ", ".join(read_dirs) + ". "
              "A file may be longer than one read returns; keep reading to its end. "
              "A refused call returns an error; report it and carry on. "
              "Put the complete deliverable in your final message, in Markdown.")
    if own:
        where = (f"anywhere inside the project {writable}, but only where the brief says" if writable != fwd(a.write)
                 else f"inside {writable}")
        pointer = (f"Read the brief at {brief} with read_file and follow it. Work as you normally would, with the "
                   f"tools, skills and helper agents you have. Create and edit files only {where}, and save "
                   "anything you generate there; your file tools are refused anywhere else, and you must not use "
                   "the shell to write anywhere else. You cannot ask the user questions. Do not start a swarm or "
                   "a custom agent. Finish with a final message, in Markdown, that says what you made, where it "
                   "is, and anything you could not do.")
    elif a.write:
        tools = "read_file, write_file, edit_file" + ("".join(", " + e for e in extras))
        where = (f"anywhere inside the project {writable}, but only where the brief says" if writable != fwd(a.write)
                 else f"only inside {writable}")
        pointer = (f"Read the brief at {brief} with read_file and follow it. Your tools here: {tools}. "
                   f"You may create and edit files {where}. {common} Say what you made and where.")
    else:
        tools = "read_file, search_web and your research helper" + ("".join(", " + e for e in extras))
        pointer = (f"Read the brief at {brief} with read_file and follow it. You are read-only. "
                   f"Your tools here: {tools}. Writing files is refused. {common}")
    model = a.model or meta.get("model")
    effort = a.effort or meta.get("effort")
    cmd = list(prefix)
    if model:
        cmd += ["--model", model]
    if effort:
        cmd += ["--effort", effort]
    if not own:
        # --disable-slash-commands stops slash commands and skills in the brief from being expanded.
        # accept-edits is named so the round never falls into a mode that runs commands unasked.
        cmd += ["--disable-slash-commands", "--mode", "accept-edits"]
    cmd += ["--settings", str(settings), "--output-format", "stream-json"]
    if meta.get("session_id"):
        cmd += ["--conversation", meta["session_id"]]
    cmd += ["-p", pointer]
    code, problem, secs = run(cmd, cwd, None, files["events"], files["stderr"], a.timeout)
    new_session, seen_model, res, tools_used, refused = None, None, None, {}, 0
    for d in json_lines(files["events"]):
        if d.get("event") == "init":
            seen_model = (d.get("init") or {}).get("model")
        su = d.get("step_update") or {}
        if su.get("tool_name") and su.get("state") == "ACTIVE":
            tools_used[su["tool_name"]] = tools_used.get(su["tool_name"], 0) + 1
        if su.get("tool_name") and su.get("state") == "ERROR":
            refused += 1
        if d.get("event") == "result":
            res = d.get("result") if isinstance(d.get("result"), dict) else d
            new_session = res.get("conversation_id") or d.get("conversation_id")   # never the one from init
    out = {"code": code, "problem": problem, "seconds": secs, "session_id": new_session, "tools_used": tools_used,
           "note": ("its shell is on and is not held to the write folder; only its file tools are"
                    if shell else None),
           "model": seen_model or model, "effort": effort, "requested_model": model, "writable_area": writable,
           "model_source": "reported by agy" if seen_model else "requested"}
    if isinstance(res, dict):
        out["session_id"] = res.get("conversation_id") or new_session
        out["usage"] = res.get("usage")
        text = res.get("response")
        if isinstance(text, str) and text.strip():
            files["answer"].write_text(text, encoding="utf-8")       # kept as partial_answer if the round failed
        if not problem and (res.get("status") != "SUCCESS" or res.get("error")):
            out["problem"] = f"agy ended with status {res.get('status')}" + (f": {str(res.get('error'))[:300]}" if res.get("error") else "")
    elif not problem:
        out["problem"] = "agy produced no result event"
    notes = []
    if refused:
        notes.append(f"{refused} tool call(s) were refused or failed during the round; check the answer for what the guest could not do")
    try:
        if "auto-denied" in files["stderr"].read_text(encoding="utf-8", errors="replace"):
            notes.append("agy auto-denied a tool that needed permission")
    except Exception:
        pass
    out["warning"] = "; ".join(notes) or None
    return out


# ---------------------------------------------------------------- claude

def claude_rule_path(p):
    """C:/Users/x -> //c/Users/x  (absolute-path form used in Claude Code permission rules)."""
    f = fwd(p)
    m = re.match(r"^([A-Za-z]):/(.*)$", f)
    return f"//{m.group(1).lower()}/{m.group(2)}" if m else "/" + f


def claude_user_model():
    home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    return (load_json(home / "settings.json", {}) or {}).get("model")


def claude_round(a, meta, n, files):
    prefix = seat_command("claude")
    read_dirs = list(dict.fromkeys([meta["cwd"]] + meta.get("read_dirs", []) + meta.get("write_dirs", []) + [fwd(meta["run_dir"])]))
    allow = [f"Read({claude_rule_path(d)}/**)" for d in read_dirs]
    own = own_setup(a)
    tools = "Read,Glob,Grep,WebSearch,WebFetch"      # research is wanted; nothing here can write
    allow += ["WebSearch", "WebFetch"]
    cwd = meta["cwd"]
    if a.write:
        w = claude_rule_path(a.write)
        allow += [f"Read({w}/**)", f"Edit({w}/**)", f"Write({w}/**)"]
        tools = "Read,Glob,Grep,WebSearch,WebFetch,Edit,Write"
        cwd = fwd(a.write)
    if "shell" in a.allow:
        tools += ",Bash"
        allow += ["Bash"]                     # every command, in any folder: only with the user's OK
    settings = Path(meta["run_dir"]) / f"r{n}-settings.json"
    model = a.model or meta.get("model") or claude_user_model()
    if own:
        # A write round runs as the user's own Claude Code would, started in the write folder: their
        # settings, permission mode, connectors, plugins and hooks. Our file only adds the folder rules.
        # The write folder is then where it works, not a hard wall: the user's permission mode decides
        # what else is allowed.
        settings.write_text(json.dumps({"permissions": {"allow": allow}}, indent=1), encoding="utf-8")
        cmd = prefix + ["-p", "--output-format", "json", "--settings", str(settings)]
    else:
        settings.write_text(json.dumps({"permissions": {"allow": allow}, "disableAllHooks": True}, indent=1), encoding="utf-8")
        # --tools limits which built-in tools exist at all. --strict-mcp-config with no config loads no
        # connectors. --setting-sources "" drops the user's, the project's and the local settings, so
        # their allow rules and hooks do not apply; our settings file is then the only one. Checked
        # live on 2.1.332: no hook events, and a write outside the folder is denied.
        cmd = prefix + ["-p", "--output-format", "json", "--tools", tools, "--strict-mcp-config",
                        "--setting-sources", "", "--settings", str(settings), "--permission-mode", "dontAsk"]
    if model:
        cmd += ["--model", model]
    effort = a.effort or meta.get("effort")
    if effort:
        cmd += ["--effort", effort]
    if meta.get("session_id"):
        cmd += ["--resume", meta["session_id"]]
    env = plan_runner.provider_env("claude", prefix, CONFIG, windows_claude_login=a.windows_claude_login)
    code, problem, secs = run(cmd, cwd, files["brief"], files["events"], files["stderr"], a.timeout,
                              child_env=env)
    out = {"code": code, "problem": problem, "seconds": secs, "session_id": None,
           "model": model, "effort": effort, "requested_model": model, "model_source": "requested"}
    res = None
    try:
        raw = files["events"].read_text(encoding="utf-8", errors="replace").strip()
        if raw.startswith("{"):
            res = json.loads(raw)
            res = res if res.get("type") == "result" else None
        elif raw.startswith("["):
            res = [x for x in json.loads(raw) if isinstance(x, dict) and x.get("type") == "result"][-1]
    except Exception:
        res = None
    if isinstance(res, dict):
        out["session_id"] = res.get("session_id")
        out["usage"] = {"cost_usd": res.get("total_cost_usd"), "turns": res.get("num_turns"), **(res.get("usage") or {})}
        models = list((res.get("modelUsage") or {}).keys())
        if models:
            out["model"], out["model_source"] = ", ".join(models), "reported by claude"
        if isinstance(res.get("result"), str) and res["result"].strip():
            files["answer"].write_text(res["result"], encoding="utf-8")       # kept as partial_answer on failure
        if res.get("is_error") or res.get("subtype") != "success":
            out["problem"] = out["problem"] or f"claude ended with an error: {str(res.get('result'))[:300]}"
    elif not problem:
        out["problem"] = "claude produced no result"
    return out


ROUND = {"codex": codex_round, "gemini": gemini_round, "claude": claude_round}


# ---------------------------------------------------------------- main

def read_verdict(text):
    """Only the exact verdict as the last non-blank line counts."""
    lines = [l.rstrip() for l in text.splitlines() if l.strip()]
    if lines and lines[-1] in ("VERDICT: APPROVED", "VERDICT: REVISE"):
        return lines[-1].split(": ")[1]
    return None


def write_meta(meta_path, meta):
    tmp = meta_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(meta, indent=1), encoding="utf-8")
    os.replace(tmp, meta_path)


def take_lock(run_dir):
    lock = run_dir / "round.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, b"starting")
        os.close(fd)
    except FileExistsError:
        raise Fail(f"another round is running in {run_dir}, or an earlier one left round.lock behind (a crash, or "
                   "a guest that could not be confirmed killed). Check for a leftover guest process, then delete "
                   "that file.")
    return lock


def say(a):
    """The host's own message in the room: its take, a summary, its verdict. No guest is called."""
    source = Path(a.say)
    if not source.is_file() or not source.read_text(encoding="utf-8", errors="replace").strip():
        raise Fail(f"message not found or empty: {a.say}")
    room = a.room
    if not room and a.run_dir:
        meta = load_json(Path(a.run_dir) / "meta.json", None)
        room = meta.get("room") if isinstance(meta, dict) else None
    if not room:
        raise Fail("--say needs --room <name>, or --run-dir of a conversation that is in a room")
    folder = room_folder(room)
    if not (folder / "room.json").is_file():
        join = folder / "runs"
        join.mkdir(parents=True, exist_ok=True)
        (folder / "room.json").write_text(json.dumps(
            {"name": room, "created": datetime.now().isoformat(timespec="seconds"), "host": a.host}, indent=1),
            encoding="utf-8")
    name = f"host-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}.md"
    shutil.copyfile(source, folder / name)
    return {"ok": True, "room": slug(room), "message": str(folder / name), "user_notes": take_notes(room) or None}


def work(a):
    brief_src = Path(a.brief)
    if not brief_src.is_file() or not brief_src.read_text(encoding="utf-8", errors="replace").strip():
        raise Fail(f"brief not found or empty: {a.brief}")
    for d in a.read:
        if not Path(d).is_dir():
            raise Fail(f"--read is not a folder: {d}")
    defaults = CONFIG.get("models") if isinstance(CONFIG.get("models"), dict) else {}
    if a.seat and not canon(a.seat):
        raise Fail(f"unknown seat '{a.seat}'; name one of: codex, gemini, claude, "
                   + ", ".join(api_seat.seats(CONFIG)))
    if a.own and a.locked:
        raise Fail("--own and --locked are opposites; pass one")
    # A named or verified guest wins. A direct first Ask can discover a guest
    # from local sign-in checks without calling every model or changing preferences.
    seat_asked = canon(a.seat) or plan_runner.saved_guest(CONFIG, a.host)
    choices = CONFIG.get("default_guest")
    pinned = isinstance(choices, dict) and a.host in choices
    if (not seat_asked and a.host and not pinned and not CONFIG.get("checked") and not a.standalone
            and (not a.run_dir or not (Path(a.run_dir) / "meta.json").exists())):
        seat_asked = plan_runner.seats_report(a.host)["suggested_default_guest"]

    if a.windows_claude_login is not None and (not a.standalone or seat_asked != "claude"):
        raise Fail("--windows-claude-login is only for a standalone Claude challenge")
    if a.standalone and (not a.seat or a.write or a.room or a.read or a.allow or a.image or
                         (a.run_dir and (Path(a.run_dir) / "meta.json").exists())):
        raise Fail("--standalone needs a named seat and a fresh read-only run")
    if a.run_dir:
        run_dir = Path(a.run_dir).resolve()
        seat_new = None
    else:
        seat_new = seat_asked
        if not seat_new:
            raise Fail("name a seat (codex, gemini or claude), or pass --host to use the saved default guest; "
                       "`runner.py seats` shows what is installed and saved")
        now = datetime.now()
        run_dir = (council_home() / "runs" / now.strftime("%Y%m%d") /
                   f"{now.strftime('%H%M%S')}-{seat_new}-{slug(a.label or brief_src.stem)}-{secrets.token_hex(2)}")
    run_dir.mkdir(parents=True, exist_ok=True)

    # One round at a time per conversation. The lock is taken before the record is read, so two
    # rounds can never pick the same round number.
    lock = take_lock(run_dir)
    keep_lock = False
    try:
        (run_dir / "host.pid").write_text(str(os.getpid()), encoding="utf-8")
        meta_path = run_dir / "meta.json"
        if meta_path.is_file():
            meta = load_json(meta_path)
            if (not isinstance(meta, dict) or not (meta.get("seat") in ROUND or is_api(meta.get("seat")))
                    or not isinstance(meta.get("rounds"), list)):
                raise Fail(f"{meta_path} is not a readable run record; start a new run folder")
            seat = meta["seat"]
            if a.seat and canon(a.seat) != seat:
                raise Fail(f"{run_dir} belongs to seat '{seat}', not '{a.seat}'. Use a new run folder for a different agent.")
            if not meta.get("session_id"):
                raise Fail(f"{run_dir} has no conversation to continue (its earlier round failed, returned no "
                           "session id, or came back under a different one). Start a new run folder with a full brief.")
            for d in a.read:
                if fwd(d) not in meta["read_dirs"]:
                    meta["read_dirs"].append(fwd(d))
        else:
            seat = seat_new or seat_asked
            if not seat:
                raise Fail("name a seat (codex, gemini or claude), or pass --host to use the saved default guest; "
                           "`runner.py seats` shows what is installed and saved")
            if any(x.name not in ("round.lock", "host.pid") for x in run_dir.iterdir()):
                raise Fail(f"{run_dir} is not empty and holds no run record; give a new or empty folder for a new run")
            cwd = Path(a.cwd or os.getcwd())
            if not cwd.is_dir():
                raise Fail(f"--cwd is not a folder: {cwd}")
            if is_api(seat) and a.write:
                raise Fail(f"{seat} is an API seat and can only read: it gives opinions and reviews, never builds. "
                           "Use a CLI seat (codex, claude, gemini) for a write round.")
            d = defaults.get(seat) if isinstance(defaults.get(seat), dict) else {}
            meta = {"seat": seat, "host": a.host, "run_dir": str(run_dir), "cwd": fwd(cwd),
                    "read_dirs": [fwd(x) for x in a.read], "write_dirs": [], "session_id": None,
                    "model": a.model or d.get("model"), "effort": a.effort or d.get("effort"), "rounds": []}
        meta.setdefault("write_dirs", [])
        a.earlier_setup = meta.get("write_setup")

        if is_api(seat) and a.write:
            raise Fail(f"{seat} is an API seat and can only read; it cannot take a write round.")
        if a.attach and not is_api(seat):
            raise Fail("--attach is for API seats; CLI seats open files by path themselves")
        unknown = [x for x in a.allow if x not in ALLOW.get(seat, set())]
        if unknown:
            raise Fail(f"--allow {', '.join(unknown)} is not available for the {seat} seat "
                       f"(it accepts: {', '.join(sorted(ALLOW.get(seat, set()))) or 'nothing'})")
        if (a.locked or a.own) and not a.write:
            raise Fail("--locked and --own only apply to a write round; a read round is always locked down")
        # COUNCIL-01: nothing that widens a round goes with --locked.
        widening = [x for x in a.allow if x in ("shell", "project-writes", "images", "web")]
        if a.locked and widening:
            raise Fail(f"--locked and --allow {', '.join(widening)} are opposites; pass one")
        needs_write = [x for x in a.allow if x in ("shell", "images", "project-writes")]
        if needs_write and not a.write:
            raise Fail(f"--allow {', '.join(needs_write)} only makes sense in a write round; a read-only round "
                       "cannot be given a shell or anything else that changes things. Add --write, or drop it.")
        if a.image and seat != "codex":
            raise Fail("--image works only for the codex seat; gemini and claude read image files by path")
        # Work out the real write folder, then run every refusal on it, and only then create or
        # record anything: a refused round leaves no folder behind and no trace in the run record.
        automatic = a.write == "auto"
        write = None
        if automatic:
            # A folder outside every project: safe for any seat, and the only confined choice for gemini.
            write = meta.get("auto_write_dir") or str(
                council_home() / "out" /
                f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{seat}-{slug(a.label or brief_src.stem)}-{secrets.token_hex(2)}")
        elif a.write:
            write = a.write
        if write and (inside(run_dir, write) or inside(write, run_dir)):
            raise Fail(f"the run folder {run_dir} and the write folder {fwd(write)} overlap, so the guest could "
                       "edit the runner's own records. Keep the two apart.")
        setup = guest_setup(a)
        if seat == "codex" and setup in (None, "locked"):
            project = codex_project_config(write or meta["cwd"])
            if project:
                raise Fail(f"{project} has its own Codex config (.codex/config.toml), which may start MCP servers "
                           "this script cannot switch off. Use another seat for this project.")
        a.mcp_off = []
        if seat == "codex" and setup == "standard":
            try:    # which MCP servers to switch off; fails closed, before the folder exists
                # asked from where the guest will run, or its nearest folder that exists yet
                where = next(p for p in [Path(write).resolve(), *Path(write).resolve().parents] if p.is_dir())
                a.mcp_off = plan_runner.codex_mcp_servers(seat_command("codex"), where)
            except plan_runner.RunError as e:
                raise Fail(str(e))
        if seat == "gemini" and write:
            gemini_check(a, meta, write, automatic)
        if write:
            a.write = write
            if automatic:
                meta["auto_write_dir"] = write
            Path(write).mkdir(parents=True, exist_ok=True)
            if fwd(write) not in meta["write_dirs"]:
                meta["write_dirs"].append(fwd(write))     # recorded before launch: a failed round may still have written
            meta["write_setup"] = setup

        n = len(meta["rounds"]) + 1
        files = {k: run_dir / f"r{n}-{v}" for k, v in
                 {"brief": "brief.md", "answer": "answer.md", "events": "events.jsonl", "stderr": "stderr.log"}.items()}
        if brief_src.resolve() != files["brief"].resolve():
            shutil.copyfile(brief_src, files["brief"])
        if files["answer"].exists():
            files["answer"].unlink()

        prev_session = meta.get("session_id")
        if a.room or not meta.get("room"):
            meta["room"] = slug(a.room or run_dir.name)
        if a.back_and_forth:
            meta["dialogue"] = True
        if not a.standalone:
            join_room(meta["room"], run_dir, a.host)
        else:
            meta["room"] = None
        write_meta(meta_path, meta)        # folders are on record before the guest starts, whatever happens next
        try:
            r = (api_round if is_api(seat) else ROUND[seat])(a, meta, n, files)
        except Fail:
            if not meta["rounds"]:         # refused before any guest ran: leave the folder reusable
                for leftover in (meta_path, files["brief"]):
                    try:
                        leftover.unlink()
                    except Exception:
                        pass
            raise

        answer_text = ""
        if files["answer"].is_file():
            answer_text = files["answer"].read_text(encoding="utf-8", errors="replace")
        has_answer = answer_text.strip() != ""
        error = r.get("problem")
        if error and "NOT be confirmed killed" in error:
            keep_lock = True            # block the next round until someone has checked for a leftover process
        if not error and r.get("code") != 0:
            error = f"{EXE.get(seat, seat)} exited with code {r.get('code')}"
        if not error and not has_answer:
            error = "the guest returned no answer"
        if error:
            try:
                tail = files["stderr"].read_text(encoding="utf-8", errors="replace").strip().splitlines()[-6:]
                if tail:
                    error += " | stderr: " + " / ".join(t.strip()[:200] for t in tail)
            except Exception:
                pass
        ok = not error

        # The conversation can go on only if this round confirmed its session id.
        warning = r.get("warning")
        verdict = read_verdict(answer_text) if ok else None
        new_session = r.get("session_id")
        if ok and prev_session and new_session != prev_session:
            warning = "; ".join(filter(None, [warning,
                f"the CLI did not confirm the conversation that was resumed ({prev_session}; it reported "
                f"{new_session or 'no id'}), so the guest may not have had the earlier rounds. No verdict is "
                "reported, do not take one from the answer, and this run folder cannot be continued: start a "
                "fresh run with the history in the brief"]))
            verdict, meta["session_id"] = None, None
        elif ok and new_session:
            meta["session_id"] = new_session
        elif ok:
            warning = "; ".join(filter(None, [warning, "the CLI reported no conversation id, so this run cannot be continued"]))
            meta["session_id"] = None
        # a failed round leaves the stored session id as it was
        if ok:
            # What was asked for stays fixed for the rest of the conversation, so a review cannot
            # change models midway because a config file changed.
            meta["model"] = a.model or meta.get("model") or r.get("requested_model")
            meta["effort"] = a.effort or meta.get("effort") or r.get("effort")

        entry = {"round": n, "when": datetime.now().isoformat(timespec="milliseconds"),
                 "mode": "write" if a.write else "read", "write_dir": fwd(a.write) if a.write else None,
                 "writable_area": r.get("writable_area") or (fwd(a.write) if a.write else None),
                 "allow": a.allow, "ok": ok, "error": error, "warning": warning,
                 "seconds": round(r.get("seconds") or 0, 1),
                 "model": r.get("model"), "model_source": r.get("model_source"), "usage": r.get("usage"),
                 "tools_used": r.get("tools_used"), "files_read": r.get("files_read"),
                 "redactions": r.get("redactions"), "retries": r.get("retries"), "provider": r.get("provider"),
                 "note": r.get("note"), "verdict": verdict,
                 "answer": str(files["answer"]) if has_answer else None}
        meta["rounds"].append(entry)
        write_meta(meta_path, meta)
    finally:
        (run_dir / "host.pid").unlink(missing_ok=True)
        if not keep_lock:
            try:
                lock.unlink()
            except Exception:
                pass

    return {"ok": ok, "seat": seat, "round": n, "run_dir": str(run_dir),
            # True when the guest is the host's own family: a second look, not an outside view.
            "same_family": bool(meta.get("host")) and meta.get("host") == (meta.get("family") or api_seat.family(seat, config=CONFIG)),
            "kind": "api" if is_api(seat) else "cli",
            "answer": entry["answer"] if ok else None,
            "partial_answer": entry["answer"] if (not ok and has_answer) else None,
            "verdict": verdict, "can_continue": bool(meta.get("session_id")) and not keep_lock,
            "model": entry["model"], "model_source": entry["model_source"], "mode": entry["mode"],
            "write_dir": entry["write_dir"], "writable_area": entry["writable_area"],
            "beyond_write_folder": ([x for x in a.allow if x in ("shell", "project-writes", "images")]
                                    + (["own-setup"] if own_setup(a) else [])) or None,
            "guest_setup": guest_setup(a),
            "seconds": entry["seconds"], "usage": entry["usage"],
            "tools_used": entry.get("tools_used"), "files_read": entry.get("files_read"),
            "redactions": entry.get("redactions"), "retries": entry.get("retries"),
            "provider": entry.get("provider"),
            "note": entry["note"], "warning": warning, "error": error,
            "room": meta["room"], "user_notes": None if a.standalone else (take_notes(meta["room"]) or None)}


NAMES = {"claude": "Claude Code", "codex": "Codex", "gemini": "Antigravity (Gemini)"}


def check(a, parse):
    """First-use test: send every installed tool one tiny question and see whether an answer comes back.

    Being installed, or even signed in, does not prove a tool can answer (no paid plan, an expired
    login). This does. What it finds is saved, so a tool that failed is not offered as a guest.
    """
    before = plan_runner.seats_report(a.host)["seats"]
    base = council_home() / "checks" / datetime.now().strftime("%Y%m%d-%H%M%S")
    place = base / "empty"
    place.mkdir(parents=True, exist_ok=True)
    brief = base / "brief.md"
    brief.write_text("This is a connection test. Reply with the single word OK and nothing else." + chr(10), encoding="utf-8")
    found = {}

    def one(seat):
        try:
            out = work(parse([seat, "--standalone", "--brief", str(brief), "--run-dir", str(base / seat), "--cwd", str(place),
                              "--timeout", str(a.timeout or 180)]))
            found[seat] = {"works": bool(out["ok"]), "model": out.get("model"), "seconds": out.get("seconds"),
                           "error": out.get("error")}
        except Fail as e:
            found[seat] = {"works": False, "error": str(e)}
        except Exception as e:
            found[seat] = {"works": False, "error": f"{type(e).__name__}: {e}"}

    threads = [threading.Thread(target=one, args=(seat,)) for seat, info in before.items()
               if info["installed"] and info["signed_in"] is not False
               and (seat in a.only if a.only else
                    info.get("kind") != "api" or api_seat.opted_in(seat, CONFIG))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    config = load_config(for_update=True)
    # Replace the last results as one snapshot. A removed CLI must not remain
    # the automatic choice just because it answered on an earlier installation.
    checked = {}
    when = datetime.now().isoformat(timespec="seconds")
    if a.only:      # a partial check keeps the other seats' earlier results
        checked = {k: v for k, v in (config.get("checked") or {}).items() if k not in found}
    for seat, result in found.items():
        checked[seat] = {"works": result["works"], "when": when,
                         "error": (result.get("error") or "")[:300] or None}
    config["checked"] = checked
    plan_runner.save_config(config)

    report = plan_runner.seats_report(a.host)
    summary = []
    for seat in report["seats"]:
        info, result = report["seats"][seat], found.get(seat)
        if not info["installed"]:
            line = "not installed"
        elif info["signed_in"] is False:
            line = "installed but not signed in" if info.get("kind") != "api" else "no API key"
        elif result and result["works"]:
            line = "working" + (f" ({result['model']})" if result.get("model") else "")
        else:
            line = "installed and signed in, but the test call failed: " + ((result or {}).get("error") or "no answer")[:200]
        summary.append(f"{NAMES.get(seat) or info.get('label') or seat}: {line}")
    if report.get("same_family_fallback"):
        summary.append(f"Only {NAMES[a.host]} works, so a second opinion would come from a fresh copy of it, "
                       "started with none of this conversation. It is a second look, not an outside view.")
    return {"ok": True, "summary": summary, **report}


def main(argv=None):
    global CONFIG
    ap = argparse.ArgumentParser(description="Send one brief to one outside agent (codex, gemini, claude).")
    ap.add_argument("seat", nargs="?", help="codex | gemini | claude, an API seat (grok, deepseek, mistral, qwen, kimi, "
                                            "groq, perplexity, openrouter, ollama, openai-api, gemini-api, claude-api, "
                                            "or your own), or an alias. Leave out when continuing a run folder.")
    ap.add_argument("--brief", help="file holding the whole message for this round")
    ap.add_argument("--room", help="name of the task this conversation belongs to. Conversations with the same room "
                                   "show as one chat in the live viewer (watch.py). Default: a room of its own.")
    ap.add_argument("--standalone", action="store_true", help="One fresh read without joining a room or collecting its notes.")
    ap.add_argument("--windows-claude-login", action=argparse.BooleanOptionalAction,
                    help="Override the saved Windows login preference for this standalone Claude review.")
    ap.add_argument("--back-and-forth", action="store_true", help="Label this conversation in Watch from round one.")
    ap.add_argument("--notes", action="store_true", help="Collect queued notes for --room without calling a guest.")
    ap.add_argument("--say", help="file holding a message of your own to post in the room (your take, your verdict). "
                                  "No guest is called. Needs --room or --run-dir.")
    ap.add_argument("--check", action="store_true",
                    help="first-use test: ask every installed tool one tiny question to see which really answer, "
                         "save what was found and print it. Pass --host.")
    ap.add_argument("--run-dir", help="folder for this conversation: a new or empty one, or one to continue")
    ap.add_argument("--label", help="short name used in the default run folder")
    ap.add_argument("--cwd", help="project folder the agent works from (default: current folder)")
    ap.add_argument("--read", action="append", default=[], help="another folder the agent may read (repeatable)")
    ap.add_argument("--write", help="the one folder the agent may write into, or 'auto' for a new folder outside "
                                    "every project. Without it the round is read-only.")
    ap.add_argument("--allow", action="append", default=[],
                    help="extra abilities, each needing the user's OK. "
                         "gemini: images, web, shell, project-writes. claude: shell. (repeatable)")
    ap.add_argument("--host", choices=("claude", "codex", "gemini"),
                    help="the host. If no guest is named, use its saved choice or discover one.")
    ap.add_argument("--own", action="store_true",
                    help="write round with the user's own setup for that tool (connectors, MCP servers, skills), "
                         "whatever was saved at setup. Needs the user's OK.")
    ap.add_argument("--locked", action="store_true",
                    help="write round without the user's connectors, skills and hooks, whatever was saved at setup")
    ap.add_argument("--model")
    ap.add_argument("--effort")
    ap.add_argument("--image", action="append", help="image to attach (codex only)")
    ap.add_argument("--attach", action="append", default=[],
                    help="API seats only: a text file inside the readable folders to paste into the brief "
                         "(for endpoints without tool support, such as perplexity). Repeatable.")
    ap.add_argument("--only", type=lambda v: [x.strip() for x in v.split(",") if x.strip()],
                    help="--check only these seats (comma-separated), keeping the others' earlier results")
    ap.add_argument("--timeout", type=int, help="seconds before the round is killed (default 1500; 180 for --check)")
    a = ap.parse_args(argv)
    CONFIG = load_config()
    checking = a.check
    if not checking:
        a.timeout = a.timeout or 1500

    if (os.environ.get("COUNCIL_GUEST") or os.environ.get("JURY_GUEST")):
        print(json.dumps({"ok": False, "error": "this agent was itself called as a council guest, and a guest "
                                                "does not call other agents. Answer the brief yourself."}))
        return 2
    try:
        if checking:
            out = check(a, ap.parse_args)
        elif a.notes:
            if not a.room or a.say or a.brief:
                raise Fail("--notes needs --room and no brief or message")
            out = {"ok": True, "room": slug(a.room), "user_notes": take_notes(a.room)}
        elif a.say:
            out = say(a)
        elif not a.brief:
            raise Fail("pass --brief <file> for a round, --say <file> to post a message of your own in the room, "
                       "or --check for the first-use test")
        else:
            out = work(a)
    except Fail as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        return 2
    except Exception as e:                      # anything unexpected still comes back as one JSON line
        print(json.dumps({"ok": False, "error": f"runner error: {type(e).__name__}: {e}"}))
        return 2
    print(json.dumps(out))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
