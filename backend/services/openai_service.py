"""
openai_service.py
-----------------
Centralized OpenAI client service for SkillPath AI.
Handles API initialization, model verification, structured quiz generation,
rate limiting, exponential backoff retries, and Whisper audio fallback.
"""

import os
import json
import time
import logging
from typing import Dict, Any, Optional, List
from pathlib import Path
from openai import OpenAI, APIError, RateLimitError, APITimeoutError, AuthenticationError

logger = logging.getLogger("skillpath.openai_service")
logger.setLevel(logging.INFO)


def _load_env_fallback():
    """Load environment variables from root or backend .env if not yet loaded."""
    potential_paths = [
        Path(__file__).resolve().parent.parent.parent / ".env",
        Path(__file__).resolve().parent.parent / ".env",
        Path(".env"),
    ]
    for env_path in potential_paths:
        if env_path.is_file():
            try:
                with open(env_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith("#") and "=" in line:
                            k, v = line.split("=", 1)
                            k = k.strip()
                            v = v.strip().strip("'\"")
                            if k not in os.environ and v:
                                os.environ[k] = v
            except Exception:
                pass


_load_env_fallback()


class OpenAIService:
    """Centralized service for interacting with OpenAI API."""

    def __init__(self):
        self._api_key = os.getenv("OPENAI_API_KEY", "").strip()
        self._model = os.getenv("OPENAI_MODEL", "gpt-6.2-sol").strip()
        self._client: Optional[OpenAI] = None
        self._verified_model: Optional[str] = None
        self._available_models: Optional[List[str]] = None

    def reload_config(self):
        """Reload configuration from environment variables."""
        _load_env_fallback()
        self._api_key = os.getenv("OPENAI_API_KEY", "").strip()
        self._model = os.getenv("OPENAI_MODEL", "gpt-6.2-sol").strip()
        self._client = None
        self._verified_model = None

    @property
    def model_name(self) -> str:
        return self._model or "gpt-6.2-sol"

    @property
    def has_api_key(self) -> bool:
        return bool(self._api_key)

    def get_client(self) -> OpenAI:
        """Returns the initialized OpenAI client or raises an exception."""
        if not self._api_key:
            _load_env_fallback()
            self._api_key = os.getenv("OPENAI_API_KEY", "").strip()

        if not self._api_key:
            raise ValueError(
                "OPENAI_API_KEY is not configured in backend environment. "
                "Please configure OPENAI_API_KEY to generate video quizzes."
            )

        if self._client is None:
            self._client = OpenAI(api_key=self._api_key, timeout=45.0)
        return self._client

    def verify_model_availability(self) -> Dict[str, Any]:
        """
        Verifies that the configured model is available to the configured API account.
        Reports the issue rather than silently switching models.
        """
        client = self.get_client()
        target_model = self.model_name

        try:
            models_page = client.models.list()
            available = [m.id for m in models_page.data]
            self._available_models = available

            if target_model not in available:
                # Do not silently switch. Explicitly report.
                err_msg = (
                    f"Configured OpenAI model '{target_model}' is not available to the configured account. "
                    f"Available models count: {len(available)}. "
                    f"Please update OPENAI_MODEL to a model accessible on this account."
                )
                logger.error(err_msg)
                return {
                    "available": False,
                    "model": target_model,
                    "error": err_msg,
                    "sample_available_models": available[:10]
                }

            self._verified_model = target_model
            logger.info(f"Model '{target_model}' verified successfully for OpenAI account.")
            return {
                "available": True,
                "model": target_model,
                "error": None
            }
        except AuthenticationError as e:
            logger.error(f"OpenAI Authentication Error: {e}")
            raise ValueError(f"Invalid OpenAI API Key: {e}") from e
        except Exception as e:
            logger.warning(f"Could not verify models list: {e}")
            return {
                "available": False,
                "model": target_model,
                "error": str(e)
            }

    def generate_structured_quiz(
        self,
        prompt: str,
        system_prompt: str,
        max_retries: int = 3,
        temperature: float = 0.2
    ) -> Dict[str, Any]:
        """
        Generates structured JSON quiz data using the configured OpenAI model.
        Supports retries with exponential backoff for transient issues.
        Logs timing and token usage without exposing secrets.
        """
        client = self.get_client()
        model = self.model_name

        last_error = None
        for attempt in range(1, max_retries + 1):
            start_time = time.time()
            try:
                logger.info(f"[OpenAI Quiz Generation] Calling model '{model}' (Attempt {attempt}/{max_retries})...")
                response = client.chat.completions.create(
                    model=model,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": prompt}
                    ],
                    response_format={"type": "json_object"},
                    temperature=temperature,
                    max_tokens=4000
                )
                duration = round(time.time() - start_time, 2)
                content = response.choices[0].message.content or ""
                usage = response.usage

                token_log = ""
                if usage:
                    token_log = f" | Tokens: prompt={usage.prompt_tokens}, completion={usage.completion_tokens}, total={usage.total_tokens}"
                logger.info(f"[OpenAI Quiz Generation] Success in {duration}s{token_log}")

                # Clean potential markdown wrapping if present
                clean_content = content.strip()
                if clean_content.startswith("```json"):
                    clean_content = clean_content[7:]
                if clean_content.startswith("```"):
                    clean_content = clean_content[3:]
                if clean_content.endswith("```"):
                    clean_content = clean_content[:-3]

                parsed = json.loads(clean_content.strip())
                return {
                    "data": parsed,
                    "model": model,
                    "duration_seconds": duration,
                    "usage": {
                        "prompt_tokens": usage.prompt_tokens if usage else None,
                        "completion_tokens": usage.completion_tokens if usage else None,
                        "total_tokens": usage.total_tokens if usage else None
                    } if usage else {}
                }

            except RateLimitError as e:
                err_text = str(e)
                # Check if it's permanent quota exhaustion vs transient RPM limit
                if "insufficient_quota" in err_text.lower() or "credits" in err_text.lower():
                    logger.error(f"[OpenAI Quota Exhausted] Account has no remaining credits: {err_text}")
                    raise RuntimeError(
                        f"OpenAI API quota exceeded: You have no credits remaining on your OpenAI account. "
                        f"Please add billing credits at https://platform.openai.com/settings/organization/billing"
                    ) from e

                wait_sec = (2 ** attempt) * 1.5
                logger.warning(f"[OpenAI Rate Limit] Attempt {attempt} failed: {e}. Retrying in {wait_sec}s...")
                last_error = e
                time.sleep(wait_sec)

            except APITimeoutError as e:
                wait_sec = 2 * attempt
                logger.warning(f"[OpenAI Timeout] Attempt {attempt} timed out. Retrying in {wait_sec}s...")
                last_error = e
                time.sleep(wait_sec)

            except APIError as e:
                logger.error(f"[OpenAI API Error] Attempt {attempt}: {e}")
                last_error = e
                if e.status_code and e.status_code >= 500:
                    time.sleep(2)
                else:
                    raise

            except json.JSONDecodeError as e:
                logger.error(f"[OpenAI JSON Decode Error] Model output was not valid JSON: {e}")
                last_error = e
                time.sleep(1)

        raise RuntimeError(f"OpenAI quiz generation failed after {max_retries} attempts: {last_error}")

    def transcribe_audio_whisper(self, audio_file_path: str) -> str:
        """
        Fallback audio transcription using OpenAI Whisper API.
        Only used when official or permitted YouTube captions are unavailable.
        """
        client = self.get_client()
        if not os.path.exists(audio_file_path):
            raise FileNotFoundError(f"Audio file not found for Whisper transcription: {audio_file_path}")

        logger.info(f"[Whisper Fallback] Transcribing audio file: {audio_file_path}")
        start_time = time.time()
        with open(audio_file_path, "rb") as audio_file:
            transcript = client.audio.transcriptions.create(
                model="whisper-1",
                file=audio_file,
                response_format="verbose_json"
            )
        duration = round(time.time() - start_time, 2)
        logger.info(f"[Whisper Fallback] Audio transcription complete in {duration}s")
        return transcript.text


# Singleton service instance
openai_service = OpenAIService()
