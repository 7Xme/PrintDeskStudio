"""Discover chat models exposed by OpenAI-compatible providers.

OpenRouter publishes its catalogue at ``GET {base}/models`` without a key.
Google Gemini exposes ``GET {native_base}/models`` (the native API, not the
OpenAI-compatible shim) and needs the API key.  Any other OpenAI-compatible
server can also be queried; unknown pricing is treated as free.

The module only uses the Python standard library so it adds no dependency.
Use :func:`fetch_models` from a worker thread, never from the GUI thread.
"""

from __future__ import annotations

import json
import logging
import math
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

log = logging.getLogger("printdesk.ai_models")

OPENROUTER_BASE = "https://openrouter.ai/api/v1"
GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/openai"
OPENAI_BASE = "https://api.openai.com/v1"

# Values accepted in the model field meaning "let the app choose".
AUTO_MODEL_VALUES = {"", "auto", "best", "best-free", "best free", "default"}

_CACHE_TTL_S = 10 * 60
_CACHE: dict[tuple[str, str, str], tuple[float, list["ModelInfo"]]] = {}

# Strong models first.  The score is a heuristic: a provider's own ranking is
# not available, so known-good families and a large context window win.
_QUALITY_HINTS: tuple[tuple[str, float], ...] = (
    ("nemotron-3-ultra", 120.0),
    ("nemotron-3.5-super", 112.0),
    ("gpt-oss", 102.0),
    ("nemotron-3.5-lightning", 96.0),
    ("gemma-4-31b", 95.0),
    ("ernie-5.5", 92.0),
    ("deepseek-v3", 90.0),
    ("deepseek-r1", 88.0),
    ("qwen3-235b", 90.0),
    ("llama-4-maverick", 88.0),
    ("mistral-large", 86.0),
    ("gemma-4-26b", 85.0),
    ("kimi", 84.0),
    ("glm-4", 82.0),
    ("nemotron-3-nano", 78.0),
    ("qwen3", 78.0),
    ("llama-4-scout", 80.0),
    ("mixtral", 72.0),
    ("flint", 68.0),
    ("lfm-3-1.7b", 24.0),
    ("toolcall", 8.0),
)

# Models that cannot write an article.  They are dropped from the list.
_NON_CHAT_HINTS = (
    "embed",
    "embedding",
    "moderation",
    "whisper",
    "tts",
    "text-to-speech",
    "speech",
    "imagen",
    "veo",
    "lyria",
    "dall-e",
    "stable-diffusion",
    "flux",
    "sdxl",
)

_GEMINI_NON_CHAT_HINTS = (
    "embedding",
    "aqa",
    "imagen",
    "veo",
    "tts",
    "image",
    "audio",
    "native-audio",
    "live",
    "computer-use",
    "robotics",
    "deep-research",
)


class ModelsError(RuntimeError):
    """The model catalogue could not be fetched or understood."""


@dataclass(frozen=True)
class ModelInfo:
    """One selectable chat model."""

    id: str
    name: str
    provider: str
    base: str
    free: bool
    context_length: int = 0
    score: float = 0.0
    note: str = ""

    @property
    def context_label(self) -> str:
        ctx = self.context_length
        if ctx >= 1_000_000:
            return f"{ctx / 1_000_000:.1f}M ctx"
        if ctx >= 1_000:
            return f"{ctx // 1000}k ctx"
        return ""

    def display(self, *, with_context: bool = True) -> str:
        if with_context and self.context_label:
            return f"{self.id}  ·  {self.context_label}"
        return self.id


# --------------------------------------------------------------------------- #
# Provider helpers
# --------------------------------------------------------------------------- #
def provider_for_base(base: str) -> str:
    """Classify a base URL into ``openrouter`` / ``gemini`` / ``openai`` / ``custom``."""
    lowered = (base or "").lower()
    if "openrouter.ai" in lowered:
        return "openrouter"
    if "generativelanguage.googleapis.com" in lowered:
        return "gemini"
    if "api.openai.com" in lowered:
        return "openai"
    return "custom"


def provider_label(provider: str, lang: str = "en") -> str:
    labels = {
        "openrouter": ("OpenRouter", "OpenRouter"),
        "gemini": ("Google Gemini", "Google Gemini"),
        "openai": ("OpenAI", "OpenAI"),
        "custom": ("Custom API", "واجهة مخصصة"),
    }
    en, ar = labels.get(provider, labels["custom"])
    return ar if lang == "ar" else en


def default_base(provider: str) -> str:
    return {
        "openrouter": OPENROUTER_BASE,
        "gemini": GEMINI_BASE,
        "openai": OPENAI_BASE,
    }.get(provider, "")


def default_model(provider: str) -> str:
    """Last-resort model when the catalogue cannot be fetched."""
    return {
        "openrouter": "openrouter/free",
        "gemini": "gemini-2.0-flash",
        "openai": "gpt-4o-mini",
    }.get(provider, "")


def requires_key(provider: str) -> bool:
    """Whether the route needs an API key before it is called.

    Local OpenAI-compatible servers (Ollama, LM Studio…) still accept any
    placeholder value; keeping the check for every provider preserves the
    original, predictable error message.
    """
    return True


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
def _get_json(url: str, headers: dict[str, str], timeout: float) -> Any:
    request = urllib.request.Request(url, method="GET", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=max(5.0, timeout)) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:400]
        try:
            parsed = json.loads(detail)
            detail = parsed.get("error", {}).get("message", detail)
        except (json.JSONDecodeError, AttributeError, ValueError):
            pass
        raise ModelsError(f"HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        raise ModelsError(f"Could not reach the model list: {reason}") from exc
    except TimeoutError as exc:
        raise ModelsError("The model list request timed out.") from exc
    except OSError as exc:
        raise ModelsError(f"Could not reach the model list: {exc}") from exc

    try:
        return json.loads(raw)
    except (json.JSONDecodeError, ValueError) as exc:
        raise ModelsError("The provider returned an invalid model list.") from exc


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #
def _as_int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _is_chat_id(model_id: str) -> bool:
    lowered = model_id.lower()
    return not any(hint in lowered for hint in _NON_CHAT_HINTS)


def _is_free_price(pricing: Any) -> bool:
    """True when both prompt and completion cost zero."""
    if not isinstance(pricing, dict):
        return False
    try:
        return float(pricing.get("prompt", 1)) == 0 and float(
            pricing.get("completion", 1)
        ) == 0
    except (TypeError, ValueError):
        return False


def _openrouter_chat(entry: dict[str, Any]) -> bool:
    architecture = entry.get("architecture") or {}
    modality = str(architecture.get("modality") or "").lower()
    inputs = [str(item).lower() for item in architecture.get("input_modalities") or []]
    outputs = [str(item).lower() for item in architecture.get("output_modalities") or []]

    if outputs:
        return "text" in outputs and (not inputs or "text" in inputs)
    if "->" in modality:
        incoming, outgoing = modality.split("->", 1)
        return "text" in outgoing and (not incoming or "text" in incoming)
    # Older entries do not describe modalities; assume text when the name is
    # not an obvious image/audio model.
    return True


def _quality_score(model_id: str, context_length: int, free: bool) -> float:
    lowered = model_id.lower()
    score = 0.0
    for pattern, weight in _QUALITY_HINTS:
        if pattern in lowered:
            score = max(score, weight)

    if context_length > 0:
        score += min(25.0, math.log2(max(context_length, 1024) / 1024) * 4.0)
    if free:
        score += 8.0
    if lowered.startswith("~"):
        score -= 60.0          # hidden / unstable entry
    if "preview" in lowered:
        score -= 5.0
    if "experimental" in lowered:
        score -= 10.0
    return score


def _gemini_quality_score(model_id: str) -> float:
    lowered = model_id.lower()
    match = re.search(r"gemini-(\d+)(?:\.(\d+))?", lowered)
    major = int(match.group(1)) if match else 2
    minor = int(match.group(2) or 0) if match else 0
    score = major * 20.0 + minor
    if "flash-lite" in lowered:
        score -= 12.0
    elif "flash" in lowered:
        score += 6.0
    elif "pro" in lowered:
        score += 2.0
    if "latest" in lowered:
        score += 4.0
    if "preview" in lowered:
        score -= 3.0
    return score


def _sort_models(models: list[ModelInfo]) -> list[ModelInfo]:
    return sorted(
        models,
        key=lambda model: (model.score, model.context_length, model.id),
        reverse=True,
    )


def _fetch_openrouter(base: str, api_key: str, timeout: float) -> list[ModelInfo]:
    url = f"{base.rstrip('/')}/models"
    headers = {
        "Accept": "application/json",
        "HTTP-Referer": "https://printdesk.local",
        "X-Title": "PrintDesk Studio",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    data = _get_json(url, headers, timeout)
    entries = data.get("data") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise ModelsError("OpenRouter did not return a model list.")

    models: list[ModelInfo] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        model_id = str(entry.get("id") or "").strip()
        if not model_id or model_id in seen:
            continue
        if not _is_chat_id(model_id) or not _openrouter_chat(entry):
            continue
        seen.add(model_id)
        free = model_id.endswith(":free") or model_id == "openrouter/free" or _is_free_price(
            entry.get("pricing")
        )
        context_length = _as_int(entry.get("context_length"))
        models.append(
            ModelInfo(
                id=model_id,
                name=str(entry.get("name") or model_id),
                provider="openrouter",
                base=base,
                free=free,
                context_length=context_length,
                score=_quality_score(model_id, context_length, free),
                note="free" if free else "",
            )
        )
    return _sort_models(models)


def _gemini_native_base(base: str) -> str:
    cleaned = (base or GEMINI_BASE).strip().rstrip("/")
    if cleaned.endswith("/openai"):
        cleaned = cleaned[: -len("/openai")]
    return cleaned or "https://generativelanguage.googleapis.com/v1beta"


def _fetch_gemini(base: str, api_key: str, timeout: float) -> list[ModelInfo]:
    if not api_key:
        raise ModelsError(
            "A Google Gemini API key is required to fetch the Gemini model list."
        )
    url = f"{_gemini_native_base(base)}/models?pageSize=1000"
    data = _get_json(url, {"Accept": "application/json", "x-goog-api-key": api_key}, timeout)
    entries = data.get("models") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise ModelsError("Gemini did not return a model list.")

    models: list[ModelInfo] = []
    seen: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        raw_name = str(entry.get("name") or "").strip()
        model_id = raw_name[len("models/") :] if raw_name.startswith("models/") else raw_name
        if not model_id or model_id in seen:
            continue
        methods = [str(item).lower() for item in entry.get("supportedGenerationMethods") or []]
        if methods and "generatecontent" not in methods:
            continue
        lowered = model_id.lower()
        if any(hint in lowered for hint in _GEMINI_NON_CHAT_HINTS):
            continue
        seen.add(model_id)
        # Gemini does not return prices.  Flash / Flash-Lite are the free-tier
        # models; Pro is treated as paid.
        free = "flash" in lowered
        context_length = _as_int(entry.get("inputTokenLimit"))
        models.append(
            ModelInfo(
                id=model_id,
                name=str(entry.get("displayName") or model_id),
                provider="gemini",
                base=base,
                free=free,
                context_length=context_length,
                score=_gemini_quality_score(model_id),
                note="free tier" if free else "paid tier",
            )
        )
    return _sort_models(models)


def _fetch_generic(base: str, api_key: str, timeout: float) -> list[ModelInfo]:
    url = f"{base.rstrip('/')}/models"
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    data = _get_json(url, headers, timeout)
    entries: Any = None
    if isinstance(data, dict):
        entries = data.get("data") or data.get("models")
    elif isinstance(data, list):
        entries = data
    if not isinstance(entries, list):
        raise ModelsError("The provider did not return a model list.")

    provider = provider_for_base(base)
    models: list[ModelInfo] = []
    seen: set[str] = set()
    for entry in entries:
        if isinstance(entry, str):
            model_id = entry.strip()
            name = model_id
        elif isinstance(entry, dict):
            model_id = str(entry.get("id") or entry.get("name") or "").strip()
            name = str(entry.get("name") or model_id)
        else:
            continue
        if not model_id or model_id in seen or not _is_chat_id(model_id):
            continue
        seen.add(model_id)
        # Unknown servers (localhost, Groq, Ollama…) do not report prices.
        free = provider != "openai"
        context_length = _as_int(
            entry.get("context_length")
            or entry.get("context_window")
            or entry.get("max_context_length")
        ) if isinstance(entry, dict) else 0
        models.append(
            ModelInfo(
                id=model_id,
                name=name,
                provider=provider,
                base=base,
                free=free,
                context_length=context_length,
                score=_quality_score(model_id, context_length, free),
                note="" if provider == "openai" else "pricing not reported",
            )
        )
    return _sort_models(models)


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def fetch_models(
    base: str,
    api_key: str = "",
    *,
    timeout: float = 25.0,
    free_only: bool = True,
) -> list[ModelInfo]:
    """Return the provider's chat models, best first.

    ``free_only`` keeps only models that are free or have no reported price.
    Results are cached in memory for ten minutes to keep generation fast.
    """
    cleaned = (base or "").strip().rstrip("/")
    if not cleaned:
        raise ModelsError("Enter an API base URL first.")
    provider = provider_for_base(cleaned)
    cache_key = (provider, cleaned, api_key)
    cached = _CACHE.get(cache_key)
    if cached and (cached[0] + _CACHE_TTL_S) > time.time():
        models = list(cached[1])
    else:
        if provider == "openrouter":
            models = _fetch_openrouter(cleaned, api_key, timeout)
        elif provider == "gemini":
            models = _fetch_gemini(cleaned, api_key, timeout)
        else:
            models = _fetch_generic(cleaned, api_key, timeout)
        _CACHE[cache_key] = (time.time(), models)
        log.info("Fetched %d chat models from %s", len(models), cleaned)

    if free_only:
        models = [model for model in models if model.free]
    return list(models)


def choose_best_free_model(
    base: str,
    api_key: str = "",
    *,
    timeout: float = 25.0,
) -> ModelInfo | None:
    """Fetch the catalogue and return the highest-ranked free chat model."""
    models = fetch_models(base, api_key, timeout=timeout, free_only=True)
    return best_free_model(models)


def best_free_model(models: list[ModelInfo]) -> ModelInfo | None:
    """Pick the best free model from an already-fetched list."""
    candidates = [model for model in models if model.free]
    if not candidates:
        return None
    return _sort_models(candidates)[0]


def clear_cache() -> None:
    """Forget cached catalogues (used after the user changes the API key)."""
    _CACHE.clear()
