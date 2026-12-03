"""OpenAI-compatible AI API client with automatic free-model selection.

Any provider that exposes ``POST {base_url}/chat/completions`` with a Bearer
token works here: OpenRouter, Google Gemini's OpenAI-compatible endpoint,
OpenAI, Groq, Ollama-compatible servers, etc.  No extra dependency is needed —
only the Python standard library.

Features:
* **Auto model** — when the model is empty or ``auto``, the provider catalogue
  is fetched and the best free chat model is used.
* **Fallback providers** — the primary route is tried first; if it fails
  (network, quota, auth, invalid reply), the next configured route is tried.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable

from .ai_models import (
    AUTO_MODEL_VALUES,
    ModelsError,
    default_model,
    fetch_models,
    provider_for_base,
    provider_label,
    requires_key,
)
from .gemini import build_prompt
from .models import TopicDoc
from .topic_parse import topic_from_text

log = logging.getLogger("printdesk.ai_api")

# Convenience presets filled in by the UI; the user can edit every field.
API_PRESETS: dict[str, tuple[str, str]] = {
    "openrouter": ("https://openrouter.ai/api/v1", "auto"),
    "gemini": (
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "auto",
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


@dataclass
class ProviderRoute:
    """One OpenAI-compatible endpoint + credentials + model."""

    base: str
    key: str = ""
    model: str = ""
    label: str = ""

    @property
    def provider(self) -> str:
        return provider_for_base(self.base)

    @property
    def display(self) -> str:
        return self.label.strip() or provider_label(self.provider)


def _extract_content(data: dict) -> str:
    """Pull the assistant text out of a chat-completions response."""
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        error = data.get("error")
        if isinstance(error, dict) and error.get("message"):
            raise AIAPIError(str(error["message"]))
        if isinstance(error, str) and error:
            raise AIAPIError(error)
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
    """Generate topics through one or more OpenAI-compatible APIs."""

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
        self.last_route: ProviderRoute | None = None
        self.last_model: str = ""

    # ------------------------------------------------------------------ #
    # Routes
    # ------------------------------------------------------------------ #
    def _routes(self) -> list[ProviderRoute]:
        settings = self.settings
        routes: list[ProviderRoute] = []

        base = (getattr(settings, "ai_api_base", "") or "").strip().rstrip("/")
        if base:
            routes.append(
                ProviderRoute(
                    base=base,
                    key=(getattr(settings, "ai_api_key", "") or "").strip(),
                    model=(getattr(settings, "ai_model", "") or "").strip(),
                )
            )

        if bool(getattr(settings, "ai_fallback_enabled", True)):
            for item in getattr(settings, "ai_fallbacks", []) or []:
                if not isinstance(item, dict):
                    continue
                fallback_base = str(item.get("base") or "").strip().rstrip("/")
                if not fallback_base:
                    continue
                routes.append(
                    ProviderRoute(
                        base=fallback_base,
                        key=str(item.get("key") or "").strip(),
                        model=str(item.get("model") or "").strip(),
                        label=str(item.get("label") or "").strip(),
                    )
                )

        # Never call the same endpoint/model twice, even if the user added the
        # primary route to the fallback list by accident.
        unique: list[ProviderRoute] = []
        seen: set[tuple[str, str]] = set()
        for route in routes:
            identity = (route.base, route.model.lower())
            if identity in seen:
                continue
            seen.add(identity)
            unique.append(route)
        return unique

    def _resolve_models(self, route: ProviderRoute, timeout: int) -> list[str]:
        """Return models to try; fetch and rank the free ones for ``auto``."""
        requested = route.model.strip()
        if requested.lower() not in AUTO_MODEL_VALUES:
            return [requested]

        self._status(
            f"Finding the best free model for {route.display}…"
        )
        candidates: list[str] = []
        try:
            models = fetch_models(
                route.base, route.key, timeout=min(timeout, 30), free_only=True
            )
            candidates = [model.id for model in models[:3] if model.id]
        except ModelsError as exc:
            self._log("warning", f"{route.display}: could not fetch the model list ({exc}).")
        except Exception as exc:  # noqa: BLE001 - discovery must never be fatal
            self._log("warning", f"{route.display}: model discovery failed ({exc}).")

        if candidates:
            self._log(
                "info",
                f"{route.display}: free model order — " + ", ".join(candidates),
            )
            return candidates

        fallback = default_model(route.provider)
        if fallback:
            self._log(
                "warning",
                f"{route.display}: free model list unavailable, trying {fallback}.",
            )
            return [fallback]
        raise AIAPIError(
            f"{route.display}: no model was selected and the model list could not be fetched."
        )

    @staticmethod
    def _provider_unreachable(exc: Exception) -> bool:
        """True when another model on the same route cannot help."""
        text = str(exc).lower()
        markers = (
            "could not reach",
            "timed out",
            "api error 401",
            "api error 403",
            "api error 404",
            "the api did not return valid json",
        )
        return any(marker in text for marker in markers)

    # ------------------------------------------------------------------ #
    # Generation
    # ------------------------------------------------------------------ #
    def generate(
        self,
        topic: str,
        language: str = "ar",
        length: str = "standard",
        instructions: str = "",
    ) -> tuple[TopicDoc, str]:
        """Return (document, raw API reply), trying fallback providers."""
        if not topic.strip():
            raise AIAPIError("Please enter a topic first.")

        routes = self._routes()
        if not routes:
            raise AIAPIError(
                "Enter the API base URL in the Topics tab (for example OpenRouter or Gemini)."
            )

        timeout = max(15, int(getattr(self.settings, "ai_timeout_s", 120) or 120))
        errors: list[str] = []
        total = len(routes)

        for index, route in enumerate(routes, start=1):
            if self._cancel():
                raise AIAPICancelled()

            provider = route.provider
            if requires_key(provider) and not route.key:
                message = f"{route.display}: API key is missing."
                self._log("warning", message)
                errors.append(message)
                continue
            if not route.base.startswith(("http://", "https://")):
                message = f"{route.display}: the base URL must start with http:// or https://."
                self._log("warning", message)
                errors.append(message)
                continue

            prefix = f"Provider {index}/{total} · {route.display}" if total > 1 else route.display
            try:
                models = self._resolve_models(route, timeout)
            except AIAPICancelled:
                raise
            except AIAPIError as exc:
                message = f"{route.display}: {exc}"
                errors.append(message)
                self._log("warning", message)
                if index < total:
                    self._status(f"{route.display} failed — trying the next provider…")
                continue
            except Exception as exc:  # noqa: BLE001 - fallback must be resilient
                message = f"{route.display}: unexpected error: {exc}"
                errors.append(message)
                log.exception("AI provider failed")
                self._log("warning", message)
                if index < total:
                    self._status(f"{route.display} failed — trying the next provider…")
                continue

            route_error: Exception | None = None
            for model in models:
                if self._cancel():
                    raise AIAPICancelled()
                try:
                    document, raw = self._try_route(
                        route, model, prefix, topic, language, length, instructions, timeout
                    )
                except AIAPICancelled:
                    raise
                except AIAPIError as exc:
                    route_error = exc
                    if len(models) > 1 and not self._provider_unreachable(exc):
                        self._log(
                            "warning",
                            f"{route.display} · {model} failed: {exc}",
                        )
                        self._status(
                            f"{route.display}: {model} failed — trying another free model…"
                        )
                        continue
                    break
                except Exception as exc:  # noqa: BLE001 - fallback must be resilient
                    route_error = exc
                    log.exception("AI provider failed")
                    break

                self.last_route = route
                self.last_model = model
                self._log(
                    "info",
                    f"Topic generated with {route.display} ({model}).",
                )
                return document, raw

            message = f"{route.display}: {route_error}"
            errors.append(message)
            self._log("warning", message)
            if index < total:
                self._status(f"{route.display} failed — trying the next provider…")

        if len(errors) == 1:
            raise AIAPIError(errors[0])
        raise AIAPIError("All AI providers failed. " + " | ".join(errors[:4]))

    def _try_route(
        self,
        route: ProviderRoute,
        model: str,
        prefix: str,
        topic: str,
        language: str,
        length: str,
        instructions: str,
        timeout: int,
    ) -> tuple[TopicDoc, str]:
        endpoint = f"{route.base.rstrip('/')}/chat/completions"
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
            if attempt == 1:
                self._status(f"{prefix} · {model} — writing…")
            else:
                self._status(f"{prefix} · retrying with a stricter JSON request…")
            last_raw = self._request(endpoint, route.key, model, prompt, timeout)
            document = topic_from_text(last_raw, language)
            if document is not None:
                document.language = language
                if not document.sections:
                    self._log("warning", "The API returned no sections; check the document.")
                self._log("info", f"Parsed topic: {document.summary()}")
                return document, last_raw
            self._log(
                "warning",
                "API reply was not valid JSON (first 400 chars): "
                + " ".join(last_raw.split())[:400],
            )

        raise AIAPIError(
            "did not return valid JSON after two attempts. Check the model name "
            "and the Raw reply for details."
        )

    # ------------------------------------------------------------------ #
    # HTTP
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
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            # Optional, but OpenRouter uses these for its usage dashboard.
            "HTTP-Referer": "https://printdesk.local",
            "X-Title": "PrintDesk Studio",
        }
        if key:
            headers["Authorization"] = f"Bearer {key}"
        request = urllib.request.Request(
            endpoint,
            data=body,
            method="POST",
            headers=headers,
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
