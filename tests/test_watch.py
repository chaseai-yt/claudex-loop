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
    spec = importlib.util.spec_from_file_location(name, ROOT / f"skills/jury/scripts/{name}.py")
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

    def test_a_note_needs_the_token_and_lands_in_the_rooms_inbox(self):
        note = {"id": "task", "text": "<b>hi</b> check the Mac path"}
        self.assertEqual(self.call("/api/say", note)[0], 403)
        self.assertEqual(self.call("/api/say", note, {"X-Jury-Token": "wrong"})[0], 403)
        self.assertFalse((self.folder / "inbox").exists())
        status, reply = self.call("/api/say", note, {"X-Jury-Token": watch.TOKEN})
        self.assertEqual(status, 200)
        saved = list((self.folder / "inbox").glob("*.md"))
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0].read_text(encoding="utf-8").strip(), note["text"])
        self.assertEqual(self.call("/api/say", {"id": "task", "text": " "}, {"X-Jury-Token": watch.TOKEN})[0], 400)
        self.assertEqual(self.call("/api/say", {"id": "../x", "text": "y"}, {"X-Jury-Token": watch.TOKEN})[0], 404)

    def test_requests_from_another_site_or_host_name_are_refused(self):
        token = {"X-Jury-Token": watch.TOKEN}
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
        env = patch.dict(os.environ, {"JURY_HOME": str(self.home)})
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
        with contextlib.redirect_stdout(out), patch.dict(os.environ, {"JURY_GUEST": ""}):
            code = ask.main(argv)
        return code, json.loads(out.getvalue())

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
