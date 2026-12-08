#!/usr/bin/env python3
"""Jury watch: one live chat room per task, in the browser.

    python watch.py [--root FOLDER] [--port N] [--no-open]

A room is every conversation the host has with its guests about one task (`ask.py --room`),
plus the host's own messages (`ask.py --say`) and the notes the user leaves from this page.
The page shows them as one timeline: the host asks, a guest works and answers, the host turns
to the next guest, the host gives its verdict.

Two things can be done from the page: leave a note for the host (written to the room's inbox/)
and stop the rounds that are running. Nothing else is ever written. Standard library only;
serves on 127.0.0.1 only.
"""
import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

TOKEN = secrets.token_urlsafe(24)
ROOT = Path.home() / ".jury" / "rooms"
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
    return (folder / "meta.json").is_file() or (folder / "r1-brief.md").is_file()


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
        if "room.json" in names or "meta.json" in names or "r1-brief.md" in names:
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


def round_running(folder):
    """True while the process named in round.lock is alive; a lock left by a crash does not count."""
    try:
        pid = int((folder / "round.lock").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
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


def run_rounds(folder, index):
    """The rounds of one conversation as chat items: the host's brief, then the guest's turn."""
    meta = read_json(folder / "meta.json") or {}
    seat = meta.get("seat") or "guest"
    done = meta.get("rounds") if isinstance(meta.get("rounds"), list) else []
    live = round_running(folder)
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
        status = ("done" if record.get("ok") else "failed") if record else ("running" if live else "stopped")
        items.append({"type": "ask", "key": f"{index}-b{number}", "at": started, "to": seat, "n": number,
                      "text": read_text(brief), "mode": record.get("mode")})
        items.append({"type": "turn", "key": f"{index}-a{number}", "at": started + 0.001, "seat": seat,
                      "run": index, "status": status, "steps": steps, "started": started,
                      "answer": read_text(folder / f"r{number}-answer.md"),
                      "verdict": record.get("verdict"), "seconds": record.get("seconds"),
                      "error": record.get("error"), "warning": record.get("warning"), "usage": record.get("usage"),
                      "model": record.get("model") or model or meta.get("model")})
        number += 1
    return seat, items


def room_state(folder):
    about = read_json(folder / "room.json") or {}
    items, seats = [], []
    for index, run in enumerate(room_runs(folder)):
        seat, rounds = run_rounds(run, index)
        items += rounds
        if rounds and seat not in seats:
            seats.append(seat)
    if not is_run(folder):
        for message in folder.glob("host-*.md"):
            items.append({"type": "host", "key": message.name, "at": mtime(message), "text": read_text(message)})
    for seen, notes in ((False, folder / "inbox"), (True, folder / "inbox" / "seen")):
        if notes.is_dir():
            for note in notes.glob("*.md"):
                items.append({"type": "note", "key": note.name, "at": mtime(note), "seen": seen,
                              "text": read_text(note, 20_000)})
    items.sort(key=lambda item: item["at"])
    working = [i["seat"] for i in items if i["type"] == "turn" and i["status"] == "running"]
    return {"name": about.get("name") or folder.name, "host": about.get("host"), "seats": seats,
            "items": items, "working": working}


def stamp(folder):
    """A cheap fingerprint of a room, so the page only redraws when something changed."""
    total, live = 0, ""
    places = [folder, folder / "inbox", folder / "inbox" / "seen", folder / "runs"]
    for run in room_runs(folder):
        if run != folder:
            places.append(run)
        live += "1" if round_running(run) else "0"
    for place in places:
        try:
            for entry in os.scandir(place):
                if entry.is_file():
                    info = entry.stat()
                    total += int(info.st_mtime * 1000) + info.st_size
        except OSError:
            pass
    return f"{total}-{live}"


def room_summary(folder):
    about = read_json(folder / "room.json") or {}
    runs = room_runs(folder)
    seats, working, changed, title, verdict = [], [], mtime(folder), "", None
    for run in runs:
        meta = read_json(run / "meta.json") or {}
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
    for extra in list(folder.glob("host-*.md")) + list((folder / "inbox").glob("*.md")):
        changed = max(changed, mtime(extra))
    return {"id": folder.resolve().relative_to(ROOT.resolve()).as_posix() or ".", "name": about.get("name") or folder.name,
            "title": title[:110], "seats": seats, "host": about.get("host"), "working": working,
            "verdict": verdict, "changed": changed}


def stop_rounds(folder):
    """Stop every round that is running in the room. Returns how many were stopped, and any trouble."""
    stopped, trouble = 0, []
    for run in room_runs(folder):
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
                os.killpg(os.getpgid(pid), 15)
            stopped += 1
        except (OSError, ValueError, subprocess.SubprocessError) as problem:
            trouble.append(str(problem)[:200])
    return stopped, "; ".join(trouble)


class Handler(BaseHTTPRequestHandler):
    server_version = "JuryWatch"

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
                         "script-src 'unsafe-inline'; connect-src 'self'; img-src data:")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if not self.local():
            return self.send(403, {"error": "local only"})
        url = urlparse(self.path)
        query = parse_qs(url.query)
        if url.path == "/":
            return self.send(200, PAGE.replace("__TOKEN__", TOKEN).replace("__ROOT__", json.dumps(str(ROOT))[1:-1])
                             .encode("utf-8"), "text/html; charset=utf-8")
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
        if not secrets.compare_digest(self.headers.get("X-Jury-Token") or "", TOKEN):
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
        if self.path == "/api/say":
            text = str(body.get("text") or "").strip()
            if not text:
                return self.send(400, {"error": "empty"})
            inbox = folder / "inbox"
            inbox.mkdir(exist_ok=True)
            name = datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2) + ".md"
            (inbox / name).write_text(text[:20_000] + "\n", encoding="utf-8")
            return self.send(200, {"ok": True, "name": name})
        if self.path == "/api/stop":
            stopped, trouble = stop_rounds(folder)
            return self.send(200, {"ok": stopped > 0 and not trouble, "stopped": stopped, "detail": trouble})
        self.send(404, {"error": "not found"})


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Jury watch</title>
<style>
:root{--bg:#07090c;--panel:#0d1117;--line:#1c2430;--ink:#e9eef4;--soft:#93a0b0;--faint:#566170;
--claude:#d97757;--codex:#10a37f;--gemini:#4c8df6;--you:#e9c46a;--bad:#f0616d;--ok:#3fb950;
--mono:ui-monospace,SFMono-Regular,"Cascadia Code",Menlo,Consolas,"Liberation Mono",monospace}
*{box-sizing:border-box}html,body{height:100%}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 var(--mono);display:grid;grid-template-columns:300px 1fr;
background-image:linear-gradient(rgba(255,255,255,.018) 1px,transparent 1px);background-size:100% 3px}
aside{border-right:1px solid var(--line);background:var(--panel);overflow:auto;height:100vh;position:sticky;top:0}
.brand{padding:18px 18px 12px;border-bottom:1px solid var(--line)}
.brand pre{margin:0;font:700 11px/1.05 var(--mono);color:var(--ink);letter-spacing:0}
.brand pre b{color:var(--claude)}.brand pre i{color:var(--codex);font-style:normal}.brand pre u{color:var(--gemini);text-decoration:none}
.brand small{display:block;margin-top:10px;color:var(--faint);font-size:11px;letter-spacing:.14em;text-transform:uppercase}
.run{display:block;width:100%;text-align:left;background:none;border:0;border-bottom:1px solid var(--line);color:inherit;
font:inherit;padding:13px 16px 13px 14px;cursor:pointer;border-left:3px solid transparent}
.run:hover{background:#111823}.run.on{background:#121a26;border-left-color:var(--c)}
.run .who{font-size:11px;letter-spacing:.16em;text-transform:uppercase;color:var(--c);display:flex;gap:8px;align-items:center}
.run .what{font-size:13.5px;color:var(--ink);margin-top:3px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.run .meta{font-size:11px;color:var(--faint);margin-top:4px}
.dot{width:8px;height:8px;border-radius:50%;background:var(--c);display:inline-block}.who i{font-style:normal;color:var(--c)}.work .now{color:var(--soft);font-weight:400;letter-spacing:0;text-transform:none;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:46%}.msg.host .body{background:#10151d}.to{color:var(--c2);font-weight:700}
.live .dot{animation:pulse 1.1s ease-in-out infinite}
main{min-width:0;display:flex;flex-direction:column;height:100vh}
header{padding:14px 26px;border-bottom:1px solid var(--line);display:flex;gap:16px;align-items:center;background:rgba(13,17,23,.9)}
header h1{font-size:15px;margin:0;font-weight:600;flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.chip{font-size:11px;letter-spacing:.14em;text-transform:uppercase;border:1px solid var(--line);color:var(--soft);padding:4px 9px;border-radius:3px;white-space:nowrap}
.chip.live{color:var(--bg);background:var(--c);border-color:var(--c);font-weight:700}
#feed{flex:1;overflow:auto;padding:26px 26px 30px;scroll-behavior:smooth}
.msg{display:grid;grid-template-columns:92px 1fr;gap:18px;margin:0 0 26px;max-width:1040px}.msg.fresh{animation:in .3s ease-out}
.mark{color:var(--c);text-align:center;user-select:none}
.mark pre{margin:0;font:700 12px/1.12 var(--mono);text-shadow:0 0 14px color-mix(in srgb,var(--c) 55%,transparent)}
.mark span{display:block;font-size:10.5px;letter-spacing:.18em;margin-top:6px;text-transform:uppercase}
.body{border:1px solid var(--line);border-left:3px solid var(--c);background:var(--panel);border-radius:4px;min-width:0}
.top{display:flex;gap:10px;align-items:center;padding:9px 14px;border-bottom:1px solid var(--line);font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--soft);flex-wrap:wrap}
.top b{color:var(--c);font-weight:700}.top .sp{flex:1}
.badge{padding:2px 8px;border-radius:3px;font-weight:700;letter-spacing:.12em}
.badge.ok{background:var(--ok);color:#04130a}.badge.rev{background:var(--you);color:#1d1503}.badge.bad{background:var(--bad);color:#1c0407}
.text{padding:14px 18px;overflow-wrap:anywhere;font-size:15.5px}
.text.fold{max-height:290px;overflow:hidden;-webkit-mask-image:linear-gradient(#000 70%,transparent)}
.more{display:block;width:100%;background:none;border:0;border-top:1px solid var(--line);color:var(--soft);font:11px var(--mono);letter-spacing:.16em;text-transform:uppercase;padding:8px;cursor:pointer}
.more:hover{color:var(--ink)}
.text h1,.text h2,.text h3{font-size:16px;margin:1.1em 0 .4em;color:#fff}.text h1{font-size:18px}
.text p{margin:.55em 0}.text ul,.text ol{margin:.5em 0;padding-left:1.4em}.text li{margin:.2em 0}
.text code{background:#151d29;border:1px solid var(--line);border-radius:3px;padding:0 5px;font-size:.93em;color:#c9d6e6}
.text pre{background:#05070a;border:1px solid var(--line);border-radius:4px;padding:11px 13px;overflow:auto;font-size:13.5px}
.text pre code{background:none;border:0;padding:0}
.text blockquote{border-left:3px solid var(--line);margin:.6em 0;padding:.1em 0 .1em 14px;color:var(--soft)}
.text table{border-collapse:collapse;font-size:14px;display:block;overflow:auto;margin:.6em 0}
.text th,.text td{border:1px solid var(--line);padding:5px 10px;text-align:left;vertical-align:top}.text th{color:#fff;background:#111823}
.text a{color:var(--gemini)}.text hr{border:0;border-top:1px solid var(--line);margin:1em 0}
.steps{padding:10px 18px 12px;font-size:14px;border-top:1px solid var(--line)}
.steps summary{cursor:pointer;color:var(--soft);font-size:11px;letter-spacing:.16em;text-transform:uppercase}
.step{display:grid;grid-template-columns:22px 62px 1fr;gap:6px;padding:2px 0;color:var(--soft)}.step.fresh{animation:in .25s ease-out}
.step .k{color:var(--faint);text-transform:uppercase;font-size:11px;letter-spacing:.12em;padding-top:3px}
.step .t{color:var(--ink);overflow-wrap:anywhere;white-space:pre-wrap}
.step.no .t,.step.no .g{color:var(--bad)}.step.run .g{color:var(--c)}.step.say .t{color:var(--soft);font-style:italic}
.work{display:flex;gap:12px;align-items:center;padding:12px 18px;color:var(--c);font-weight:700;letter-spacing:.14em;text-transform:uppercase;font-size:12px;border-top:1px solid var(--line)}
.scan{flex:1;height:2px;background:linear-gradient(90deg,transparent,var(--c),transparent);background-size:40% 100%;background-repeat:no-repeat;animation:scan 1.5s linear infinite}
.cur{display:inline-block;width:9px;height:17px;background:var(--c);vertical-align:-3px;animation:blink 1s steps(1) infinite}
.err{padding:10px 18px;color:var(--bad);border-top:1px solid var(--line);font-size:13.5px}.warn{padding:10px 18px;color:var(--you);border-top:1px solid var(--line);font-size:13.5px}
footer{border-top:1px solid var(--line);padding:14px 26px;display:flex;gap:12px;background:var(--panel);align-items:flex-end}
footer textarea{flex:1;background:#05070a;color:var(--ink);border:1px solid var(--line);border-radius:4px;font:15px/1.4 var(--mono);padding:10px 12px;resize:none;height:46px;max-height:180px}
footer textarea:focus{outline:1px solid var(--you);border-color:var(--you)}
button.act{font:700 12px var(--mono);letter-spacing:.16em;text-transform:uppercase;border-radius:4px;padding:0 18px;height:46px;cursor:pointer;border:1px solid var(--you);background:var(--you);color:#1d1503}
button.act:disabled{opacity:.35;cursor:default}button.stop{border-color:var(--bad);background:transparent;color:var(--bad)}
.empty{color:var(--faint);padding:60px 26px;max-width:640px}.empty pre{color:var(--soft);font:700 13px/1.1 var(--mono)}
@keyframes in{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
@keyframes blink{50%{opacity:0}}@keyframes pulse{50%{opacity:.25}}@keyframes scan{from{background-position:-40% 0}to{background-position:140% 0}}
@media (prefers-reduced-motion:reduce){*{animation:none!important;scroll-behavior:auto!important}}
@media (max-width:820px){body{grid-template-columns:1fr}aside{height:auto;max-height:34vh;position:static}.msg{grid-template-columns:1fr}.mark{display:none}}
</style></head><body>
<aside><div class="brand"><pre>
<b>     ██</b> <i>██  ██</i> <u>█████ </u> ██  ██
<b>     ██</b> <i>██  ██</i> <u>██  ██</u> ██  ██
<b>     ██</b> <i>██  ██</i> <u>█████ </u>  ████
<b>██   ██</b> <i>██  ██</i> <u>██ ██ </u>   ██
<b> █████ </b> <i> ████ </i> <u>██  ██</u>   ██   </pre><small>watch &middot; the jury advises, you decide</small></div><div id="rooms"></div></aside>
<main><header><h1 id="title">no room yet</h1><span class="chip" id="state"></span></header>
<div id="feed"></div>
<footer><textarea id="say" placeholder="Butt in: leave a note in the room. The host reads it before its next move. Enter to send, Shift+Enter for a new line."></textarea>
<button class="act" id="send" disabled>send</button><button class="act stop" id="stop" hidden>stop round</button></footer></main>
<script>
const TOKEN="__TOKEN__",ROOT="__ROOT__";
const SEATS={claude:{c:"var(--claude)",name:"Claude",art:"  /\\  \n /  \\ \n/_/\\_\\"},
 codex:{c:"var(--codex)",name:"Codex",art:"+----+\n| >_ |\n+----+"},
 gemini:{c:"var(--gemini)",name:"Gemini",art:" .--. \n( () )\n '--' "},
 guest:{c:"var(--soft)",name:"Guest",art:"+----+\n| ?? |\n+----+"},
 host:{c:"var(--ink)",name:"Host",art:"[====]\n| :: |\n[____]"},
 you:{c:"var(--you)",name:"You",art:"  o  \n /|\\ \n / \\ "}};
let current=null,version="",skew=0,open={},steps={},last=null,seen=new Set(),seenSteps={},liveSeen=new Set();
const $=id=>document.getElementById(id);
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
function inline(s){return esc(s).replace(/`([^`]+)`/g,"<code>$1</code>").replace(/\*\*([^*]+)\*\*/g,"<b>$1</b>")
 .replace(/(^|[\s(])\*([^*\s][^*]*)\*/g,"$1<i>$2</i>").replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g,'<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
 .replace(/\[([^\]]+)\]\([^)]*\)/g,"$1")}
function md(src){const L=String(src||"").replace(/\r/g,"").split("\n");let o="",i=0;
 while(i<L.length){let l=L[i];
  if(/^```/.test(l)){let b=[];i++;while(i<L.length&&!/^```/.test(L[i]))b.push(L[i++]);i++;o+="<pre><code>"+esc(b.join("\n"))+"</code></pre>";continue}
  if(/^\s*\|.*\|\s*$/.test(l)&&i+1<L.length&&/^\s*\|[\s:|-]+\|\s*$/.test(L[i+1])){const row=x=>x.trim().replace(/^\||\|$/g,"").split("|");
   o+="<table><tr>"+row(l).map(c=>"<th>"+inline(c.trim())+"</th>").join("")+"</tr>";i+=2;
   while(i<L.length&&/^\s*\|.*\|\s*$/.test(L[i]))o+="<tr>"+row(L[i++]).map(c=>"<td>"+inline(c.trim())+"</td>").join("")+"</tr>";o+="</table>";continue}
  let m;if(m=l.match(/^(#{1,4})\s+(.*)/)){const n=Math.min(m[1].length,3);o+=`<h${n}>${inline(m[2])}</h${n}>`;i++;continue}
  if(/^\s*(---+|\*\*\*+)\s*$/.test(l)){o+="<hr>";i++;continue}
  if(/^\s*>/.test(l)){let b=[];while(i<L.length&&/^\s*>/.test(L[i]))b.push(L[i++].replace(/^\s*>\s?/,""));o+="<blockquote>"+md(b.join("\n"))+"</blockquote>";continue}
  if(/^\s*([-*+]|\d+[.)])\s+/.test(l)){const ord=/^\s*\d/.test(l);o+=ord?"<ol>":"<ul>";
   while(i<L.length&&(/^\s*([-*+]|\d+[.)])\s+/.test(L[i])||(/^\s{2,}\S/.test(L[i])&&L[i].trim()))){
    if(/^\s*([-*+]|\d+[.)])\s+/.test(L[i]))o+="<li>"+inline(L[i].replace(/^\s*([-*+]|\d+[.)])\s+/,""));else o+="<br>"+inline(L[i].trim());i++}
   o+=ord?"</ol>":"</ul>";continue}
  if(!l.trim()){i++;continue}
  let p=[];while(i<L.length&&L[i].trim()&&!/^(```|#{1,4}\s|\s*>|\s*([-*+]|\d+[.)])\s)/.test(L[i]))p.push(L[i++]);o+="<p>"+p.map(inline).join("<br>")+"</p>"}
 return o}
const seatOf=k=>SEATS[k]?k:"guest";
const mark=(k,label)=>{const s=SEATS[k]||SEATS.guest;return `<div class="mark"><pre>${esc(s.art)}</pre><span>${esc(label||s.name)}</span></div>`};
const clock=s=>{s=Math.max(0,Math.floor(s));return (s>=60?Math.floor(s/60)+"m ":"")+String(s%60).padStart(s>=60?2:1,"0")+"s"};
const num=n=>n>=1e6?(n/1e6).toFixed(1)+"M":n>=1e3?Math.round(n/1e3)+"k":String(n);
function tokens(u){if(!u)return"";const i=(u.input_tokens||0),o=(u.output_tokens||0);return i||o?`${num(i)} in / ${num(o)} out`:""}
const GLYPH={read:"▸",cmd:"$",write:"✎",web:"◎",agent:"◈",tool:"·",say:"“"};
function stepRow(s,fresh){return `<div class="step ${s.state||""} ${s.kind} ${fresh?"fresh":""}"><span class="g">${s.state==="no"?"✕":s.state==="run"?"◌":GLYPH[s.kind]||"·"}</span><span class="k">${esc(s.state==="no"?"refused":s.kind)}</span><span class="t">${esc(s.text)}</span></div>`}
function box(key,cls,who,color,top,inner){const fresh=!seen.has(key);seen.add(key);return `<div class="msg ${cls} ${fresh?"fresh":""}" style="--c:${color}">${who}<div class="body"><div class="top">${top}</div>${inner}</div></div>`}
function fold(id,html,long){const o=open[id];return `<div class="text ${long&&!o?"fold":""}">${html}</div>`+(long?`<button class="more" data-fold="${esc(id)}">${o?"show less":"show all"}</button>`:"")}
function draw(d){const hostKey=SEATS[d.host]&&d.host!=="guest"?d.host:"host",H=SEATS[hostKey],hostLabel=hostKey==="host"?"Host":H.name+" · host";let h="";
 d.items.forEach(m=>{
  if(m.type==="ask"){const S=SEATS[seatOf(m.to)];
   h+=box(m.key,"host",mark(hostKey,hostLabel),H.c,`<b>${esc(H.name)}</b> to <span class="to" style="--c2:${S.c}">${esc(S.name)}</span><span class="sp"></span>${m.n>1?"round "+m.n+" · ":""}${m.mode?esc(m.mode==="write"?"can write":"read-only"):""}`,
    fold(m.key,md(m.text),(m.text||"").length>900))}
  else if(m.type==="host"){h+=box(m.key,"host",mark(hostKey,hostLabel),H.c,`<b>${esc(H.name)}</b> to the room`,fold(m.key,md(m.text),(m.text||"").length>2600))}
  else if(m.type==="note"){h+=box(m.key,"",mark("you"),"var(--you)",`<b>you</b> butting in<span class="sp"></span><span>${m.seen?"read by the host":"waiting for the host"}</span>`,`<div class="text">${md(m.text)}</div>`)}
  else{const seat=seatOf(m.seat),S=SEATS[seat];let top=`<b>${esc(S.name)}</b>${m.model?" · "+esc(m.model):""}<span class="sp"></span>`;
   if(m.verdict)top+=`<span class="badge ${m.verdict==="APPROVED"?"ok":"rev"}">${esc(m.verdict)}</span>`;
   if(m.status==="failed")top+=`<span class="badge bad">failed</span>`;if(m.status==="stopped")top+=`<span class="badge bad">stopped</span>`;
   if(m.seconds)top+=`<span>${clock(m.seconds)}</span>`;const t=tokens(m.usage);if(t)top+=`<span>${t}</span>`;
   let inner="";const had=seenSteps[m.key]??m.steps.length;seenSteps[m.key]=m.steps.length;
   if(m.status==="running"){const from=Math.max(0,m.steps.length-14),now=[...m.steps].reverse().find(s=>s.state==="run");
    inner+=`<div class="steps">${m.steps.slice(from).map((s,i)=>stepRow(s,from+i>=had)).join("")||'<div class="step"><span class="g">◌</span><span class="k">start</span><span class="t">reading the brief</span></div>'}</div>
    <div class="work"><span>${esc(S.name)} is working</span>${now?`<span class="now">${esc(now.text)}</span>`:""}<span class="scan"></span><span>${m.steps.length} steps</span><span data-since="${m.started||0}">0s</span><span class="cur"></span></div>`}
   else{if(m.answer)inner+=fold(m.key,md(m.answer),m.answer.length>2600);
    if(m.error)inner+=`<div class="err">✕ ${esc(m.error)}</div>`;if(m.warning)inner+=`<div class="warn">! ${esc(m.warning)}</div>`;
    if(m.steps.length)inner+=`<details class="steps" data-steps="${esc(m.key)}" ${steps[m.key]?"open":""}><summary>activity · ${m.steps.length} steps</summary>${m.steps.map(s=>stepRow(s,false)).join("")}</details>`;
    if(!m.answer&&!m.error)inner+=`<div class="err">no answer was saved for this round</div>`}
   h+=box(m.key,"",mark(seat),S.c,top,inner)}});
 if(!d.items.length)h=`<div class="empty">Nothing in this room yet.</div>`;
 const feed=$("feed"),near=feed.scrollHeight-feed.scrollTop-feed.clientHeight<160;feed.innerHTML=h;if(near)feed.scrollTop=feed.scrollHeight;
 const st=$("state"),w=[...new Set(d.working)].map(s=>SEATS[seatOf(s)].name);
 st.textContent=w.length?w.join(" + ")+(w.length>1?" are":" is")+" working":d.items.length?"idle":"";st.className="chip"+(w.length?" live":"");
 st.style.setProperty("--c",w.length?SEATS[seatOf(d.working[0])].c:"var(--soft)");
 const b=$("stop");b.hidden=!w.length;if(!armed)b.textContent=w.length>1?"stop rounds":"stop round";tick()}
function tick(){document.querySelectorAll("[data-since]").forEach(e=>{const s=+e.dataset.since;if(s)e.textContent=clock(Date.now()/1000+skew-s)})}
async function get(u){const r=await fetch(u,{cache:"no-store"});return r.json()}
async function loadRooms(){let d;try{d=await get("/api/rooms")}catch(e){return}
 const el=$("rooms");if(!d.rooms.length){el.innerHTML=`<div class="empty" style="padding:22px 16px">No rooms under<br>${esc(ROOT)}<br><br>Start a jury conversation and it appears here.</div>`;return}
 const fresh=d.rooms.find(r=>r.working.length&&!liveSeen.has(r.id));d.rooms.forEach(r=>{if(r.working.length)liveSeen.add(r.id);else liveSeen.delete(r.id)});
 if(!current||!d.rooms.some(r=>r.id===current))pick((d.rooms.find(r=>r.working.length)||d.rooms[0]).id);
 else if(fresh&&fresh.id!==current&&!$("say").value)pick(fresh.id);
 el.innerHTML=d.rooms.map(r=>{const who=[r.host&&SEATS[r.host]?r.host:null,...r.seats].filter(Boolean),c=r.working.length?SEATS[seatOf(r.working[0])].c:"var(--soft)";
  return `<button class="run ${r.id===current?"on":""} ${r.working.length?"live":""}" style="--c:${c}" data-room="${esc(r.id)}">
  <div class="who">${r.working.length?'<span class="dot"></span>':""}${who.map(s=>`<i style="--c:${SEATS[seatOf(s)].c}">${esc(SEATS[seatOf(s)].name)}</i>`).join('<span style="color:var(--faint)">+</span>')}${r.working.length?" · live":r.verdict?" · "+esc(r.verdict.toLowerCase()):""}</div>
  <div class="what">${esc(r.title||r.name)}</div><div class="meta">${esc(r.name)} · ${esc(new Date(r.changed*1000).toLocaleString([], {month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"}))}</div></button>`}).join("");
 const now=d.rooms.find(r=>r.id===current);if(now)$("title").textContent=now.title||now.name}
function pick(id){current=id;version="";open={};steps={};seen=new Set();seenSteps={};$("send").disabled=false;loadRoom()}
async function loadRoom(){if(!current)return;const asked=current;let d;try{d=await get(`/api/room?id=${encodeURIComponent(asked)}&v=${encodeURIComponent(version)}`)}catch(e){return}
 if(d.error||asked!==current)return;skew=d.now-Date.now()/1000;if(d.same)return;version=d.v;last=d;draw(d)}
async function post(path,body){const r=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json","X-Jury-Token":TOKEN},body:JSON.stringify(body)});return r.json()}
async function send(){const t=$("say").value.trim();if(!t||!current)return;$("send").disabled=true;try{await post("/api/say",{id:current,text:t});$("say").value="";version="";await loadRoom();$("feed").scrollTop=$("feed").scrollHeight}finally{$("send").disabled=false}}
document.addEventListener("click",e=>{const r=e.target.closest("[data-room]");if(r){pick(r.dataset.room);loadRooms();return}
 const f=e.target.closest("[data-fold]");if(f){open[f.dataset.fold]=!open[f.dataset.fold];if(last)draw(last);return}});
document.addEventListener("toggle",e=>{const s=e.target.closest&&e.target.closest("[data-steps]");if(s)steps[s.dataset.steps]=s.open},true);
$("send").onclick=send;$("say").addEventListener("keydown",e=>{if(e.key==="Enter"&&!e.shiftKey){e.preventDefault();send()}});
let armed=0;$("stop").onclick=async()=>{if(!current)return;const b=$("stop");if(!armed){armed=Date.now();b.textContent="click again to stop";setTimeout(()=>{if(armed){armed=0;if(last)draw(last)}},4000);return}
 armed=0;b.textContent="stopping";const r=await post("/api/stop",{id:current});if(!r.ok)b.textContent="could not stop";version="";loadRoom()};
loadRooms();setInterval(loadRooms,2500);setInterval(loadRoom,900);setInterval(tick,1000);
</script></body></html>
"""


def main():
    global ROOT
    parser = argparse.ArgumentParser(description="Watch Jury rooms live in the browser.")
    parser.add_argument("--root", help="folder that holds rooms (default: ~/.jury/rooms, or JURY_HOME/rooms)")
    parser.add_argument("--port", type=int, default=5879, help="port to try first (default 5879, J-U-R-Y on a phone keypad)")
    parser.add_argument("--no-open", action="store_true", help="do not open the browser")
    args = parser.parse_args()
    home = Path(os.environ.get("JURY_HOME") or Path.home() / ".jury")
    ROOT = Path(args.root).resolve() if args.root else (home / "rooms").resolve()
    server = None
    for port in range(args.port, args.port + 20):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
            break
        except OSError:
            continue
    if not server:
        sys.exit(f"jury watch: no free port from {args.port} to {args.port + 19}")
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"jury watch: {url}\nwatching {ROOT}\nCtrl+C to stop", flush=True)
    if not args.no_open:
        threading.Timer(0.4, webbrowser.open, [url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
