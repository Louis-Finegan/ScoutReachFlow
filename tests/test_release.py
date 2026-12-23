"""Release metadata, renamed launchers and compatibility with previous names."""
import importlib
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

import scoutreachflow
from scoutreachflow.web import USER_AGENT


class ReleaseCompatibilityTest(unittest.TestCase):
    packages = ("scoutreachflow", "outreach_workflow")

    def metadata(self):
        return tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())

    def run_module(self, package, *arguments):
        result = subprocess.run([sys.executable, "-m", package, *arguments],
                                check=True, text=True, capture_output=True)
        return result.stdout

    def test_version_matches_package_metadata_and_user_agent(self):
        version = self.metadata()["project"]["version"]
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")
        self.assertEqual(scoutreachflow.__version__, version)
        self.assertEqual(USER_AGENT, "ScoutReachFlow/" + version)

    def test_canonical_and_legacy_console_scripts_share_entrypoint(self):
        project = self.metadata()["project"]
        self.assertEqual(project["name"], "scoutreachflow")
        target = project["scripts"]["scoutreachflow"]
        for command in ("outreach-workflow", "outreach-swarm"):
            self.assertEqual(target, project["scripts"][command])
        module_name, function_name = target.split(":")
        self.assertTrue(callable(getattr(importlib.import_module(module_name), function_name)))

    def test_legacy_imports_reference_the_same_modules(self):
        for package in self.packages[1:]:
            old = importlib.import_module(package)
            self.assertEqual(old.__version__, scoutreachflow.__version__)
            for name in ("core", "web", "agents", "attachments", "store", "mail", "pipeline", "locking", "cli"):
                with self.subTest(package=package, module=name):
                    self.assertIs(importlib.import_module(package + "." + name),
                                  importlib.import_module("scoutreachflow." + name))

    def test_legacy_patch_targets_reach_canonical_provider(self):
        canonical = importlib.import_module("scoutreachflow.agents")
        for package in self.packages[1:]:
            with self.subTest(package=package), patch(package + ".agents.api_json") as request:
                self.assertIs(canonical.api_json, request)

    def test_all_module_launchers_show_the_same_help(self):
        current = self.run_module("scoutreachflow", "--help")
        for package in self.packages[1:]:
            with self.subTest(package=package):
                self.assertEqual(current, self.run_module(package, "--help"))
        self.assertIn("scoutreachflow", current)
        self.assertIn("sync-inbox", current)

    def test_all_module_launchers_report_release_version(self):
        expected = "ScoutReachFlow " + scoutreachflow.__version__
        for package in self.packages:
            with self.subTest(package=package):
                self.assertEqual(self.run_module(package, "--version").strip(), expected)

    def test_legacy_and_new_launchers_reuse_the_same_campaign_state(self):
        with tempfile.TemporaryDirectory() as temp:
            first = json.loads(self.run_module("scoutreachflow", "demo", "--directory", temp))
            self.assertEqual([row["decision"] for row in first["outcomes"]],
                             ["ready", "exclude", "hold", "hold"])
            self.assertEqual(first["metrics"]["model_calls"], 0)
            for package in self.packages[1:]:
                with self.subTest(package=package):
                    repeat = json.loads(self.run_module(package, "demo", "--directory", temp))
                    self.assertEqual(repeat["outcomes"], [])
                    self.assertEqual(repeat["metrics"]["fixture_calls"], 0)
            with closing(sqlite3.connect(Path(temp) / "state.sqlite3")) as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
