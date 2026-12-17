#!/usr/bin/env python3
"""Council Live: one live chat room per task, in the browser.

    python watch.py [--root FOLDER] [--port N] [--no-open]

A room is every conversation the host has with its guests about one task (`ask.py --room`),
plus the host's own messages (`ask.py --say`) and the notes the user leaves from this page.
The page shows them as one timeline: the host asks, a guest works and answers, the host turns
to the next guest, the host gives its verdict.

The viewer serves on 127.0.0.1 only. A user can leave notes, stop active rounds or explicitly
invite one fresh reviewer to check a quoted message. Watching and replay never call a model.
"""
import argparse
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import challenge  # noqa: E402
import runner as plan_runner  # noqa: E402

TOKEN = secrets.token_urlsafe(24)
ROOT = Path.home() / ".council" / "rooms"
WINDOWS_CLAUDE_LOGIN = None  # no session override: the probe and standalone Ask use the saved choice
MAX_TEXT = 400_000          # the most of one brief or answer sent to the page
MAX_STEPS = 400             # the most activity lines kept per round


def read_text(path, limit=MAX_TEXT):
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return text if len(text) <= limit else text[:limit] + "\n\n[cut here: the file is longer]"


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return None


def inside(path, root):
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError):
        return False


def is_run(folder):
    return (folder / "watch.json").is_file() or (folder / "meta.json").is_file() or (folder / "r1-brief.md").is_file()


def room_folder(room_id):
    """The room folder for an id from the page, or None. Never anything outside the root."""
    if not room_id or "\x00" in room_id:
        return None
    path = ROOT / room_id
    if not inside(path, ROOT) or not path.is_dir():
        return None
    path = path.resolve()
    return path if (path / "room.json").is_file() or is_run(path) else None


def room_runs(folder):
    """The conversations in a room. A run folder on its own counts as a room of one."""
    if is_run(folder):
        return [folder]
    runs = []
    try:
        entries = sorted((folder / "runs").glob("*.txt"))
    except OSError:
        entries = []
    for entry in entries:
        text = (read_text(entry, 2000) or "").strip()
        if not text or "\x00" in text:
            continue
        run = Path(text)
        if run.is_dir() and is_run(run):
            runs.append(run)
    return runs


def find_rooms():
    """Rooms under the root, up to three levels down."""
    found = []
    if not ROOT.is_dir():
        return found
    stack = [(ROOT, 0)]
    while stack:
        folder, depth = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        names = {e.name for e in entries}
        if "watch.json" in names or "room.json" in names or "meta.json" in names or "r1-brief.md" in names:
            found.append(Path(folder))
            continue
        if depth < 3:
            stack += [(Path(e.path), depth + 1) for e in entries
                      if e.is_dir(follow_symlinks=False) and e.name not in ("inbox", "runs", "__pycache__")]
    return found


def short(path_text, keep=3):
    parts = re.split(r"[\\/]+", str(path_text).strip())
    return "/".join(parts[-keep:]) if len(parts) > keep else "/".join(parts)


def clean_command(command):
    """Drop the shell wrapper Codex puts around a command, so the line shows what was run."""
    text = str(command)
    match = re.search(r'-Command\s+"?(.*?)"?\s*$', text, flags=re.S)
    if match and "powershell" in text.lower():
        text = match.group(1)
    match = re.match(r"""^(?:/bin/)?(?:ba|z)?sh\s+-l?c\s+['"](.*)['"]\s*$""", text, flags=re.S)
    if match:
        text = match.group(1)
    return text.replace('\\"', '"').strip()[:240]


def parse_events(path, seat):
    """Turn a guest CLI's event stream into plain activity lines the page can draw."""
    steps, order = {}, []

    def put(key, **values):
        if key not in steps:
            order.append(key)
            steps[key] = {}
        steps[key].update(values)

    try:
        handle = path.open(encoding="utf-8", errors="replace")
    except OSError:
        return [], None
    model = None
    with handle:
        for line in handle:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            if event.get("api"):        # an API seat (api_seat.py): its own small event lines
                if event.get("type") == "tool":
                    kind = {"read_file": "read", "list_dir": "read", "search": "tool"}.get(event.get("name"), "tool")
                    put(("a", len(order)), kind=kind, text=str(event.get("target") or event.get("name"))[:240],
                        state="ok" if event.get("ok") else "no", tool=event.get("name"))
                elif event.get("type") == "answer" and event.get("text"):
                    put(("a", len(order)), kind="say", text=event["text"][:1200], state="ok")
                continue
            if seat == "gemini":
                if event.get("event") == "init":
                    model = (event.get("init") or {}).get("model")
                step = event.get("step_update") or {}
                name = step.get("tool_name")
                if not name:
                    continue
                params = (step.get("tool_info") or {}).get("parameters") or {}
                target = params.get("Path") or params.get("CommandLine") or params.get("query") or \
                    params.get("TypeName") or ""
                kind = {"read_file": "read", "write_file": "write", "edit_file": "write",
                        "run_command": "cmd", "search_web": "web", "invoke_subagent": "agent"}.get(name, "tool")
                state = {"ACTIVE": "run", "DONE": "ok", "ERROR": "no"}.get(step.get("state"), "run")
                text = short(target) if kind in ("read", "write") else str(target)[:240]
                put(("g", step.get("step_index")), kind=kind, text=text or name, state=state, tool=name)
            elif seat == "codex":
                item = event.get("item") or {}
                kind, key = item.get("type"), ("c", item.get("id"))
                done = event.get("type") == "item.completed"
                if kind == "agent_message" and item.get("text"):
                    put(key, kind="say", text=item["text"][:1200], state="ok")
                elif kind == "command_execution":
                    code = item.get("exit_code")
                    put(key, kind="cmd", text=clean_command(item.get("command", "")),
                        state=("run" if not done else "ok" if code in (0, None) else "no"))
                elif kind == "file_change":
                    names = ", ".join(short(c.get("path", "")) for c in item.get("changes") or [])
                    put(key, kind="write", text=names, state="ok" if done else "run")
                elif kind in ("web_search", "mcp_tool_call"):
                    put(key, kind="web" if kind == "web_search" else "tool",
                        text=str(item.get("query") or item.get("tool") or kind)[:240], state="ok" if done else "run")
    lines = [steps[k] for k in order][-MAX_STEPS:]
    return lines, model


def round_running(folder, filename="round.lock"):
    """Is the guest or its parent still alive? A stale lock alone does not count."""
    try:
        pid = int((folder / filename).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    if pid <= 1:
        return False
    if os.name == "nt":
        import ctypes
        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = kernel.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel.CloseHandle(handle)
        return bool(ok) and code.value == 259
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def mtime(path):
    try:
        return path.stat().st_mtime
    except OSError:
        return 0


def formal_turn(folder, index, info):
    """Expose just the public question and the actual validated result of one Loop step."""
    result = read_json(folder / "result.json") or {}
    seat, mode, at = info["seat"], info["mode"], info["at"]
    status = {"completed": "done", "failed": "failed"}.get(result.get("status"))
    if not status:
        status = "running" if round_running(folder) else "pending"
    response = result.get("response") if status == "done" else None
    review = response if isinstance(response, dict) else {}
    steps, model = parse_events(folder / "stdout.txt", seat) if seat != "claude" else ([], None)
    observed = result.get("observed_models") or []
    question = info.get("message") or {"review": "Review the plan", "build": "Build the work order",
                                      "inspect": "Inspect the changes"}[mode]
    return seat, [
        {"type": "ask", "key": f"{index}-b", "at": at, "to": seat, "phase": mode,
         "text": question, "action": not info.get("message")},
        {"type": "turn", "key": f"{index}-a", "reply_to": f"{index}-b",
         "at": at + 0.001, "seat": seat, "phase": mode,
         "status": status, "started": at, "steps": steps, "error": result.get("error"),
         "seconds": result.get("elapsed_seconds"), "verdict": review.get("verdict"),
         "model": result.get("effective_model") or model or (observed[0] if observed else None),
         "answer": (response if isinstance(response, str) else review.get("summary", ""))[:MAX_TEXT],
         "review": review or None}]


def run_rounds(folder, index):
    """The rounds of one conversation as chat items: the host's brief, then the guest's turn."""
    formal = read_json(folder / "watch.json")
    if isinstance(formal, dict) and formal.get("mode") in ("review", "build", "inspect") and "at" in formal and "seat" in formal:
        return formal_turn(folder, index, formal)
    meta = read_json(folder / "meta.json") or {}
    seat = meta.get("seat") or "guest"
    done = meta.get("rounds") if isinstance(meta.get("rounds"), list) else []
    live = round_running(folder)
    finalizing = not live and round_running(folder, "host.pid")
    items, number = [], 1
    while (folder / f"r{number}-brief.md").is_file():
        record = next((r for r in done if isinstance(r, dict) and r.get("round") == number), None) or {}
        brief = folder / f"r{number}-brief.md"
        started = mtime(brief)
        try:        # the record knows when the round ended and how long it took
            started = datetime.fromisoformat(record["when"]).timestamp() - float(record.get("seconds") or 0)
        except (KeyError, TypeError, ValueError):
            pass
        steps, model = parse_events(folder / f"r{number}-events.jsonl", seat)
        status = ("done" if record.get("ok") else "failed") if record else ("running" if live else "pending" if finalizing else "stopped")
        items.append({"type": "ask", "key": f"{index}-b{number}", "at": started, "to": seat, "n": number,
                      "text": read_text(brief), "dialogue": meta.get("dialogue"), "mode": record.get("mode")})
        items.append({"type": "turn", "key": f"{index}-a{number}", "reply_to": f"{index}-b{number}",
                      "at": started + 0.001, "seat": seat,
                      "run": index, "status": status, "steps": steps, "started": started,
                      "answer": read_text(folder / f"r{number}-answer.md"),
                      "verdict": record.get("verdict"), "seconds": record.get("seconds"),
                      "error": record.get("error"), "warning": record.get("warning"), "usage": record.get("usage"),
                      "model": record.get("model") or model or meta.get("model")})
        number += 1
    return seat, items


NAMES = challenge.NAMES


def challenge_target(item, host):
    """Snapshot the speaker's words. Never include tool activity, errors or other messages."""
    guest = item["type"] == "turn"
    if guest and item["status"] != "done":
        return None
    if item["type"] not in ("ask", "host", "turn") or item.get("action"):
        return None
    words = challenge.public_text(item, challenge.FOCUS_CHARS)
    if not words:
        return None
    author = item.get("seat") if guest else host
    return {"key": item["key"], "speaker": NAMES.get(author, "Guest" if guest else "Host"),
            "role": "guest" if guest else "host", "quote": words}


def reviewer_for(state, target):
    """Prefer an unused family, then a fresh copy of someone other than the speaker."""
    config = plan_runner.load_config()
    saved = config.get("seats")
    allowed = saved if isinstance(saved, list) and saved else plan_runner.PROVIDERS
    checked = config.get("checked") or {}
    used = {state["host"], *state["seats"]}
    # An outside check never changes the original lineup.
    order = sorted(plan_runner.GUEST_PREFERENCE,
                   key=lambda p: (p in used, NAMES[p] == target["speaker"]))
    for seat in order:
        if seat not in allowed:
            continue
        last = checked.get(seat) if isinstance(checked, dict) else None
        if isinstance(last, dict) and last.get("works") is False:
            continue
        if WINDOWS_CLAUDE_LOGIN is not None and seat == "claude":
            status = plan_runner.probe_seat(seat, windows_claude_login=WINDOWS_CLAUDE_LOGIN)
        else:
            status = plan_runner.probe_seat(seat)
        if status["installed"] and status["signed_in"] is not False:
            return {"seat": seat, "fallback": seat in used}
    return None


def publish(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def ask_outside(job, request):
    """Run one isolated Ask. Never resume a participant or consume the host's inbox."""
    prompt = challenge.brief(request["context"], request["concern"])
    brief = job / "brief.md"
    brief.write_text(prompt, encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="council-check-") as empty:
        cmd = [sys.executable, str(Path(__file__).resolve().with_name("ask.py")), request["seat"],
               "--standalone", "--brief", str(brief), "--run-dir", str(job / "run"),
               "--cwd", empty, "--timeout", "240"]
        if WINDOWS_CLAUDE_LOGIN is not None and request["seat"] == "claude":
            cmd.append("--windows-claude-login" if WINDOWS_CLAUDE_LOGIN else "--no-windows-claude-login")
        proc = subprocess.run(cmd, cwd=empty, stdin=subprocess.DEVNULL, capture_output=True)
    result = json.loads(proc.stdout)
    if not result.get("ok") or proc.returncode:
        return {"error": (result.get("error") or "The reviewer could not answer.")[:600]}
    answer = read_text(job / "run" / "r1-answer.md", 6000)
    return challenge.parse_reply(answer) if answer and answer.strip() else {"error": "The reviewer returned no answer."}


def finish_challenge(job, request):
    try:
        outcome = ask_outside(job, request)
        if "answer" in outcome:
            # The host sees the response once at its next normal check-in. This is not a user directive.
            inbox = job.parent.parent / "inbox"
            inbox.mkdir(exist_ok=True)
            publish(inbox / (datetime.now().strftime("%Y%m%d-%H%M%S-%f-") + job.name + "-opinion.md"),
                    {"source": "council_challenge", "seat": request["seat"], "fallback": request["fallback"],
                     "target": request["target"], "concern": request["concern"], **outcome})
    except Exception as exc:
        outcome = {"error": f"Challenge failed: {str(exc)[:300]}"}
    publish(job / "result.json", outcome)


def challenge_jobs(folder):
    return [p.parent for p in (folder / "challenges").glob("*/request.json") if inside(p, folder)]


def challenge_items(job):
    request = read_json(job / "request.json")
    if not isinstance(request, dict) or request.get("seat") not in NAMES:
        return []
    result = read_json(job / "result.json") or {}
    at = mtime(job / "request.json")
    active = round_running(job, "watch.pid") or round_running(job / "run")
    status = "done" if result.get("answer") else "failed" if result else "running" if active else "stopped"
    return [
        {"type": "note", "at": at, "key": job.name + "-invite", "target": request["target"],
         "text": request["concern"], "invited": request["seat"], "fallback": request["fallback"]},
        {"type": "turn", "at": at + 0.001, "key": job.name + "-check", "seat": request["seat"],
         "outside": True, "fallback": request["fallback"], "status": status, **result},
    ]


# Bind the provider and exact preview to one confirmation. Later turns cannot enter the call.
offers = {}
offer_lock = threading.Lock()


def offer_challenge(folder, target, route, context):
    token = secrets.token_hex(16)
    now = time.monotonic()
    with offer_lock:
        for key in [k for k, entry in offers.items() if entry[0] < now]:
            del offers[key]
        offers[token] = (now + 300, folder, target, {**route, "context": context})
    return token


def start_challenge(folder, target, token, concern):
    with offer_lock:
        offer = offers.pop(token, None)
        if not offer or offer[0] < time.monotonic() or offer[1:3] != (folder, target):
            return False
        job = folder / "challenges" / secrets.token_hex(12)
        if not inside(job, folder):
            return False
        job.mkdir(parents=True)
        request = {**offer[3], "target": target, "concern": concern}
        (job / "watch.pid").write_text(str(os.getpid()), encoding="utf-8")
        publish(job / "request.json", request)
        threading.Thread(target=finish_challenge, args=(job, request), daemon=False).start()
    return True


def room_state(folder):
    about = read_json(folder / "room.json") or {}
    items, seats = [], []
    for run in room_runs(folder):
        # New runs may sort before existing ones. Keep keys stable for open details and animations.
        seat, rounds = run_rounds(run, hashlib.sha256(str(run).encode()).hexdigest()[:16])
        items += rounds
        if rounds and seat not in seats:
            seats.append(seat)
    if not is_run(folder):
        for message in folder.glob("host-*.md"):
            items.append({"type": "host", "key": message.name, "at": mtime(message), "text": read_text(message)})
    for item in items:
        target = challenge_target(item, about.get("host"))
        if target:
            item["challenge"] = target
    for job in challenge_jobs(folder):
        items.extend(challenge_items(job))
    for seen, notes in ((False, folder / "inbox"), (True, folder / "inbox" / "seen")):
        if notes.is_dir():
            for note in notes.glob("*.md"):
                if note.name.endswith("-opinion.md"):
                    continue  # already rendered as its own reply
                entry = {"type": "note", "key": note.name, "at": mtime(note), "seen": seen,
                         "text": read_text(note, 20_000)}
                if note.name.endswith("-challenge.md"):
                    payload = read_json(note)
                    if isinstance(payload, dict) and isinstance(payload.get("target"), dict):
                        entry.update(target=payload["target"], text=payload.get("concern") or "")
                items.append(entry)
    items.sort(key=lambda item: item["at"])
    working = [i["seat"] for i in items if i["type"] == "turn" and i["status"] == "running"]
    return {"name": about.get("name") or folder.name, "host": about.get("host"), "seats": seats,
            "items": items, "working": working}


def stamp(folder):
    """A cheap fingerprint of a room, so the page only redraws when something changed."""
    total, live = 0, ""
    places = [folder, folder / "inbox", folder / "inbox" / "seen", folder / "runs"]
    for job in challenge_jobs(folder):
        places.append(job)
        live += "1" if round_running(job, "watch.pid") else "0"
    for run in room_runs(folder):
        if run != folder:
            places.append(run)
        live += "1" if round_running(run) else "2" if round_running(run, "host.pid") else "0"
    for place in places:
        try:
            for entry in os.scandir(place):
                if entry.is_file():
                    info = entry.stat()
                    total += int(info.st_mtime * 1000) + info.st_size
        except OSError:
            pass
    # Moving a note to seen/ preserves its timestamp and size.
    return f"{total}-{live}-{len(list((folder / 'inbox').glob('*.md')))}"


def room_summary(folder):
    about = read_json(folder / "room.json") or {}
    runs = room_runs(folder)
    seats, working, changed, title, verdict = [], [], mtime(folder), "", None
    for run in runs:
        meta = read_json(run / "watch.json") or read_json(run / "meta.json") or {}
        seat = meta.get("seat") or "guest"
        if seat not in seats:
            seats.append(seat)
        if round_running(run):
            working.append(seat)
        try:
            changed = max([changed] + [e.stat().st_mtime for e in os.scandir(run)])
        except OSError:
            pass
        done = meta.get("rounds") if isinstance(meta.get("rounds"), list) else []
        if done and isinstance(done[-1], dict) and done[-1].get("verdict"):
            verdict = done[-1]["verdict"]
    if runs:
        first = (read_text(runs[0] / "r1-brief.md", 600) or "").strip().splitlines()
        title = next((l.strip("# ").strip() for l in first if l.strip()), "")
    for job in challenge_jobs(folder):
        for item in challenge_items(job):
            changed = max(changed, item["at"], mtime(job / "result.json"))
            if item.get("status") == "running":
                working.append(item["seat"])
    for extra in list(folder.glob("host-*.md")) + list((folder / "inbox").glob("*.md")):
        changed = max(changed, mtime(extra))
    return {"id": folder.resolve().relative_to(ROOT.resolve()).as_posix() or ".", "name": about.get("name") or folder.name,
            "title": title[:110], "seats": seats, "host": about.get("host"), "working": working,
            "verdict": verdict, "changed": changed}


def stop_rounds(folder):
    """Stop every round that is running in the room. Returns how many were stopped, and any trouble."""
    stopped, trouble = 0, []
    for run in room_runs(folder) + [job / "run" for job in challenge_jobs(folder)]:
        if not round_running(run):
            continue
        try:
            pid = int((run / "round.lock").read_text(encoding="utf-8").strip())
            if os.name == "nt":
                done = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=20)
                if done.returncode != 0:
                    trouble.append((done.stderr or done.stdout).decode("utf-8", "replace").strip()[:200])
                    continue
            else:
                if os.getpgid(pid) != pid:
                    trouble.append("Cannot stop a process in a shared process group.")
                    continue
                os.killpg(pid, 15)
            stopped += 1
        except (OSError, ValueError, subprocess.SubprocessError) as problem:
            trouble.append(str(problem)[:200])
    return stopped, "; ".join(trouble)


class Handler(BaseHTTPRequestHandler):
    server_version = "CouncilLive"

    def log_message(self, *_):
        pass

    def local(self):
        host = (self.headers.get("Host") or "").split(":")[0].strip("[]").lower()
        return host in ("127.0.0.1", "localhost", "::1")

    def send(self, code, body, kind="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; "
                         "script-src 'unsafe-inline'; connect-src 'self'; font-src 'self'; img-src 'self' data:; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.local():
            return self.send(403, {"error": "local only"})
        url = urlparse(self.path)
        query = parse_qs(url.query)
        if url.path == "/":
            return self.send(200, PAGE.replace("__TOKEN__", TOKEN)
                             .encode("utf-8"), "text/html; charset=utf-8")
        if url.path in ("/sky.png", "/dither.png"):
            return self.send(200, (UI / url.path[1:]).read_bytes(), "image/png")
        if url.path in ("/mono.woff2", "/hanken400.woff2", "/hanken600.woff2", "/hanken800.woff2"):
            return self.send(200, (UI / url.path[1:]).read_bytes(), "font/woff2")
        if url.path == "/api/rooms":
            rooms = sorted((room_summary(f) for f in find_rooms()), key=lambda r: -r["changed"])
            return self.send(200, {"rooms": rooms[:200]})
        if url.path == "/api/room":
            folder = room_folder((query.get("id") or [""])[0])
            if not folder:
                return self.send(404, {"error": "no such room"})
            now = stamp(folder)
            if (query.get("v") or [""])[0] == now:
                return self.send(200, {"same": True, "now": time.time()})
            return self.send(200, {"v": now, "now": time.time(), **room_state(folder)})
        self.send(404, {"error": "not found"})

    def do_POST(self):
        # Read what was sent before answering, even to refuse: closing with it unread resets the connection.
        try:
            length = max(0, int(self.headers.get("Content-Length") or 0))
        except ValueError:
            length = 0
        raw = self.rfile.read(min(length, 200_000))
        origin = self.headers.get("Origin")
        if not self.local() or (origin and urlparse(origin).hostname not in ("127.0.0.1", "localhost")):
            return self.send(403, {"error": "local only"})
        if not secrets.compare_digest(self.headers.get("X-Council-Token") or "", TOKEN):
            return self.send(403, {"error": "bad token"})
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            return self.send(400, {"error": "bad request"})
        if not isinstance(body, dict):
            return self.send(400, {"error": "bad request"})
        folder = room_folder(str(body.get("id") or ""))
        if not folder:
            return self.send(404, {"error": "no such room"})
        if self.path in ("/api/challenge/preview", "/api/challenge"):
            state = room_state(folder)
            target = body.get("target")
            if not isinstance(target, dict) or not any(item.get("challenge") == target for item in state["items"]):
                return self.send(409, {"error": "Message changed. Reopen the challenge."})
            if self.path == "/api/challenge/preview":
                # Older tabs advertised an excerpt-only call. Require the context-aware preview.
                if body.get("previewContext") is not True:
                    return self.send(409, {"error": "Refresh Council Live to preview the discussion first."})
                context = challenge.context_for(state, target)
                route = reviewer_for(state, target)
                if not route:
                    return self.send(409, {"error": "No reviewer available. Check your CLI logins and run Council setup."})
                token = offer_challenge(folder, target, route, context)
                return self.send(200, {**route, "context": context, "offer": token})
            concern = str(body.get("text") or "").strip()
            if len(concern) > 1000:
                return self.send(400, {"error": "Keep your concern to 1,000 characters."})
            if not start_challenge(folder, target, str(body.get("offer")), concern):
                return self.send(409, {"error": "Confirmation expired or already used. Reopen the challenge."})
            return self.send(202, {"ok": True})
        if self.path == "/api/say":
            text = str(body.get("text") or "").strip()
            if not text:
                return self.send(400, {"error": "empty"})
            inbox = folder / "inbox"
            inbox.mkdir(exist_ok=True)
            name = datetime.now().strftime("%Y%m%d-%H%M%S-%f-") + secrets.token_hex(2) + ".md"
            # Publish only complete notes to the host polling for *.md.
            tmp = inbox / (name + ".tmp")
            tmp.write_text(text[:20_000] + "\n", encoding="utf-8")
            tmp.replace(inbox / name)
            return self.send(200, {"ok": True, "name": name})
        if self.path == "/api/stop":
            stopped, trouble = stop_rounds(folder)
            return self.send(200, {"ok": stopped > 0 and not trouble, "stopped": stopped, "detail": trouble})
        self.send(404, {"error": "not found"})


UI = Path(__file__).with_name("watch")
PAGE = ((UI / "index.html").read_text(encoding="utf-8")
        .replace("/* GLASS */", (UI / "glass.css").read_text(encoding="utf-8")))


def main():
    global ROOT, WINDOWS_CLAUDE_LOGIN
    parser = argparse.ArgumentParser(description="Watch Council rooms live in the browser.")
    parser.add_argument("--root", help="folder that holds rooms (default: ~/.council/rooms, or COUNCIL_HOME/rooms)")
    parser.add_argument("--port", type=int, default=5879, help="port to try first (default 5879)")
    parser.add_argument("--demo", action="store_true", help="Open a scripted replay. No model calls.")
    parser.add_argument("--room", help="Open a specific room by id.")
    parser.add_argument("--no-open", action="store_true", help="do not open the browser")
    parser.add_argument("--windows-claude-login", action=argparse.BooleanOptionalAction,
                        help="Override the saved Windows Claude login preference for this viewer session.")
    args = parser.parse_args()
    WINDOWS_CLAUDE_LOGIN = args.windows_claude_login
    home = Path(os.environ.get("COUNCIL_HOME") or os.environ.get("JURY_HOME") or Path.home() / ".council")
    ROOT = Path(args.root).resolve() if args.root else (home / "rooms").resolve()
    server = None
    for port in range(args.port, args.port + 20):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
            break
        except OSError:
            continue
    if not server:
        sys.exit(f"council live: no free port from {args.port} to {args.port + 19}")
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    if args.demo:
        url += "?demo=1"
    elif args.room:
        url += "?room=" + quote(args.room)
    print(f"council live: {url}\nwatching {ROOT}\nCtrl+C to stop", flush=True)
    if not args.no_open:
        threading.Timer(0.4, webbrowser.open, [url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
