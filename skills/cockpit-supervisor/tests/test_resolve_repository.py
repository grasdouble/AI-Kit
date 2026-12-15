import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from cockpit_supervisor import _registry
from cockpit_supervisor.resolve_repository import resolve


class ResolveRepositoryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name).resolve()
        self.config = home / "projects.local.json"
        self.checkout = home / "repository location" / "working source"
        self.checkout.mkdir(parents=True)
        subprocess.run(["git", "init", "--quiet", self.checkout], check=True)
        patcher = patch.object(_registry, "CONFIG", self.config)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.configure("Group/service")

    def configure(self, *repositories):
        rows = [{"id": repo, "path": str(self.checkout if repo == "Group/service" else self.config.parent / "other" / repo)}
                for repo in repositories]
        self.config.write_text(json.dumps({"repositories": rows}), encoding="utf-8")

    def test_unique_names_resolve_to_registered_id_and_path(self):
        for target in ("SERVICE", "group/SERVICE", str(self.checkout)):
            with self.subTest(target=target):
                report, code = resolve(target)
                self.assertEqual(code, 0)
                self.assertEqual(report, {
                    "status": "resolved",
                    "repository": {"id": "Group/service", "path": str(self.checkout)},
                })

    def test_basename_collision_does_not_prefer_exact_case(self):
        self.configure("Group/service", "Other/SERVICE")
        report, code = resolve("service")
        self.assertEqual(code, 1)
        self.assertEqual(report["status"], "ambiguous")
        self.assertEqual([repo["id"] for repo in report["candidates"]], ["Group/service", "Other/SERVICE"])

    def test_id_collision_requires_exact_id(self):
        self.configure("Group/service", "Group/SERVICE")
        report, code = resolve("group/SERVICE")
        self.assertEqual(code, 1)
        self.assertEqual(report["status"], "ambiguous")
        self.assertEqual([repo["id"] for repo in report["candidates"]], ["Group/SERVICE", "Group/service"])

        report, code = resolve("Group/service")
        self.assertEqual(code, 0)
        self.assertEqual(report["repository"]["id"], "Group/service")

    def test_unknown_name_and_nonmatching_path_are_unmanaged(self):
        for target in ("SERV", str(self.checkout.with_name("SERVICE"))):
            with self.subTest(target=target):
                report, code = resolve(target)
                self.assertEqual(code, 1)
                self.assertEqual(report["status"], "unmanaged")

    def test_unique_name_still_reports_missing_checkout(self):
        self.configure("Group/missing-repo")
        report, code = resolve("MISSING-REPO")
        self.assertEqual(code, 2)
        self.assertEqual(report["status"], "missing")
        self.assertEqual(report["repository"]["id"], "Group/missing-repo")
