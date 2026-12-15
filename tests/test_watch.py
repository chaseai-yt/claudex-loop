"""Tests for the live viewer (watch.py) and the room support in ask.py. No model calls."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"skills/council/scripts/{name}.py")
    module = importlib.util.module_from_spec(spec)
    with patch.object(sys, "path", sys.path.copy()):
        spec.loader.exec_module(module)
    return module


watch = load("watch")
ask = load("ask")

CODEX_EVENTS = [
    {"type": "item.started", "item": {"id": "i1", "type": "command_execution", "command": "git status"}},
    {"type": "item.completed", "item": {"id": "i1", "type": "command_execution", "command": "git status",
                                        "exit_code": 0}},
    {"type": "item.completed", "item": {"id": "i2", "type": "command_execution", "command": "cat nope",
                                        "exit_code": 1}},
]
GEMINI_EVENTS = [
    {"event": "init", "init": {"model": "gemini-test"}},
    {"event": "step_update", "step_update": {"step_index": 1, "state": "DONE", "tool_name": "read_file",
                                             "tool_info": {"parameters": {"Path": "C:/a/b/c/d.py"}}}},
]


def make_run(folder, seat, rounds, events=(), lock_pid=None):
    """A run folder as ask.py leaves it. `rounds` is a list of (when, seconds, answer or None)."""
    folder.mkdir(parents=True)
    record = []
    for number, (when, seconds, answer) in enumerate(rounds, 1):
        (folder / f"r{number}-brief.md").write_text(f"Brief {number} for {seat}\n", encoding="utf-8")
        (folder / f"r{number}-events.jsonl").write_text(
            "".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        if answer is not None:
            (folder / f"r{number}-answer.md").write_text(answer, encoding="utf-8")
            record.append({"round": number, "when": when, "seconds": seconds, "ok": True, "mode": "read",
                           "verdict": "APPROVED" if "APPROVED" in answer else None})
    (folder / "meta.json").write_text(json.dumps({"seat": seat, "rounds": record}), encoding="utf-8")
    if lock_pid is not None:
        (folder / "round.lock").write_text(str(lock_pid), encoding="utf-8")
    return folder


class WatchCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.rooms = self.base / "rooms"
        self.rooms.mkdir()
        root = patch.object(watch, "ROOT", self.rooms)
        root.start()
        self.addCleanup(root.stop)

    def room(self, name, runs, host="claude"):
        folder = self.rooms / name
        (folder / "runs").mkdir(parents=True)
        (folder / "room.json").write_text(json.dumps({"name": name, "host": host}), encoding="utf-8")
        for index, run in enumerate(runs):
            (folder / "runs" / f"{index}.txt").write_text(run.as_posix(), encoding="utf-8")
        return folder


class RoomTests(WatchCase):
    def test_two_guests_and_the_host_come_back_as_one_timeline_in_time_order(self):
        gemini = make_run(self.base / "g", "gemini", [("2026-01-01T10:10:00", 600, "Gemini says no.")],
                          GEMINI_EVENTS)
        codex = make_run(self.base / "c", "codex", [("2026-01-01T10:30:00", 300, "Fine.\n\nVERDICT: APPROVED")],
                         CODEX_EVENTS)
        folder = self.room("task", [gemini, codex])
        (folder / "host-1.md").write_text("My verdict.", encoding="utf-8")
        state = watch.room_state(folder)
        self.assertEqual(state["host"], "claude")
        self.assertEqual(state["seats"], ["gemini", "codex"])
        self.assertEqual([(i["type"], i.get("to") or i.get("seat")) for i in state["items"]],
                         [("ask", "gemini"), ("turn", "gemini"), ("ask", "codex"), ("turn", "codex"), ("host", None)])
        turns = [i for i in state["items"] if i["type"] == "turn"]
        self.assertEqual(turns[0]["model"], "gemini-test")
        self.assertEqual(turns[0]["steps"][0]["text"], "b/c/d.py")
        self.assertEqual(turns[1]["verdict"], "APPROVED")
        self.assertEqual([s["state"] for s in turns[1]["steps"]], ["ok", "no"])
        self.assertEqual(state["working"], [])

    def test_a_run_folder_on_its_own_is_a_room_of_one(self):
        make_run(self.rooms / "lone", "codex", [("2026-01-01T10:00:00", 5, "Done.")])
        rooms = watch.find_rooms()
        self.assertEqual([r.name for r in rooms], ["lone"])
        self.assertEqual(len(watch.room_state(rooms[0])["items"]), 2)
        self.assertEqual(watch.room_summary(rooms[0])["seats"], ["codex"])

    def test_notes_show_as_waiting_until_the_host_has_taken_them(self):
        folder = self.room("task", [])
        (folder / "inbox" / "seen").mkdir(parents=True)
        (folder / "inbox" / "new.md").write_text("look at this", encoding="utf-8")
        (folder / "inbox" / "seen" / "old.md").write_text("earlier", encoding="utf-8")
        notes = {i["text"]: i["seen"] for i in watch.room_state(folder)["items"]}
        self.assertEqual(notes, {"look at this": False, "earlier": True})

    def test_failed_review_never_shows_an_approval(self):
        run = self.base / "formal"
        run.mkdir()
        (run / "watch.json").write_text(json.dumps({"mode": "review", "at": 123, "seat": "codex"}))
        (run / "result.json").write_text(json.dumps({"status": "failed", "response": {"verdict": "APPROVED"},
                                                    "error": "Plan changed during review."}))
        turn = watch.room_state(self.room("task", [run]))["items"][-1]
        self.assertEqual(turn["status"], "failed")
        self.assertIsNone(turn["verdict"])
        self.assertIsNone(turn["review"])

    def test_seen_note_invalidates_poll_version_and_stays_visible(self):
        folder = self.room("read", [])
        with patch.dict(os.environ, {"COUNCIL_HOME": str(self.base)}):
            (folder / "inbox").mkdir()
            (folder / "inbox" / "a.md").write_text("One more test")
            before = watch.stamp(folder)
            self.assertEqual(ask.take_notes("read"), ["One more test"])
            self.assertNotEqual(before, watch.stamp(folder))
            self.assertTrue(watch.room_state(folder)["items"][0]["seen"])

    def test_finalizing_is_not_reported_as_a_crash(self):
        run = make_run(self.base / "saving", "gemini", [("", 0, None)])
        room = self.room("saving", [run])
        pid = run / "host.pid"
        pid.write_text(str(os.getpid()), encoding="utf-8")
        stamp = watch.stamp(room)
        state = watch.room_state(room)
        self.assertEqual(state["items"][-1]["status"], "pending")
        self.assertEqual(watch.stop_rounds(room), (0, ""))
        pid.unlink()
        self.assertNotEqual(stamp, watch.stamp(room))
        self.assertEqual(watch.room_state(room)["items"][-1]["status"], "stopped")

    def test_a_lock_left_by_a_dead_process_does_not_count_as_running(self):
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        run = make_run(self.base / "r", "codex", [("", 0, None)], lock_pid=dead.pid)
        folder = self.room("task", [run])
        state = watch.room_state(folder)
        self.assertEqual(state["working"], [])
        self.assertEqual(state["items"][-1]["status"], "stopped")

    def test_a_running_round_is_live_and_stop_ends_it(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"],
                                 **({} if os.name == "nt" else {"start_new_session": True}))
        self.addCleanup(lambda: child.poll() is None and child.kill())
        run = make_run(self.base / "r", "codex", [("", 0, None)], CODEX_EVENTS, lock_pid=child.pid)
        folder = self.room("task", [run])
        before = watch.stamp(folder)
        self.assertEqual(watch.room_state(folder)["working"], ["codex"])
        self.assertEqual(watch.room_summary(folder)["working"], ["codex"])
        stopped, trouble = watch.stop_rounds(folder)
        self.assertEqual((stopped, trouble), (1, ""))
        child.wait(timeout=20)
        self.assertEqual(watch.room_state(folder)["working"], [])
        self.assertNotEqual(watch.stamp(folder), before)
        self.assertTrue((run / "r1-brief.md").is_file(), "stopping never deletes run files")

    def test_ids_from_the_page_never_reach_outside_the_root(self):
        make_run(self.base / "outside", "codex", [("2026-01-01T10:00:00", 5, "x")])
        self.room("task", [])
        self.assertIsNotNone(watch.room_folder("task"))
        for bad in ("../outside", "..", "", "task/../../outside", str(self.base / "outside"), "missing"):
            self.assertIsNone(watch.room_folder(bad), bad)

    def test_a_listed_run_that_is_not_a_run_folder_is_ignored(self):
        (self.base / "plain").mkdir()
        (self.base / "plain" / "secret.txt").write_text("no", encoding="utf-8")
        folder = self.room("task", [self.base / "plain", self.base / "gone"])
        self.assertEqual(watch.room_runs(folder), [])


class ChallengeContextTests(WatchCase):
    def test_two_positions_and_their_evidence_are_present_without_model_names(self):
        run = make_run(self.base / "r", "gemini", [
            ("2026-01-01T10:00:00", 3, "No, Codex. Two windows can still pay."),
            ("2026-01-01T10:01:00", 3, "Use a unique order key. Two windows reproduced it."),
            ("2026-01-01T10:02:00", 3, "Later answer")], GEMINI_EVENTS)
        (run / "r1-brief.md").write_text("Gemini, how do we prevent two charges?", encoding="utf-8")
        (run / "r2-brief.md").write_text("I favor a disabled button. It passed 500 clicks.", encoding="utf-8")
        state = watch.room_state(self.room("task", [run], host="codex"))
        selected = state["items"][3]["challenge"]
        state["items"][1:1] = [
            {"type": "note", "text": "private note"},
            {"type": "turn", "outside": True, "answer": "prior challenge"},
            {"type": "turn", "status": "failed", "answer": "failed draft"},
        ]
        ctx = watch.challenge.context_for(state, selected)
        self.assertEqual([m["speaker"] for m in ctx["discussion"]], ["A", "B", "A"])
        self.assertEqual(ctx["selected"]["speaker"], "B")
        brief = watch.challenge.brief(ctx, "")
        for word in ["two charges", "Two windows", "500 clicks", "unique order key", "TIEBREAK", "CHECK"]:
            self.assertIn(word, brief)
        for word in ["codex", "gemini", "private note", "failed draft", "prior challenge", "later answer",
                     "brief 3", "read_file", "readme.md"]:
            self.assertNotIn(word, brief.lower())
        self.assertEqual(json.loads(brief.splitlines()[-1]), {**ctx, "concern": ""})

    def test_loop_evidence_and_limitations_without_plan_logs_or_user_notes(self):
        run = self.base / "review"
        run.mkdir()
        (run / "watch.json").write_text(json.dumps({
            "mode": "review", "seat": "codex", "at": 100, "message": "Keep the same API. Is a lock enough?"}))
        (run / "prompt.txt").write_text("private plan and diff")
        (run / "result.json").write_text(json.dumps({
            "status": "completed", "user_notes": ["host only"], "response": {
                "summary": "The lock is local.", "verdict": "REVISE",
                "findings": [{"id": "F1", "severity": "high", "path": "/private/local/path",
                              "evidence": "Two workers can both commit.", "fix": "Add a unique constraint."}],
                "limitations": ["Not tested under load."], "coverage": ["Concurrent requests"]}}))
        folder = self.room("loop", [run])
        (folder / "host-final.md").write_text("We agree on the constraint.")
        state = watch.room_state(folder)
        for index in (1, 2):
            ctx = watch.challenge.context_for(state, state["items"][index]["challenge"])
            prompt = watch.challenge.brief(ctx, "What about timeouts?")
            for expected in ("Keep the same API", "Plan review", "Two workers", "unique constraint",
                             "Not tested under load", "Concurrent requests", "What about timeouts?"):
                self.assertIn(expected, prompt)
            for private in ("private", "host only", "result.json"):
                self.assertNotIn(private, prompt)
            self.assertEqual("We agree" in prompt, index == 2)

    def test_bound_long_histories_but_keep_the_task_related_constraint_and_last_exchange(self):
        room = {"host": "claude", "items": []}
        lines = ["Original goal. " + "x" * 9000, "Do not remove the unique receipt constraint."]
        lines.extend(["Old unrelated material."] * 15)
        lines.extend(["Later checks " + "y" * 4200 + " already passed."] * 6)
        lines.extend(["I agree with this.", "Yes. " + "z" * 8000 + " Keep the receipt."])
        for k, line in enumerate(lines):
            item = {"type": "ask" if k % 2 == 0 else "turn", "key": str(k), "seat": "codex",
                    "text": line, "status": "done"}
            item["challenge"] = watch.challenge_target(item, room["host"])
            room["items"].append(item)
        ctx = watch.challenge.context_for(room, room["items"][-1]["challenge"])
        text = "\n".join(r["text"] for r in ctx["discussion"])
        self.assertLessEqual(len(ctx["discussion"]), watch.challenge.MAX_PRIOR)
        self.assertLessEqual(sum(len(r["text"]) for r in ctx["discussion"]), watch.challenge.PRIOR_CHARS)
        self.assertLessEqual(len(ctx["selected"]["text"]), watch.challenge.FOCUS_CHARS)
        self.assertEqual(ctx["omitted"] + len(ctx["discussion"]), len(lines) - 1)
        self.assertTrue(text.startswith("Original goal."))
        self.assertIn("unique receipt constraint", text)
        self.assertIn("already passed", text)
        self.assertNotIn("unrelated", text)
        self.assertTrue(text.endswith("I agree with this."))
        self.assertTrue(ctx["selected"]["text"].endswith("Keep the receipt."))

    def test_interleaved_updates_dont_bury_the_question_or_other_position(self):
        items = []
        for index, (kind, text) in enumerate([
            ("host", "Only two workers."), ("ask", "What broke?"), ("turn", "One writer starved."),
            ("ask", "Can we serialize commits?"), ("turn", "No, the deadline is strict."),
            *[("host", "Still checking.") for _ in range(8)], ("host", "I prefer a lock."),
            ("turn", "Here is my answer."),
        ]):
            item = {"type": kind, "text": text, "seat": "codex", "key": str(index), "status": "done"}
            item["challenge"] = watch.challenge_target(item, "claude")
            items.append(item)
        items[-1]["reply_to"] = items[3]["key"]
        state = {"host": "claude", "items": items}
        host = watch.challenge.context_for(state, items[-2]["challenge"])
        self.assertIn("No, the deadline is strict.", [m["text"] for m in host["discussion"]])
        reply = watch.challenge.context_for(state, items[-1]["challenge"])
        self.assertIn("Can we serialize commits?", [m["text"] for m in reply["discussion"]])

    def test_opening_message_can_be_checked_on_its_own(self):
        room = self.room("task", [])
        (room / "host-initial.md").write_text("One claim")
        state = watch.room_state(room)
        ctx = watch.challenge.context_for(state, state["items"][0]["challenge"])
        self.assertEqual(ctx, {"discussion": [], "selected": {"speaker": "A", "text": "One claim"}, "omitted": 0})

    def test_only_the_reviewers_explicit_label_sets_the_assessment(self):
        for heading, kind in (("TIEBREAK", "tie"), ("**CHECK**", "check")):
            self.assertEqual(watch.challenge.parse_reply(heading + "\r\n\nReason."),
                             {"assessment": kind, "answer": "Reason."})
        for answer in ("A disagreement alone is insufficient.", "CHECK", "TIEBREAK was unnecessary"):
            self.assertEqual(watch.challenge.parse_reply(answer), {"answer": answer})


class ServerTests(WatchCase):
    def setUp(self):
        super().setUp()
        self.folder = self.room("task", [])
        self.server = watch.ThreadingHTTPServer(("127.0.0.1", 0), watch.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def call(self, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.url + path, data=data, headers=headers or {})
        try:
            with urllib.request.urlopen(request, timeout=10) as reply:
                return reply.status, reply.read()
        except urllib.error.HTTPError as problem:
            return problem.code, problem.read()

    def test_page_and_rooms_are_served_and_the_page_loads_nothing_from_outside(self):
        status, page = self.call("/")
        self.assertEqual(status, 200)
        text = page.decode("utf-8")
        self.assertIn(watch.TOKEN, text)
        self.assertNotIn("https://", text)
        self.assertNotIn("http://", text)
        status, rooms = self.call("/api/rooms")
        self.assertEqual([r["id"] for r in json.loads(rooms)["rooms"]], ["task"])
        status, room = self.call("/api/room?id=task")
        self.assertEqual(json.loads(room)["name"], "task")
        version = json.loads(room)["v"]
        self.assertTrue(json.loads(self.call(f"/api/room?id=task&v={version}")[1])["same"])
        self.assertEqual(self.call("/api/room?id=../x")[0], 404)

    def test_light_ascii_default_and_local_fonts(self):
        status, page = self.call("/")
        self.assertEqual(status, 200)
        self.assertIn(b'<body class="paper">', page)
        self.assertIn(b'<pre id="landscape" aria-hidden="true">', page)
        for name in ("mono", "hanken400", "hanken600", "hanken800"):
            status, data = self.call(f"/{name}.woff2")
            self.assertEqual(status, 200)
            self.assertTrue(data.startswith(b"wOF2"))
        self.assertEqual(self.call("/other.woff2")[0], 404)

    def test_local_backgrounds(self):
        for name in ("sky", "dither"):
            status, data = self.call(f"/{name}.png")
            self.assertEqual(status, 200)
            self.assertTrue(data.startswith(b"\x89PNG"))
        self.assertEqual(self.call("/other.png")[0], 404)

    def test_a_note_needs_the_token_and_lands_in_the_rooms_inbox(self):
        note = {"id": "task", "text": "<b>hi</b> check the Mac path"}
        self.assertEqual(self.call("/api/say", note)[0], 403)
        self.assertEqual(self.call("/api/say", note, {"X-Council-Token": "wrong"})[0], 403)
        self.assertFalse((self.folder / "inbox").exists())
        status, reply = self.call("/api/say", note, {"X-Council-Token": watch.TOKEN})
        self.assertEqual(status, 200)
        saved = list((self.folder / "inbox").glob("*.md"))
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0].read_text(encoding="utf-8").strip(), note["text"])
        self.assertEqual(self.call("/api/say", {"id": "task", "text": " "}, {"X-Council-Token": watch.TOKEN})[0], 400)
        self.assertEqual(self.call("/api/say", {"id": "../x", "text": "y"}, {"X-Council-Token": watch.TOKEN})[0], 404)

    def test_route_prefers_an_unused_provider_then_a_fresh_session(self):
        def available(p):
            return {"installed": p in working, "signed_in": p not in signed_out}
        config, signed_out = {}, set()
        working = {"codex", "gemini", "claude"}
        with patch.object(watch.plan_runner, "probe_seat", side_effect=available), \
             patch.object(watch.plan_runner, "load_config", return_value=config):
            def route(host="codex", guest="gemini", speaker="Codex"):
                return watch.reviewer_for({"host": host, "seats": [guest]}, {"speaker": speaker})
            for host, guest, unused in [("codex", "gemini", "claude"), ("claude", "codex", "gemini"),
                                        ("gemini", "claude", "codex")]:
                self.assertEqual(route(host, guest), {"seat": unused, "fallback": False})
            signed_out.add("claude")
            self.assertEqual(route(), {"seat": "gemini", "fallback": True})
            self.assertEqual(route(speaker="Gemini"), {"seat": "codex", "fallback": True})
            signed_out.clear()
            config["seats"] = ["codex", "gemini"]
            config["checked"] = {"gemini": {"works": False}}
            self.assertEqual(route(), {"seat": "codex", "fallback": True})
            working.clear()
            self.assertIsNone(route())

    def test_windows_login_is_scoped_to_the_claude_probe_and_matching_invitation(self):
        with patch.object(watch, "WINDOWS_CLAUDE_LOGIN", True), \
             patch.object(watch.plan_runner, "load_config", return_value={}), \
             patch.object(watch.plan_runner, "probe_seat", return_value={"installed":True,"signed_in":True}) as probe, \
             patch.object(watch.subprocess, "run", return_value=subprocess.CompletedProcess(
                 [], 1, b'{"ok":false}')) as launch:
            for guest, expected in (("gemini", "claude"), ("claude", "gemini")):
                route = watch.reviewer_for({"host":"codex","seats":[guest]}, {"speaker":"Codex"})
                self.assertEqual(route, {"seat":expected, "fallback":False})
                self.assertEqual(probe.call_args.kwargs, {"windows_claude_login":True} if expected == "claude" else {})
                watch.ask_outside(self.base, {**route, "context":{}, "concern":""})
                self.assertEqual("--windows-claude-login" in launch.call_args.args[0], expected == "claude")
                self.assertNotIn("env", launch.call_args.kwargs)

    def test_live_honors_saved_login_without_launch_flags(self):
        config = {"seats": ["codex", "gemini", "claude"], "windows_claude_login": True}
        state, selected = {"host":"codex", "seats":["gemini"]}, {"speaker":"Codex"}
        def run(cmd, **kwargs):
            if cmd[1:] == ["auth", "status"]:
                signed_in = kwargs.get("env") == {"token":"test"}
                return subprocess.CompletedProcess(cmd, 0, json.dumps({"loggedIn":signed_in}).encode())
            if "--standalone" in cmd:
                self.assertEqual(cmd[2], "claude")
                self.assertNotIn("env", kwargs)
                self.assertFalse(any("windows-claude-login" in arg for arg in cmd))
                return subprocess.CompletedProcess(cmd, 1, b'{"ok":false,"error":"test reply"}')
            return subprocess.CompletedProcess(cmd, 0, b"ok")
        with patch.object(watch.plan_runner, "load_config", return_value=config), \
             patch.object(watch.plan_runner, "cli_prefix", side_effect=lambda seat: [seat]), \
             patch.object(watch.plan_runner, "windows_claude_env", return_value={"token":"test"}) as login, \
             patch.object(watch.subprocess, "run", side_effect=run):
            route = watch.reviewer_for(state, selected)
            self.assertEqual(route, {"seat":"claude", "fallback":False})
            reply = watch.ask_outside(self.base, {**route, "context":{}, "concern":""})
            self.assertEqual(reply, {"error":"test reply"})
            with patch.object(watch, "WINDOWS_CLAUDE_LOGIN", False):
                self.assertEqual(watch.reviewer_for(state, selected), {"seat":"gemini", "fallback":True})
            login.assert_called_once_with(["claude"])

    def test_challenge_calls_a_third_guest_once_without_consuming_the_inbox(self):
        run = make_run(self.base / "r", "gemini", [("2026-01-01T10:00:00", 3, "Claim. <img>")])
        folder = self.room("review", [run], host="codex")
        headers = {"X-Council-Token": watch.TOKEN}
        self.call("/api/say", {"id": "review", "text": "unrelated note"}, headers)
        target = watch.room_state(folder)["items"][1]["challenge"]
        body = {"id": "review", "target": target, "text": "Why?", "previewContext": True}
        def answer(cmd, **kw):
            brief = Path(cmd[cmd.index("--brief") + 1]).read_text(encoding="utf-8")
            self.assertIn("Claim. <img>", brief)
            self.assertIn("Why?", brief)
            self.assertIn("Brief 1", brief)
            self.assertNotIn("new unseen context", brief)
            self.assertEqual(json.loads(brief.splitlines()[-1]), {**preview["context"], "concern": "Why?"})
            self.assertNotIn("unrelated note", brief)
            self.assertIn("--standalone", cmd)
            self.assertNotIn("--write", cmd)
            self.assertEqual(cmd[2], "claude")
            self.assertEqual(list(Path(kw["cwd"]).iterdir()), [])
            output = Path(cmd[cmd.index("--run-dir") + 1])
            output.mkdir()
            (output / "r1-answer.md").write_text("CHECK\nCounterexample", encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, b'{"ok": true}')
        with patch.object(watch, "reviewer_for", return_value={"seat":"claude", "fallback":False}), \
             patch.object(watch.subprocess, "run", side_effect=answer) as cli:
            status, raw = self.call("/api/challenge/preview", body, headers)
            self.assertEqual(status, 200)
            preview = json.loads(raw)
            self.assertEqual(preview["context"]["selected"]["text"], target["quote"])
            self.assertEqual(len(preview["context"]["discussion"]), 1)
            body["offer"] = preview["offer"]
            body["context"] = {"discussion": ["new unseen context"]}
            (run / "r1-brief.md").write_text("new unseen context", encoding="utf-8")
            self.assertEqual(cli.call_count, 0)
            self.assertEqual(self.call("/api/challenge", body, headers)[0], 202)
            self.assertEqual(self.call("/api/challenge", body, headers)[0], 409)
            for _ in range(150):
                if list((folder / "challenges").glob("*/result.json")):
                    break
                time.sleep(.02)
            cli.assert_called_once()
        state = watch.room_state(folder)
        self.assertEqual(state["seats"], ["gemini"])
        invite, reply = state["items"][-2:]
        self.assertEqual(invite["target"], target)
        self.assertEqual(reply.get("answer"), "Counterexample", reply)
        self.assertTrue(reply["outside"])
        self.assertEqual(reply["assessment"], "check")
        self.assertNotIn("challenge", reply)
        with patch.dict(os.environ, COUNCIL_HOME=str(self.base)):
            regular, response = ask.take_notes("review")
            self.assertEqual(regular, "unrelated note")
            self.assertEqual(json.loads(response)["source"], "council_challenge")
            self.assertEqual(json.loads(response)["answer"], reply["answer"])
            self.assertEqual(json.loads(response)["assessment"], "check")
            self.assertNotIn("context", json.loads(response))
            self.assertEqual(ask.take_notes("review"), [])

    def test_unavailable_reviewer_and_failed_invite_never_switch_or_retry(self):
        (self.folder / "host-opinion.md").write_text("Claim", encoding="utf-8")
        target = watch.room_state(self.folder)["items"][0]["challenge"]
        body = {"id": "task", "target": target}
        headers = {"X-Council-Token": watch.TOKEN}
        # An older tab with quote-only disclosure cannot request an expanded brief.
        self.assertEqual(self.call("/api/challenge/preview", body, headers)[0], 409)
        body["previewContext"] = True
        with patch.object(watch, "reviewer_for", return_value=None):
            self.assertEqual(self.call("/api/challenge/preview", body, headers)[0], 409)
        self.assertEqual(self.call("/api/challenge", body, headers)[0], 409)
        self.assertFalse(watch.challenge_jobs(self.folder))
        with patch.object(watch, "ask_outside", return_value={"error": "Signed out"}) as call:
            with patch.object(watch, "reviewer_for", return_value={"seat": "codex", "fallback": True}):
                status, raw = self.call("/api/challenge/preview", body, headers)
                self.assertEqual(status, 200)
                body["offer"] = json.loads(raw)["offer"]
            self.assertEqual(self.call("/api/challenge", body, headers)[0], 202)
            job, = watch.challenge_jobs(self.folder)
            for _ in range(150):
                if (job / "result.json").exists():
                    break
                time.sleep(.02)
            reply = watch.room_state(self.folder)["items"][-1]
            self.assertEqual((reply["seat"], reply["status"], reply["error"]), ("codex", "failed", "Signed out"))
            self.assertTrue(reply["fallback"])
            self.assertFalse((self.folder / "inbox").exists())
            call.assert_called_once()

    def test_challenges_require_a_current_message_in_the_same_room(self):
        (self.folder / "host-sample.md").write_text("Original claim", encoding="utf-8")
        target = watch.room_state(self.folder)["items"][0]["challenge"]
        body = {"id": "task", "target": target}
        headers = {"X-Council-Token": watch.TOKEN}
        self.assertEqual(self.call("/api/challenge", body)[0], 403)
        self.assertEqual(self.call("/api/challenge", dict(body, text="x" * 1001), headers)[0], 400)
        self.room("other", [])
        self.assertEqual(self.call("/api/challenge", dict(body, id="other"), headers)[0], 409)
        (self.folder / "host-sample.md").write_text("Edited claim", encoding="utf-8")
        self.assertEqual(self.call("/api/challenge", body, headers)[0], 409)
        self.assertFalse((self.folder / "inbox").exists())

    def test_requests_from_another_site_or_host_name_are_refused(self):
        token = {"X-Council-Token": watch.TOKEN}
        self.assertEqual(self.call("/api/rooms", headers={"Host": "evil.example"})[0], 403)
        self.assertEqual(self.call("/api/say", {"id": "task", "text": "x"},
                                   {**token, "Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.call("/api/stop", {"id": "task"}, {**token, "Host": "evil.example"})[0], 403)
        status, reply = self.call("/api/stop", {"id": "task"}, token)
        self.assertEqual((status, json.loads(reply)["stopped"]), (200, 0))


class AskRoomTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name).resolve()
        env = patch.dict(os.environ, {"COUNCIL_HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)

    def test_joining_twice_lists_a_conversation_once_and_the_viewer_finds_it(self):
        run = make_run(self.home / "runs" / "one", "codex", [("2026-01-01T10:00:00", 5, "x")])
        other = make_run(self.home / "runs" / "two", "gemini", [("2026-01-01T11:00:00", 5, "y")])
        folder = ask.join_room("My Task!", run, "claude")
        ask.join_room("My Task!", run, "claude")
        ask.join_room("my task", other)
        self.assertEqual(folder, self.home / "rooms" / "my-task")
        self.assertEqual(len(list((folder / "runs").glob("*.txt"))), 2)
        self.assertEqual(json.loads((folder / "room.json").read_text(encoding="utf-8"))["host"], "claude")
        with patch.object(watch, "ROOT", self.home / "rooms"):
            self.assertEqual(sorted(r.name for r in watch.room_runs(folder)), ["one", "two"])

    def test_notes_are_handed_to_the_host_once(self):
        inbox = ask.room_folder("task") / "inbox"
        inbox.mkdir(parents=True)
        (inbox / "20260101-1.md").write_text("first\n", encoding="utf-8")
        (inbox / "20260101-2.md").write_text("second\n", encoding="utf-8")
        self.assertEqual(ask.take_notes("task"), ["first", "second"])
        self.assertEqual(ask.take_notes("task"), [])
        self.assertEqual(len(list((inbox / "seen").glob("*.md"))), 2)

    def run_main(self, argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch.dict(os.environ, {"COUNCIL_GUEST": ""}):
            code = ask.main(argv)
        return code, json.loads(out.getvalue())

    def test_host_can_check_queued_notes_between_rounds(self):
        inbox = ask.room_folder("task") / "inbox"
        inbox.mkdir(parents=True)
        (inbox / "1.md").write_text("Hold on")
        self.assertEqual(self.run_main(["--room", "task", "--notes"])[1]["user_notes"], ["Hold on"])
        self.assertEqual(self.run_main(["--room", "task", "--notes"])[1]["user_notes"], [])

    def test_say_posts_the_hosts_own_message_and_returns_waiting_notes(self):
        message = self.home / "verdict.md"
        message.write_text("Go ahead.\n", encoding="utf-8")
        inbox = ask.room_folder("task") / "inbox"
        inbox.mkdir(parents=True)
        (inbox / "n.md").write_text("wait, one thing", encoding="utf-8")
        code, out = self.run_main(["--room", "task", "--host", "claude", "--say", str(message)])
        self.assertEqual((code, out["ok"], out["user_notes"]), (0, True, ["wait, one thing"]))
        with patch.object(watch, "ROOT", self.home / "rooms"):
            state = watch.room_state(self.home / "rooms" / "task")
        self.assertEqual([(i["type"], i["text"].strip()) for i in state["items"] if i["type"] == "host"],
                         [("host", "Go ahead.")])
        self.assertEqual(state["host"], "claude")

    def test_say_without_a_room_and_a_call_with_neither_brief_nor_say_are_refused(self):
        message = self.home / "m.md"
        message.write_text("x", encoding="utf-8")
        code, out = self.run_main(["--say", str(message)])
        self.assertEqual(code, 2)
        self.assertIn("--room", out["error"])
        code, out = self.run_main(["codex"])
        self.assertEqual(code, 2)
        self.assertIn("--brief", out["error"])


if __name__ == "__main__":
    unittest.main()
