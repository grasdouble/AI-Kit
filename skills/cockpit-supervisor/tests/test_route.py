from contextlib import ExitStack, redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from cockpit_supervisor import _request_records, route
import supervisor


REQUEST_ID = "2026-01-01-routing-test"
ORCA_RUNTIME = {"runtime": {"capabilities": ["orchestration.contract.v1"]}}
ORCA_CALLER = {**ORCA_RUNTIME, "caller": {"orcaSessionId": "session-1"}}


class RouteTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.memory = self.root / ".local" / "memory"
        stack.enter_context(patch.object(_request_records, "MEMORY", self.memory))
        stack.enter_context(patch.dict("os.environ", {"ORCA_CLI_COMMAND": str(self.root / "missing-orca")}, clear=True))

    def run_route(self, *args):
        stdout = io.StringIO()
        with patch.object(sys, "argv", ["route", *args]), redirect_stdout(stdout):
            code = route.main()
        return code, json.loads(stdout.getvalue())

    def assert_blocked(self, detail, *args):
        code, report = self.run_route(*args)
        self.assertEqual(code, 2)
        self.assertEqual(report["status"], "blocked")
        self.assertNotIn("reference", report)
        self.assertIn(detail, report["detail"])

    def assert_routed(self, *args):
        code, report = self.run_route("--orca", *args)
        self.assertEqual(code, 0)
        self.assertEqual(report, {"status": "routed", "reference": "references/orca/workflow.md"})
        self.assertTrue((Path(__file__).resolve().parents[1] / report["reference"]).is_file())

    def test_unsupported_origins_do_not_probe_orca_even_with_an_inherited_terminal(self):
        with patch.dict("os.environ", {"ORCA_TERMINAL_HANDLE": "term-inherited"}), patch.object(
            route, "orca", side_effect=AssertionError("Must not probe Orca"),
        ):
            self.assert_blocked("Only conversations originating in local Orca")
            for option in ("--claude-session", "--copilot-session", "--backend"):
                with self.subTest(option=option), patch.object(sys, "argv", ["route", "--orca", option, "unverified"]):
                    stderr = io.StringIO()
                    with redirect_stderr(stderr), self.assertRaises(SystemExit) as error:
                        route.main()
                    self.assertEqual(error.exception.code, 2)
                    self.assertIn("unrecognized arguments:", stderr.getvalue())

    def test_existing_request_requires_the_new_memory_and_an_orca_record(self):
        args = ("--request", REQUEST_ID)
        record = f"- Request ID: {REQUEST_ID}\n- Status: in-progress\n- Backend: orca\n"
        for legacy_root in (".orca-memory", ".cockpit-supervisor-memory"):
            old = self.root / legacy_root / "active" / REQUEST_ID / "request.md"
            old.parent.mkdir(parents=True)
            old.write_text(record, encoding="utf-8")
        with patch.object(route, "orca", return_value=ORCA_CALLER):
            self.assert_blocked("Cannot identify one request", "--orca", *args)
            current = self.memory / "active" / REQUEST_ID / "request.md"
            current.parent.mkdir(parents=True)
            current.write_text(record.replace("Backend: orca", "Backend: unsupported"), encoding="utf-8")
            self.assert_blocked("not a local Orca Request Record", "--orca", *args)
            current.write_text(record, encoding="utf-8")
            self.assert_routed(*args)

    def test_native_orca_chat_routes_without_a_terminal(self):
        with patch.object(route, "orca", return_value=ORCA_CALLER):
            self.assert_routed()

    def test_known_orca_caller_without_native_delegation_fails_closed(self):
        with patch.object(route, "orca", return_value={"caller": {"orcaSessionId": "session-1"}}):
            self.assert_blocked("Native Orca delegation has not been verified", "--orca")

    def test_running_orca_app_without_a_caller_does_not_route(self):
        with patch.object(route, "orca", return_value={"app": {"running": True}}):
            self.assert_blocked("No verified local Orca caller", "--orca")
        self.assert_blocked("Cannot verify the current Orca session", "--orca")

    def test_orca_terminal_must_match_the_callers_handle(self):
        for handle in ("term-own", "term-other"):
            with self.subTest(handle=handle), patch.dict(
                "os.environ", {"ORCA_TERMINAL_HANDLE": "term-own"},
            ), patch.object(route, "orca", side_effect=[ORCA_RUNTIME, {"terminal": {"handle": handle}}]):
                if handle == "term-own":
                    self.assert_routed()
                else:
                    self.assert_blocked("No verified local Orca caller", "--orca")

    def test_direct_creation_is_blocked_without_verified_origin(self):
        # Invoke the public command with a bogus local repo: it must fail at the origin gate,
        # not execute the command and fail later during repository lookup.
        argv = ["supervisor", "orca.worktree.create", "example/project", "never-created"]
        stderr = io.StringIO()
        with patch.object(sys, "argv", argv), redirect_stderr(stderr), self.assertRaises(SystemExit) as error:
            supervisor.main()
        self.assertEqual(error.exception.code, 2)
        self.assertIn("Cannot verify the current Orca session", stderr.getvalue())
