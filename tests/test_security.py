"""Offline regressions for credential, retrieval and delivery safety boundaries."""
import copy
import io
import json
import os
import socket
import ssl
import tempfile
import unittest
from contextlib import contextmanager
from email.message import EmailMessage, Message
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.request import HTTPSHandler, ProxyHandler, build_opener
from urllib.response import addinfourl
from urllib.robotparser import RobotFileParser

from scoutreachflow.cli import packaged_json
from scoutreachflow.core import WorkflowError, digest, stamp
from scoutreachflow.mail import SMTPTransport, reserve_send
from scoutreachflow.pipeline import FixtureProvider, run_research
from scoutreachflow.store import Store
from scoutreachflow.web import (FETCH_POLICY_VERSION, CompanyFetcher, FetchError,
                               api_json, public_addresses)


class MemoryHTTPS(HTTPSHandler):
    """Use urllib's real status/redirect processing without opening a socket."""
    def __init__(self, status=200, location=None, body=b'{"ok": true}'):
        super().__init__()
        self.status, self.location, self.body = status, location, body
        self.requests = []

    def https_open(self, request):
        self.requests.append(request)
        headers = Message()
        headers["Content-Type"] = "application/json"
        if self.location:
            headers["Location"] = self.location
        response = addinfourl(io.BytesIO(self.body), headers, request.full_url, self.status)
        response.msg = "OK" if self.status == 200 else "Simulated error"
        return response


class APISafetyTest(unittest.TestCase):
    @contextmanager
    def adapter(self, handler):
        def opener(*handlers):
            return build_opener(ProxyHandler({}), handler, *handlers)
        with patch("scoutreachflow.web.build_opener", side_effect=opener), \
             patch("socket.create_connection", side_effect=AssertionError("Unexpected socket")) as network:
            try:
                yield
            finally:
                network.assert_not_called()

    def test_api_redirects_never_forward_credentials_or_post_body(self):
        destinations = ("https://api.audit/other", "https://different.audit/", "http://different.audit/")
        for status in (301, 302, 303, 307, 308):
            for destination in destinations:
                for payload in (None, {"private": "AUDIT_PLACEHOLDER"}):
                    with self.subTest(status=status, destination=destination, post=payload is not None):
                        handler = MemoryHTTPS(status, destination)
                        with self.adapter(handler), self.assertRaises(WorkflowError):
                            api_json("https://api.audit/v1", payload, {
                                "Authorization": "Bearer AUDIT_PLACEHOLDER",
                                "x-api-key": "AUDIT_PLACEHOLDER",
                                "X-Subscription-Token": "AUDIT_PLACEHOLDER"})
                        self.assertEqual(len(handler.requests), 1)
                        self.assertEqual(handler.requests[0].full_url, "https://api.audit/v1")

    def test_api_requires_https_before_creating_an_opener(self):
        for url in ("http://api.audit/", "file:///private", "data:application/json,{}"):
            with self.subTest(url=url), patch("scoutreachflow.web.build_opener") as opener:
                with self.assertRaisesRegex(WorkflowError, "HTTPS"):
                    api_json(url)
                opener.assert_not_called()

    def test_api_success_still_decodes_json(self):
        handler = MemoryHTTPS()
        with self.adapter(handler):
            self.assertEqual(api_json("https://api.audit/v1", {"input": "fixture"}), {"ok": True})
        self.assertEqual(len(handler.requests), 1)
        self.assertEqual(handler.requests[0].get_method(), "POST")

    def test_api_error_does_not_echo_response_body_or_retry(self):
        handler = MemoryHTTPS(401, body=b'private prompt and AUDIT_PLACEHOLDER')
        with self.adapter(handler), self.assertRaises(WorkflowError) as error:
            api_json("https://api.audit/v1")
        self.assertNotIn("AUDIT_PLACEHOLDER", str(error.exception))
        self.assertNotIn("private prompt", str(error.exception))
        self.assertIn("HTTPError", str(error.exception))
        self.assertEqual(len(handler.requests), 1)

    def test_api_response_size_is_bounded(self):
        handler = MemoryHTTPS(body=b" " * 4000001)
        with self.adapter(handler), self.assertRaises(WorkflowError):
            api_json("https://api.audit/v1")
        self.assertEqual(len(handler.requests), 1)


class RetrievalSafetyTest(unittest.TestCase):
    def test_dns_rejects_multicast_in_either_family_or_mixed_answers(self):
        for addresses in (("224.0.0.1",), ("ff02::1",), ("8.8.8.8", "224.0.0.1"),
                          ("fec0::1",), ("::ffff:224.0.0.1",), ("::ffff:127.0.0.1",)):
            answers = [(socket.AF_INET6 if ":" in address else socket.AF_INET,
                        socket.SOCK_STREAM, 6, "", (address, 443)) for address in addresses]
            with self.subTest(addresses=addresses), patch("socket.getaddrinfo", return_value=answers):
                with self.assertRaisesRegex(FetchError, "unicast"):
                    public_addresses("company.audit")

    def test_dns_allows_public_unicast_without_connecting(self):
        addresses = ["8.8.8.8", "2606:4700:4700::1111", "::ffff:8.8.8.8"]
        answers = [(0, socket.SOCK_STREAM, 6, "", (address, 443)) for address in addresses]
        with patch("socket.getaddrinfo", return_value=answers):
            self.assertEqual(public_addresses("company.audit"), addresses)

    def redirected_page(self, destination):
        fetcher = CompanyFetcher("company.audit")
        fetcher.robots = RobotFileParser()
        fetcher.robots.parse(["User-agent: *", "Disallow: /blocked"])
        fetcher.delay = 0
        requested = []

        class Connection:
            def __init__(self, host, **kwargs):
                self.host = host

            def request(self, method, path, headers):
                self.path = path
                requested.append((self.host, path))

            def getresponse(self):
                response = MagicMock()
                response.status = 302 if self.path == "/start" else 200
                response.getheaders.return_value = ([("Location", destination)] if response.status == 302
                                                     else [("Content-Type", "text/html")])
                response.read.return_value = b"<p>Public careers page</p>"
                return response

            def close(self):
                pass

        return fetcher, requested, Connection

    def test_disallowed_redirect_is_held_before_second_connection(self):
        fetcher, requested, connection = self.redirected_page("/blocked")
        with patch("scoutreachflow.web.PinnedHTTPS", connection):
            with self.assertRaisesRegex(FetchError, "robots"):
                fetcher.page("https://company.audit/start", 1000)
        self.assertEqual(requested, [("company.audit", "/start")])

    def test_allowed_redirect_retains_final_source_identity(self):
        fetcher, requested, connection = self.redirected_page("/careers")
        with patch("scoutreachflow.web.PinnedHTTPS", connection):
            source, _ = fetcher.page("https://company.audit/start", 1000)
        self.assertEqual(requested, [("company.audit", "/start"), ("company.audit", "/careers")])
        self.assertEqual(source["url"], "https://company.audit/careers")
        self.assertIn("Public careers page", source["text"])

    def test_cross_domain_and_http_redirects_remain_held(self):
        for destination in ("https://different.audit/careers", "http://company.audit/careers"):
            fetcher, requested, connection = self.redirected_page(destination)
            with self.subTest(destination=destination), patch("scoutreachflow.web.PinnedHTTPS", connection):
                with self.assertRaises(WorkflowError):
                    fetcher.page("https://company.audit/start", 1000)
            self.assertEqual(requested, [("company.audit", "/start")])


class SMTPSafetyTest(unittest.TestCase):
    environment = {"SMTP_HOST": "smtp.audit", "SMTP_USERNAME": "fixture",
                   "SMTP_PASSWORD": "AUDIT_PLACEHOLDER"}

    def message(self):
        message = EmailMessage()
        message["From"], message["To"] = "sender@sender.audit", "recipient@recipient.audit"
        message["Message-ID"] = "<fixture@sender.audit>"
        message.set_content("Offline fixture")
        return message

    def test_reserved_addresses_are_rejected_before_smtp_for_both_headers(self):
        hosts = ("example.com", "example.net", "example.org", "sub.example.com",
                 "a.b.example.net", "sub.example.org", "company.example", "company.test", "company.invalid")
        with patch.dict(os.environ, self.environment, clear=True), \
             patch("scoutreachflow.mail.smtplib.SMTP") as smtp, \
             patch("scoutreachflow.mail.smtplib.SMTP_SSL") as smtp_ssl:
            transport = SMTPTransport()
            for header in ("From", "To"):
                for host in hosts:
                    message = self.message()
                    message.replace_header(header, "fixture@" + host)
                    with self.subTest(header=header, host=host), self.assertRaises(WorkflowError):
                        transport.send(message)
            smtp.assert_not_called()
            smtp_ssl.assert_not_called()

    def test_smtp_modes_require_verified_tls_before_credentials_and_send(self):
        for mode in ("starttls", "tls"):
            environment = {**self.environment, "SMTP_SECURITY": mode}
            with self.subTest(mode=mode), patch.dict(os.environ, environment, clear=True), \
                 patch("scoutreachflow.mail.smtplib.SMTP") as smtp, \
                 patch("scoutreachflow.mail.smtplib.SMTP_SSL") as smtp_ssl:
                constructor = smtp if mode == "starttls" else smtp_ssl
                client = constructor.return_value
                client.send_message.return_value = {}
                self.assertEqual(SMTPTransport().send(self.message()), "smtp_accepted:<fixture@sender.audit>")
                if mode == "starttls":
                    context = client.starttls.call_args.kwargs["context"]
                    operations = [call[0] for call in client.method_calls]
                    self.assertLess(operations.index("starttls"), operations.index("login"))
                    smtp_ssl.assert_not_called()
                else:
                    context = constructor.call_args.kwargs["context"]
                    smtp.assert_not_called()
                self.assertTrue(context.check_hostname)
                self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
                client.login.assert_called_once_with("fixture", "AUDIT_PLACEHOLDER")
                client.send_message.assert_called_once()

    def test_cleartext_smtp_configuration_is_rejected(self):
        with patch.dict(os.environ, {**self.environment, "SMTP_SECURITY": "plain"}, clear=True), \
             patch("scoutreachflow.mail.smtplib.SMTP") as smtp:
            with self.assertRaises(WorkflowError):
                SMTPTransport()
            smtp.assert_not_called()


class RetrievalPolicyUpgradeTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = packaged_json("career.json")
        self.config["delivery"].update(enabled=True, weekdays=list(range(7)), send_hours=[0, 24],
                                       require_inbox_sync=False)
        self.fixtures = packaged_json("demo.json")
        source = copy.deepcopy(self.fixtures["companies"]["acorn.example"]["source"])
        source.update(checked_at=stamp(), content_hash=digest(source["text"]))
        self.bundle = {"sources": [source], "errors": []}
        self.store = Store(Path(temp.name) / "state.sqlite3", self.config)
        self.addCleanup(self.store.close)

    def research(self, **kwargs):
        return run_research(self.config, self.store, FixtureProvider(self.fixtures["companies"]),
                            [{"domain": "acorn.example"}], **kwargs)

    def test_legacy_page_cache_cannot_bypass_new_retrieval_policy(self):
        research = self.config["research"]
        old_key = "pages:" + digest(["acorn.example", research["max_pages_per_company"], research["max_page_chars"]])
        self.store.cache(old_key, {"sources": [], "errors": ["legacy cache"]}, 6)
        fetcher = MagicMock(return_value=copy.deepcopy(self.bundle))
        report = self.research(fetcher=fetcher)
        fetcher.assert_called_once_with("acorn.example")
        self.assertEqual(report["outcomes"][0]["decision"], "ready")
        record = json.loads(self.store.company("acorn.example")["record"])
        self.assertEqual(record["retrieval_policy"], FETCH_POLICY_VERSION)

    def test_legacy_approved_draft_requires_refresh_and_new_approval(self):
        self.research(fetcher=lambda host: copy.deepcopy(self.bundle))
        row = self.store.db.execute("SELECT * FROM messages WHERE kind='initial'").fetchone()
        self.store.set_meta("history_confirmed_at", stamp())
        record = json.loads(self.store.company("acorn.example")["record"])
        record.pop("retrieval_policy")
        self.store.record_company("acorn.example", "Acorn", "ready", record)
        self.store.db.execute("UPDATE messages SET evidence_hash=? WHERE id=?", (digest(record), row["id"]))
        self.store.approve(row["id"], row["content_hash"])
        attempt, reason = reserve_send(self.store, self.config, row["id"])
        self.assertIsNone(attempt)
        self.assertIn("Retrieval policy changed", reason)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0], 0)

        self.research(refresh=True, fetcher=lambda host: copy.deepcopy(self.bundle))
        refreshed = self.store.message(row["id"])
        self.assertEqual(refreshed["id"], row["id"])
        self.assertIsNone(refreshed["approval_hash"])
        attempt, reason = reserve_send(self.store, self.config, row["id"])
        self.assertIsNone(attempt)
        self.assertIn("Awaiting approval", reason)
        self.store.approve(row["id"], refreshed["content_hash"])
        attempt, reason = reserve_send(self.store, self.config, row["id"])
        self.assertIsNotNone(attempt)
        self.assertEqual(reason, "Reserved.")


if __name__ == "__main__":
    unittest.main()
