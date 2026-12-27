"""Additional local privacy and evidence regressions."""
import copy
import os
from pathlib import Path
import tempfile
import unittest

from scoutreachflow.agents import validate_assessment
from scoutreachflow.cli import packaged_json
from scoutreachflow.core import WorkflowError, digest, published_addresses, stamp
from scoutreachflow.privacy import private_text
from scoutreachflow.store import Store


class PatchSafetyTest(unittest.TestCase):
    def test_email_tokens_require_exact_complete_addresses(self):
        self.assertEqual(published_addresses("Email: (Careers@acorn.example)."), {"careers@acorn.example"})
        self.assertEqual(published_addresses("careers@acorn.example.evil"), {"careers@acorn.example.evil"})
        self.assertNotIn("areers@acorn.example", published_addresses("careers@acorn.example"))
        self.assertEqual(published_addresses("x@@acorn.example"), set())

    def test_truncated_quote_does_not_verify_contact(self):
        fixture = packaged_json("demo.json")["companies"]["acorn.example"]
        source = copy.deepcopy(fixture["source"])
        source.update(checked_at=stamp(), content_hash=digest(source["text"]))
        assessment = copy.deepcopy(fixture["research"])
        full = assessment["contact"]["email"]
        self.assertIn(full, source["text"])
        assessment["contact"]["email"] = full[1:]
        assessment["contact"]["quote"] = full[1:]
        with self.assertRaisesRegex(WorkflowError, "No cited"):
            validate_assessment(assessment, "acorn.example", [source],
                packaged_json("career.json")["target"]["criteria"], 72)

    def test_cache_cleanup_is_dry_run_and_preserves_history(self):
        with tempfile.TemporaryDirectory() as temp:
            config = packaged_json("career.json")
            store = Store(Path(temp)/"state.sqlite3", config)
            try:
                store.cache("old", {"synthetic": True}, -1)
                store.cache("fresh", {"synthetic": True}, 1)
                store.suppress("acorn.example", "opt_out")
                self.assertEqual(store.cleanup_cache()["deleted"], 0)
                self.assertEqual(store.db.execute("SELECT COUNT(*) FROM cache").fetchone()[0], 2)
                self.assertEqual(store.cleanup_cache(True)["deleted"], 1)
                self.assertIsNotNone(store.cached("fresh"))
                self.assertEqual(store.suppression("acorn.example"), "opt_out")
            finally:
                store.close()

    @unittest.skipUnless(os.name == "posix", "POSIX mode assertions")
    def test_private_files_and_existing_file_permissions(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"nested"/"report.txt"
            private_text(path, "synthetic")
            self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            path.chmod(0o644)
            private_text(path, "replacement")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            state = Path(temp)/"state.sqlite3"
            store = Store(state, packaged_json("career.json"))
            try:
                self.assertEqual(state.stat().st_mode & 0o777, 0o600)
                for suffix in ("-wal", "-shm"):
                    sidecar = Path(str(state)+suffix)
                    if sidecar.exists():
                        self.assertEqual(sidecar.stat().st_mode & 0o777, 0o600)
            finally:
                store.close()

    @unittest.skipUnless(os.name == "posix", "POSIX mode assertions")
    def test_existing_unrelated_directory_is_not_chmodded(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)/"existing"
            directory.mkdir()
            directory.chmod(0o755)
            private_text(directory/"report.txt", "synthetic")
            self.assertEqual(directory.stat().st_mode & 0o777, 0o755)
            self.assertEqual((directory/"report.txt").stat().st_mode & 0o777, 0o600)

    def test_recipient_deduplication_across_domains_reserves_prior_contact(self):
        with tempfile.TemporaryDirectory() as temp:
            config = packaged_json("career.json")
            store = Store(Path(temp)/"state.sqlite3", config)
            try:
                store.draft(config, "acorn.example", "careers@acorn.example", "initial",
                            "Synthetic", "Synthetic")
                self.assertTrue(store.has_initial_recipient("careers@acorn.example", "other.example"))
                self.assertFalse(store.has_initial_recipient("careers@acorn.example", "acorn.example"))
            finally:
                store.close()

    @unittest.skipUnless(os.name == "posix", "POSIX symlink assertions")
    def test_no_symlink_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp)/"target.txt"
            target.write_text("unchanged")
            link = Path(temp)/"link.txt"
            link.symlink_to(target)
            with self.assertRaises(WorkflowError):
                private_text(link, "bad")
            self.assertEqual(target.read_text(), "unchanged")
