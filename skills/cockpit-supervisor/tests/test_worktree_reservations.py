from contextlib import ExitStack, redirect_stdout
from datetime import date
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from cockpit_supervisor import _registry, _request_records
from cockpit_supervisor import _reservations as reservations
from cockpit_supervisor.orca import archive_request
from cockpit_supervisor.orca.worktree import create as orca_create, preflight as orca_preflight


REPO = "example/fixture"
FIRST = "2026-01-01-first"
SECOND = "2026-01-01-second"


class WorktreeReservationsTest(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.checkout = self.root / "separate location" / "repo-main"
        self.checkout.mkdir(parents=True)
        self.git("init", "--quiet")
        tree = self.git("mktree", input="")
        commit = self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                          "commit-tree", tree, "-m", "Fixture base")
        self.git("update-ref", "HEAD", commit)
        config = self.root / "projects.local.json"
        config.write_text(json.dumps({"repositories": [{"id": REPO, "path": str(self.checkout)}]}), encoding="utf-8")
        self.stack.enter_context(patch.object(_registry, "CONFIG", config))
        self.memory = self.root / ".local" / "memory"
        self.stack.enter_context(patch.object(reservations, "MEMORY", self.memory))
        self.stack.enter_context(patch.object(_request_records, "MEMORY", self.memory))
        self.stack.enter_context(patch.object(archive_request, "MEMORY", self.memory))
        self.stack.enter_context(patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}))
        for request_id in (FIRST, SECOND):
            record = self.request_dir(request_id) / "request.md"
            record.parent.mkdir(parents=True)
            record.write_text(f"# Fixture\n\n- Request ID: {request_id}\n- Status: in-progress\n- Backend: orca\n", encoding="utf-8")

    def git(self, *args, input=None):
        return subprocess.run(
            ["git", "-C", str(self.checkout), *args], input=input, text=True, capture_output=True, check=True,
            env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"},
        ).stdout.rstrip("\n")

    def request_dir(self, request_id):
        return self.memory / "active" / request_id

    def worktree(self, name):
        path = self.root / name
        self.git("worktree", "add", "--quiet", "--detach", str(path), "HEAD")
        return path

    def orca_create(self, path, request, *, preexisting=False):
        identifier = f"fixture::{path}"
        receipt = {"ok": True, "result": {"worktree": {"id": identifier, "path": str(path), "hostId": "local"}}}
        run = subprocess.run

        def create(command, *args, **kwargs):
            if command[:3] != ["fake-orca", "worktree", "create"]:
                return run(command, *args, **kwargs)
            if not preexisting:
                self.git("worktree", "add", "--quiet", "-b", path.name, str(path), "HEAD")
            return subprocess.CompletedProcess(command, 0, stdout=json.dumps(receipt).encode())

        stdout = io.StringIO()
        with ExitStack() as stack:
            stack.enter_context(patch.object(orca_create, "registered_local_repo", return_value="fixture"))
            stack.enter_context(patch.object(orca_create, "orca_command", side_effect=lambda *args: ["fake-orca", *args]))
            stack.enter_context(patch.object(orca_create.subprocess, "run", side_effect=create))
            stack.enter_context(redirect_stdout(stdout))
            code = orca_create.create_worktree(REPO, self.checkout, path.name, request)
        return code, json.loads(stdout.getvalue())

    def test_orca_creates_then_reserves_and_history_does_not_authorize_replacement(self):
        path = self.root / "new-orca"
        code, result = self.orca_create(path, FIRST)
        self.assertEqual((code, result["result"]["reservation"]["requestId"]), (0, FIRST))
        self.assertTrue((self.memory / "worktree-reservations.sqlite3").is_file())
        alias = self.root / "alias"
        alias.symlink_to(path)
        self.assertEqual(reservations.reserve_worktree(REPO, alias, FIRST)["path"], str(path))
        with self.assertRaisesRegex(_registry.ProjectError, "was not created for request"):
            reservations.reserve_worktree(REPO, alias, SECOND)
        self.git("worktree", "remove", str(path))
        self.git("worktree", "add", "--quiet", str(path), "new-orca")
        with self.assertRaisesRegex(_registry.ProjectError, "no verified Cockpit Supervisor creation evidence"):
            reservations.reservation_owner(REPO, self.checkout, path)
        self.assertEqual(reservations.reservations_for(REPO), {str(path): FIRST})

    def test_old_worktree_cannot_be_reserved_reused_or_removed_by_orca(self):
        path = self.worktree("old-worktree")
        code, result = self.orca_create(path, FIRST, preexisting=True)
        self.assertEqual(code, 2)
        self.assertIn("preexisting worktree", result["error"]["message"])
        with self.assertRaisesRegex(_registry.ProjectError, "no verified Cockpit Supervisor creation evidence"):
            reservations.reserve_worktree(REPO, path, FIRST)
        self.assertIsNone(reservations.reservation_owner(REPO, self.checkout, path))
        identifier = f"fixture::{path}"
        native_tree = {"id": identifier, "path": str(path), "hostId": "local", "repoId": "fixture",
                       "displayName": path.name, "isMainWorktree": False, "isBare": False, "git": True}
        with patch.object(orca_preflight, "orca", side_effect=[{"worktree": native_tree},
                {"repo": {"path": str(self.checkout), "kind": "git"}}]):
            preview = orca_preflight.preflight(REPO, f"id:{identifier}")
        self.assertEqual(preview["status"], "blocked")
        self.assertEqual(preview["blockers"][0]["code"], "worktree_creation_unverified")
        self.assertTrue(path.is_dir())

    def test_replacement_does_not_release_the_archived_owner(self):
        original = self.worktree("original")
        replacement = self.worktree("replacement")
        reservations.record_creation(REPO, self.checkout, original, FIRST)
        reservations.record_creation(REPO, self.checkout, replacement, FIRST)
        reservations.reserve_worktree(REPO, original, FIRST)
        with self.assertRaisesRegex(_registry.ProjectError, "already owns"):
            reservations.reserve_worktree(REPO, replacement, FIRST)
        self.git("worktree", "remove", str(original))
        reservations.reserve_worktree(REPO, replacement, FIRST)
        record = self.request_dir(FIRST) / "request.md"
        record.write_text(f"- Request ID: {FIRST}\n- Status: completed\n- Backend: orca\n- Run: not created\n",
                          encoding="utf-8")
        report = {"blockers": []}
        self.assertEqual(archive_request.archive(FIRST, True, report), ("archived", 0))
        archived = Path(report["destination"])
        self.assertEqual(archived.parent.parent, self.memory / "archive")
        self.assertEqual(_request_records.inspect_record(FIRST)["record"], str(archived / "request.md"))
        self.assertEqual(reservations.reservations_for(REPO), {str(original): FIRST, str(replacement): FIRST})
        with self.assertRaisesRegex(_registry.ProjectError, "was not created for request"):
            reservations.reserve_worktree(REPO, replacement, SECOND)

    def test_refuses_main_checkout_and_unrelated_paths(self):
        with self.assertRaisesRegex(_registry.ProjectError, "main checkout"):
            reservations.reserve_worktree(REPO, self.checkout, FIRST)
        nested = self.worktree("checkout") / "subdirectory"
        nested.mkdir()
        with self.assertRaisesRegex(_registry.ProjectError, "not a linked worktree"):
            reservations.reserve_worktree(REPO, nested, FIRST)
        self.assertEqual(reservations.reservations_for(REPO), {})

    def test_orca_creation_only_cannot_be_reserved_later(self):
        path = self.root / "creation-only"
        code, result = self.orca_create(path, None)
        self.assertEqual(code, 0)
        self.assertNotIn("reservation", result["result"])
        self.assertIsNone(reservations.creation_owner(REPO, self.checkout, path))
        with self.assertRaisesRegex(_registry.ProjectError, "was not created for request"):
            reservations.reserve_worktree(REPO, path, FIRST)
