"""YC discovery contracts, provider isolation and evidence boundaries. No network."""
import copy
import json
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
from scoutreachflow.web import BraveSearch, YCombinatorSearch, create_discovery


def company(host="acorn.example", **changes):
    row = {"name": "Acorn Forecast", "slug": "acorn-forecast", "website": "http://www." + host,
           "status": "Active", "teamSize": 12, "locations": ["Boston, MA, USA"],
           "regions": ["United States of America", "America / Canada"], "badges": ["isHiring"]}
    return row | changes


def page(rows, number=1, total=1):
    return {"companies": rows, "page": number, "totalPages": total,
            "nextPage": "https://untrusted.example/do-not-follow"}


class YCDiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.config = packaged_json("career.json")
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name) / "state.sqlite3"
        self.store = Store(self.state, self.config)
        self.addCleanup(self.store.close)

    def test_new_campaigns_use_yc_and_legacy_configs_keep_brave(self):
        self.assertIsInstance(create_discovery(self.config), YCombinatorSearch)
        legacy = copy.deepcopy(self.config)
        del legacy["discovery"]
        self.assertIsInstance(create_discovery(legacy), BraveSearch)
        legacy["discovery"] = {"provider": "brave"}
        self.assertIsInstance(create_discovery(legacy), BraveSearch)

    def test_native_query_and_pagination_require_no_key(self):
        responses = [page([company()], total=2), page([company("elm.example")], 2, 2)]
        with patch.dict(os.environ, {}, clear=True), patch("scoutreachflow.web.api_json", side_effect=responses) as request:
            rows = YCombinatorSearch().search("demand planning & analytics")
        self.assertEqual(len(rows), 2)
        for number, call in enumerate(request.call_args_list, 1):
            url = urlsplit(call.args[0])
            self.assertEqual(url.hostname, "api.ycombinator.com")
            self.assertEqual(url.path, "/v0.1/companies")
            self.assertEqual(parse_qs(url.query), {"q": ["demand planning & analytics"], "status": ["Active"], "page": [str(number)]})
            self.assertNotIn("X-Subscription-Token", call.kwargs["headers"])

    def test_http_directory_websites_become_https_candidates(self):
        with patch("scoutreachflow.web.api_json", return_value=page([company()])):
            result = discover(self.config, self.store)
        self.assertEqual(result[0]["domain"], "acorn.example")
        self.assertEqual(result[0]["name"], "Acorn Forecast")
        self.assertEqual(result[0]["discovery"]["url"], "https://www.ycombinator.com/companies/acorn-forecast")
        self.assertEqual(YCombinatorSearch().candidate(company())["url"], "https://acorn.example/")

    def test_missing_and_unsafe_website_identities_are_skipped(self):
        search = YCombinatorSearch()
        for website in (None, "", "javascript:alert(1)", "https://name:secret@company.example", "http://company.example:81", "https://127.0.0.1", "https://company.example:444"):
            with self.subTest(website=website):
                self.assertIsNone(search.candidate(company(website=website)))

    def test_filters_exclude_other_locations_statuses_sizes_and_hiring(self):
        search = YCombinatorSearch({"locations": ["Boston"], "max_team_size": 200, "hiring_only": True})
        self.assertIsNotNone(search.candidate(company()))
        for changes in ({"locations": ["Paris"]}, {"status": "Inactive"}, {"teamSize": 201},
                        {"teamSize": 0}, {"teamSize": None}, {"teamSize": True}, {"badges": []}):
            with self.subTest(changes=changes):
                self.assertIsNone(search.candidate(company(**changes)))

    def test_region_terms_are_case_insensitive_and_unknown_size_can_be_unfiltered(self):
        search = YCombinatorSearch({"locations": ["united states"], "max_team_size": None})
        self.assertIsNotNone(search.candidate(company(teamSize=0)))

    def test_bad_optional_fields_do_not_crash_candidate_validation(self):
        search = YCombinatorSearch({"locations": ["Boston"], "hiring_only": True})
        self.assertIsNone(search.candidate(company(locations=42, regions=None)))
        self.assertIsNone(search.candidate(company(badges=True)))
        result = search.candidate(company(name="bad\nname", slug="../evil"))
        self.assertEqual(result["company_name"], "acorn.example")
        self.assertEqual(result["discovery"]["url"], "https://www.ycombinator.com/companies")

    def test_page_limit_bounds_network_even_when_filters_find_no_matches(self):
        responses = [page([company(teamSize=500)], 1, 200), page([company(teamSize=500)], 2, 200)]
        with patch("scoutreachflow.web.api_json", side_effect=responses) as request:
            result = YCombinatorSearch({"max_pages_per_query": 2, "max_team_size": 200}).search("analytics")
        self.assertEqual(result, [])
        self.assertEqual(request.call_count, 2)

    def test_requested_count_stops_early_and_duplicate_domains_do_not_count_twice(self):
        responses = [page([company(), company()], total=3), page([company("elm.example")], 2, 3)]
        with patch("scoutreachflow.web.api_json", side_effect=responses) as request:
            result = YCombinatorSearch().search("forecasting", count=2)
        self.assertEqual(len(result), 2)
        self.assertEqual(request.call_count, 2)

    def test_empty_directory_result_stops_without_a_second_request(self):
        with patch("scoutreachflow.web.api_json", return_value=page([], total=0)) as request:
            self.assertEqual(YCombinatorSearch().search("no matches"), [])
        request.assert_called_once()

    def test_invalid_shapes_and_pagination_fail_explicitly(self):
        for response in ([], {}, {"companies": {}}, page([], number=True), page([], number=2),
                         page([], total=-1), page([], total="1"), page([company()], total=0)):
            with self.subTest(response=response), patch("scoutreachflow.web.api_json", return_value=response):
                with self.assertRaises(WorkflowError):
                    YCombinatorSearch().search("analytics")

    def test_failure_does_not_fall_back_to_brave_or_cache_success(self):
        with patch("scoutreachflow.web.api_json", side_effect=WorkflowError("YC unavailable")), \
             patch.object(BraveSearch, "search", side_effect=AssertionError("Unexpected fallback")):
            with self.assertRaisesRegex(WorkflowError, "YC unavailable"):
                discover(self.config, self.store)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM cache").fetchone()[0], 0)

    def test_queries_and_filtered_results_are_cached(self):
        with patch("scoutreachflow.web.api_json", return_value=page([company()])) as request:
            first = discover(self.config, self.store)
            second = discover(self.config, self.store)
        self.assertEqual(first, second)
        self.assertEqual(request.call_count, 2)

    def test_provider_and_filter_changes_cannot_reuse_wrong_discovery_cache(self):
        with patch("scoutreachflow.web.api_json", return_value=page([company()])) as request:
            discover(self.config, self.store)
            self.config["discovery"]["max_team_size"] = 5
            self.assertEqual(discover(self.config, self.store), [])
        self.assertEqual(request.call_count, 4)
        self.config["discovery"] = {"provider": "brave"}
        with patch.dict(os.environ, {"BRAVE_SEARCH_API_KEY": "mock-key"}), \
             patch("scoutreachflow.web.api_json", return_value={"web": {"results": [{"url": "https://elm.example"}]}}) as request:
            result = discover(self.config, self.store)
        self.assertEqual(result[0]["domain"], "elm.example")
        self.assertEqual(request.call_count, 2)

    def test_changing_only_discovery_retains_existing_contact_state(self):
        original = profile_hash(self.config)
        self.store.suppress("acorn.example", "prior contact")
        self.config["discovery"] = {"provider": "brave"}
        self.assertEqual(profile_hash(self.config), original)
        other = Store(self.state, self.config)
        self.addCleanup(other.close)
        self.assertEqual(other.suppression("acorn.example"), "prior contact")

    def test_seeds_bypass_directory_and_search_providers(self):
        with patch("scoutreachflow.web.api_json", side_effect=AssertionError("Unexpected discovery request")):
            result = run_research(self.config, self.store, FixtureProvider({}), [])
        self.assertEqual(result["outcomes"], [])

    def test_discovered_companies_still_use_first_party_evidence_and_history(self):
        fixtures = packaged_json("demo.json")
        source = copy.deepcopy(fixtures["companies"]["acorn.example"]["source"])
        source.update(checked_at=stamp(), content_hash=digest(source["text"]))
        def fetch(host):
            self.assertEqual(host, "acorn.example")
            return {"sources": [source], "errors": []}
        with patch("scoutreachflow.web.api_json", return_value=page([company()])) as request:
            first = run_research(self.config, self.store, FixtureProvider(fixtures["companies"]), fetcher=fetch)
            repeat = run_research(self.config, self.store, FixtureProvider(fixtures["companies"]), fetcher=fetch)
        self.assertEqual(first["outcomes"][0]["decision"], "ready")
        self.assertEqual(repeat["outcomes"], [])
        self.assertEqual(request.call_count, 2)
        record = json.loads(self.store.company("acorn.example")["record"])
        self.assertEqual(record["discovery"]["provider"], "yc")
        self.assertEqual(record["sources"], [source])
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 1)

    def test_directory_entry_without_company_evidence_cannot_be_approved(self):
        with patch("scoutreachflow.web.api_json", return_value=page([company()])):
            report = run_research(self.config, self.store, FixtureProvider({}),
                                  fetcher=lambda host: {"sources": [], "errors": ["Unavailable"]})
        self.assertEqual(report["outcomes"][0]["decision"], "hold")
        self.assertEqual(report["metrics"]["fixture_calls"], 0)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 0)

    def test_legacy_config_remains_valid_without_discovery(self):
        del self.config["discovery"]
        validate_config(self.config)
        self.assertNotIn("discovery", self.config)

    def test_invalid_discovery_options_are_rejected(self):
        for changes in ({"provider": "unknown"}, {"max_pages_per_query": 0}, {"max_pages_per_query": 11},
                        {"status": "maybe"}, {"locations": "Boston"}, {"locations": [""]},
                        {"max_team_size": 0}, {"hiring_only": "false"}, {"unknown": True}):
            config = copy.deepcopy(self.config)
            config["discovery"].update(changes)
            with self.subTest(changes=changes), self.assertRaises(WorkflowError):
                validate_config(config)


if __name__ == "__main__":
    unittest.main()
