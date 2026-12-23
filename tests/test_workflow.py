"""Behavioral checks at evidence, approval, delivery and recovery boundaries."""
import copy
import io
import json
import os
import socket
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path
from unittest.mock import patch

from scoutreachflow.agents import (AgentRunner, BudgetExceeded, OpenAIResponses,
                                   reconcile, validate_assessment)
from scoutreachflow.cli import main, packaged_json
from scoutreachflow.core import (WorkflowError, digest, domain, email_address,
                                 in_send_window, now, stamp, validate_config)
from scoutreachflow.mail import (build_message, confirm_human_rejection, dispatch,
                                 ingest_message, queue_followups, reserve_send,
                                 resolve_attempt, sync_imap)
from scoutreachflow.pipeline import FixtureProvider, run_research
from scoutreachflow.store import Store
from scoutreachflow.web import CompanyFetcher, FetchError, fetch_public, public_addresses


class FakeTransport:
    def __init__(self, fail=False):
        self.fail, self.messages = fail, []

    def send(self, message):
        self.messages.append(message)
        if self.fail:
            raise TimeoutError("Simulated disconnect after DATA")
        return "test-provider-accepted"


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)
        self.config = packaged_json("career.json")
        self.config["delivery"].update(enabled=True, weekdays=list(range(7)), send_hours=[0, 24],
            require_inbox_sync=False, ack_effective_after="2020-01-01T00:00:00Z")
        self.fixtures = packaged_json("demo.json")
        self.bundles = {}
        for host, fixture in self.fixtures["companies"].items():
            source = copy.deepcopy(fixture["source"])
            source.update(checked_at=stamp(), content_hash=digest(source["text"]))
            self.bundles[host] = {"sources": [source], "errors": []}
        self.store = Store(self.path / "state.sqlite3", self.config)
        self.addCleanup(self.store.close)

    def research(self, hosts=("acorn.example",), **kwargs):
        candidates = [{"domain": host} for host in hosts]
        return run_research(self.config, self.store, FixtureProvider(self.fixtures["companies"]),
            candidates, fetcher=lambda host: copy.deepcopy(self.bundles[host]), **kwargs)

    def initial(self):
        row = self.store.db.execute("SELECT * FROM messages WHERE kind='initial'").fetchone()
        if row is None:
            self.research()
            row = self.store.db.execute("SELECT * FROM messages WHERE kind='initial'").fetchone()
        return row

    def authorize(self):
        self.store.set_meta("history_confirmed_at", stamp())
        row = self.initial()
        self.store.approve(row["id"], row["content_hash"])
        return row

    def send_initial(self):
        row = self.authorize()
        result = dispatch(self.store, self.config, FakeTransport())
        self.assertEqual(result[0]["status"], "sent")
        return self.store.message(row["id"])

    def reply(self, body="Thanks, we are not hiring at present.", **headers):
        parent = self.initial()
        message = EmailMessage()
        message["From"] = headers.pop("From", parent["recipient"])
        message["To"] = self.config["profile"]["email"]
        message["Subject"] = "Re: " + parent["subject"]
        message["Message-ID"] = headers.pop("Message-ID", "<reply-1@acorn.example>")
        message["In-Reply-To"] = parent["message_id"]
        message["Date"] = format_datetime(now())
        for key, value in headers.items():
            message[key] = value
        message.set_content(body)
        return message.as_bytes()

    def test_end_to_end_filters_duplicates_and_unknowns(self):
        result = self.research(("acorn.example", "www.acorn.example", "kite.example", "moss.example", "stone.example"))
        decisions = {r["domain"]: r["decision"] for r in result["outcomes"]}
        self.assertEqual(decisions, {"acorn.example": "ready", "kite.example": "exclude", "moss.example": "hold", "stone.example": "hold"})
        self.assertEqual(len(result["skipped"]), 1)
        self.assertEqual(result["metrics"]["fixture_calls"], 4)
        self.assertEqual(result["metrics"]["model_calls"], 0)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 1)

    def test_repeat_run_makes_no_calls_or_duplicate_drafts(self):
        self.research()
        result = self.research()
        self.assertEqual(result["metrics"]["fixture_calls"], 0)
        self.assertEqual(result["outcomes"], [])
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 1)

    def test_unknown_does_not_become_a_positive(self):
        result = self.research(("moss.example",))
        self.assertEqual(result["outcomes"][0]["decision"], "hold")
        self.assertEqual(result["metrics"]["fixture_calls"], 1)

    def test_conflicting_independent_assessments_hold(self):
        research = self.fixtures["companies"]["acorn.example"]["research"]
        review = copy.deepcopy(research)
        review["checks"][0]["status"] = "fail"
        self.assertEqual(reconcile(research, review)[0], "hold")

    def test_fabricated_quote_is_downgraded(self):
        result = copy.deepcopy(self.fixtures["companies"]["acorn.example"]["research"])
        result["checks"][0]["quote"] = "This sentence is not in the source"
        checked = validate_assessment(result, "acorn.example", self.bundles["acorn.example"]["sources"],
            self.config["target"]["criteria"], 72)
        self.assertEqual(checked["checks"][0]["status"], "unknown")

    def test_guessed_email_is_rejected(self):
        result = copy.deepcopy(self.fixtures["companies"]["acorn.example"]["research"])
        result["contact"]["email"] = "founder@acorn.example"
        with self.assertRaises(WorkflowError):
            validate_assessment(result, "acorn.example", self.bundles["acorn.example"]["sources"], self.config["target"]["criteria"], 72)

    def test_stale_evidence_is_rejected(self):
        source = self.bundles["acorn.example"]["sources"][0]
        source["checked_at"] = stamp(now() - timedelta(days=4))
        with self.assertRaises(WorkflowError):
            validate_assessment(self.fixtures["companies"]["acorn.example"]["research"], "acorn.example", [source], self.config["target"]["criteria"], 72)

    def test_changed_profile_cannot_reuse_old_state(self):
        changed = copy.deepcopy(self.config)
        changed["profile"]["background"] = "Different qualifications."
        with self.assertRaises(WorkflowError):
            other = Store(self.path / "state.sqlite3", changed)
            other.close()

    def test_operational_delivery_switch_can_change(self):
        changed = copy.deepcopy(self.config)
        changed["delivery"]["enabled"] = False
        other = Store(self.path / "state.sqlite3", changed)
        other.close()

    def test_header_injection_in_profile_is_rejected(self):
        self.config["profile"]["name"] = "Alex\r\nBcc: other@example.net"
        with self.assertRaises(WorkflowError):
            validate_config(self.config)

    def test_auto_delivery_requires_independent_review_configuration(self):
        self.config["research"]["review_mode"] = "manual"
        self.config["delivery"]["mode"] = "bounded_auto"
        with self.assertRaises(WorkflowError):
            validate_config(self.config)

    def test_token_admission_rejects_call_before_provider(self):
        self.config["research"]["max_run_tokens"] = 1
        runner = AgentRunner(self.config, self.store, FixtureProvider(self.fixtures["companies"]))
        with self.assertRaises(BudgetExceeded):
            runner.assess("acorn.example", self.bundles["acorn.example"]["sources"])
        self.assertEqual(runner.stats["fixture_calls"], 0)

    def test_call_budget_holds_candidate_without_partial_auto_approval(self):
        self.config["research"]["max_model_calls"] = 1
        result = self.research()
        self.assertEqual(result["outcomes"][0]["decision"], "deferred")
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 0)
        # A later ordinary run resumes the cached first assessment without a cooldown.
        second = self.research()
        self.assertEqual(second["outcomes"][0]["decision"], "ready")
        self.assertEqual(second["metrics"]["fixture_calls"], 1)

    def test_identical_source_packet_reuses_model_cache(self):
        first = AgentRunner(self.config, self.store, FixtureProvider(self.fixtures["companies"]))
        first.assess("acorn.example", self.bundles["acorn.example"]["sources"])
        second = AgentRunner(self.config, self.store, FixtureProvider(self.fixtures["companies"]))
        second.assess("acorn.example", self.bundles["acorn.example"]["sources"])
        self.assertEqual(second.stats["cache_hits"], 1)
        self.assertEqual(second.stats["fixture_calls"], 0)

    def test_blind_reviewer_does_not_receive_researcher_conclusions(self):
        packets = []
        fixture = FixtureProvider(self.fixtures["companies"])
        original = fixture.complete
        def inspect(system, packet, schema, output_limit):
            packets.append((system, copy.deepcopy(packet)))
            return original(system, packet, schema, output_limit)
        fixture.complete = inspect
        runner = AgentRunner(self.config, self.store, fixture)
        runner.assess("acorn.example", self.bundles["acorn.example"]["sources"])
        runner.assess("acorn.example", self.bundles["acorn.example"]["sources"], "reviewer")
        self.assertEqual(len(packets), 2)
        self.assertNotEqual(packets[0][0], packets[1][0])
        self.assertEqual(packets[0][1], packets[1][1])
        self.assertEqual(set(packets[1][1]), {"profile", "criteria", "company_domain", "sources"})

    def test_manual_approval_required_before_dispatch(self):
        self.initial()
        self.store.set_meta("history_confirmed_at", stamp())
        transport = FakeTransport()
        self.assertEqual(dispatch(self.store, self.config, transport)[0]["status"], "held")
        self.assertEqual(transport.messages, [])

    def test_wrong_approval_hash_is_rejected(self):
        with self.assertRaises(WorkflowError):
            self.store.approve(self.initial()["id"], "old-content")

    def test_edit_revokes_approval_and_auto_eligibility(self):
        row = self.authorize()
        self.store.edit(row["id"], "A new message.\n\nAlex")
        changed = self.store.message(row["id"])
        self.assertIsNone(changed["approval_hash"])
        self.assertFalse(changed["auto_eligible"])
        self.assertNotEqual(changed["content_hash"], row["content_hash"])

    def test_bounded_auto_can_send_reviewed_draft_without_manual_approval(self):
        self.initial()
        self.config["delivery"]["mode"] = "bounded_auto"
        self.store.set_meta("history_confirmed_at", stamp())
        self.assertEqual(dispatch(self.store, self.config, FakeTransport())[0]["status"], "sent")

    def test_disabled_delivery_and_unconfirmed_history_hold(self):
        row = self.authorize()
        self.config["delivery"]["enabled"] = False
        self.assertIsNone(reserve_send(self.store, self.config, row["id"])[0])
        self.config["delivery"]["enabled"] = True
        self.store.set_meta("history_confirmed_at", "")
        self.assertIsNone(reserve_send(self.store, self.config, row["id"])[0])

    def test_stale_or_incomplete_inbox_sync_holds(self):
        row = self.authorize()
        self.config["delivery"]["require_inbox_sync"] = True
        self.store.set_meta("inbox_synced_at", stamp(now() - timedelta(hours=1)))
        self.assertIsNone(reserve_send(self.store, self.config, row["id"])[0])
        self.store.set_meta("inbox_synced_at", stamp())
        self.assertIsNotNone(reserve_send(self.store, self.config, row["id"])[0])

    def test_suppression_overrides_existing_approval(self):
        row = self.authorize()
        self.store.suppress(row["domain"], "opt_out")
        self.assertEqual(dispatch(self.store, self.config, FakeTransport()), [])
        self.assertEqual(self.store.message(row["id"])["status"], "cancelled")

    def test_successful_send_is_not_replayed(self):
        self.authorize()
        transport = FakeTransport()
        self.assertEqual(dispatch(self.store, self.config, transport)[0]["status"], "sent")
        self.assertEqual(dispatch(self.store, self.config, transport), [])
        self.assertEqual(len(transport.messages), 1)

    def test_uncertain_smtp_attempt_is_never_automatically_retried(self):
        row = self.authorize()
        transport = FakeTransport(fail=True)
        self.assertEqual(dispatch(self.store, self.config, transport)[0]["status"], "uncertain")
        self.assertEqual(dispatch(self.store, self.config, transport), [])
        self.assertEqual(len(transport.messages), 1)
        resolve_attempt(self.store, row["id"], False, "Provider log confirms DATA was never accepted.")
        current = self.store.message(row["id"])
        self.assertEqual(current["status"], "draft")
        self.assertIsNone(current["approval_hash"])
        self.assertFalse(current["auto_eligible"])

    def test_reservation_survives_interrupted_process_and_counts_toward_quota(self):
        row = self.authorize()
        self.config["delivery"]["daily_send_limit"] = 1
        self.assertIsNotNone(reserve_send(self.store, self.config, row["id"])[0])
        self.assertEqual(self.store.message(row["id"])["status"], "sending")
        self.assertEqual(dispatch(self.store, self.config, FakeTransport()), [])
        resolve_attempt(self.store, row["id"], True, "Message found in provider accepted-mail log.")
        self.assertEqual(self.store.message(row["id"])["status"], "sent")

    def test_two_connections_cannot_reserve_same_message(self):
        row = self.authorize()
        other = Store(self.path / "state.sqlite3", self.config)
        try:
            self.assertIsNotNone(reserve_send(self.store, self.config, row["id"])[0])
            self.assertIsNone(reserve_send(other, self.config, row["id"])[0])
        finally:
            other.close()

    def test_followup_is_queued_once_and_in_same_thread(self):
        row = self.send_initial()
        self.store.db.execute("UPDATE messages SET sent_at=? WHERE id=?", (stamp(now() - timedelta(days=8)), row["id"]))
        first = queue_followups(self.store, self.config)
        second = queue_followups(self.store, self.config)
        self.assertEqual(first, second)
        followup = self.store.message(first[0])
        self.assertEqual(followup["in_reply_to"], row["message_id"])
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM messages WHERE kind='followup'").fetchone()[0], 1)

    def test_any_reply_cancels_pending_followup(self):
        row = self.send_initial()
        self.store.db.execute("UPDATE messages SET sent_at=? WHERE id=?", (stamp(now() - timedelta(days=8)), row["id"]))
        followup = queue_followups(self.store, self.config)[0]
        category = ingest_message(self.store, self.reply("Let's have a call next week."))
        self.assertEqual(category, "needs_review")
        self.assertEqual(self.store.message(followup)["status"], "cancelled")
        self.assertEqual(queue_followups(self.store, self.config), [])

    def test_human_rejection_acknowledgement_is_brief_and_deduplicated(self):
        self.send_initial()
        raw = self.reply()
        self.assertEqual(ingest_message(self.store, raw), "rejection_candidate")
        event = "<reply-1@acorn.example>"
        identifier = confirm_human_rejection(self.store, self.config, event)
        self.assertEqual(confirm_human_rejection(self.store, self.config, event), identifier)
        self.assertEqual(ingest_message(self.store, raw), "duplicate")
        acknowledgement = self.store.message(identifier)
        self.assertEqual(acknowledgement["status"], "draft")
        self.assertLess(len(acknowledgement["body"].split()), 30)
        self.assertEqual(acknowledgement["in_reply_to"], event)
        self.store.approve(identifier, acknowledgement["content_hash"])
        self.assertEqual(dispatch(self.store, self.config, FakeTransport())[0]["status"], "sent")

    def test_opt_out_gets_no_thank_you(self):
        self.send_initial()
        self.assertEqual(ingest_message(self.store, self.reply("Please remove me and do not contact me again.")), "opt_out")
        with self.assertRaises(WorkflowError):
            confirm_human_rejection(self.store, self.config, "<reply-1@acorn.example>")
        self.assertEqual(self.store.suppression("acorn.example"), "opt_out")

    def test_automated_rejection_gets_no_thank_you(self):
        self.send_initial()
        self.assertEqual(ingest_message(self.store, self.reply(**{"Auto-Submitted": "auto-replied"})), "automated")
        with self.assertRaises(WorkflowError):
            confirm_human_rejection(self.store, self.config, "<reply-1@acorn.example>")

    def test_different_sender_cannot_trigger_automatic_ack(self):
        self.send_initial()
        ingest_message(self.store, self.reply(From="someone@unrelated.example"))
        with self.assertRaises(WorkflowError):
            confirm_human_rejection(self.store, self.config, "<reply-1@acorn.example>")

    def test_pre_rule_rejection_is_not_acknowledged_retroactively(self):
        self.send_initial()
        ingest_message(self.store, self.reply(), received_at="2019-12-31T12:00:00Z")
        with self.assertRaises(WorkflowError):
            confirm_human_rejection(self.store, self.config, "<reply-1@acorn.example>")

    def test_refreshed_draft_revokes_old_approval(self):
        row = self.authorize()
        self.research(refresh=True)
        refreshed = self.store.message(row["id"])
        # A refreshed assessment has a new source timestamp only when retrieval did.
        self.assertEqual(refreshed["status"], "draft")
        self.bundles["acorn.example"]["sources"][0]["checked_at"] = stamp()
        self.research(refresh=True)
        self.assertIsNone(self.store.message(row["id"])["approval_hash"])

    def test_sources_expire_again_at_send_time(self):
        row = self.authorize()
        attempt, reason = reserve_send(self.store, self.config, row["id"], now() + timedelta(days=4))
        self.assertIsNone(attempt)
        self.assertIn("expired", reason)

    def test_message_headers_preserve_thread_and_identity(self):
        row = self.initial()
        message = build_message(self.config, row)
        self.assertEqual(str(message["Message-ID"]), row["message_id"])
        self.assertEqual(str(message["To"]), row["recipient"])
        self.assertIsNone(message["Bcc"])

    def test_offline_demo_never_contacts_external_services(self):
        with patch("scoutreachflow.web.build_opener", side_effect=AssertionError("Unexpected network")), \
             patch("socket.create_connection", side_effect=AssertionError("Unexpected socket")), \
             redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["demo", "--directory", str(self.path / "demo")]), 0)
        data = json.loads(output.getvalue())
        self.assertEqual(data["mode"], "offline_fixture")
        self.assertEqual(data["metrics"]["model_calls"], 0)
        self.assertTrue(Path(data["report"]).is_file())

    def additional_draft(self):
        first = self.initial()
        record = json.loads(self.store.company(first["domain"])["record"])
        self.store.record_company("elm.example", "Elm Forecast", "ready", record)
        identifier = self.store.draft(self.config, "elm.example", "careers@elm.example", "initial",
            "Analyst opportunities", first["body"], True, evidence_hash=digest(record))
        self.store.approve(identifier, self.store.message(identifier)["content_hash"])
        return identifier

    def test_daily_initial_company_limit_holds_second_company(self):
        self.authorize()
        self.additional_draft()
        self.config["delivery"]["daily_new_company_limit"] = 1
        results = dispatch(self.store, self.config, FakeTransport())
        self.assertEqual([r["status"] for r in results], ["sent", "held"])
        self.assertIn("Daily", results[1]["reason"])

    def test_uncertain_attempt_consumes_global_allowance(self):
        self.authorize()
        self.additional_draft()
        self.config["delivery"]["daily_send_limit"] = 1
        results = dispatch(self.store, self.config, FakeTransport(fail=True))
        self.assertEqual([r["status"] for r in results], ["uncertain", "held"])

    def test_acknowledgement_uses_total_limit_but_not_initial_company_limit(self):
        self.config["delivery"]["daily_new_company_limit"] = 1
        self.send_initial()
        ingest_message(self.store, self.reply())
        identifier = confirm_human_rejection(self.store, self.config, "<reply-1@acorn.example>")
        self.store.approve(identifier, self.store.message(identifier)["content_hash"])
        self.config["delivery"]["daily_send_limit"] = 1
        self.assertEqual(dispatch(self.store, self.config, FakeTransport())[0]["status"], "held")
        self.config["delivery"]["daily_send_limit"] = 2
        self.assertEqual(dispatch(self.store, self.config, FakeTransport())[0]["status"], "sent")

    def test_second_rejection_does_not_create_second_acknowledgement(self):
        self.send_initial()
        ingest_message(self.store, self.reply())
        first = confirm_human_rejection(self.store, self.config, "<reply-1@acorn.example>")
        ingest_message(self.store, self.reply(**{"Message-ID": "<reply-2@acorn.example>"}))
        second = confirm_human_rejection(self.store, self.config, "<reply-2@acorn.example>")
        self.assertEqual(first, second)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM messages WHERE kind='acknowledgement'").fetchone()[0], 1)

    def test_bounce_suppresses_company(self):
        self.send_initial()
        category = ingest_message(self.store, self.reply("Delivery failed.", From="mailer-daemon@mail.example"))
        self.assertEqual(category, "bounce")
        self.assertEqual(self.store.suppression("acorn.example"), "bounce")

    def test_cycle_refreshes_due_followup_before_dispatch(self):
        row = self.send_initial()
        self.store.db.execute("UPDATE messages SET sent_at=? WHERE id=?", (stamp(now() - timedelta(days=8)), row["id"]))
        result = run_research(self.config, self.store, FixtureProvider(self.fixtures["companies"]), [],
            fetcher=lambda host: copy.deepcopy(self.bundles[host]), refresh_due=True)
        self.assertEqual(result["outcomes"][0]["decision"], "ready")
        identifiers = queue_followups(self.store, self.config)
        self.assertEqual(len(identifiers), 1)
        followup = self.store.message(identifiers[0])
        self.store.approve(followup["id"], followup["content_hash"])
        self.assertEqual(dispatch(self.store, self.config, FakeTransport())[0]["status"], "sent")

    def imap_factory(self, fail_uid=None, validity=b"7"):
        payloads = {1: self.reply(**{"Message-ID": "<imap-1@acorn.example>"}),
                    2: self.reply(**{"Message-ID": "<imap-2@acorn.example>"})}
        date = now().strftime("%d-%b-%Y %H:%M:%S +0000")
        class FakeIMAP:
            def __init__(self, *args, **kwargs):
                pass
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def login(self, *args):
                return "OK", []
            def select(self, *args, **kwargs):
                return "OK", [b"2"]
            def response(self, key):
                return key, [validity]
            def uid(self, operation, *args):
                if operation == "search":
                    lower = int(args[-1].split(":")[0])
                    return "OK", [b" ".join(str(uid).encode() for uid in payloads if uid >= lower)]
                uid = int(args[0])
                if uid == fail_uid:
                    return "NO", []
                header = f'{uid} (UID {uid} INTERNALDATE "{date}" BODY[] {{100}}'.encode()
                return "OK", [(header, payloads[uid]), b")"]
        return FakeIMAP

    def test_partial_imap_batch_never_authorizes_delivery(self):
        self.send_initial()
        with patch.dict(os.environ, {"IMAP_HOST": "mail.example", "IMAP_USERNAME": "alex", "IMAP_PASSWORD": "private-test-password", "IMAP_FOLDER": "INBOX"}), \
             patch("scoutreachflow.mail.imaplib.IMAP4_SSL", self.imap_factory()):
            first = sync_imap(self.store, limit=1)
            self.assertTrue(first["has_more"])
            self.assertFalse(self.store.meta("inbox_synced_at"))
            second = sync_imap(self.store, limit=1)
            self.assertFalse(second["has_more"])
            self.assertTrue(self.store.meta("inbox_synced_at"))
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM incoming").fetchone()[0], 2)

    def test_imap_cursor_stops_at_failed_message(self):
        self.send_initial()
        key = "imap:" + digest(["mail.example", "alex", "INBOX"])
        with patch.dict(os.environ, {"IMAP_HOST": "mail.example", "IMAP_USERNAME": "alex", "IMAP_PASSWORD": "private-test-password", "IMAP_FOLDER": "INBOX"}), \
             patch("scoutreachflow.mail.imaplib.IMAP4_SSL", self.imap_factory(fail_uid=2)):
            with self.assertRaises(WorkflowError):
                sync_imap(self.store)
        self.assertEqual(self.store.meta(key + ":cursor"), "1")
        self.assertFalse(self.store.meta("inbox_synced_at"))

    def test_imap_uidvalidity_change_resets_cursor(self):
        self.send_initial()
        key = "imap:" + digest(["mail.example", "alex", "INBOX"])
        self.store.set_meta(key + ":validity", "6")
        self.store.set_meta(key + ":cursor", "999")
        with patch.dict(os.environ, {"IMAP_HOST": "mail.example", "IMAP_USERNAME": "alex", "IMAP_PASSWORD": "private-test-password", "IMAP_FOLDER": "INBOX"}), \
             patch("scoutreachflow.mail.imaplib.IMAP4_SSL", self.imap_factory()):
            result = sync_imap(self.store)
        self.assertEqual(result["processed"], 2)
        self.assertEqual(self.store.meta(key + ":cursor"), "2")

    def test_history_import_blocks_research_before_model_calls(self):
        config_path = self.path / "config.json"
        config_path.write_text(json.dumps(self.config))
        history = self.path / "history.csv"
        history.write_text("domain,email,status\nacorn.example,careers@acorn.example,contacted\n")
        with redirect_stdout(io.StringIO()):
            code = main(["--config", str(config_path), "--state", str(self.path / "state.sqlite3"), "history-import", str(history)])
        self.assertEqual(code, 0)
        result = self.research()
        self.assertEqual(result["outcomes"], [])
        self.assertEqual(result["metrics"]["fixture_calls"], 0)

    def test_send_preview_never_connects_to_mail_provider(self):
        self.initial()
        config_path = self.path / "config.json"
        config_path.write_text(json.dumps(self.config))
        with patch("scoutreachflow.cli.SMTPTransport", side_effect=AssertionError("Unexpected SMTP")), \
             redirect_stdout(io.StringIO()) as output:
            code = main(["--config", str(config_path), "send"])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(output.getvalue())["dry_run"])


class AdapterTest(unittest.TestCase):
    def test_domain_and_email_identity(self):
        self.assertEqual(domain("https://www.ACORN.example/careers"), "acorn.example")
        self.assertEqual(email_address("Careers@www.acorn.example"), "careers@www.acorn.example")
        for value in ("http://acorn.example", "https://user:pass@acorn.example", "https://acorn.example:444/"):
            with self.assertRaises(WorkflowError):
                domain(value)

    def test_private_and_mixed_dns_answers_are_blocked(self):
        for address in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "::1"):
            with patch("socket.getaddrinfo", return_value=[(socket.AF_INET, socket.SOCK_STREAM, 0, "", (address, 443))]):
                with self.assertRaises(FetchError):
                    public_addresses("company.example")

    def test_external_redirect_is_rejected_before_connection(self):
        with self.assertRaises(FetchError):
            fetch_public("https://attacker.example/path", "acorn.example")

    def test_fetch_page_limit_counts_homepage(self):
        fetcher = CompanyFetcher("acorn.example")
        def fake_page(url, chars):
            return {"id": url, "url": url, "text": "sample"}, ["/careers", "/contact", "/about"]
        with patch.object(fetcher, "check_robots"), patch.object(fetcher, "page", side_effect=fake_page) as page:
            bundle = fetcher.collect(3, 1000)
        self.assertEqual(page.call_count, 3)
        self.assertEqual(len(bundle["sources"]), 3)

    def test_send_window_tracks_daylight_saving(self):
        config = packaged_json("career.json")
        # 09:00 New York is 14:00 UTC in winter and 13:00 UTC in summer.
        self.assertTrue(in_send_window(config, datetime(2026, 12, 21, 14, tzinfo=timezone.utc)))
        self.assertTrue(in_send_window(config, datetime(2026, 7, 6, 13, tzinfo=timezone.utc)))
        self.assertFalse(in_send_window(config, datetime(2026, 12, 21, 13, tzinfo=timezone.utc)))

    def test_openai_responses_contract_and_usage(self):
        result = {"company_name": "Test"}
        response = {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(result)}]}],
                    "usage": {"input_tokens": 30, "output_tokens": 10, "input_tokens_details": {"cached_tokens": 5}}}
        with patch.dict(os.environ, {"OPENAI_MODEL": "configured-model", "OPENAI_API_KEY": "test-key"}), \
             patch("scoutreachflow.agents.api_json", return_value=response) as request:
            value, usage = OpenAIResponses().complete("system", {"sources": []}, {"type": "object"}, 100)
        self.assertEqual(value, result)
        payload = request.call_args.kwargs["payload"]
        self.assertFalse(payload["store"])
        self.assertEqual(payload["max_output_tokens"], 100)
        self.assertTrue(payload["text"]["format"]["strict"])
        self.assertEqual(usage["cached_input_tokens"], 5)


if __name__ == "__main__":
    unittest.main()
