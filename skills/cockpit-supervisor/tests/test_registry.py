import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SKILL = Path(__file__).resolve().parents[1]


class StandaloneRegistryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.clone = self.root / "fresh clone"
        self.skill = self.clone / ".agents" / "skills" / "cockpit-supervisor"
        shutil.copytree(SKILL / "scripts", self.skill / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        self.command = self.skill / "scripts" / "supervisor.py"
        self.local = self.skill / ".local"
        self.config = self.local / "projects.local.json"
        self.env = {**os.environ, "HOME": str(self.root / "empty home"), "PYTHONPATH": "",
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        self.env.pop("ORCA_TERMINAL_HANDLE", None)

    def checkout(self, relative):
        path = self.root / relative
        path.mkdir(parents=True)
        subprocess.run(["git", "init", "--quiet", path], env=self.env, check=True)
        return path

    def cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, self.command, *args], cwd=self.root, env=self.env,
                                capture_output=True, text=True)
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
            return json.loads(result.stdout)
        self.assertNotEqual(result.returncode, 0)
        return result

    def test_standalone_registry_resolves_stable_id_and_path_outside_legacy_layout(self):
        path = self.checkout("repositories/nonstandard checkout name")
        alias = self.root / "alias"
        alias.symlink_to(path)
        self.cli("registry", "add", "stable/service", alias)
        expected = {"id": "stable/service", "path": str(path)}
        self.assertEqual(json.loads(self.config.read_text())["repositories"], [expected])
        self.assertTrue((self.local / "registry.lock").is_file())
        self.assertFalse((self.clone / "projects.local.json").exists())
        self.assertFalse((self.clone / ".cockpit-supervisor-registry.lock").exists())
        for name in ("stable/service", "SERVICE", "nonstandard checkout name", str(path)):
            self.assertEqual(self.cli("resolve_repository", name)["repository"], expected)
        self.assertIn("Duplicate repository", self.cli("registry", "add", "another/id", path, ok=False).stderr)
        self.cli("registry", "remove", "stable/service")
        self.assertTrue((path / ".git").is_dir())
        self.assertEqual(self.cli("registry", "list"), [])

    def test_import_only_registry_and_preferences_and_no_runtime_dependency(self):
        legacy_root = self.root / "legacy checkouts"
        path = self.checkout("legacy checkouts/group/api")
        old = self.root / "old supervisor"
        old.mkdir()
        memory = old / ".orca-memory"
        memory.mkdir()
        (memory / "history.marker").touch()
        profile = {"cli": "omp", "omp": {"model": "provider/model", "advisor": False},
                   "copilot-cli": {"model": "example-model"}}
        old_config = old / "projects.local.json"
        old_data = {"repositories": ["group/api"], "coordination_memory_language": "fr",
                    "worker": profile, "requests": ["old-request"], "reservations": {str(path): "old-request"}}
        old_config.write_text(json.dumps(old_data), encoding="utf-8")
        expected = {"repositories": [{"id": "group/api", "path": str(path)}],
                    "worker": profile, "memory_language": "fr"}
        args = ("registry", "import-legacy")
        self.assertEqual(self.cli(*args, old, "--legacy-root", legacy_root), {"status": "preview", **expected})
        self.assertFalse(self.local.exists())
        self.assertEqual(self.cli(*args, old_config, "--legacy-root", legacy_root, "--apply"),
                         {"status": "imported", **expected})
        self.assertIn("already exists", self.cli(*args, old, "--legacy-root", legacy_root, "--apply", ok=False).stderr)
        self.assertEqual(json.loads(self.config.read_text()), expected)
        self.assertEqual(json.loads(old_config.read_text()), old_data)
        self.assertFalse((self.local / "memory").exists())
        self.assertFalse((self.clone / ".cockpit-supervisor-memory").exists())
        self.assertFalse((self.clone / ".orca-memory").exists())
        old.rename(self.root / "unavailable legacy source")
        self.assertEqual(self.cli("resolve_repository", "group/api")["repository"], expected["repositories"][0])
        language = subprocess.check_output([sys.executable, self.command, "memory_language"], cwd=self.root, env=self.env)
        self.assertEqual(language.strip(), b"fr")
