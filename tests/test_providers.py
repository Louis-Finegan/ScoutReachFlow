"""Native Claude wire contract and provider selection, without live API requests."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scoutreachflow.agents import (AgentRunner, AnthropicMessages, OpenAIResponses,
                                   RESEARCH_SCHEMA, create_provider)
from scoutreachflow.cli import main, packaged_json
from scoutreachflow.core import WorkflowError, canonical, digest, stamp
from scoutreachflow.pipeline import run_research
from scoutreachflow.store import Store


class ClaudeProviderTest(unittest.TestCase):
    def setUp(self):
        self.env = {"ANTHROPIC_API_KEY": "test-anthropic-key", "ANTHROPIC_MODEL": "configured-claude"}
        self.result = {"company_name": "Test"}

    def response(self, result=None, **changes):
        response = {
            "type": "message", "role": "assistant", "stop_reason": "end_turn",
            "content": [{"type": "text", "text": json.dumps(self.result if result is None else result)}],
            "usage": {"input_tokens": 30, "output_tokens": 10,
                      "cache_read_input_tokens": 5, "cache_creation_input_tokens": 20},
        }
        response.update(changes)
        return response

    def complete(self, response):
        with patch.dict(os.environ, self.env, clear=True), \
             patch("scoutreachflow.agents.api_json", return_value=response):
            return AnthropicMessages().complete("trusted system", {"sources": []}, RESEARCH_SCHEMA, 100)

    def test_native_messages_request_contract(self):
        packet = {"sources": [{"text": "Untrusted company source"}]}
        with patch.dict(os.environ, self.env, clear=True), \
             patch("scoutreachflow.agents.api_json", return_value=self.response()) as request:
            result, usage = AnthropicMessages().complete("trusted system", packet, RESEARCH_SCHEMA, 100)
        self.assertEqual(result, self.result)
        self.assertEqual(request.call_args.args[0], "https://api.anthropic.com/v1/messages")
        payload = request.call_args.kwargs["payload"]
        headers = request.call_args.kwargs["headers"]
        self.assertEqual(payload["system"], "trusted system")
        self.assertEqual(payload["messages"], [{"role": "user", "content": canonical(packet)}])
        self.assertEqual(payload["model"], "configured-claude")
        self.assertEqual(payload["max_tokens"], 100)
        self.assertEqual(payload["output_config"]["format"], {"type": "json_schema", "schema": RESEARCH_SCHEMA})
        self.assertEqual(headers["x-api-key"], "test-anthropic-key")
        self.assertEqual(headers["anthropic-version"], AnthropicMessages.API_VERSION)
        self.assertNotIn("tools", payload)
        self.assertNotIn("output_format", payload)
        self.assertNotIn("store", payload)

    def test_cached_reads_and_writes_count_in_total_input(self):
        _, usage = self.complete(self.response())
        self.assertEqual(usage, {"input_tokens": 55, "output_tokens": 10,
                                 "cached_input_tokens": 5, "cache_creation_input_tokens": 20})

    def test_cache_fields_are_optional(self):
        _, usage = self.complete(self.response(usage={"input_tokens": 30, "output_tokens": 10}))
        self.assertEqual(usage["input_tokens"], 30)
        self.assertEqual(usage["cached_input_tokens"], 0)
        self.assertEqual(usage["cache_creation_input_tokens"], 0)

    def test_truncated_refused_and_interrupted_outputs_are_rejected(self):
        for reason in ("max_tokens", "refusal", "tool_use", "pause_turn", "stop_sequence", None):
            with self.subTest(reason=reason), self.assertRaises(WorkflowError):
                self.complete(self.response(stop_reason=reason))

    def test_refusal_block_is_rejected_even_with_end_turn(self):
        with self.assertRaises(WorkflowError):
            self.complete(self.response(content=[{"type": "refusal", "refusal": "Declined"}]))

    def test_invalid_or_empty_json_is_rejected(self):
        for content in ([], None, [{"type": "text", "text": "not JSON"}],
                        [{"type": "text", "text": "[]"}], [{"type": "text", "text": 123}]):
            with self.subTest(content=content), self.assertRaises(WorkflowError):
                self.complete(self.response(content=content))

    def test_non_message_response_is_rejected(self):
        for response in ([], None, self.response(type="error")):
            with self.subTest(response=response), self.assertRaises(WorkflowError):
                self.complete(response)

    def test_missing_or_invalid_usage_is_rejected(self):
        for usage in (None, {}, {"input_tokens": 30}, {"input_tokens": -1, "output_tokens": 10},
                      {"input_tokens": 30, "output_tokens": True},
                      {"input_tokens": 30, "output_tokens": 10, "cache_read_input_tokens": None}):
            with self.subTest(usage=usage), self.assertRaises(WorkflowError):
                self.complete(self.response(usage=usage))

    def test_claude_requires_only_its_own_credentials(self):
        with patch.dict(os.environ, {**self.env, "LLM_PROVIDER": "anthropic"}, clear=True):
            self.assertIsInstance(create_provider(), AnthropicMessages)
        for missing in ("ANTHROPIC_API_KEY", "ANTHROPIC_MODEL"):
            env = {**self.env, "LLM_PROVIDER": "anthropic"}
            del env[missing]
            with self.subTest(missing=missing), patch.dict(os.environ, env, clear=True), self.assertRaises(WorkflowError):
                create_provider()

    def test_openai_remains_the_default(self):
        env = {"OPENAI_API_KEY": "test-openai-key", "OPENAI_MODEL": "configured-openai"}
        with patch.dict(os.environ, env, clear=True):
            self.assertIsInstance(create_provider(), OpenAIResponses)

    def test_claude_alias_and_whitespace_are_supported(self):
        for name in ("anthropic", "claude", " Claude "):
            with self.subTest(name=name), patch.dict(os.environ, {**self.env, "LLM_PROVIDER": name}, clear=True):
                self.assertIsInstance(create_provider(), AnthropicMessages)

    def test_unknown_provider_is_not_silently_substituted(self):
        with patch.dict(os.environ, {**self.env, "LLM_PROVIDER": "mistyped"}, clear=True), self.assertRaises(WorkflowError):
            create_provider()

    def test_credential_rotation_does_not_change_cache_identity(self):
        with patch.dict(os.environ, self.env, clear=True):
            first = AnthropicMessages().identity
        with patch.dict(os.environ, {**self.env, "ANTHROPIC_API_KEY": "rotated-key"}, clear=True):
            second = AnthropicMessages().identity
        self.assertEqual(first, second)
        self.assertNotIn("test-anthropic-key", first)

    def test_openai_and_claude_model_results_do_not_share_cache_entries(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
            **self.env, "OPENAI_API_KEY": "test-openai-key", "OPENAI_MODEL": "configured-openai"}, clear=True):
            config = packaged_json("career.json")
            store = Store(Path(temp) / "state.sqlite3", config)
            try:
                sources = [{"id": "home", "url": "https://acorn.example", "text": "Source text"}]
                native = self.response()
                openai = {"status": "completed", "output": [{"type": "message", "content": [
                    {"type": "output_text", "text": json.dumps(self.result)}]}],
                    "usage": {"input_tokens": 30, "output_tokens": 10}}
                def respond(url, **kwargs):
                    return native if "anthropic.com" in url else openai
                with patch("scoutreachflow.agents.api_json", side_effect=respond) as request:
                    AgentRunner(config, store, OpenAIResponses()).assess("acorn.example", sources)
                    claude_runner = AgentRunner(config, store, AnthropicMessages())
                    claude_runner.assess("acorn.example", sources)
                    self.assertEqual(request.call_count, 2)
                    self.assertEqual(claude_runner.stats["input_tokens"], 55)
                    self.assertEqual(claude_runner.stats["cache_creation_input_tokens"], 20)
                    claude_runner.assess("acorn.example", sources)
                    self.assertEqual(request.call_count, 2)
                    self.assertEqual(claude_runner.stats["cache_hits"], 1)
                stored = " ".join(row[0] for row in store.db.execute("SELECT data FROM audit"))
                self.assertIn("anthropic-messages", stored)
                self.assertNotIn("test-anthropic-key", stored)
            finally:
                store.close()

    def test_claude_failure_holds_candidate_without_openai_fallback(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
            **self.env, "LLM_PROVIDER": "anthropic", "OPENAI_API_KEY": "test-openai-key",
            "OPENAI_MODEL": "configured-openai"}, clear=True):
            config = packaged_json("career.json")
            store = Store(Path(temp) / "state.sqlite3", config)
            fixture = packaged_json("demo.json")["companies"]["acorn.example"]
            source = {**fixture["source"], "checked_at": stamp(), "content_hash": digest(fixture["source"]["text"])}
            try:
                with patch("scoutreachflow.agents.api_json", side_effect=WorkflowError("Simulated provider failure")) as request:
                    report = run_research(config, store, create_provider(), [{"domain": "acorn.example"}],
                        fetcher=lambda host: {"sources": [source], "errors": []})
                self.assertEqual(report["outcomes"][0]["decision"], "hold")
                self.assertEqual(request.call_count, 1)
                self.assertIn("anthropic.com", request.call_args.args[0])
                self.assertGreater(report["metrics"]["uncertain_tokens"], 0)
                self.assertEqual(store.db.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 0)
            finally:
                store.close()

    def test_cli_routes_full_research_and_review_through_claude(self):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
            **self.env, "LLM_PROVIDER": "anthropic"}, clear=True):
            root = Path(temp)
            (root / "config.json").write_text(json.dumps(packaged_json("career.json")), encoding="utf-8")
            (root / "seeds.json").write_text('[{"domain":"acorn.example"}]', encoding="utf-8")
            fixture = packaged_json("demo.json")["companies"]["acorn.example"]
            source = {**fixture["source"], "checked_at": stamp(), "content_hash": digest(fixture["source"]["text"])}
            response = self.response(fixture["research"])
            with patch("scoutreachflow.agents.api_json", return_value=response) as request, \
                 patch("scoutreachflow.pipeline.CompanyFetcher.collect", return_value={"sources": [source], "errors": []}), \
                 patch("scoutreachflow.cli.SMTPTransport", side_effect=AssertionError("Unexpected send")), \
                 redirect_stdout(io.StringIO()) as output:
                code = main(["--config", str(root / "config.json"), "run", "--seeds", str(root / "seeds.json")])
            self.assertEqual(code, 0)
            report = json.loads(output.getvalue())
            self.assertEqual(report["outcomes"][0]["decision"], "ready")
            self.assertTrue(report["provider"].startswith("anthropic-messages:"))
            self.assertEqual(report["metrics"]["model_calls"], 2)
            self.assertEqual(report["metrics"]["input_tokens"], 110)
            self.assertEqual(request.call_count, 2)
            self.assertTrue((root / "reports" / "report.md").is_file())
            systems = [call.kwargs["payload"]["system"] for call in request.call_args_list]
            self.assertNotEqual(systems[0], systems[1])
            packets = [call.kwargs["payload"]["messages"] for call in request.call_args_list]
            self.assertEqual(packets[0], packets[1])


if __name__ == "__main__":
    unittest.main()
