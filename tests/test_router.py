import io
import json
import unittest
from datetime import date
from unittest.mock import patch
from app.router import GeminiRouter, route


class TestRouter(unittest.TestCase):
    def test_model_contract(self):
        response = {"candidates":[{"content":{"parts":[{"text":json.dumps({"topic":"gold_ownership"})}]}}]}
        with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(response).encode())) as mock:
            intent=route("What about the bullion behind my digital holding?", date(2026,1,1), GeminiRouter("fake-key"))
            self.assertEqual(intent.kind,"gold_ownership")
            self.assertEqual(intent.detail,"gemini")
            self.assertIn("generateContent", mock.call_args.args[0].full_url)

    def test_provider_error_falls_back(self):
        with patch("urllib.request.urlopen",side_effect=TimeoutError):
            intent=route("Should I buy gold or put it in an FD?", date(2026,1,1), GeminiRouter("fake-key"))
            self.assertEqual(intent.kind,"gold_vs_fd")
            self.assertEqual(intent.detail,"local")

    def test_contextual_followup(self):
        intent=route("What if prices fall?", date(2026,1,1), GeminiRouter(), previous_gold=True)
        self.assertEqual(intent.kind,"gold_risk")
        self.assertEqual(route("500", date(2026,1,1), GeminiRouter(), previous_gold=True).kind,"quote")
    
    def test_http_503_logs_and_falls_back(self):
        from urllib.error import HTTPError

        error = HTTPError(
            "https://example.invalid", 503, "Unavailable", None, None
        )

        with patch("urllib.request.urlopen", side_effect=error):
            with self.assertLogs("app.router", level="WARNING") as captured:
                intent = route(
                    "Should I buy gold or put it in an FD?",
                    date(2026, 1, 1),
                    GeminiRouter("fake-key")
                )

        self.assertEqual(intent.kind, "gold_vs_fd")
        self.assertEqual(intent.detail, "local")
        self.assertIn("HTTP 503", " ".join(captured.output))
        self.assertNotIn("fake-key", " ".join(captured.output))