"""Contract tests for API seats (api_seat.py) against a local fake OpenAI-compatible server."""
import contextlib
import http.server
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/council/scripts"
sys.path.insert(0, str(SCRIPTS))
import api_seat  # noqa: E402

REVIEW = {"verdict": "REVISE", "summary": "One gap.", "coverage": ["PLAN.md"], "limitations": ["none"],
          "findings": [{"id": "F1", "severity": "medium", "path": "PLAN.md", "evidence": "no retry", "fix": "add one"}]}


class Fake(http.server.BaseHTTPRequestHandler):
    """Round 1: ask to read a file, then a secret, then answer with what it read."""
    script = []
    seen = []
    status = 200

    def log_message(self, *args):
        pass

    def do_GET(self):
        self._send({"data": [{"id": "fake-1"}, {"id": "fake-2"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Fake.seen.append({"body": body, "auth": self.headers.get("Authorization")})
        if Fake.status == -1:              # drop the connection without an answer
            Fake.status = 200
            self.close_connection = True
            self.connection.shutdown(2)
            return
        if Fake.status != 200:
            code, Fake.status = Fake.status, 200
            self.send_response(code)
            if code == 429:
                self.send_header("Retry-After", "0.01")
            self.end_headers()
            self.wfile.write(b'{"error": "tools are not supported for this model"}' if code == 400 else b'{"error": "slow down"}')
            return
        step = Fake.script.pop(0)
        self._send(step(body) if callable(step) else step)

    def _send(self, obj):
        data = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def tool_call(name, args, cid="c1"):
    return {"model": "fake-1", "usage": {"prompt_tokens": 10, "completion_tokens": 2},
            "choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
                {"id": cid, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}}]}


def answer(text):
    return {"model": "fake-1", "usage": {"prompt_tokens": 5, "completion_tokens": 5},
            "choices": [{"message": {"role": "assistant", "content": text}}]}


class ApiSeatTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.home, self.project = t / "home", t / "project"
        self.project.mkdir()
        (self.project / "app.py").write_text("def pay():\n    return charge()\n", encoding="utf-8")
        (self.project / ".env").write_text("TOKEN=hunter2\n", encoding="utf-8")
        (t / "outside.txt").write_text("private\n", encoding="utf-8")
        self.home.mkdir()
        (self.home / "config.json").write_text(json.dumps({"api_seats": {
            "fakeai": {"base_url": self.url, "key_env": "FAKE_API_KEY", "model": "fake-1", "family": "fake",
                       "label": "Fake AI", "aliases": ["fake"]}}}), encoding="utf-8")
        self.env = patch.dict(os.environ, {"COUNCIL_HOME": str(self.home), "FAKE_API_KEY": "sk-test",
                                           "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"})
        self.env.start()
        for spec in api_seat.PRESETS.values():     # a developer's real keys must not leak into the tests
            if spec.get("key_env"):
                os.environ.pop(spec["key_env"], None)
        Fake.seen.clear()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def config(self):
        return json.loads((self.home / "config.json").read_text())

    def test_presets_include_grok_and_never_shadow_cli_seats(self):
        seats = api_seat.seats({"api_seats": {"claude": {"base_url": "http://x"}}})
        self.assertIn("grok", seats)
        self.assertEqual(seats["grok"]["key_env"], "XAI_API_KEY")
        self.assertNotIn("claude", seats)
        self.assertEqual(api_seat.aliases({})["xai"], "grok")
        self.assertEqual(api_seat.family("openrouter", "anthropic/claude-x", {}), "claude")
        self.assertEqual(api_seat.family("grok", config={}), "grok")

    def test_tool_loop_reads_inside_refuses_secrets_and_outside(self):
        Fake.script[:] = [tool_call("read_file", {"path": "app.py"}),
                          tool_call("read_file", {"path": ".env"}, "c2"),
                          tool_call("read_file", {"path": "../outside.txt"}, "c3"),
                          tool_call("search", {"pattern": "charge"}, "c4"),
                          answer("Looks fine.\n\nVERDICT: APPROVED")]
        conv = Path(self.tmp.name) / "conv.json"
        r = api_seat.run_round("fakeai", "Review app.py", conv, roots=[str(self.project)], cwd=str(self.project),
                               config=self.config())
        self.assertEqual(r["answer"], "Looks fine.\n\nVERDICT: APPROVED")
        self.assertEqual(r["tools_used"], {"read_file": 3, "search": 1})
        tool_msgs = [m["content"] for m in Fake.seen[-1]["body"]["messages"] if m["role"] == "tool"]
        self.assertIn("return charge()", tool_msgs[0])
        self.assertTrue(tool_msgs[1].startswith("ERROR") and "secrets" in tool_msgs[1], tool_msgs[1])
        self.assertTrue(tool_msgs[2].startswith("ERROR") and "outside" in tool_msgs[2])
        self.assertIn("app.py:2", tool_msgs[3])
        self.assertNotIn(".env", tool_msgs[3])
        self.assertTrue(all("hunter2" not in json.dumps(s["body"]) for s in Fake.seen))
        self.assertEqual(Fake.seen[0]["auth"], "Bearer sk-test")
        self.assertTrue(all(t["function"]["name"] in ("list_dir", "read_file", "search")
                            for t in Fake.seen[0]["body"]["tools"]))

    def test_continue_keeps_session_and_history(self):
        conv = Path(self.tmp.name) / "conv.json"
        Fake.script[:] = [answer("first")]
        r1 = api_seat.run_round("fakeai", "one", conv, roots=[str(self.project)], cwd=str(self.project),
                                config=self.config())
        Fake.script[:] = [answer("second")]
        r2 = api_seat.run_round("fakeai", "two", conv, roots=[str(self.project)], cwd=str(self.project),
                                config=self.config())
        self.assertEqual(r1["session_id"], r2["session_id"])
        contents = [m["content"] for m in Fake.seen[-1]["body"]["messages"]]
        self.assertIn("one", contents)
        self.assertIn("first", contents)

    def test_endpoint_without_tools_falls_back_with_warning(self):
        Fake.status = 400
        Fake.script[:] = [answer("no tools answer")]
        conv = Path(self.tmp.name) / "conv.json"
        r = api_seat.run_round("fakeai", "q", conv, roots=[str(self.project)], cwd=str(self.project),
                               config=self.config())
        self.assertIn("does not accept tools", r["warning"])
        self.assertNotIn("tools", Fake.seen[-1]["body"])

    def test_missing_key_is_reported(self):
        with patch.dict(os.environ, {"FAKE_API_KEY": ""}):
            with self.assertRaises(api_seat.ApiError) as e:
                api_seat.run_round("fakeai", "q", Path(self.tmp.name) / "c.json", roots=[str(self.project)],
                                   cwd=str(self.project), config=self.config())
        self.assertIn("FAKE_API_KEY", str(e.exception))

    def run_ask(self, *args):
        cmd = [sys.executable, str(SCRIPTS / "ask.py"), *args]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        return json.loads(p.stdout.strip().splitlines()[-1])

    def test_ask_read_round_and_follow_up(self):
        brief = Path(self.tmp.name) / "brief.md"
        brief.write_text("Is app.py right?\n", encoding="utf-8")
        run_dir = Path(self.tmp.name) / "run"
        Fake.script[:] = [tool_call("list_dir", {"path": "."}), answer("It is.\n\nVERDICT: APPROVED")]
        out = self.run_ask("fake", "--brief", str(brief), "--cwd", str(self.project), "--run-dir", str(run_dir),
                           "--host", "claude")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["seat"], "fakeai")
        self.assertEqual(out["kind"], "api")
        self.assertEqual(out["verdict"], "APPROVED")
        self.assertFalse(out["same_family"])
        self.assertTrue(out["can_continue"])
        events = (run_dir / "r1-events.jsonl").read_text()
        self.assertIn('"name": "list_dir"', events)
        Fake.script[:] = [answer("Still yes.")]
        out2 = self.run_ask("--run-dir", str(run_dir), "--brief", str(brief))
        self.assertTrue(out2["ok"], out2)
        self.assertEqual(out2["round"], 2)

    def test_ask_refuses_write_round(self):
        brief = Path(self.tmp.name) / "brief.md"
        brief.write_text("Build it\n", encoding="utf-8")
        out = self.run_ask("fakeai", "--brief", str(brief), "--cwd", str(self.project), "--write", "auto")
        self.assertFalse(out["ok"])
        self.assertIn("can only read", out["error"])

    def test_runner_structured_review_with_repair_turn(self):
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)
        (self.project / "PLAN.md").write_text("# Plan\nAdd retries.\n", encoding="utf-8")
        bad = dict(REVIEW, verdict="APPROVED")          # APPROVED with a medium finding: invalid
        Fake.script[:] = [tool_call("read_file", {"path": "PLAN.md"}),
                          answer("Here:\n```json\n" + json.dumps(bad) + "\n```"),
                          answer(json.dumps({**REVIEW, "extra": 1}))]
        p = subprocess.run([sys.executable, str(SCRIPTS / "runner.py"), "review", "--host", "claude",
                            "--reviewer", "fake", "--repo", str(self.project), "--plan", "PLAN.md",
                            "--artifacts", str(Path(self.tmp.name) / "art")],
                           capture_output=True, text=True, timeout=60)
        record = json.loads(p.stdout[p.stdout.index("{\n"):])
        self.assertEqual(record["status"], "completed", record)
        self.assertEqual(record["provider"], "fakeai")
        self.assertEqual(record["response"]["verdict"], "REVISE")
        self.assertNotIn("extra", record["response"])
        self.assertEqual(record["executable"][0], "api")

    def test_runner_refuses_api_builder(self):
        p = subprocess.run([sys.executable, str(SCRIPTS / "runner.py"), "roles", "--host", "claude",
                            "--builder", "fakeai"], capture_output=True, text=True, timeout=60)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("API seat", p.stderr)

    def test_seats_report_lists_keyed_api_seat_and_models_command(self):
        p = subprocess.run([sys.executable, str(SCRIPTS / "runner.py"), "seats", "--host", "claude"],
                           capture_output=True, text=True, timeout=120)
        report = json.loads(p.stdout)
        self.assertEqual(report["seats"]["fakeai"]["kind"], "api")
        self.assertNotIn("grok", report["seats"])     # no XAI_API_KEY here
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            api_seat.main(["models", "fakeai"])
        self.assertEqual(json.loads(buf.getvalue())["models"], ["fake-1", "fake-2"])


class ApiSeatFixesTest(ApiSeatTest):
    """Budget, masking, paging, retries, rollback, gating and other safeguards."""

    def round(self, brief="q", **kw):
        return api_seat.run_round("fakeai", brief, Path(self.tmp.name) / "conv.json", roots=[str(self.project)],
                                  cwd=str(self.project), config=self.config(), **kw)

    def test_glob_with_folders_matches_and_empty_glob_says_so(self):
        (self.project / "src" / "deep").mkdir(parents=True)
        (self.project / "src" / "deep" / "mod.py").write_text("charge = 1\n", encoding="utf-8")
        reader = api_seat.Reader([str(self.project)], str(self.project))
        self.assertIn("mod.py:1", reader.search("charge", ".", "**/*.py"))
        self.assertIn("mod.py:1", reader.search("charge", ".", "src/**/*.py"))
        self.assertIn("matched no files", reader.search("charge", ".", "**/*.rs"))

    def test_git_internals_and_more_secret_files_refused_and_values_masked(self):
        (self.project / ".git").mkdir()
        (self.project / ".git" / "config").write_text("url = https://bob:tok3n@github.com/x\n", encoding="utf-8")
        (self.project / "prod.env").write_text("A=1\n", encoding="utf-8")
        (self.project / "conf.py").write_text("KEY = 'AKIAABCDEFGHIJKLMNOP'\n", encoding="utf-8")
        reader = api_seat.Reader([str(self.project)], str(self.project))
        self.assertTrue(reader.call("read_file", {"path": ".git/config"}).startswith("ERROR"))
        self.assertTrue(reader.call("read_file", {"path": "prod.env"}).startswith("ERROR"))
        out = reader.call("read_file", {"path": "conf.py"})
        self.assertNotIn("AKIA", out)
        self.assertIn("[REDACTED]", out)
        self.assertEqual(reader.redactions, 1)

    def test_brief_and_diff_are_masked(self):
        Fake.script[:] = [answer("ok")]
        self.round("diff: +TOKEN=ghp_" + "a" * 36)
        self.assertNotIn("ghp_", json.dumps(Fake.seen[-1]["body"]))

    def test_long_file_pages_with_true_line_numbers(self):
        (self.project / "big.txt").write_text("".join(f"line {i} " + "x" * 200 + "\n" for i in range(1, 400)),
                                              encoding="utf-8")
        reader = api_seat.Reader([str(self.project)], str(self.project))
        out = reader.read_file("big.txt")
        last = int(out.splitlines()[0].split("lines 1-")[1].split(" ")[0])
        self.assertLess(last, 399)
        self.assertIn(f"start={last + 1}", out)
        self.assertIn(f"\n{last}\tline {last} ", out)

    def test_budget_exhaustion_forces_a_final_answer(self):
        with patch.object(api_seat, "MAX_STEPS", 2):
            Fake.script[:] = [tool_call("list_dir", {"path": "."}), tool_call("list_dir", {"path": "."}, "c2"),
                              answer("Final list.")]
            r = self.round()
        last = Fake.seen[-1]["body"]
        self.assertEqual(last["tool_choice"], "none")
        self.assertIn("budget", last["messages"][-1]["content"])
        self.assertEqual(r["answer"], "Final list.")
        self.assertIn("reading budget ran out", r["warning"])

    def test_rate_limit_is_retried_at_transport_level(self):
        Fake.status = 429
        Fake.script[:] = [answer("after retry")]
        r = self.round()
        self.assertEqual(r["answer"], "after retry")
        self.assertEqual(r["retries"], 1)

    def test_dropped_connection_is_retried(self):
        Fake.status = -1
        Fake.script[:] = [answer("after reconnect")]
        r = self.round()
        self.assertEqual(r["answer"], "after reconnect")
        self.assertEqual(r["retries"], 1)

    def test_failed_round_rolls_back_conversation(self):
        Fake.script[:] = [answer("first")]
        self.round("one")
        conv = Path(self.tmp.name) / "conv.json"
        before = json.loads(conv.read_text())["messages"]
        Fake.script[:] = [answer("")]
        with self.assertRaises(api_seat.ApiError):
            self.round("two")
        self.assertEqual(len(json.loads(conv.read_text())["messages"]), len(before))
        self.assertTrue(list(Path(self.tmp.name).glob("conv-failed-*.json")))

    def test_follow_up_stubs_earlier_file_contents(self):
        (self.project / "big.py").write_text("y = 2\n" * 500, encoding="utf-8")
        Fake.script[:] = [tool_call("read_file", {"path": "big.py"}), answer("first")]
        self.round("one")
        Fake.script[:] = [answer("second")]
        self.round("two")
        tool = [m for m in Fake.seen[-1]["body"]["messages"] if m["role"] == "tool"][0]
        self.assertIn("read it again", tool["content"])

    def runner_review(self, script, *, diff_file=None):
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)
        (self.project / "PLAN.md").write_text("# Plan\nAdd retries.\n", encoding="utf-8")
        Fake.script[:] = script
        p = subprocess.run([sys.executable, str(SCRIPTS / "runner.py"), "review", "--host", "claude",
                            "--reviewer", "fakeai", "--repo", str(self.project), "--plan", "PLAN.md",
                            "--artifacts", str(Path(self.tmp.name) / "art")], capture_output=True, text=True, timeout=60)
        return json.loads(p.stdout[p.stdout.index("{\n"):])

    def test_api_approval_without_reading_is_refused(self):
        ok = {**REVIEW, "verdict": "APPROVED", "findings": []}
        record = self.runner_review([answer(json.dumps(ok))])
        self.assertEqual(record["status"], "failed")
        self.assertIn("without opening a single file", record["error"])

    def test_repair_turn_keeps_first_turn_evidence(self):
        bad = dict(REVIEW, verdict="APPROVED")
        record = self.runner_review([tool_call("read_file", {"path": "PLAN.md"}), answer(json.dumps(bad)),
                                     answer(json.dumps({**REVIEW, "verdict": "APPROVED", "findings": []}))])
        self.assertEqual(record["status"], "completed", record)
        self.assertTrue(record["files_read"][0].endswith("PLAN.md"))
        self.assertEqual(record["tools_used"], {"read_file": 1})

    def test_api_diff_withholds_secret_files_and_caps(self):
        runner = importlib.util.module_from_spec(importlib.util.spec_from_file_location("r", SCRIPTS / "runner.py"))
        runner.__spec__.loader.exec_module(runner)
        diff = ("diff --git a/prod.env b/prod.env\n+KEY=hunter2\n"
                "diff --git a/app.py b/app.py\n+x = 1\n")
        out = runner.api_diff(diff)
        self.assertNotIn("hunter2", out)
        self.assertIn("+x = 1", out)
        self.assertIn("withheld", out)
        with patch.object(runner, "API_DIFF_CHARS", 10):
            self.assertIn("diff cut", runner.api_diff(diff))

    def test_live_key_and_custom_key_values_are_masked(self):
        with patch.dict(os.environ, {"FAKE_API_KEY": "plainvalue-123456"}):
            (self.project / "k.txt").write_text("token plainvalue-123456\n", encoding="utf-8")
            Fake.script[:] = [tool_call("read_file", {"path": "k.txt"}), answer("done")]
            self.round()
        self.assertNotIn("plainvalue-123456", json.dumps(Fake.seen[-1]["body"]))

    def test_failed_follow_up_restores_unstubbed_conversation(self):
        (self.project / "big.py").write_text("y = 2\n" * 500, encoding="utf-8")
        Fake.script[:] = [tool_call("read_file", {"path": "big.py"}), answer("first")]
        self.round("one")
        conv = Path(self.tmp.name) / "conv.json"
        saved = conv.read_bytes()
        Fake.script[:] = [answer("")]
        with self.assertRaises(api_seat.ApiError):
            self.round("two")
        self.assertEqual(conv.read_bytes(), saved)

    def test_dict_arguments_and_reasoning_echo(self):
        call = tool_call("list_dir", {"path": "."})
        call["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = {"path": "."}
        call["choices"][0]["message"]["reasoning_details"] = [{"text": "think"}]
        Fake.script[:] = [call, answer("ok")]
        r = self.round()
        self.assertEqual(r["tools_used"], {"list_dir": 1})
        assistant = [m for m in Fake.seen[-1]["body"]["messages"] if m["role"] == "assistant"][0]
        self.assertEqual(assistant["reasoning_details"], [{"text": "think"}])

    def test_nested_repeat_pattern_refused(self):
        reader = api_seat.Reader([str(self.project)], str(self.project))
        self.assertIn("nested repeats", reader.call("search", {"pattern": "(a+)+$"}))

    def test_router_family_comes_from_model(self):
        self.assertEqual(api_seat.family("groq", "openai/gpt-oss-120b", {}), "codex")
        self.assertEqual(api_seat.family("groq", "llama-3.3-70b-versatile", {}), "llama")

    def test_keyed_but_unchosen_seat_is_not_picked_automatically(self):
        cfg = self.config()
        cfg["checked"] = {"fakeai": {"works": True}, "deepseek": {"works": None}}
        (self.home / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-x"}):
            p = subprocess.run([sys.executable, str(SCRIPTS / "runner.py"), "seats", "--host", "claude"],
                               capture_output=True, text=True, timeout=120, env={**os.environ, "PATH": "/nonexistent"})
            report = json.loads(p.stdout)
        self.assertIn("deepseek", report["seats"])
        self.assertFalse(report["seats"]["deepseek"]["opted_in"])
        self.assertNotIn("deepseek", report["usable_guests"])
        self.assertIn("fakeai", report["usable_guests"])      # configured and passed the check


if __name__ == "__main__":
    unittest.main()
