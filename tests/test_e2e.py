"""Offline CLI lifecycle tests. External services are simulated; sockets are blocked."""
import copy
import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import ExitStack, closing, contextmanager, redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path
from unittest.mock import patch

from scoutreachflow.cli import main, packaged_json
from scoutreachflow.core import digest, stamp


class CapturedDelivery:
    def __init__(self):
        self.attempts = []
        self.accepted = []
        self.fail_next = False

    def send(self, message):
        self.attempts.append(message)
        if self.fail_next:
            self.fail_next = False
            raise TimeoutError("Synthetic disconnect after DATA")
        self.accepted.append(message)
        return "offline-capture:" + message["Message-ID"]


class Scenario:
    """Private fictional campaign, real application internals, simulated I/O."""
    def __init__(self, case, directory, provider):
        self.case, self.root, self.provider = case, directory, provider
        self.config_path = self.root / "campaign" / "config.json"
        self.state = self.config_path.parent / "state.sqlite3"
        self.when = datetime.now(timezone.utc).replace(microsecond=0)
        self.fixtures = packaged_json("demo.json")
        self.transport = CapturedDelivery()
        self.mailbox, self.model_calls, self.directory_calls = {}, [], []

    def install(self, stack):
        stack.enter_context(patch.dict(os.environ, {
            "LLM_PROVIDER": self.provider, "OPENAI_API_KEY": "offline-placeholder",
            "OPENAI_MODEL": "offline-model", "ANTHROPIC_API_KEY": "offline-placeholder",
            "ANTHROPIC_MODEL": "offline-model", "IMAP_HOST": "imap.offline.invalid",
            "IMAP_USERNAME": "alex@example.net", "IMAP_PASSWORD": "offline-placeholder",
            "IMAP_FOLDER": "INBOX", "IMAP_PORT": "993",
        }))
        for module in ("core", "mail", "store", "agents", "pipeline"):
            stack.enter_context(patch("scoutreachflow." + module + ".now", side_effect=lambda: self.when))
        for target in ("socket.create_connection", "socket.getaddrinfo", "socket.socket.connect",
                       "socket.socket.connect_ex", "scoutreachflow.web.build_opener"):
            stack.enter_context(patch(target, side_effect=AssertionError("Offline test attempted network access")))
        stack.enter_context(patch("scoutreachflow.web.api_json", side_effect=self.directory))
        stack.enter_context(patch("scoutreachflow.agents.api_json", side_effect=self.model))
        stack.enter_context(patch("scoutreachflow.pipeline.CompanyFetcher.collect", autospec=True,
                                  side_effect=self.collect))
        stack.enter_context(patch("scoutreachflow.cli.SMTPTransport", return_value=self.transport))
        stack.enter_context(patch("scoutreachflow.mail.imaplib.IMAP4_SSL", side_effect=self.imap))
        self.cli("init", "--directory", str(self.config_path.parent))
        config = json.loads(self.config_path.read_text(encoding="utf-8"))
        config["discovery"]["max_pages_per_query"] = 1
        config["delivery"].update(enabled=True, mode="manual", weekdays=list(range(7)),
            send_hours=[0, 24], timezone="UTC", require_inbox_sync=True,
            followup_after_days=1, ack_effective_after="2020-01-01T00:00:00Z")
        self.config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")

    def cli(self, *arguments, expected=0):
        output, error = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(error):
            code = main(["--config", str(self.config_path), *arguments])
        self.case.assertEqual(code, expected, error.getvalue())
        return json.loads(output.getvalue()) if code == 0 else error.getvalue()

    def rows(self, sql):
        with closing(sqlite3.connect(self.state)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(sql)]

    def message(self, kind):
        matches = [row for row in self.rows("SELECT * FROM messages") if row["kind"] == kind]
        self.case.assertEqual(len(matches), 1)
        return matches[0]

    def approve(self, row):
        return self.cli("approve", row["id"], "--digest", row["content_hash"])

    def directory(self, url, **kwargs):
        self.case.assertTrue(url.startswith("https://api.ycombinator.com/v0.1/companies?"))
        self.directory_calls.append(url)
        row = {"name": "Acorn Forecast", "slug": "acorn-forecast", "website": "https://acorn.example/",
               "status": "Active", "teamSize": 12, "locations": ["Boston"], "regions": [], "badges": []}
        return {"companies": [row, copy.deepcopy(row)], "page": 1, "totalPages": 1, "nextPage": None}

    def collect(self, fetcher, max_pages, max_chars):
        self.case.assertEqual(fetcher.host, "acorn.example")
        source = copy.deepcopy(self.fixtures["companies"][fetcher.host]["source"])
        source.update(checked_at=stamp(), content_hash=digest(source["text"]))
        return {"sources": [source], "errors": []}

    def model(self, url, payload=None, headers=None):
        is_openai = url == "https://api.openai.com/v1/responses"
        self.case.assertEqual(url, "https://api.openai.com/v1/responses" if self.provider == "openai"
                              else "https://api.anthropic.com/v1/messages")
        system = payload["instructions"] if is_openai else payload["system"]
        packet = json.loads(payload["input"] if is_openai else payload["messages"][0]["content"])
        self.case.assertEqual(set(packet), {"profile", "criteria", "company_domain", "sources"})
        self.case.assertEqual(packet["company_domain"], "acorn.example")
        role = "reviewer" if system.startswith("Independently") else "researcher"
        self.model_calls.append(role)
        assessment = copy.deepcopy(self.fixtures["companies"]["acorn.example"]["research"])
        content = json.dumps(assessment)
        if is_openai:
            return {"status": "completed", "output": [{"type": "message", "content": [
                {"type": "output_text", "text": content}]}],
                "usage": {"input_tokens": 100, "output_tokens": 80}}
        return {"type": "message", "stop_reason": "end_turn", "content": [{"type": "text", "text": content}],
                "usage": {"input_tokens": 100, "output_tokens": 80}}

    def imap(self, *args, **kwargs):
        scenario = self
        class Inbox:
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def login(self, *args):
                return "OK", []
            def select(self, folder, readonly=False):
                scenario.case.assertTrue(readonly)
                return "OK", []
            def response(self, name):
                return name, [b"7"]
            def uid(self, operation, *args):
                if operation == "search":
                    lower = int(args[-1].split(":")[0])
                    uids = [str(uid).encode() for uid in sorted(scenario.mailbox) if uid >= lower]
                    return "OK", [b" ".join(uids)]
                scenario.case.assertEqual(operation, "fetch")
                scenario.case.assertIn("BODY.PEEK[]", args[-1])
                uid = int(args[0])
                raw, received = scenario.mailbox[uid]
                date = received.strftime("%d-%b-%Y %H:%M:%S %z")
                header = f'{uid} (UID {uid} INTERNALDATE "{date}" BODY[] {{{len(raw)}}}'.encode()
                return "OK", [(header, raw), b")"]
        return Inbox()

    def research(self):
        result = self.cli("run")
        self.case.assertEqual([row["decision"] for row in result["outcomes"]], ["ready"])
        self.case.assertEqual(self.model_calls, ["researcher", "reviewer"])
        self.case.assertTrue(Path(result["report"]).is_file())
        return self.message("initial")

    def confirm_history(self):
        history = self.root / "history.csv"
        history.write_text("domain,email,status\nblocked.example,,contacted\n", encoding="utf-8")
        self.cli("history-import", str(history))
        self.cli("history-confirm", "--note", "Fictional isolated E2E campaign; synthetic history imported.")

    def reply(self, body, identifier="<offline-reply@acorn.example>"):
        parent = self.message("initial")
        message = EmailMessage()
        message["From"], message["To"] = parent["recipient"], "alex@example.net"
        message["Subject"] = "Re: " + parent["subject"]
        message["Message-ID"], message["In-Reply-To"] = identifier, parent["message_id"]
        message["Date"] = format_datetime(self.when)
        message.set_content(body)
        self.mailbox[len(self.mailbox) + 1] = (message.as_bytes(), self.when)
        return identifier


class OfflineEndToEndTest(unittest.TestCase):
    @contextmanager
    def scenario(self, provider="openai"):
        with ExitStack() as stack:
            directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="scoutreachflow e2e ")))
            scenario = Scenario(self, directory, provider)
            scenario.install(stack)
            yield scenario

    def test_attachment_approval_refresh_and_captured_delivery_for_both_providers(self):
        for provider in ("openai", "anthropic"):
            with self.subTest(provider=provider), self.scenario(provider) as s:
                config = json.loads(s.config_path.read_text())
                config["delivery"]["attachments"] = ["resume.pdf"]
                s.config_path.write_text(json.dumps(config), encoding="utf-8")
                document = s.config_path.parent / "attachments" / "resume.pdf"
                document.write_bytes(b"%PDF-1.4 Fictional CV version A")
                original = s.research()
                s.confirm_history()
                s.approve(original)
                document.write_bytes(b"%PDF-1.4 Fictional CV version B")
                self.assertEqual(s.cli("send", "--live")["sent"][0]["status"], "held")
                self.assertEqual(s.transport.attempts, [])
                self.assertEqual(s.rows("SELECT * FROM attempts"), [])
                s.cli("run", "--refresh")
                revised = s.message("initial")
                self.assertEqual(revised["id"], original["id"])
                self.assertNotEqual(revised["content_hash"], original["content_hash"])
                self.assertIsNone(revised["approval_hash"])
                self.assertEqual(len(s.model_calls), 2)
                s.approve(revised)
                self.assertTrue(s.cli("send")["dry_run"])
                self.assertEqual(s.cli("send", "--live")["sent"][0]["status"], "sent")
                parts = list(s.transport.accepted[0].iter_attachments())
                self.assertEqual(len(parts), 1)
                self.assertEqual(parts[0].get_filename(), "resume.pdf")
                self.assertEqual(parts[0].get_payload(decode=True), document.read_bytes())
                self.assertEqual(s.cli("send", "--live")["sent"], [])
                self.assertEqual(len(s.transport.accepted), 1)

    def test_manual_outreach_reply_and_acknowledgement_lifecycle(self):
        for provider in ("openai", "anthropic"):
            with self.subTest(provider=provider), self.scenario(provider) as s:
                original = s.research()
                s.confirm_history()
                held = s.cli("send", "--live")
                self.assertEqual(held["sent"][0]["status"], "held")
                self.assertEqual(s.transport.attempts, [])
                s.approve(original)
                revised = s.root / "revised.txt"
                revised.write_text(original["body"] + "\nOffline review edit.\n", encoding="utf-8")
                s.cli("edit", original["id"], "--body-file", str(revised))
                self.assertIn("Draft changed", s.cli("approve", original["id"], "--digest",
                                                   original["content_hash"], expected=2))
                self.assertEqual(s.cli("send", "--live")["sent"][0]["status"], "held")
                s.approve(s.message("initial"))
                self.assertTrue(s.cli("send")["dry_run"])
                self.assertEqual(s.transport.attempts, [])
                self.assertEqual(s.cli("send", "--live")["sent"][0]["status"], "sent")
                self.assertEqual(s.cli("send", "--live")["sent"], [])
                self.assertEqual(s.cli("run")["outcomes"], [])
                self.assertEqual(len(s.model_calls), 2)
                self.assertEqual(len(s.transport.accepted), 1)
                s.when += timedelta(days=2)
                followups = s.cli("followups")["draft_ids"]
                self.assertEqual(len(followups), 1)
                self.assertEqual(s.cli("followups")["draft_ids"], followups)
                self.assertEqual(s.message("followup")["in_reply_to"], original["message_id"])
                event = s.reply("Thanks for your message. We are not hiring at present.")
                self.assertEqual(s.cli("sync-inbox")["processed"], 1)
                self.assertEqual(s.cli("sync-inbox")["processed"], 0)
                self.assertEqual(s.message("followup")["status"], "cancelled")
                ack = s.cli("confirm-rejection", event)["draft_id"]
                self.assertEqual(s.cli("confirm-rejection", event)["draft_id"], ack)
                self.assertEqual(s.cli("send", "--live")["sent"][0]["status"], "held")
                s.approve(s.message("acknowledgement"))
                self.assertEqual(s.cli("send", "--live")["sent"][0]["status"], "sent")
                self.assertEqual(s.transport.accepted[-1]["In-Reply-To"], event)
                self.assertEqual(len(s.transport.accepted), 2)
                self.assertEqual(s.cli("followups")["draft_ids"], [])
                self.assertEqual(s.cli("send", "--live")["sent"], [])
                s.cli("export")
                status = s.cli("status")
                self.assertEqual(status["messages"], {"cancelled": 1, "sent": 2})
                self.assertEqual(status["inbox_categories"], {"human_rejection": 1})

    def test_uncertain_delivery_requires_resolution_and_fresh_approval(self):
        with self.scenario() as s:
            original = s.research()
            s.confirm_history()
            s.approve(original)
            s.transport.fail_next = True
            self.assertEqual(s.cli("send", "--live")["sent"][0]["status"], "uncertain")
            self.assertEqual(s.cli("send", "--live")["sent"], [])
            self.assertEqual(len(s.transport.attempts), 1)
            s.cli("resolve", original["id"], "--delivered", "no", "--note",
                  "Synthetic provider evidence confirms no message was accepted.")
            self.assertEqual(s.cli("send", "--live")["sent"][0]["status"], "held")
            self.assertEqual(len(s.transport.attempts), 1)
            s.approve(s.message("initial"))
            self.assertEqual(s.cli("send", "--live")["sent"][0]["status"], "sent")
            self.assertEqual(len(s.transport.attempts), 2)
            self.assertEqual(len(s.transport.accepted), 1)
            self.assertEqual(s.cli("send", "--live")["sent"], [])

    def test_opt_out_stops_followups_and_acknowledgements(self):
        with self.scenario() as s:
            original = s.research()
            s.confirm_history()
            s.approve(original)
            self.assertEqual(s.cli("send", "--live")["sent"][0]["status"], "sent")
            s.when += timedelta(days=2)
            self.assertEqual(len(s.cli("followups")["draft_ids"]), 1)
            event = s.reply("Please remove me. Do not contact me again.", "<offline-optout@acorn.example>")
            self.assertEqual(s.cli("sync-inbox")["processed"], 1)
            self.assertEqual(s.message("followup")["status"], "cancelled")
            s.cli("confirm-rejection", event, expected=2)
            self.assertEqual(s.cli("followups")["draft_ids"], [])
            self.assertEqual(s.cli("send", "--live")["sent"], [])
            self.assertEqual(len(s.transport.accepted), 1)
            self.assertEqual(s.cli("status")["inbox_categories"], {"opt_out": 1})
            self.assertEqual(s.rows("SELECT key,reason FROM suppressions WHERE key='acorn.example'"),
                             [{"key": "acorn.example", "reason": "opt_out"}])


if __name__ == "__main__":
    unittest.main()
