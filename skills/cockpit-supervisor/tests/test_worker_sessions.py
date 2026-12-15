from contextlib import ExitStack
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cockpit_supervisor._registry import ProjectError
from cockpit_supervisor.orca.worker_core import profiles
from cockpit_supervisor.orca.workers import omp


class WorkerSessionTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.memory = self.root / ".local" / "memory"
        stack.enter_context(patch.object(profiles, "MEMORY", self.memory))
        self.request = "2026-01-01-worker-fixture"
        profiles.profile_dir(self.request).parent.mkdir(parents=True)

    def test_orca_worker_cli_profiles_remain_selectable(self):
        choices = {"omp": {"model": "provider/model", "advisor": False},
                   "claude-cli": {"model": "claude-opus-5-5"}, "copilot-cli": {"model": "gpt-5.6-sol"}}
        for cli, options in choices.items():
            with self.subTest(cli=cli), patch.object(profiles, "worker_config", return_value={"cli": cli, **choices}):
                self.assertEqual(profiles.configured_profile(), {"cli": cli, "options": options})

    def test_follow_up_needs_original_run_worktree_dispatch_and_profile(self):
        scope = (self.request, "run_fixture", "repo::/fixture", "task_fixture", "dispatch_fixture")
        original = {"cli": "omp", "options": {"model": "provider/original", "advisor": False}}
        profile_path = Path(profiles.save_profile(*scope, original))
        self.assertEqual(profile_path.parent, self.memory / "active" / self.request / "worker-profiles")
        current = {"cli": "copilot-cli", "copilot-cli": {"model": "gpt-5.6-sol"}}
        with patch.object(profiles, "worker_config", return_value=current):
            self.assertEqual(profiles.recorded_profile(*scope), original)
            with self.assertRaisesRegex(ProjectError, "does not match"):
                profiles.recorded_profile(scope[0], scope[1], "repo::/other", *scope[3:])
            with self.assertRaisesRegex(ProjectError, "no saved Worker Launch Profile"):
                profiles.recorded_profile(*scope[:-1], "other_dispatch")

    def test_omp_transcript_requires_exact_session_checkout_and_incoming_task(self):
        transcript = self.root / "session.jsonl"
        checkout = self.root / "worktree"
        session, task = "omp-exact", "task_exact"
        rows = [
            {"type": "session", "id": session, "cwd": str(checkout)},
            {"type": "message", "message": {"role": "user", "content": omp.TASK_PROMPT + f"Your task ID is: {task}\n"}},
        ]
        transcript.write_text("\n".join(map(json.dumps, rows)) + "\n", encoding="utf-8")
        omp.transcript_evidence(transcript, session, checkout, task)
        for provided in (("omp-other", checkout, task), (session, self.root, task), (session, checkout, "task_other")):
            with self.subTest(provided=provided), self.assertRaisesRegex(ProjectError, "transcript"):
                omp.transcript_evidence(transcript, *provided)
