"""Attachment approval, MIME delivery, local-file boundaries and state upgrades."""
import copy
import email
import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from datetime import timedelta
from email import policy
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

from scoutreachflow.attachments import attachment_manifest, load_attachments
from scoutreachflow.cli import main, packaged_json
from scoutreachflow.core import WorkflowError, digest, load_config, now, profile_hash, stamp, validate_config
from scoutreachflow.mail import (build_message, confirm_human_rejection, dispatch, ingest_message,
                                 queue_followups, reserve_send)
from scoutreachflow.pipeline import FixtureProvider, export_report, run_research
from scoutreachflow.store import Store


class CapturedTransport:
    def __init__(self):
        self.messages = []

    def send(self, message):
        self.messages.append(message)
        return "offline-accepted"


class AttachmentTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="attachments with spaces ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.directory = self.root / "attachments"
        self.directory.mkdir()
        self.config_path = self.root / "config.json"
        config = packaged_json("career.json")
        config["delivery"].update(attachments=["resume.pdf", "transcript.txt"], enabled=True,
            weekdays=list(range(7)), send_hours=[0, 24], require_inbox_sync=False,
            ack_effective_after="2020-01-01T00:00:00Z")
        self.config_path.write_text(json.dumps(config), encoding="utf-8")
        self.config = load_config(self.config_path)
        self.contents = {"resume.pdf": b"%PDF-1.4\nATTACHMENT_ONLY_VERSION_A\n", "transcript.txt": b"Fictional transcript\n"}
        for name, data in self.contents.items():
            (self.directory / name).write_bytes(data)
        self.fixtures = packaged_json("demo.json")
        source = copy.deepcopy(self.fixtures["companies"]["acorn.example"]["source"])
        source.update(checked_at=stamp(), content_hash=digest(source["text"]))
        self.bundle = {"sources": [source], "errors": []}
        self.store = Store(self.root / "state.sqlite3", self.config)
        self.addCleanup(self.store.close)
        self.store.set_meta("history_confirmed_at", stamp())
        for target in ("socket.create_connection", "scoutreachflow.web.build_opener"):
            guard = self.enterContext(patch(target, side_effect=AssertionError("Unexpected network")))
            self.addCleanup(guard.assert_not_called)

    def research(self, **kwargs):
        return run_research(self.config, self.store, FixtureProvider(self.fixtures["companies"]),
            [{"domain": "acorn.example"}], fetcher=lambda host: copy.deepcopy(self.bundle), **kwargs)

    def initial(self):
        self.research()
        return self.store.db.execute("SELECT * FROM messages WHERE kind='initial'").fetchone()

    def approve(self, row):
        self.store.approve(row["id"], row["content_hash"], config=self.config)

    def test_mime_roundtrip_matches_reviewed_files_and_export(self):
        row = self.initial()
        manifest = json.loads(row["attachments"])
        self.assertEqual(manifest, attachment_manifest(load_attachments(self.config)))
        self.approve(row)
        transport = CapturedTransport()
        self.assertEqual(dispatch(self.store, self.config, transport)[0]["status"], "sent")
        message = email.message_from_bytes(transport.messages[0].as_bytes(), policy=policy.default)
        self.assertEqual(message.get_content_type(), "multipart/mixed")
        self.assertEqual(message.get_body(preferencelist=("plain",)).get_content().replace("\r\n", "\n").strip(), row["body"].strip())
        self.assertEqual({part.get_filename(): part.get_payload(decode=True) for part in message.iter_attachments()}, self.contents)
        self.assertEqual([part.get_content_type() for part in message.iter_attachments()], ["application/pdf", "text/plain"])
        report = Path(export_report(self.config, self.store, self.root / "reports"))
        self.assertIn("resume.pdf", report.read_text(encoding="utf-8"))
        preview = email.message_from_bytes((report.parent / (row["id"] + ".eml")).read_bytes(), policy=policy.default)
        self.assertEqual(len(list(preview.iter_attachments())), 2)
        self.assertEqual(dispatch(self.store, self.config, transport), [])
        self.assertEqual(len(transport.messages), 1)

    def test_changed_same_size_bytes_hold_delivery_then_refresh_changes_approval_digest(self):
        row = self.initial()
        self.approve(row)
        (self.directory / "resume.pdf").write_bytes(self.contents["resume.pdf"].replace(b"VERSION_A", b"VERSION_B"))
        transport = CapturedTransport()
        held = dispatch(self.store, self.config, transport)[0]
        self.assertEqual(held["status"], "held")
        self.assertIn("Attachments changed", held["reason"])
        self.assertEqual(transport.messages, [])
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 0)
        self.assertIsNone(self.store.message(row["id"])["approval_hash"])
        self.assertEqual(self.store.message(row["id"])["auto_eligible"], 0)
        with self.assertRaises(WorkflowError):
            self.approve(row)
        self.research(refresh=True)
        revised = self.store.message(row["id"])
        self.assertEqual(revised["id"], row["id"])
        self.assertEqual(revised["evidence_hash"], row["evidence_hash"])
        self.assertNotEqual(revised["content_hash"], row["content_hash"])
        self.assertIsNone(revised["approval_hash"])
        self.approve(revised)
        self.assertEqual(dispatch(self.store, self.config, transport)[0]["status"], "sent")
        self.assertIn(b"VERSION_B", list(transport.messages[0].iter_attachments())[0].get_payload(decode=True))

    def test_adding_removing_reordering_or_renaming_files_holds_old_draft(self):
        row = self.initial()
        (self.directory / "renamed.pdf").write_bytes(self.contents["resume.pdf"])
        for names in ([], ["resume.pdf"], ["transcript.txt", "resume.pdf"],
                      ["renamed.pdf", "transcript.txt"], ["resume.pdf", "transcript.txt", "renamed.pdf"]):
            with self.subTest(names=names):
                self.store.approve(row["id"], row["content_hash"])
                self.config["delivery"]["attachments"] = names
                attempt, reason = reserve_send(self.store, self.config, row["id"])
                self.assertIsNone(attempt)
                self.assertIn("Attachments changed", reason)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 0)

    def test_missing_file_holds_without_smtp_or_uncertain_attempt(self):
        row = self.initial()
        self.approve(row)
        (self.directory / "resume.pdf").unlink()
        transport = CapturedTransport()
        result = dispatch(self.store, self.config, transport)[0]
        self.assertEqual(result["status"], "held")
        self.assertIn("resume.pdf", result["reason"])
        self.assertEqual(transport.messages, [])
        self.assertEqual(self.store.message(row["id"])["status"], "draft")
        self.assertIsNone(self.store.message(row["id"])["approval_hash"])
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 0)

    def test_bounded_auto_cannot_bypass_changed_attachments(self):
        row = self.initial()
        self.config["delivery"]["mode"] = "bounded_auto"
        self.assertTrue(row["auto_eligible"])
        (self.directory / "resume.pdf").write_bytes(b"Replacement document")
        attempt, reason = reserve_send(self.store, self.config, row["id"])
        self.assertIsNone(attempt)
        self.assertIn("Attachments changed", reason)
        self.assertEqual(self.store.message(row["id"])["auto_eligible"], 0)

    def test_dispatch_uses_captured_approved_bytes_if_file_changes_after_reservation(self):
        row = self.initial()
        self.approve(row)
        real_reserve = reserve_send
        def reserve_and_change(*args, **kwargs):
            result = real_reserve(*args, **kwargs)
            (self.directory / "resume.pdf").write_bytes(b"Later unreviewed content")
            return result
        transport = CapturedTransport()
        with patch("scoutreachflow.mail.reserve_send", side_effect=reserve_and_change):
            self.assertEqual(dispatch(self.store, self.config, transport)[0]["status"], "sent")
        sent = list(transport.messages[0].iter_attachments())[0]
        self.assertEqual(sent.get_payload(decode=True), self.contents["resume.pdf"])

    def test_followups_and_acknowledgements_never_reattach_documents(self):
        row = self.initial()
        self.approve(row)
        dispatch(self.store, self.config, CapturedTransport())
        for path in self.directory.iterdir():
            path.unlink()
        identifier = queue_followups(self.store, self.config, now() + timedelta(days=8))[0]
        followup = build_message(self.config, self.store.message(identifier))
        self.assertEqual(list(followup.iter_attachments()), [])
        self.assertEqual(followup["In-Reply-To"], row["message_id"])
        reply = EmailMessage()
        reply["From"], reply["To"] = row["recipient"], self.config["profile"]["email"]
        reply["Message-ID"], reply["In-Reply-To"] = "<attachment-reply@acorn.example>", row["message_id"]
        reply["Date"] = format_datetime(now())
        reply.set_content("We are not hiring at present.")
        ingest_message(self.store, reply.as_bytes())
        ack_id = confirm_human_rejection(self.store, self.config, str(reply["Message-ID"]))
        self.assertEqual(list(build_message(self.config, self.store.message(ack_id)).iter_attachments()), [])

    def test_export_removes_stale_preview_and_reports_changed_file(self):
        row = self.initial()
        output = self.root / "reports"
        export_report(self.config, self.store, output)
        preview = output / (row["id"] + ".eml")
        self.assertTrue(preview.exists())
        (self.directory / "resume.pdf").write_bytes(b"Changed")
        report = Path(export_report(self.config, self.store, output)).read_text(encoding="utf-8")
        self.assertFalse(preview.exists())
        self.assertIn("Attachments changed", report)
        self.assertIn(json.loads(row["attachments"])[0]["sha256"], report)

    def test_missing_attachment_fails_before_discovery_fetch_or_model_calls(self):
        (self.directory / "resume.pdf").unlink()
        provider, fetcher, discovery = MagicMock(), MagicMock(), MagicMock()
        with self.assertRaises(WorkflowError):
            run_research(self.config, self.store, provider, fetcher=fetcher, search=discovery)
        provider.complete.assert_not_called()
        fetcher.assert_not_called()
        discovery.search.assert_not_called()

    def test_filename_validation_rejects_paths_unsafe_names_duplicates_and_unsupported_types(self):
        cases = (["../resume.pdf"], ["/tmp/resume.pdf"], ["C:\\resume.pdf"], ["folder/resume.pdf"],
                 ["a\nBcc.pdf"], ["a\x7f.pdf"], ["resume.exe"], [".secret.pdf"], ["CON.pdf"],
                 ["resume.pdf "], ["resume.pdf", "RESUME.PDF"], [""], "resume.pdf", None, [7],
                 [f"{index}.pdf" for index in range(6)])
        for names in cases:
            with self.subTest(names=names):
                config = copy.deepcopy(self.config)
                config["delivery"]["attachments"] = names
                with self.assertRaises(WorkflowError):
                    validate_config(config)

    def test_empty_files_and_combined_or_individual_oversize_are_rejected(self):
        for sizes in ((0, 3), (11, 3), (6, 6)):
            for name, size in zip(self.contents, sizes):
                (self.directory / name).write_bytes(b"x" * size)
            with self.subTest(sizes=sizes), patch("scoutreachflow.attachments.MAX_TOTAL_BYTES", 10):
                with self.assertRaises(WorkflowError):
                    load_attachments(self.config)

    def test_directories_and_special_files_are_rejected(self):
        (self.directory / "folder.pdf").mkdir()
        self.config["delivery"]["attachments"] = ["folder.pdf"]
        with self.assertRaises(WorkflowError):
            load_attachments(self.config)
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.directory / "pipe.pdf")
            self.config["delivery"]["attachments"] = ["pipe.pdf"]
            with self.assertRaises(WorkflowError):
                load_attachments(self.config)

    def test_symlinked_file_or_directory_cannot_escape_private_attachment_folder(self):
        outside = self.root / "other.pdf"
        outside.write_bytes(b"Private unrelated file")
        link = self.directory / "linked.pdf"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("This OS/user does not permit symlink creation")
        self.config["delivery"]["attachments"] = ["linked.pdf"]
        with self.assertRaises(WorkflowError):
            load_attachments(self.config)
        link.unlink()
        for path in self.directory.iterdir():
            path.unlink()
        self.directory.rmdir()
        self.directory.symlink_to(self.root, target_is_directory=True)
        self.config["delivery"]["attachments"] = ["other.pdf"]
        with self.assertRaises(WorkflowError):
            load_attachments(self.config)

    def test_unicode_filename_and_config_relative_resolution_work_from_another_cwd(self):
        name = "Résumé 2027.PDF"
        (self.directory / name).write_bytes(b"Fictional document")
        self.config["delivery"]["attachments"] = [name]
        original_directory = Path.cwd()
        unrelated = self.root / "unrelated"
        unrelated.mkdir()
        try:
            os.chdir(unrelated)
            row = self.initial()
            message = email.message_from_bytes(build_message(self.config, row).as_bytes(), policy=policy.default)
        finally:
            os.chdir(original_directory)
        self.assertEqual(list(message.iter_attachments())[0].get_filename(), name)

    def test_existing_config_defaults_to_plain_text_without_changing_campaign_fingerprint(self):
        before = profile_hash(self.config)
        self.config["delivery"].pop("attachments")
        validate_config(self.config)
        self.assertEqual(profile_hash(self.config), before)
        row = self.initial()
        self.assertEqual(json.loads(row["attachments"]), [])
        self.assertEqual(build_message(self.config, row).get_content_type(), "text/plain")
        self.assertEqual(list(build_message(self.config, row).iter_attachments()), [])

    def test_documents_and_paths_are_not_supplied_to_models_or_persisted_as_bytes(self):
        provider = FixtureProvider(self.fixtures["companies"])
        original = provider.complete
        packets = []
        def complete(system, packet, schema, output_limit):
            packets.append(json.dumps(packet))
            return original(system, packet, schema, output_limit)
        provider.complete = complete
        run_research(self.config, self.store, provider, [{"domain": "acorn.example"}],
                     fetcher=lambda host: copy.deepcopy(self.bundle))
        serialized = "\n".join(packets)
        self.assertNotIn("resume.pdf", serialized)
        self.assertNotIn("ATTACHMENT_ONLY_VERSION_A", serialized)
        self.assertNotIn(str(self.root), serialized)
        for row in self.store.db.execute("SELECT data FROM audit"):
            self.assertNotIn("ATTACHMENT_ONLY_VERSION_A", row[0])
            self.assertNotIn(str(self.root), row[0])

    def test_refresh_does_not_change_sent_message_attachment_history(self):
        row = self.initial()
        self.approve(row)
        dispatch(self.store, self.config, CapturedTransport())
        sent = dict(self.store.message(row["id"]))
        (self.directory / "resume.pdf").write_bytes(b"Updated resume")
        self.research(refresh=True)
        self.assertEqual(dict(self.store.message(row["id"])), sent)

    def test_legacy_database_upgrade_preserves_approval_ids_and_history(self):
        self.config["delivery"]["attachments"] = []
        row = self.initial()
        self.approve(row)
        expected = dict(self.store.message(row["id"]))
        self.store.close()
        with closing(sqlite3.connect(self.root / "state.sqlite3")) as db:
            db.execute("ALTER TABLE messages DROP COLUMN attachments")
            db.commit()
        upgraded = Store(self.root / "state.sqlite3", self.config)
        self.addCleanup(upgraded.close)
        self.assertEqual(dict(upgraded.message(row["id"])), expected)
        self.assertTrue(upgraded.meta("history_confirmed_at"))
        self.assertEqual(len(upgraded.db.execute("SELECT * FROM messages").fetchall()), 1)

    def test_init_creates_private_attachment_folder_and_empty_default(self):
        directory = self.root / "fresh campaign"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["init", "--directory", str(directory)]), 0)
        self.assertTrue((directory / "attachments").is_dir())
        self.assertEqual(load_config(directory / "config.json")["delivery"]["attachments"], [])
        self.assertIn("*", (directory / ".gitignore").read_text())


if __name__ == "__main__":
    unittest.main()
