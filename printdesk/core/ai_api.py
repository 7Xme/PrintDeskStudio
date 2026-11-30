"""OpenAI-compatible AI API client for topic generation.

Any provider that exposes ``POST {base_url}/chat/completions`` with a Bearer
token works here: OpenRouter, Google Gemini's OpenAI-compatible endpoint,
OpenAI, Groq, Ollama-compatible servers, etc.  No extra dependency is needed —
only the Python standard library.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Callable

from .gemini import build_prompt
from .models import TopicDoc
from .topic_parse import topic_from_text

log = logging.getLogger("printdesk.ai_api")

# Convenience presets filled in by the UI; the user can edit every field.
API_PRESETS: dict[str, tuple[str, str]] = {
    "openrouter": ("https://openrouter.ai/api/v1", "openai/gpt-4o-mini"),
    "gemini": (
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "gemini-2.0-flash",
    ),
    "openai": ("https://api.openai.com/v1", "gpt-4o-mini"),
}

SYSTEM_PROMPT = (
    "You write clean, print-ready school articles. "
    "Always answer with a single valid JSON object and nothing else."
)


class AIAPIError(RuntimeError):
    """Fatal API configuration / network / response problem (user-facing)."""


class AIAPICancelled(RuntimeError):
    """The user pressed Cancel."""


def _extract_content(data: dict) -> str:
    """Pull the assistant text out of a chat-completions response."""
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise AIAPIError("The API replied without any choices. Check the model name.")
    message = choices[0].get("message") or {}
    content = message.get("content", "")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        # Some providers return [{"type":"text","text":"..."}, ...].
        parts = []
        for part in content:
            if isinstance(part, dict):
                text = part.get("text") or part.get("content")
                if isinstance(text, str):
                    parts.append(text)
        if parts:
            return "".join(parts).strip()
    raise AIAPIError("The API replied with an empty message.")


class AIAPIClient:
    """Generate topics through an OpenAI-compatible chat-completions API."""

    def __init__(
        self,
        settings,
        *,
        on_status: Callable[[str], None] | None = None,
        on_log: Callable[[str, str], None] | None = None,
        cancel: Callable[[], bool] | None = None,
    ) -> None:
        self.settings = settings
        self._status = on_status or (lambda _m: None)
        self._log = on_log or (lambda _lvl, _m: None)
        self._cancel = cancel or (lambda: False)

    # ------------------------------------------------------------------ #
    def generate(
        self,
        topic: str,
        language: str = "ar",
        length: str = "standard",
        instructions: str = "",
    ) -> tuple[TopicDoc, str]:
        """Return (document, raw API reply)."""
        if not topic.strip():
            raise AIAPIError("Please enter a topic first.")

        base = (getattr(self.settings, "ai_api_base", "") or "").strip().rstrip("/")
        key = (getattr(self.settings, "ai_api_key", "") or "").strip()
        model = (getattr(self.settings, "ai_model", "") or "").strip()
        if not base:
            raise AIAPIError("Enter the API base URL in the Topics tab (e.g. OpenRouter or Gemini).")
        if not key:
            raise AIAPIError("Enter your API key in the Topics tab.")
        if not model:
            raise AIAPIError("Enter the model name in the Topics tab.")

        endpoint = f"{base}/chat/completions"
        timeout = max(15, int(getattr(self.settings, "ai_timeout_s", 120) or 120))

        last_raw = ""
        for attempt in range(1, 3):
            if self._cancel():
                raise AIAPICancelled()
            prompt = build_prompt(topic, language, length, instructions)
            if attempt > 1:
                prompt += (
                    "\n\nIMPORTANT: Your previous answer could not be parsed as JSON. "
                    "Return ONLY the raw JSON object this time, starting with { and ending with }."
                )
            self._status(
                f"Asking the AI API ({model})…" if attempt == 1 else "Retrying with a stricter JSON request…"
            )
            last_raw = self._request(endpoint, key, model, prompt, timeout)
            doc = topic_from_text(last_raw, language)
            if doc is not None:
                doc.language = language
                if not doc.sections:
                    self._log("warning", "The API returned no sections; check the document.")
                self._log("info", f"Parsed topic: {doc.summary()}")
                return doc, last_raw
            self._log(
                "warning",
                "API reply was not valid JSON (first 400 chars): "
                + " ".join(last_raw.split())[:400],
            )

        raise AIAPIError(
            "The AI API did not return valid JSON after two attempts. "
            "Check the model name and Raw reply for details."
        )

    # ------------------------------------------------------------------ #
    def _request(self, endpoint: str, key: str, model: str, prompt: str, timeout: int) -> str:
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.4,
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            endpoint,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                # Optional, but OpenRouter uses these for its usage dashboard.
                "HTTP-Referer": "https://printdesk.local",
                "X-Title": "PrintDesk Studio",
            },
        )
        if self._cancel():
            raise AIAPICancelled()
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:600]
            try:
                parsed = json.loads(detail)
                detail = parsed.get("error", {}).get("message", detail)
            except (json.JSONDecodeError, AttributeError, ValueError):
                pass
            raise AIAPIError(f"API error {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if "timed out" in str(reason).lower() or "timeout" in str(reason).lower():
                raise AIAPIError("The API request timed out. Increase the API timeout in Settings.") from exc
            raise AIAPIError(f"Could not reach the API: {reason}") from exc
        except TimeoutError as exc:
            raise AIAPIError("The API request timed out. Increase the API timeout in Settings.") from exc
        except OSError as exc:
            raise AIAPIError(f"Could not reach the API: {exc}") from exc

        if self._cancel():
            raise AIAPICancelled()
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, ValueError) as exc:
            raise AIAPIError("The API did not return valid JSON. Check the base URL and model.") from exc
        if not isinstance(data, dict):
            raise AIAPIError("The API returned an unexpected response.")
        return _extract_content(data)
