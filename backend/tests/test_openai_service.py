"""
test_openai_service.py
----------------------
Unit tests for OpenAIService:
- Model availability verification
- Structured output parsing
- Error handling (RateLimitError, Quota exhaustion)
- Retries with backoff
"""

import unittest
from unittest.mock import MagicMock, patch
from openai import RateLimitError, APIError

from services.openai_service import OpenAIService


class TestOpenAIService(unittest.TestCase):

    def setUp(self):
        self.service = OpenAIService()
        self.service._api_key = "test-key"
        self.service._model = "gpt-6.2-sol"

    def test_model_name_default(self):
        self.assertEqual(self.service.model_name, "gpt-6.2-sol")

    @patch("services.openai_service.OpenAI")
    def test_verify_model_availability_success(self, mock_openai):
        mock_client = MagicMock()
        mock_openai.return_value = mock_client
        self.service._client = mock_client

        model_1 = MagicMock()
        model_1.id = "gpt-6.2-sol"
        model_2 = MagicMock()
        model_2.id = "gpt-4o"
        mock_client.models.list.return_value = MagicMock(data=[model_1, model_2])

        result = self.service.verify_model_availability()
        self.assertTrue(result["available"])
        self.assertEqual(result["model"], "gpt-6.2-sol")
        self.assertIsNone(result["error"])

    @patch("services.openai_service.OpenAI")
    def test_verify_model_availability_missing_model_reports_error(self, mock_openai):
        mock_client = MagicMock()
        mock_openai.return_value = mock_client
        self.service._client = mock_client

        model_1 = MagicMock()
        model_1.id = "gpt-4o"
        mock_client.models.list.return_value = MagicMock(data=[model_1])

        result = self.service.verify_model_availability()
        self.assertFalse(result["available"])
        self.assertIn("not available to the configured account", result["error"])

    @patch("services.openai_service.OpenAI")
    def test_generate_structured_quiz_success(self, mock_openai):
        mock_client = MagicMock()
        mock_openai.return_value = mock_client
        self.service._client = mock_client

        mock_choice = MagicMock()
        mock_choice.message.content = '{"questions": [{"question_id": "q1", "question": "What is overfitting?"}]}'
        mock_usage = MagicMock()
        mock_usage.prompt_tokens = 500
        mock_usage.completion_tokens = 150
        mock_usage.total_tokens = 650

        mock_client.chat.completions.create.return_value = MagicMock(
            choices=[mock_choice],
            usage=mock_usage
        )

        res = self.service.generate_structured_quiz(
            prompt="Generate quiz",
            system_prompt="System prompt"
        )
        self.assertIn("data", res)
        self.assertEqual(res["data"]["questions"][0]["question_id"], "q1")
        self.assertEqual(res["usage"]["total_tokens"], 650)

    @patch("services.openai_service.OpenAI")
    def test_generate_structured_quiz_quota_exhausted_immediate_fail(self, mock_openai):
        mock_client = MagicMock()
        mock_openai.return_value = mock_client
        self.service._client = mock_client

        # Simulate 429 quota exhaustion
        rate_err = RateLimitError(
            message="You have no credits remaining. Add credits to continue using the API",
            response=MagicMock(status_code=429),
            body={"error": {"code": "insufficient_quota"}}
        )
        mock_client.chat.completions.create.side_effect = rate_err

        with self.assertRaises(RuntimeError) as ctx:
            self.service.generate_structured_quiz(
                prompt="Generate quiz",
                system_prompt="System prompt",
                max_retries=3
            )
        self.assertIn("quota exceeded", str(ctx.exception))
        # Should NOT have retried 3 times for permanent quota exhaustion
        self.assertEqual(mock_client.chat.completions.create.call_count, 1)


if __name__ == "__main__":
    unittest.main()
