"""Application settings with atomic JSON persistence."""

from __future__ import annotations

import dataclasses
import json
import os
import tempfile
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from . import paths


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


def _clean_fallback_routes(value: Any) -> list[dict[str, str]]:
    """Keep only valid, unique fallback provider routes."""
    routes: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    if not isinstance(value, list):
        return routes
    for item in value[:20]:
        if not isinstance(item, dict):
            continue
        base = str(item.get("base") or item.get("base_url") or "").strip().rstrip("/")
        if not base:
            continue
        model = str(item.get("model") or "").strip()
        key = str(item.get("key") or item.get("api_key") or "").strip()
        label = str(item.get("label") or "").strip()[:80]
        identity = (base, model)
        if identity in seen:
            continue
        seen.add(identity)
        routes.append({"label": label, "base": base, "key": key, "model": model})
    return routes


@dataclass
class Settings:
    # --- general ----------------------------------------------------------- #
    ui_language: str = "en"
    first_run: bool = True

    # --- browser / automation --------------------------------------------- #
    chrome_profile_dir: str = field(default_factory=lambda: str(paths.DEFAULT_CHROME_PROFILE))
    chrome_channel: str = "auto"          # auto | chrome | msedge | chromium
    headless: bool = True
    show_browser_on_block: bool = True
    block_gemini_images: bool = True      # skip images on Gemini so pages load faster
    search_engine: str = "auto"           # auto | google | bing
    safe_search: bool = False
    nav_timeout_s: int = 45
    image_timeout_s: int = 12           # dead CDNs must not stall the batch
    max_image_mb: int = 15
    min_image_px: int = 180
    gemini_timeout_s: int = 30           # browser + generation stays under ~40 s

    # --- images / print layout -------------------------------------------- #
    default_count: int = 24
    printer_name: str = ""
    paper: str = "A4"                     # A4 | Letter
    orientation: str = "portrait"         # portrait | landscape
    per_sheet: int = 4                    # 1 | 2 | 4 | 6 | 9
    fit: str = "contain"                  # contain | cover
    margin_mm: float = 8.0
    gap_mm: float = 4.0
    cut_guides: bool = True
    color_mode: str = "color"             # color | mono
    reuse_saved_images: bool = True       # load images/<phrase>/ before searching

    # --- topics ------------------------------------------------------------ #
    topic_output_dir: str = field(default_factory=lambda: str(paths.DEFAULT_TOPICS_DIR))
    topic_language: str = "ar"            # ar | fr | en
    topic_length: str = "standard"        # short | standard | long
    topic_instructions: str = ""
    topic_mode: str = "preview"           # open | print | preview
    doc_color_mode: str = "color"         # color | mono
    reuse_saved_topics: bool = True       # load topics/<phrase>/ before Gemini

    # --- topic generation source ---------------------------------------- #
    topic_source: str = "automation"      # automation (Gemini web) | api
    ai_api_base: str = ""                 # OpenAI-compatible base URL
    ai_api_key: str = ""
    ai_model: str = ""                    # empty / "auto" = best free model
    ai_timeout_s: int = 120
    ai_fallback_enabled: bool = True      # try fallback providers on failure
    ai_fallbacks: list[dict[str, str]] = field(default_factory=list)

    # --- window ------------------------------------------------------------ #
    window_geometry: str = ""

    # ------------------------------------------------------------------ #
    # Validation & persistence
    # ------------------------------------------------------------------ #
    def normalize(self) -> "Settings":
        self.ui_language = self.ui_language if self.ui_language in ("en", "ar") else "en"
        self.chrome_channel = (
            self.chrome_channel if self.chrome_channel in ("auto", "chrome", "msedge", "chromium") else "auto"
        )
        self.search_engine = self.search_engine if self.search_engine in ("auto", "google", "bing") else "auto"
        self.paper = self.paper if self.paper in ("A4", "Letter") else "A4"
        self.orientation = self.orientation if self.orientation in ("portrait", "landscape") else "portrait"
        self.per_sheet = self.per_sheet if self.per_sheet in (1, 2, 4, 6, 9) else 4
        self.fit = self.fit if self.fit in ("contain", "cover") else "contain"
        self.color_mode = self.color_mode if self.color_mode in ("color", "mono") else "color"
        self.doc_color_mode = self.doc_color_mode if self.doc_color_mode in ("color", "mono") else "color"
        self.topic_language = self.topic_language if self.topic_language in ("ar", "fr", "en") else "ar"
        self.topic_length = self.topic_length if self.topic_length in ("short", "standard", "long") else "standard"
        self.topic_mode = self.topic_mode if self.topic_mode in ("open", "print", "preview") else "preview"
        self.topic_source = (
            self.topic_source if self.topic_source in ("automation", "api") else "automation"
        )
        self.default_count = _clamp(self.default_count, 10, 40)
        self.nav_timeout_s = _clamp(self.nav_timeout_s, 10, 180)
        self.image_timeout_s = _clamp(self.image_timeout_s, 5, 120)
        self.gemini_timeout_s = _clamp(self.gemini_timeout_s, 30, 600)
        self.ai_timeout_s = _clamp(self.ai_timeout_s, 15, 600)
        self.ai_api_base = self.ai_api_base.strip().rstrip("/")
        self.ai_model = self.ai_model.strip()
        self.ai_fallback_enabled = bool(self.ai_fallback_enabled)
        self.ai_fallbacks = _clean_fallback_routes(self.ai_fallbacks)
        self.max_image_mb = _clamp(self.max_image_mb, 1, 60)
        self.min_image_px = _clamp(self.min_image_px, 80, 1200)
        self.margin_mm = max(0.0, min(30.0, float(self.margin_mm)))
        self.gap_mm = max(0.0, min(20.0, float(self.gap_mm)))
        if not self.chrome_profile_dir:
            self.chrome_profile_dir = str(paths.DEFAULT_CHROME_PROFILE)
        if not self.topic_output_dir:
            self.topic_output_dir = str(paths.DEFAULT_TOPICS_DIR)
        return self

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Settings":
        known = {f.name for f in fields(cls)}
        clean = {k: v for k, v in data.items() if k in known}
        try:
            return cls(**clean).normalize()
        except (TypeError, ValueError):
            return cls().normalize()

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        path = path or paths.CONFIG_FILE
        try:
            if path.is_file():
                with path.open("r", encoding="utf-8") as handle:
                    return cls.from_dict(json.load(handle))
        except (OSError, json.JSONDecodeError):
            pass
        return cls().normalize()

    def save(self, path: Path | None = None) -> None:
        path = path or paths.CONFIG_FILE
        self.normalize()
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.to_dict(), indent=2, ensure_ascii=False)
        try:
            fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".settings_", suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, path)
        except OSError:
            # Never lose the app because settings could not be written.
            try:
                path.write_text(payload, encoding="utf-8")
            except OSError:
                pass

    # ------------------------------------------------------------------ #
    # Derived helpers
    # ------------------------------------------------------------------ #
    @property
    def chrome_profile(self) -> Path:
        return Path(self.chrome_profile_dir).expanduser()

    @property
    def topics_dir(self) -> Path:
        return Path(self.topic_output_dir).expanduser()

    def print_options(self) -> dict[str, Any]:
        return {
            "paper": self.paper,
            "orientation": self.orientation,
            "per_sheet": self.per_sheet,
            "fit": self.fit,
            "margin_mm": self.margin_mm,
            "gap_mm": self.gap_mm,
            "cut_guides": self.cut_guides,
            "color_mode": self.color_mode,
            "printer": self.printer_name,
        }
