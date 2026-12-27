"""Brave discovery, migration, seed and evidence boundaries. No network."""
import copy
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from scoutreachflow.cli import packaged_json
from scoutreachflow.core import WorkflowError, digest, profile_hash, stamp, validate_config
from scoutreachflow.pipeline import FixtureProvider, discover, run_research
from scoutreachflow.store import Store
from scoutreachflow.web import BraveSearch, create_discovery


def results(*hosts):
    return {"web": {"results": [{"url": "https://" + host + "/", "title": host} for host in hosts]}}


class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.config = packaged_json("career.json")
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name) / "state.sqlite3"
        self.store = Store(self.state, self.config)
        self.addCleanup(self.store.close)
        self.env = patch.dict(os.environ, {"BRAVE_SEARCH_API_KEY": "offline-placeholder"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_default_and_omitted_discovery_use_brave(self):
        self.assertIsInstance(create_discovery(self.config), BraveSearch)
        del self.config["discovery"]
        validate_config(self.config)
        self.assertIsInstance(create_discovery(self.config), BraveSearch)

    def test_legacy_config_fails_closed_and_can_migrate_without_changing_history(self):
        original = profile_hash(self.config)
        self.store.suppress("acorn.example", "prior contact")
        self.config["discovery"] = {"provider": "yc", "locations": ["Boston"]}
        with patch("scoutreachflow.web.api_json") as request:
            with self.assertRaisesRegex(WorkflowError, "Legacy directory discovery"):
                validate_config(self.config)
            with self.assertRaises(WorkflowError):
                create_discovery(self.config)
            request.assert_not_called()
        self.config["discovery"] = {"provider": "brave"}
        validate_config(self.config)
        self.assertEqual(profile_hash(self.config), original)
        other = Store(self.state, self.config)
        self.addCleanup(other.close)
        self.assertEqual(other.suppression("acorn.example"), "prior contact")

    def test_brave_query_uses_documented_endpoint_and_credentials(self):
        with patch("scoutreachflow.web.api_json", return_value=results("acorn.example")) as request:
            rows = BraveSearch().search("demand planning & analytics")
        self.assertEqual(rows[0]["url"], "https://acorn.example/")
        url = urlsplit(request.call_args.args[0])
        self.assertEqual(url.hostname, "api.search.brave.com")
        self.assertEqual(url.path, "/res/v1/web/search")
        self.assertEqual(parse_qs(url.query)["q"], ["demand planning & analytics"])
        self.assertEqual(request.call_args.kwargs["headers"]["X-Subscription-Token"], "offline-placeholder")

    def test_without_key_seed_mode_still_works(self):
        with patch.dict(os.environ, {}, clear=True), patch("scoutreachflow.web.api_json") as request:
            with self.assertRaisesRegex(WorkflowError, "BRAVE_SEARCH_API_KEY"):
                BraveSearch().search("analytics")
            report = run_research(self.config, self.store, FixtureProvider({}), [])
            self.assertEqual(report["outcomes"], [])
            request.assert_not_called()

    def test_cache_and_first_party_evidence_dedup(self):
        fixtures = packaged_json("demo.json")
        source = copy.deepcopy(fixtures["companies"]["acorn.example"]["source"])
        source.update(checked_at=stamp(), content_hash=digest(source["text"]))
        def fetch(host):
            self.assertEqual(host, "acorn.example")
            return {"sources": [source], "errors": []}
        with patch("scoutreachflow.web.api_json", return_value=results("acorn.example", "acorn.example")) as request:
            first = run_research(self.config, self.store, FixtureProvider(fixtures["companies"]), fetcher=fetch)
            repeat = run_research(self.config, self.store, FixtureProvider(fixtures["companies"]), fetcher=fetch)
        self.assertEqual(first["outcomes"][0]["decision"], "ready")
        self.assertEqual(repeat["outcomes"], [])
        self.assertEqual(request.call_count, 2)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 1)

    def test_search_result_without_first_party_evidence_is_held(self):
        with patch("scoutreachflow.web.api_json", return_value=results("acorn.example")):
            report = run_research(self.config, self.store, FixtureProvider({}),
                                  fetcher=lambda host: {"sources": [], "errors": ["Unavailable"]})
        self.assertEqual(report["outcomes"][0]["decision"], "hold")
        self.assertEqual(report["metrics"]["fixture_calls"], 0)

    def test_failure_does_not_cache_success(self):
        with patch("scoutreachflow.web.api_json", side_effect=WorkflowError("Brave unavailable")):
            with self.assertRaisesRegex(WorkflowError, "Brave unavailable"):
                discover(self.config, self.store)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM cache").fetchone()[0], 0)
