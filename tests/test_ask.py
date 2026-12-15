"""Contract tests for ask.py with real subprocesses and no model calls."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("ask", ROOT / "skills/council/scripts/ask.py")
ask = importlib.util.module_from_spec(SPEC)
with patch.object(sys, "path", sys.path.copy()):
    SPEC.loader.exec_module(ask)

SEATS = ("codex", "gemini", "claude")
SESSION = "12345678-1234-4567-8123-123456789abc"
BRIEF = "# Work order\nReview the supplied brief.\n"
ANSWER = "Reviewed the supplied brief.\n\nVERDICT: APPROVED\n"
CODEX_STANDARD_FEATURES = ("apps", "plugins", "hooks", "multi_agent", "computer_use", "browser_use")
CODEX_ISOLATED_FEATURES = CODEX_STANDARD_FEATURES
GEMINI_DENY = ("command(*)", "mcp(*)", "read_url(*)", "execute_url(*)", "download_url(*)")
GEMINI_SHELL_NOTE = "its shell is on and is not held to the write folder"


def option_values(argv, flag):
    return [argv[i + 1] for i, arg in enumerate(argv) if arg == flag]

FAKE_CLI = r'''
import json
import os
from pathlib import Path
import sys
import time


def emit(event):
    print(json.dumps(event))


argv = sys.argv[1:]
invocation = Path(os.environ['FAKE_INVOCATION'])
if argv[:2] == ['mcp', 'list']:
    invocation.with_suffix('.mcp.json').write_text(
        json.dumps({'argv': argv, 'cwd': os.getcwd()}), encoding='utf-8')
    print(os.environ.get('FAKE_MCP', '[]'))
    sys.exit(0)

if argv in (['--version'], ['login', 'status'], ['auth', 'status'], ['models']):
    print('fake-cli 1.0')
    sys.exit(0)

codex = argv[:1] == ['exec']
gemini = '--output-format' in argv and argv[argv.index('--output-format') + 1] == 'stream-json'
invocation.write_text(json.dumps({
    'argv': argv, 'cwd': os.getcwd(), 'brief': None if gemini else sys.stdin.read(),
    'guest': os.environ.get('COUNCIL_GUEST'),
}), encoding='utf-8')
case = os.environ['FAKE_CASE']
if case == 'timeout':
    time.sleep(4)
    invocation.with_suffix('.woke').touch()
    sys.exit(0)
if case == 'empty':
    sys.exit(0)

session = os.environ['FAKE_SESSION']
if case == 'wrong_session':
    session = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
elif case == 'no_session':
    session = None
answer = os.environ['FAKE_ANSWER']

if codex:
    Path(argv[argv.index('-o') + 1]).write_text(answer, encoding='utf-8')
    if session:
        emit({'type': 'thread.started', 'thread_id': session})
    if case == 'retry':
        emit({'type': 'error', 'message': 'Retrying after a temporary error'})
    if case == 'turn_failed':
        emit({'type': 'turn.failed', 'error': {'message': 'quota exhausted'}})
    elif case != 'incomplete':
        emit({'type': 'turn.completed', 'usage': {'input_tokens': 10, 'output_tokens': 5}})
elif gemini:
    emit({'event': 'init', 'conversation_id': session, 'init': {'model': 'gemini-reported'}})
    if case == 'tool_steps':
        emit({'event': 'step_update', 'step_update': {'state': 'ACTIVE', 'tool_name': 'read_file'}})
        emit({'event': 'step_update', 'step_update': {'state': 'ERROR', 'tool_name': 'write_file'}})
    if case != 'incomplete':
        result = {'conversation_id': None if case == 'result_without_id' else session,
                  'status': 'SUCCESS', 'response': answer}
        if case == 'turn_failed':
            result.update(status='ERROR', error='quota exhausted')
        emit({'event': 'result', 'result': result})
elif argv[:3] == ['-p', '--output-format', 'json'] and case == 'not_a_result':
    emit({'type': 'assistant', 'session_id': session, 'result': answer})
elif argv[:3] == ['-p', '--output-format', 'json'] and case == 'no_subtype':
    emit({'type': 'result', 'is_error': False, 'session_id': session, 'result': answer})
elif argv[:3] == ['-p', '--output-format', 'json']:
    emit({'type': 'result', 'subtype': 'success', 'is_error': case == 'turn_failed',
          'session_id': session, 'result': answer,
          'modelUsage': {'claude-reported': {'inputTokens': 10}}})
else:
    sys.exit('Unrecognized fake CLI arguments')

if case == 'exit':
    print('Fake CLI exited after emitting output', file=sys.stderr)
    sys.exit(7)
'''


class AskTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="council ask test ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.project = self.root / "read project"
        self.project.mkdir()
        self.brief = self.root / "work order.md"
        self.brief.write_text(BRIEF, encoding="utf-8")
        self.home = self.root / "council home"
        self.home.mkdir()
        self.codex_home = self.root / "codex home"
        self.codex_home.mkdir()
        self.cli = self.root / "fake cli.py"
        self.cli.write_text(FAKE_CLI, encoding="utf-8")
        self.invocation = self.root / "invocation.json"
        self.mcp_invocation = self.invocation.with_suffix(".mcp.json")

        patches = contextlib.ExitStack()
        self.addCleanup(patches.close)
        patches.enter_context(patch.dict(os.environ, {
            "COUNCIL_HOME": str(self.home), "CODEX_HOME": str(self.codex_home),
            "CLAUDE_CONFIG_DIR": str(self.root / "claude home"), "FAKE_MCP": "[]",
            "FAKE_INVOCATION": str(self.invocation), "FAKE_SESSION": SESSION, "FAKE_ANSWER": ANSWER,
        }))
        os.environ.pop("COUNCIL_GUEST", None)
        patches.enter_context(patch.object(Path, "home", return_value=self.root / "user home"))
        patches.enter_context(patch.object(ask, "gemini_trusted_workspaces", return_value=[]))
        patches.enter_context(patch.object(ask, "seat_command", wraps=ask.seat_command))
        patches.enter_context(patch.object(ask.plan_runner, "cli_prefix", return_value=[sys.executable, str(self.cli)]))
        patches.enter_context(patch.object(ask, "CONFIG", {}))

        # These checks walk ancestors of the fixture, which can sit under a real home or checkout.
        is_file, exists = Path.is_file, Path.exists

        def is_fixture_file(path):
            if path.name == "config.toml" and path.parent.name == ".codex" and not path.is_relative_to(self.root):
                return False
            return is_file(path)

        def fixture_path_exists(path):
            if path.name == ".git" and not path.is_relative_to(self.root):
                return False
            return exists(path)

        patches.enter_context(patch.object(Path, "is_file", is_fixture_file))
        patches.enter_context(patch.object(Path, "exists", fixture_path_exists))

    def invoke(self, seat=None, *, case="ok", extra=(), cwd=None, brief=None):
        args = ["--brief", str(brief or self.brief), "--cwd", str(cwd or self.project), *extra]
        if seat is not None:
            args.insert(0, seat)
        self.invocation.unlink(missing_ok=True)
        self.mcp_invocation.unlink(missing_ok=True)
        output = io.StringIO()
        with patch.dict(os.environ, {"FAKE_CASE": case}), contextlib.redirect_stdout(output):
            code = ask.main(args)
        lines = output.getvalue().splitlines()
        self.assertEqual(len(lines), 1, output.getvalue())
        return code, json.loads(lines[0])

    def configure(self, **values):
        (self.home / "config.json").write_text(json.dumps(values), encoding="utf-8")

    def invocation_record(self):
        return json.loads(self.invocation.read_text(encoding="utf-8"))

    def meta(self, result):
        return json.loads((Path(result["run_dir"]) / "meta.json").read_text(encoding="utf-8"))

    def settings(self, argv):
        return json.loads(Path(argv[argv.index("--settings") + 1]).read_text(encoding="utf-8"))

    def assert_answer(self, code, result):
        self.assertEqual(code, 0, result)
        self.assertIs(result["ok"], True)
        self.assertEqual(Path(result["answer"]).read_text(encoding="utf-8"), ANSWER)
        self.assertIsNone(result["partial_answer"])

    def assert_failure(self, code, result):
        self.assertEqual(code, 1, result)
        self.assertIs(result["ok"], False)
        self.assertIsNone(result["answer"])
        self.assertIsNone(result["verdict"])
        self.assertTrue(result["error"], result)

    def assert_refused(self, code, result, message):
        self.assertEqual(code, 2, result)
        self.assertIs(result["ok"], False)
        self.assertFalse(self.invocation.exists(), "the fake CLI was started")
        self.assertIn(message, result["error"])

    def test_windows_claude_login_flag_is_only_for_a_fresh_claude_review(self):
        flag = "--windows-claude-login"
        with patch.object(ask.plan_runner, "windows_claude_env",
                          side_effect=lambda _: {**os.environ, "CLAUDE_CODE_OAUTH_TOKEN": "fictional-login"}) as login:
            for seat, extra in (("claude", ()), ("codex", ("--standalone",)), ("gemini", ("--standalone",))):
                code, result = self.invoke(seat, extra=(flag, *extra))
                self.assertNotEqual(code, 0)
                self.assertIn("standalone Claude", result["error"])
            code, _ = self.invoke("claude", extra=("--standalone",))
            self.assertEqual(code, 0)
            login.assert_not_called()
            with patch.object(ask.subprocess, "Popen", wraps=ask.subprocess.Popen) as proc:
                code, result = self.invoke("claude", extra=("--standalone", flag))
            self.assertEqual(code, 0, result)
            login.assert_called_once()
            self.assertEqual(proc.call_args.kwargs["env"]["CLAUDE_CODE_OAUTH_TOKEN"], "fictional-login")
            self.assertNotIn("fictional-login", str(proc.call_args.args))
            self.assertNotIn("fictional-login", json.dumps([result, self.meta(result)]))

    def test_saved_claude_login_applies_to_asks_challenges_and_followups_without_flags(self):
        self.configure(windows_claude_login=True, default_guest={"codex":"claude"})
        with patch.object(ask.plan_runner, "windows_claude_env",
                          side_effect=lambda _: {**os.environ, "CLAUDE_CODE_OAUTH_TOKEN":"fictional-login"}) as login:
            code, first = self.invoke(extra=("--host", "codex", "--back-and-forth"))
            self.assert_answer(code, first)
            self.assertEqual(first["seat"], "claude")
            for seat, extra in ((None, ("--run-dir", first["run_dir"])), ("claude", ("--standalone",)),
                                ("claude", ("--write", "auto", "--locked"))):
                with patch.object(ask.subprocess, "Popen", wraps=ask.subprocess.Popen) as proc:
                    code, result = self.invoke(seat, extra=extra)
                self.assert_answer(code, result)
                self.assertEqual(proc.call_args.kwargs["env"]["CLAUDE_CODE_OAUTH_TOKEN"], "fictional-login")
                self.assertNotIn("fictional-login", json.dumps([result, self.meta(result)]))
            self.assertEqual(login.call_count, 4)
            self.assertEqual(self.invoke("claude", extra=("--standalone", "--no-windows-claude-login"))[0], 0)
            for seat in ("gemini", "codex"):
                self.assertEqual(self.invoke(seat)[0], 0)
            self.assertEqual(login.call_count, 4)

    def test_standalone_is_a_fresh_read_without_a_room(self):
        for seat in SEATS:
            with self.subTest(seat=seat):
                code, result = self.invoke(seat, extra=["--standalone"])
                self.assert_answer(code, result)
                self.assertIsNone(result["room"])
                self.assertIsNone(result["user_notes"])
                self.assertFalse((self.home / "rooms").exists())
                self.assertEqual(result["mode"], "read")
                code, refused = self.invoke(seat, extra=["--standalone", "--run-dir", result["run_dir"]])
                self.assertEqual(code, 2, refused)

    def test_read_rounds_save_answers_and_use_read_only_settings(self):
        for seat in SEATS:
            with self.subTest(seat=seat):
                code, result = self.invoke(seat)
                self.assert_answer(code, result)
                self.assertEqual((result["seat"], result["round"], result["mode"]), (seat, 1, "read"))
                self.assertIsNone(result["guest_setup"])
                self.assertEqual(result["verdict"], "APPROVED")
                self.assertEqual(self.meta(result)["session_id"], SESSION)
                self.assertIs(result["can_continue"], True)
                launch = self.invocation_record()
                self.assertEqual(Path(launch["cwd"]).resolve(), self.project)
                self.assertEqual(launch["guest"], "1")
                argv = launch["argv"]
                if seat == "codex":
                    self.assertEqual(argv[0], "exec")
                    self.assertEqual(argv[argv.index("-s") + 1], "read-only")
                    self.assertIn("--ignore-user-config", argv)
                    self.assertIn("--ignore-rules", argv)
                    self.assertCountEqual(option_values(argv, "--disable"), CODEX_ISOLATED_FEATURES)
                    self.assertFalse(self.mcp_invocation.exists())
                    self.assertEqual(argv[-4:], ["--json", "-o", result["answer"], "-"])
                    self.assertEqual(launch["brief"], BRIEF)
                elif seat == "gemini":
                    self.assertEqual(argv[argv.index("--output-format") + 1], "stream-json")
                    self.assertIn((Path(result["run_dir"]) / "r1-brief.md").as_posix(), argv[argv.index("-p") + 1])
                    deny = self.settings(argv)["permissions"]["deny"]
                    # Research stays on in a read round: page reads are allowed, never denied.
                    self.assertLessEqual(set((*GEMINI_DENY, "write_file(*)")) - {"read_url(*)"}, set(deny))
                    self.assertNotIn("read_url(*)", deny)
                    self.assertIn("--disable-slash-commands", argv)
                    self.assertEqual(option_values(argv, "--mode"), ["accept-edits"])
                else:
                    self.assertEqual(argv[:3], ["-p", "--output-format", "json"])
                    self.assertEqual(argv[argv.index("--tools") + 1], "Read,Glob,Grep,WebSearch,WebFetch")
                    self.assertIn("--strict-mcp-config", argv)
                    self.assertEqual(argv[argv.index("--setting-sources") + 1], "")
                    self.assertEqual(argv[argv.index("--permission-mode") + 1], "dontAsk")
                    self.assertIs(self.settings(argv)["disableAllHooks"], True)
                    self.assertEqual(launch["brief"], BRIEF)

    def test_follow_up_in_each_seat_resumes_the_saved_session(self):
        followup = self.root / "next brief.md"
        followup.write_text("Review the next revision.\n", encoding="utf-8")
        for seat in SEATS:
            with self.subTest(seat=seat):
                options = ("--effort", "high") if seat == "codex" else ()
                first_code, first = self.invoke(seat, extra=options)
                self.assert_answer(first_code, first)
                if seat == "codex":
                    self.assertIn('model_reasoning_effort="high"', option_values(self.invocation_record()["argv"], "-c"))
                code, result = self.invoke(extra=("--run-dir", first["run_dir"]), brief=followup)
                self.assert_answer(code, result)
                self.assertEqual((result["round"], result["run_dir"]), (2, first["run_dir"]))
                self.assertIs(result["can_continue"], True)
                meta = self.meta(result)
                self.assertEqual(meta["session_id"], SESSION)
                self.assertEqual([r["round"] for r in meta["rounds"]], [1, 2])
                self.assertEqual((Path(result["run_dir"]) / "r2-brief.md").read_bytes(), followup.read_bytes())
                argv = self.invocation_record()["argv"]
                if seat == "codex":
                    self.assertEqual(argv[:3], ["exec", "resume", SESSION])
                    overrides = option_values(argv, "-c")
                    self.assertIn('sandbox_mode="read-only"', overrides)
                    self.assertIn('model_reasoning_effort="high"', overrides)
                else:
                    flag = "--conversation" if seat == "gemini" else "--resume"
                    self.assertEqual(argv[argv.index(flag) + 1], SESSION)

    def test_follow_up_with_wrong_or_missing_session_cannot_continue(self):
        for seat in SEATS:
            for case in ("wrong_session", "no_session"):
                with self.subTest(seat=seat, case=case):
                    first_code, first = self.invoke(seat)
                    self.assert_answer(first_code, first)
                    resume = ("--run-dir", first["run_dir"])
                    code, result = self.invoke(case=case, extra=resume)
                    self.assert_answer(code, result)
                    self.assertEqual(result["round"], 2)
                    self.assertIsNone(result["verdict"])
                    self.assertIs(result["can_continue"], False)
                    self.assertIn("did not confirm the conversation", result["warning"])
                    self.assertIsNone(self.meta(result)["session_id"])
                    code, refused = self.invoke(extra=resume)
                    self.assert_refused(code, refused, "has no conversation to continue")

    def test_read_verdict_requires_an_exact_final_nonblank_line(self):
        for text, expected in (
            ("Review complete.\nVERDICT: APPROVED\n\n\t\n", "APPROVED"),
            ("VERDICT: REVISE\r\n\r\n", "REVISE"),
            ("VERDICT: APPROVED\nMore details.", None),
            ("A mention of VERDICT: REVISE", None),
            ("VERDICT: APPROVED with changes", None),
            ("`VERDICT: APPROVED`", None),
            ("```\nVERDICT: REVISE\n```", None),
            ("**VERDICT: REVISE**", None),
            ("Verdict: APPROVED", None),
            (" \n\t\n", None),
        ):
            with self.subTest(text=text):
                self.assertEqual(ask.read_verdict(text), expected)

    def test_read_verdict_accepts_trailing_space_but_rejects_indentation(self):
        self.assertIsNone(ask.read_verdict("    VERDICT: APPROVED"))
        self.assertIsNone(ask.read_verdict("\tVERDICT: REVISE  "))
        self.assertEqual(ask.read_verdict("VERDICT: REVISE \t\n\n"), "REVISE")

    def test_nonzero_exit_keeps_only_a_partial_answer(self):
        for seat in SEATS:
            with self.subTest(seat=seat):
                code, result = self.invoke(seat, case="exit")
                self.assert_failure(code, result)
                self.assertIn("exited with code 7", result["error"])
                self.assertEqual(Path(result["partial_answer"]).read_text(encoding="utf-8"), ANSWER)

    def test_empty_output_has_no_answer_or_partial(self):
        for seat in SEATS:
            with self.subTest(seat=seat):
                code, result = self.invoke(seat, case="empty")
                self.assert_failure(code, result)
                self.assertIsNone(result["partial_answer"])

    def test_cli_failure_events_never_yield_an_answer(self):
        for seat, case, error, partial in (
            ("codex", "turn_failed", "turn.failed", True),
            ("codex", "incomplete", "no turn.completed event", True),
            ("gemini", "turn_failed", "status ERROR", True),
            ("gemini", "incomplete", "no result event", False),
        ):
            with self.subTest(seat=seat, case=case):
                code, result = self.invoke(seat, case=case)
                self.assert_failure(code, result)
                self.assertIn(error, result["error"])
                if partial:
                    self.assertEqual(Path(result["partial_answer"]).read_text(encoding="utf-8"), ANSWER)
                else:
                    self.assertIsNone(result["partial_answer"])

    def test_claude_error_result_keeps_partial_text(self):
        code, result = self.invoke("claude", case="turn_failed")
        self.assert_failure(code, result)
        self.assertIn("claude ended with an error", result["error"])
        self.assertIsNotNone(result["partial_answer"])
        self.assertEqual(Path(result["partial_answer"]).read_text(encoding="utf-8"), ANSWER)

    def test_codex_error_event_followed_by_completion_is_success(self):
        code, result = self.invoke("codex", case="retry")
        self.assert_answer(code, result)
        self.assertEqual(result["verdict"], "APPROVED")
        self.assertEqual(result["usage"], {"input_tokens": 10, "output_tokens": 5})

    def test_gemini_tool_events_report_usage_and_refusals(self):
        code, result = self.invoke("gemini", case="tool_steps")
        self.assert_answer(code, result)
        self.assertEqual(self.meta(result)["rounds"][0]["tools_used"], {"read_file": 1})
        self.assertIn("1 tool call(s) were refused or failed", result["warning"])

    def test_timeout_reports_failure(self):
        code, result = self.invoke("codex", case="timeout", extra=("--timeout", "1"))
        self.assert_failure(code, result)
        self.assertIn("timed out", result["error"])
        self.assertIsNone(result["partial_answer"])

    def test_timeout_kills_the_guest_if_windows_taskkill_fails(self):
        failed_kill = subprocess.CompletedProcess(["taskkill"], 1)
        with patch.object(ask, "WINDOWS", True), \
             patch.object(ask.subprocess, "run", return_value=failed_kill) as taskkill:
            code, result = self.invoke("codex", case="timeout", extra=("--timeout", "1"))
        self.assert_failure(code, result)
        self.assertIn("timed out", result["error"])
        taskkill.assert_called_once()
        self.assertIs(result["can_continue"], False)
        self.assertFalse(self.invocation.with_suffix(".woke").exists(), "the guest kept running after the timeout")

    def test_wait_timeout_with_an_already_exited_child_preserves_the_answer(self):
        popen = subprocess.Popen

        def start_child(*args, **kwargs):
            proc = popen(*args, **kwargs)
            real_wait = proc.wait

            def wait_past_deadline(timeout):
                # Inject the timeout after the real child exits so poll sees a finished process.
                real_wait(timeout=10)
                raise subprocess.TimeoutExpired(proc.args, timeout)

            proc.wait = wait_past_deadline
            return proc

        with patch.object(ask.subprocess, "Popen", side_effect=start_child), patch.object(ask, "kill_tree") as kill:
            code, result = self.invoke("codex", extra=("--timeout", "1"))
        self.assert_answer(code, result)
        self.assertIsNone(result["error"])
        kill.assert_not_called()

    def test_guest_refused_before_launch(self):
        with patch.dict(os.environ, {"COUNCIL_GUEST": "1"}):
            code, result = self.invoke("codex")
        self.assert_refused(code, result, "a guest does not call other agents")

    def test_invalid_options_refused_before_launch(self):
        for seat, options, message in (
            ("unknown", (), "unknown seat"),
            ("codex", ("--allow", "web"), "--allow web is not available for the codex seat"),
            ("claude", ("--allow", "shell"), "--allow shell only makes sense in a write round"),
            ("codex", ("--locked",), "--locked and --own only apply to a write round"),
            ("codex", ("--own",), "--locked and --own only apply to a write round"),
            ("codex", ("--own", "--locked", "--write", "auto"), "--own and --locked are opposites"),
            ("gemini", ("--image", str(self.root / "attachment.png")), "--image works only for the codex seat"),
            ("claude", ("--image", str(self.root / "attachment.png")), "--image works only for the codex seat"),
        ):
            with self.subTest(seat=seat, options=options):
                code, result = self.invoke(seat, extra=options)
                self.assert_refused(code, result, message)

    def test_overlapping_run_and_write_folders_refused_in_both_directions(self):
        parent = self.root / "parent"
        child = parent / "child"
        other = self.root / "other parent"
        for run, write in ((child, parent), (other, other / "child")):
            with self.subTest(run=run, write=write):
                code, result = self.invoke("codex", extra=("--run-dir", str(run), "--write", str(write)))
                self.assert_refused(code, result, "overlap")

    def test_new_run_in_nonempty_folder_refused_before_launch(self):
        run = self.root / "existing run"
        run.mkdir()
        (run / "unrelated.txt").write_text("Keep this.\n", encoding="utf-8")
        code, result = self.invoke("codex", extra=("--run-dir", str(run)))
        self.assert_refused(code, result, "is not empty and holds no run record")

    def test_follow_up_with_existing_round_lock_refused_before_launch(self):
        code, first = self.invoke("codex")
        self.assert_answer(code, first)
        lock = Path(first["run_dir"]) / "round.lock"
        lock.write_text("123", encoding="utf-8")
        code, result = self.invoke(extra=("--run-dir", first["run_dir"]))
        self.assert_refused(code, result, "round.lock")
        self.assertEqual(lock.read_text(encoding="utf-8"), "123")

    def test_gemini_project_write_needs_permission_and_the_owner_as_cwd(self):
        (self.project / ".git").mkdir()
        workspace = self.project / "nested workspace"
        workspace.mkdir()
        write = ("--write", str(workspace / "deliverables"))
        code, result = self.invoke("gemini", extra=write)
        self.assert_refused(code, result, "add --allow project-writes")
        code, result = self.invoke("gemini", cwd=workspace, extra=(*write, "--allow", "project-writes"))
        self.assert_refused(code, result, "which is not the --cwd given")

    def test_codex_read_refuses_config_in_nonhome_parent(self):
        child = self.project / "nested project"
        child.mkdir()
        code, first = self.invoke("codex", cwd=child)
        self.assert_answer(code, first)
        previous = self.meta(first)
        config = self.project / ".codex" / "config.toml"
        config.parent.mkdir()
        config.write_text('model = "test-model"\n', encoding="utf-8")
        run = self.root / "refused read"
        code, result = self.invoke("codex", cwd=child, extra=("--run-dir", str(run)))
        message = f"{self.project.as_posix()} has its own Codex config"
        self.assert_refused(code, result, message)
        self.assertEqual(list(run.glob("*")), [])
        code, result = self.invoke(extra=("--run-dir", first["run_dir"]))
        self.assert_refused(code, result, message)
        self.assertEqual(self.meta(first), previous)
        self.assertEqual(list(Path(first["run_dir"]).glob("r2-*")), [])

    def test_codex_locked_write_refuses_project_config_without_creating_the_write_folder(self):
        owner = self.root / "separate project"
        config = owner / ".codex" / "config.toml"
        config.parent.mkdir(parents=True)
        config.write_text('model = "test-model"\n', encoding="utf-8")
        write = owner / "nested" / "new output"
        options = ("--locked", "--write", str(write))
        message = f"{owner.as_posix()} has its own Codex config"

        run = self.root / "refused locked write"
        code, result = self.invoke("codex", extra=(*options, "--run-dir", str(run)))
        self.assert_refused(code, result, message)
        self.assertFalse(write.parent.exists())
        self.assertEqual(list(run.glob("*")), [])

        code, first = self.invoke("codex")
        self.assert_answer(code, first)
        previous = self.meta(first)
        code, result = self.invoke(extra=(*options, "--run-dir", first["run_dir"]))
        self.assert_refused(code, result, message)
        self.assertFalse(write.parent.exists())
        self.assertEqual(self.meta(first), previous)
        self.assertEqual(list(Path(first["run_dir"]).glob("r2-*")), [])

    def test_codex_locked_auto_write_checks_the_actual_write_ancestor_for_config(self):
        # Codex validates the read project before resolving the automatic write folder.
        owner = self.home / "out"
        config = owner / ".codex" / "config.toml"
        config.parent.mkdir(parents=True)
        config.write_text('model = "test-model"\n', encoding="utf-8")
        code, result = self.invoke("codex", extra=("--locked", "--write", "auto"))
        self.assert_refused(code, result, f"{owner.as_posix()} has its own Codex config")
        self.assertEqual(list(owner.iterdir()), [config.parent])

    def test_write_seats_apply_each_setup(self):
        servers = json.dumps([
            {"name": "first", "enabled": True},
            {"name": "disabled", "enabled": False},
            {"name": "second-server", "enabled": True},
        ])
        for scenario, options, saved, setup in (
            ("default", (), False, "standard"),
            ("explicit own", ("--own",), False, "own"),
            ("explicit locked", ("--locked",), False, "locked"),
            ("saved connectors", (), True, "own"),
            ("locked overrides saved connectors", ("--locked",), True, "locked"),
        ):
            if saved:
                self.configure(build_connectors=True)
            for seat in SEATS:
                with self.subTest(seat=seat, scenario=scenario), patch.dict(os.environ, {"FAKE_MCP": servers}):
                    write = self.root / "write folder"
                    code, result = self.invoke(seat, extra=("--write", str(write), *options))
                    self.assert_answer(code, result)
                    self.assertEqual((result["mode"], result["guest_setup"]), ("write", setup))
                    launch = self.invocation_record()
                    self.assertEqual(Path(launch["cwd"]).resolve(), write)
                    argv = launch["argv"]
                    if seat == "codex":
                        self.assert_codex_write_setup(argv, write, setup)
                    elif seat == "gemini":
                        self.assert_gemini_write_setup(argv, write, setup, result["note"])
                    else:
                        self.assert_claude_write_setup(argv, setup)

    def assert_codex_write_setup(self, argv, write, setup):
        self.assertEqual(option_values(argv, "-s"), ["workspace-write"])
        self.assertEqual("--ignore-user-config" in argv, setup == "locked")
        self.assertEqual("--ignore-rules" in argv, setup != "own")
        disabled = {"standard": CODEX_STANDARD_FEATURES, "locked": CODEX_ISOLATED_FEATURES, "own": ()}
        self.assertCountEqual(option_values(argv, "--disable"), disabled[setup])
        overrides = option_values(argv, "-c")
        expected_sandbox = ["sandbox_workspace_write.network_access=true"]
        if setup == "standard":
            expected_sandbox.append("sandbox_workspace_write.writable_roots=[]")
        if setup == "locked":
            expected_sandbox = ["sandbox_workspace_write.writable_roots=[]",
                                "sandbox_workspace_write.exclude_tmpdir_env_var=true",
                                "sandbox_workspace_write.exclude_slash_tmp=true",
                                "sandbox_workspace_write.network_access=false"]
        self.assertCountEqual([value for value in overrides if value.startswith("sandbox_workspace_write.")],
                              expected_sandbox)
        mcp_overrides = [value for value in overrides if value.startswith("mcp_servers.")]
        if setup == "standard":
            probe = json.loads(self.mcp_invocation.read_text(encoding="utf-8"))
            self.assertEqual(probe["argv"], ["mcp", "list", "--json", "--disable", "apps", "--disable", "plugins"])
            # The probe runs before the write folder is created, from it or its nearest existing parent.
            self.assertIn(Path(probe["cwd"]).resolve(), [write, *write.parents])
            self.assertIn("notify=[]", overrides)
            self.assertCountEqual(mcp_overrides, ["mcp_servers.first.enabled=false",
                                                  "mcp_servers.second-server.enabled=false"])
        else:
            self.assertEqual(mcp_overrides, [])
            self.assertFalse(self.mcp_invocation.exists())

    def assert_claude_write_setup(self, argv, setup):
        settings = self.settings(argv)
        if setup == "own":
            for flag in ("--tools", "--strict-mcp-config", "--setting-sources", "--permission-mode"):
                self.assertNotIn(flag, argv)
            self.assertNotIn("disableAllHooks", settings)
        else:
            self.assertEqual(option_values(argv, "--tools"), ["Read,Glob,Grep,WebSearch,WebFetch,Edit,Write"])
            self.assertIn("--strict-mcp-config", argv)
            self.assertEqual(option_values(argv, "--setting-sources"), [""])
            self.assertEqual(option_values(argv, "--permission-mode"), ["dontAsk"])
            self.assertIs(settings["disableAllHooks"], True)

    def assert_gemini_write_setup(self, argv, write, setup, note):
        permissions = self.settings(argv)["permissions"]
        allowed_writes = [rule for rule in permissions["allow"] if rule.startswith("write_file(")]
        self.assertEqual(allowed_writes, [f"write_file({write.as_posix()})"])
        if setup == "own":
            self.assertNotIn("--mode", argv)
            self.assertNotIn("--disable-slash-commands", argv)
            self.assertNotIn("command(*)", permissions["deny"])
            self.assertNotIn("mcp(*)", permissions["deny"])
            self.assertIn(GEMINI_SHELL_NOTE, note)
        else:
            self.assertIn("--disable-slash-commands", argv)
            self.assertEqual(option_values(argv, "--mode"), ["accept-edits"])
            self.assertLessEqual(set(GEMINI_DENY), set(permissions["deny"]))
            self.assertIsNone(note)

    def test_codex_standard_refuses_unusable_mcp_list_before_guest_launch(self):
        for listing in ("not json", "{}", '[{"name":"bad.name","enabled":true}]'):
            with self.subTest(listing=listing), patch.dict(os.environ, {"FAKE_MCP": listing}):
                code, result = self.invoke("codex", extra=("--write", str(self.root / "write folder")))
                self.assert_refused(code, result, "MCP server")
                self.assertTrue(self.mcp_invocation.is_file(), "the fake MCP probe was not started")

    def test_codex_mcp_probe_refusal_does_not_record_a_write_directory(self):
        # The follow-up persists write_dirs before the probe and leaves it changed if the probe refuses.
        code, first = self.invoke("codex")
        self.assert_answer(code, first)
        previous = self.meta(first)
        write = self.root / "write folder"
        write.mkdir()
        with patch.dict(os.environ, {"FAKE_MCP": "not json"}):
            code, result = self.invoke(extra=("--run-dir", first["run_dir"], "--write", str(write)))
        self.assert_refused(code, result, "MCP server")
        self.assertEqual(self.meta(first)["write_dirs"], previous["write_dirs"])

    def test_codex_has_no_connector_opt_in_for_any_round(self):
        # A read-only round never has connectors; a write round gets them only through the own setup.
        for extra in ((), ("--write", "auto"), ("--write", "auto", "--locked")):
            code, result = self.invoke("codex", extra=("--allow", "connectors", *extra))
            self.assert_refused(code, result, "--allow connectors is not available for the codex seat")

    def test_a_locked_conversation_stays_locked_until_it_is_widened_on_purpose(self):
        self.configure(build_connectors=True)
        code, first = self.invoke("codex", extra=("--write", "auto", "--locked"))
        self.assert_answer(code, first)
        self.assertEqual(first["guest_setup"], "locked")
        code, again = self.invoke(extra=("--run-dir", first["run_dir"], "--write", "auto"))
        self.assertEqual((code, again["guest_setup"]), (0, "locked"))  # the saved choice does not widen it
        self.assertIn("--ignore-user-config", self.invocation_record()["argv"])
        code, wider = self.invoke(extra=("--run-dir", first["run_dir"], "--write", "auto", "--own"))
        self.assertEqual((code, wider["guest_setup"]), (0, "own"))

    def test_a_saved_guest_left_out_of_the_seats_is_not_used(self):
        self.configure(seats=["claude", "codex"], default_guest={"claude": "gemini"})
        code, result = self.invoke(extra=("--host", "claude"))
        self.assert_refused(code, result, "runner.py seats")

    def test_a_saved_guest_from_the_hosts_own_family_is_a_fresh_copy_and_says_so(self):
        self.configure(seats=["claude"], default_guest={"claude": "claude"})
        code, result = self.invoke(extra=("--host", "claude"))
        self.assert_answer(code, result)
        self.assertEqual((result["seat"], result["same_family"]), ("claude", True))
        self.assertEqual(self.invocation_record()["guest"], "1")     # so the copy cannot call guests itself
        code, other = self.invoke("codex", extra=("--host", "claude"))
        self.assertEqual((code, other["same_family"]), (0, False))

    def test_check_tries_every_tool_and_saves_which_ones_answer(self):
        self.configure(windows_claude_login=True)
        code, report = self.invoke(extra=("--check", "--host", "claude"))
        self.assertEqual(code, 0)
        self.assertEqual([report["seats"][p]["works"] for p in SEATS], [True, True, True])
        self.assertEqual(report["suggested_default_guest"], "gemini")
        self.assertEqual(len(report["summary"]), 3)
        self.assertTrue(all(": working" in line for line in report["summary"]), report["summary"])
        config = json.loads((self.home / "config.json").read_text(encoding="utf-8"))
        self.assertIs(config["windows_claude_login"], True)
        saved = config["checked"]
        self.assertEqual({p: saved[p]["works"] for p in SEATS}, dict.fromkeys(SEATS, True))

        code, report = self.invoke(case="empty", extra=("--check", "--host", "claude"))
        self.assertEqual(code, 0)
        self.assertEqual([report["seats"][p]["works"] for p in SEATS], [False, False, False])
        self.assertEqual((report["usable_guests"], report["suggested_default_guest"]), ([], None))
        self.assertTrue(all("the test call failed" in line for line in report["summary"]), report["summary"])

    def test_a_call_with_neither_a_brief_nor_check_is_refused(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = ask.main(["codex"])
        self.assertEqual(code, 2)
        self.assertIn("--brief", json.loads(output.getvalue())["error"])

    def test_locked_rounds_refuse_everything_that_widens_them(self):
        for seat, widening in (("claude", "shell"), ("gemini", "shell"), ("gemini", "project-writes"),
                               ("gemini", "images"), ("gemini", "web")):
            with self.subTest(seat=seat, widening=widening):
                code, result = self.invoke(seat, extra=("--write", "auto", "--locked", "--allow", widening))
                self.assert_refused(code, result, f"--locked and --allow {widening} are opposites")
                self.assertEqual(list((self.home / "out").glob("*")) if (self.home / "out").exists() else [], [])

    def test_gemini_resume_needs_the_conversation_id_on_the_final_result(self):
        code, first = self.invoke("gemini")
        self.assert_answer(code, first)
        # The init event still carries the expected id; the result does not.
        code, result = self.invoke(case="result_without_id", extra=("--run-dir", first["run_dir"]))
        self.assertEqual(code, 0, result)
        self.assertIsNone(result["verdict"])
        self.assertIs(result["can_continue"], False)
        self.assertIn("did not confirm the conversation", result["warning"])

    def test_claude_needs_a_successful_terminal_result(self):
        for case in ("not_a_result", "no_subtype"):
            with self.subTest(case=case):
                code, result = self.invoke("claude", case=case)
                self.assert_failure(code, result)
        self.assertFalse((self.home / "out").exists())

    def test_gemini_standard_write_with_shell_moves_command_to_allow(self):
        write = self.root / "shell output"
        code, result = self.invoke("gemini", extra=("--write", str(write), "--allow", "shell"))
        self.assert_answer(code, result)
        self.assertEqual(result["guest_setup"], "standard")
        self.assertIn(GEMINI_SHELL_NOTE, result["note"])
        argv = self.invocation_record()["argv"]
        self.assertEqual(option_values(argv, "--mode"), ["accept-edits"])
        self.assertIn("--disable-slash-commands", argv)
        permissions = self.settings(argv)["permissions"]
        self.assertIn("command(*)", permissions["allow"])
        self.assertNotIn("command(*)", permissions["deny"])
        self.assertLessEqual(set(GEMINI_DENY) - {"command(*)"}, set(permissions["deny"]))

    def test_gemini_shell_opt_in_is_not_contradicted_by_the_prompt(self):
        # The common instructions forbid commands even when --allow shell adds run_command.
        code, result = self.invoke("gemini", extra=("--write", "auto", "--allow", "shell"))
        self.assert_answer(code, result)
        prompt, = option_values(self.invocation_record()["argv"], "-p")
        self.assertIn("run_command", prompt)
        self.assertNotIn("You cannot run commands", prompt)

    def test_gemini_auto_write_keeps_the_project_and_run_folder_read_only(self):
        (self.project / ".git").mkdir()
        nested = self.project / "docs"
        nested.mkdir()
        code, first = self.invoke("gemini", cwd=nested)
        self.assert_answer(code, first)
        code, result = self.invoke(extra=("--run-dir", first["run_dir"], "--write", "auto"))
        self.assert_answer(code, result)
        self.assertEqual(result["round"], 2)
        write = Path(result["write_dir"])
        self.assertEqual(write.parent, self.home / "out")
        self.assertTrue(write.is_dir())
        self.assertEqual(Path(result["writable_area"]), write)
        launch = self.invocation_record()
        self.assertEqual(Path(launch["cwd"]).resolve(), write)
        rules = self.settings(launch["argv"])["permissions"]
        self.assertIn(f"write_file({write.as_posix()})", rules["allow"])
        self.assertIn(f"write_file({self.project.as_posix()})", rules["deny"])
        self.assertIn(f"write_file({Path(first['run_dir']).as_posix()})", rules["deny"])

    def test_gemini_write_inside_a_read_folder_refused_without_creating_it(self):
        reference = self.root / "reference folder"
        reference.mkdir()
        read = ("--read", str(reference))
        write = reference / "nested output"
        run = self.root / "refused gemini write"
        code, result = self.invoke("gemini", extra=(*read, "--write", str(write), "--run-dir", str(run)))
        self.assert_refused(code, result, "which this conversation may read")
        self.assertFalse(write.exists())
        self.assertEqual(list(run.glob("*")), [])

        code, first = self.invoke("gemini", extra=read)
        self.assert_answer(code, first)
        previous = self.meta(first)
        code, result = self.invoke(extra=("--run-dir", first["run_dir"], "--write", str(write)))
        self.assert_refused(code, result, "which this conversation may read")
        self.assertFalse(write.exists())
        self.assertEqual(self.meta(first), previous)
        self.assertEqual(list(Path(first["run_dir"]).glob("r2-*")), [])

    def test_gemini_auto_write_inside_a_read_folder_is_refused(self):
        # gemini_check skips auto and the resolved path is never checked against earlier read folders.
        out = self.home / "out"
        out.mkdir()
        code, first = self.invoke("gemini", extra=("--read", str(out)))
        self.assert_answer(code, first)
        previous = self.meta(first)
        code, result = self.invoke(extra=("--run-dir", first["run_dir"], "--write", "auto"))
        self.assert_refused(code, result, "which this conversation may read")
        self.assertEqual(list(out.iterdir()), [])
        self.assertEqual(self.meta(first), previous)

    def test_saved_default_guest_and_explicit_seat_override(self):
        self.configure(default_guest={"claude": "gemini"})
        code, result = self.invoke(extra=("--host", "claude"))
        self.assert_answer(code, result)
        self.assertEqual(result["seat"], "gemini")
        code, result = self.invoke("codex", extra=("--host", "claude"))
        self.assert_answer(code, result)
        self.assertEqual(result["seat"], "codex")

    def test_fresh_direct_ask_discovers_a_guest_and_does_not_probe_on_resume(self):
        for extra in ((), ("--run-dir", str(self.root / "new run"))):
            with patch.object(ask.plan_runner, "seats_report", wraps=ask.plan_runner.seats_report) as discover:
                code, result = self.invoke(extra=("--host", "claude", *extra))
                self.assert_answer(code, result)
                self.assertEqual(result["seat"], "gemini")
                again, second = self.invoke(extra=("--host", "claude", "--run-dir", result["run_dir"]))
                self.assert_answer(again, second)
                self.assertEqual(second["seat"], result["seat"])
                discover.assert_called_once_with("claude")
        self.assertFalse((self.home / "config.json").exists())

    def test_missing_guest_with_no_available_provider_points_to_discovery(self):
        with patch.object(ask.plan_runner, "seats_report", return_value={"suggested_default_guest":None}):
            for extra in ((), ("--run-dir", str(self.root / "new run"))):
                code, result = self.invoke(extra=("--host", "claude", *extra))
                self.assert_refused(code, result, "runner.py seats")

    def test_first_connection_check_needs_no_setup_and_leaves_no_rooms(self):
        code, report = self.invoke(extra=("--check", "--host", "codex"))
        self.assertEqual(code, 0, report)
        self.assertFalse(report["needs_setup"])
        self.assertEqual(report["default_guest"], "gemini")
        self.assertFalse((self.home / "rooms").exists())
        config = json.loads((self.home / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(set(config), {"checked"})
        with patch.object(ask.plan_runner, "seats_report", side_effect=AssertionError("already verified")):
            code, result = self.invoke(extra=("--host", "codex"))
            self.assert_answer(code, result)
            self.assertEqual(result["seat"], "gemini")
            code, result = self.invoke(extra=("--host", "gemini", "--write", "auto"))
            self.assert_answer(code, result)
            self.assertEqual((result["seat"], result["guest_setup"]), ("codex", "standard"))

    def test_unrequested_model_is_omitted_and_explicit_model_persists(self):
        for seat in SEATS:
            with self.subTest(seat=seat):
                model_flag = "-m" if seat == "codex" else "--model"
                code, result = self.invoke(seat)
                self.assert_answer(code, result)
                self.assertNotIn(model_flag, self.invocation_record()["argv"])
                self.assertIsNone(self.meta(result)["model"])

                model = "chosen-model"
                code, first = self.invoke(seat, extra=("--model", model))
                self.assert_answer(code, first)
                argv = self.invocation_record()["argv"]
                self.assertEqual(argv[argv.index(model_flag) + 1], model)
                self.assertEqual(self.meta(first)["model"], model)
                code, result = self.invoke(extra=("--run-dir", first["run_dir"]))
                self.assert_answer(code, result)
                self.assertEqual(result["round"], 2)
                argv = self.invocation_record()["argv"]
                self.assertEqual(argv[argv.index(model_flag) + 1], model)

    def test_codex_user_config_fallback_reads_only_the_expected_sections(self):
        config = self.codex_home / "config.toml"
        config.write_text(
            'model = "local-model"\n'
            'model_reasoning_effort = "high"\n'
            "service_tier = 'fast' # preserve the saved tier\n"
            '[profiles.custom]\n'
            'model = "profile-model"\n'
            'model_reasoning_effort = "low"\n'
            '[windows]\n'
            'sandbox = "elevated"\n'
            '[other]\n'
            'service_tier = "other-tier"\n'
            'sandbox = "other-sandbox"\n',
            encoding="utf-8",
        )
        with patch.dict(sys.modules, {"tomllib": None}):
            settings = ask.codex_user_config()
        self.assertEqual(settings, {"model": "local-model", "model_reasoning_effort": "high", "service_tier": "fast",
                                    "windows": {"sandbox": "elevated"}})

    def test_codex_user_config_fallback_ignores_keys_under_a_commented_table_header(self):
        # A comment after a valid table header makes its keys look top level to the fallback parser.
        (self.codex_home / "config.toml").write_text(
            'model = "local-model"\n[profiles.custom] # a profile\nmodel = "profile-model"\n',
            encoding="utf-8",
        )
        with patch.dict(sys.modules, {"tomllib": None}):
            settings = ask.codex_user_config()
        self.assertEqual(settings.get("model"), "local-model")


if __name__ == "__main__":
    unittest.main()
