"""Groq transport. Never log bodies, headers, keys or provider exception text."""

import logging
from functools import cached_property
from time import sleep

import groq

from app.config import GroqSettings, load_groq_settings


class GroqFailure(RuntimeError):
    pass


class GroqBadRequest(GroqFailure):
    """HTTP 400. Keep provider messages and request data out of checkpoints."""


class GroqOutputRejected(GroqBadRequest):
    """The provider rejected generated JSON. Never retain the rejected text."""


class GroqRateLimit(GroqFailure):
    pass


class GroqClient:
    def __init__(self, settings: GroqSettings | None = None, retries: int = 2):
        self.settings = settings or load_groq_settings()
        if retries not in (0, 1, 2):
            raise ValueError("Choose zero to two retries.")
        self.retries = retries

    @cached_property
    def sdk(self) -> groq.Groq:
        if not self.settings.api_key:
            raise GroqFailure("Set GROQ_API_KEY locally to enable generation.")
        return groq.Groq(api_key=self.settings.api_key, timeout=self.settings.timeout_seconds,
                         max_retries=0)

    def complete(self, request: dict) -> tuple[str, dict[str, int] | None]:
        for attempt in range(self.retries + 1):
            delay = 0.5 * 2**attempt
            error_type = GroqFailure
            try:
                response = self.sdk.chat.completions.create(**request)
                break
            except groq.APIStatusError as exc:
                code = exc.status_code
                if code == 400:
                    # Only fixed categories may reach logs. Never print the provider payload.
                    body = exc.body if isinstance(exc.body, dict) else {}
                    error = body.get("error", body)
                    category = error.get("code") if isinstance(error, dict) else None
                    if category not in ("json_validate_failed", "invalid_json_schema",
                                        "context_length_exceeded", "invalid_request_error"):
                        category = "unknown"
                    failed = error.get("failed_generation") if isinstance(error, dict) else None
                    has_generation = isinstance(failed, str) and bool(failed.strip())
                    # Classify diagnostics without logging the provider message or prompt.
                    message = error.get("message") if isinstance(error, dict) else None
                    message = message.lower() if isinstance(message, str) else ""
                    hint = next((term for term in ("max_completion_tokens", "reasoning_effort",
                                 "response_format", "citations", "clarification_question", "schema",
                                 "truncated", "failed to generate json") if term in message), "unknown")
                    logging.getLogger(__name__).warning(
                        "GroqBadRequest HTTP 400: category=%s candidate_present=%s hint=%s",
                        category, has_generation, hint)
                    if category == "json_validate_failed":
                        raise GroqOutputRejected("Groq rejected generated JSON (HTTP 400).") from None
                    raise GroqBadRequest("Groq rejected the request (HTTP 400).") from None
                if code in (401, 403):
                    raise GroqFailure("Groq authentication or access denied.") from None
                if code not in (408, 429) and code < 500:
                    raise GroqFailure(f"Groq rejected the request (HTTP {code}).") from None
                if code == 429:
                    error_type = GroqRateLimit
                    # Avoid sending another request during a provider cooldown.
                    wait = exc.response.headers.get("retry-after", "").strip()
                    if wait:
                        if not wait.isascii() or not wait.isdecimal() or len(wait) > 8:
                            raise GroqRateLimit("Groq rate limit reached.") from None
                        delay = max(delay, int(wait))
                        if delay > 5:
                            raise GroqRateLimit("Groq rate limit reached.") from None
                failure = "Groq rate limit reached." if code == 429 else "Groq service unavailable."
            except groq.APITimeoutError:
                failure = "Groq request timed out."
            except groq.APIConnectionError:
                failure = "Cannot connect to Groq."
            except groq.GroqError:
                raise GroqFailure("Groq SDK request failed.") from None
            if attempt == self.retries:
                raise error_type(failure)
            sleep(delay)

        if not response.choices or response.choices[0].finish_reason != "stop":
            raise GroqFailure("Groq returned an incomplete response.")
        content = response.choices[0].message.content
        if not content:
            raise GroqFailure("Groq returned no answer.")
        usage = response.usage
        counts = None if not usage else dict(prompt=usage.prompt_tokens,
                                            completion=usage.completion_tokens,
                                            total=usage.total_tokens)
        return content, counts
