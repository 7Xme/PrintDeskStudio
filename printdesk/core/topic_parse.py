"""Tolerant JSON extraction + normalisation of AI topic payloads.

Gemini sometimes wraps JSON in markdown fences, adds a sentence before it,
uses smart quotes, or returns Arabic key names.  Everything here is defensive:
we never raise on malformed input, we return ``None`` instead.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .models import Section, TopicDoc

_FENCE_RE = re.compile(r"```(?:json|JSON|javascript|js)?\s*(.*?)```", re.DOTALL)

_ARABIC_KEYS = {
    "title": ("title", "subject", "heading", "العنوان", "عنوان", "الموضوع"),
    "language": ("language", "lang", "اللغة"),
    "introduction": ("introduction", "intro", "مقدمة", "المقدمة", "تمهيد"),
    "sections": ("sections", "body", "main_sections", "content", "الأقسام", "أقسام", "المحتوى", "الفقرة"),
    "conclusion": ("conclusion", "summary", "closing", "الخاتمة", "خاتمة", "الخلاصة"),
    "heading": ("heading", "title", "subtitle", "name", "العنوان", "عنوان", "الفقرة"),
    "paragraphs": ("paragraphs", "paragraph", "content", "body", "text", "الفقرات", "الفقرة", "المحتوى"),
    "bullets": ("bullet_points", "bullets", "points", "list", "النقاط", "نقاط", "قائمة"),
}


# --------------------------------------------------------------------------- #
# Extraction
# --------------------------------------------------------------------------- #
def _strip_fences(text: str) -> str:
    match = _FENCE_RE.search(text)
    if match and "{" in match.group(1):
        return match.group(1).strip()
    return text.strip()


def _balanced_object(text: str, start: int) -> str | None:
    """Return the balanced {...} block starting at ``start`` (string aware)."""
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    return None


def _repair(text: str) -> str:
    """Best-effort fixes for the most common LLM JSON mistakes."""
    fixed = (
        text.replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u00a0", " ")
    )
    fixed = re.sub(r",\s*([}\]])", r"\1", fixed)            # trailing commas
    fixed = re.sub(r"^\s*[^{\[]*", "", fixed, count=1)      # leading prose
    fixed = re.sub(r"//[^\n\"]*$", "", fixed, flags=re.MULTILINE)  # // comments
    # Balance unclosed braces / brackets outside strings.
    opens = {"{": 0, "[": 0}
    closes = {"}": 0, "]": 0}
    in_string = False
    escaped = False
    for char in fixed:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in opens:
            opens[char] += 1
        elif char in closes:
            closes[char] += 1
    suffix = "]" * max(0, opens["["] - closes["]"]) + "}" * max(0, opens["{"] - closes["}"])
    return fixed + suffix


def extract_json_object(text: str) -> dict[str, Any] | None:
    """Find and parse the first JSON object inside an arbitrary AI reply."""
    if not text or not text.strip():
        return None
    candidates: list[str] = []
    body = _strip_fences(text)
    candidates.append(body)

    # Scan every "{" until a balanced object parses.
    for match in re.finditer(r"\{", body):
        block = _balanced_object(body, match.start())
        if block:
            candidates.append(block)
            break

    for candidate in candidates:
        for attempt in (candidate, _repair(candidate)):
            try:
                data = json.loads(attempt)
                if isinstance(data, dict):
                    return data
            except (json.JSONDecodeError, ValueError):
                continue
    return None


# --------------------------------------------------------------------------- #
# Normalisation
# --------------------------------------------------------------------------- #
def _pick(data: dict[str, Any], field: str) -> Any:
    for key in _ARABIC_KEYS.get(field, (field,)):
        if key in data and data[key] not in (None, "", [], {}):
            return data[key]
    # case-insensitive fallback
    lowered = {str(k).strip().lower(): v for k, v in data.items()}
    for key in _ARABIC_KEYS.get(field, (field,)):
        value = lowered.get(key.lower())
        if value not in (None, "", [], {}):
            return value
    return None


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        for key in ("text", "content", "paragraph", "value"):
            if key in value:
                return _as_text(value[key])
        return " ".join(_as_text(v) for v in value.values()).strip()
    if isinstance(value, (list, tuple)):
        return " ".join(_as_text(v) for v in value if _as_text(v)).strip()
    return str(value).strip()


def _as_paragraphs(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        chunks = re.split(r"\n\s*\n|\n", value)
        return [c.strip() for c in chunks if c.strip()]
    if isinstance(value, (list, tuple)):
        out: list[str] = []
        for item in value:
            text = _as_text(item)
            if text:
                out.append(text)
        return out
    text = _as_text(value)
    return [text] if text else []


def _as_bullets(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        lines = [ln.strip(" \t•-–—*·") for ln in value.splitlines()]
        if len(lines) <= 1:
            lines = [part.strip() for part in re.split(r"[;؛]", value) if part.strip()]
        return [ln for ln in lines if ln]
    if isinstance(value, (list, tuple)):
        out: list[str] = []
        for item in value:
            text = _as_text(item)
            if text:
                out.append(text.strip(" •-–—*·"))
        return out
    text = _as_text(value)
    return [text] if text else []


def _normalise_section(raw: Any) -> Section | None:
    if isinstance(raw, str):
        text = raw.strip()
        return Section(heading="", paragraphs=[text] if text else []) if text else None
    if not isinstance(raw, dict):
        return None
    heading = _as_text(_pick(raw, "heading"))
    paragraphs = _as_paragraphs(_pick(raw, "paragraphs"))
    bullets = _as_bullets(_pick(raw, "bullets"))
    if not paragraphs and not bullets and not heading:
        # Maybe the dict maps sub-headings to text.
        joined = " ".join(_as_text(v) for v in raw.values()).strip()
        if joined:
            return Section(heading="", paragraphs=[joined])
        return None
    section = Section(
        heading=heading[:300],
        paragraphs=[p[:8000] for p in paragraphs[:14]],
        bullet_points=[b[:600] for b in bullets[:20]],
    )
    return section if not section.is_empty() else None


def topic_from_payload(data: dict[str, Any], fallback_language: str = "ar") -> TopicDoc | None:
    """Convert a loosely-shaped dict into a validated :class:`TopicDoc`."""
    if not isinstance(data, dict):
        return None

    title = _as_text(_pick(data, "title"))[:300]
    language = _as_text(_pick(data, "language")).lower()[:8] or fallback_language
    if language.startswith("ar"):
        language = "ar"
    elif language.startswith("fr"):
        language = "fr"
    elif language.startswith("en"):
        language = "en"
    else:
        language = fallback_language

    introduction = _as_text(_pick(data, "introduction"))[:20000]
    conclusion = _as_text(_pick(data, "conclusion"))[:20000]

    raw_sections = _pick(data, "sections")
    sections: list[Section] = []
    if isinstance(raw_sections, dict):
        raw_sections = [raw_sections]
    if isinstance(raw_sections, (list, tuple)):
        for item in raw_sections[:40]:
            section = _normalise_section(item)
            if section:
                sections.append(section)
    elif isinstance(raw_sections, str):
        section = _normalise_section(raw_sections)
        if section:
            sections.append(section)

    # If the model dumped everything into "body", still produce something usable.
    if not sections and not introduction and not conclusion:
        body = _as_text(_pick(data, "sections"))
        if body:
            introduction = body[:20000]

    if not title and not sections and not introduction:
        return None

    doc = TopicDoc(
        title=title or ("بدون عنوان" if language == "ar" else "Untitled"),
        language=language,
        introduction=introduction,
        sections=sections,
        conclusion=conclusion,
        raw_text=json.dumps(data, ensure_ascii=False)[:20000],
    )
    return doc


def topic_from_text(text: str, fallback_language: str = "ar") -> TopicDoc | None:
    data = extract_json_object(text)
    if data is None:
        return None
    return topic_from_payload(data, fallback_language)
