"""Tiny bilingual layer (English / Arabic) with live language switching.

Widgets keep the pair of strings they show and call :func:`t` again from a
``retranslate()`` slot, so switching language never rebuilds the window.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication

LANGUAGES: tuple[str, ...] = ("en", "ar")

LANGUAGE_LABELS: dict[str, str] = {
    "en": "English",
    "ar": "العربية",
}

# Language -> (html dir, word language code, UI font)
LANGUAGE_META: dict[str, dict[str, str]] = {
    "en": {"dir": "ltr", "word": "en-US", "font": "Segoe UI"},
    "ar": {"dir": "rtl", "word": "ar-SA", "font": "Segoe UI"},
    "fr": {"dir": "ltr", "word": "fr-FR", "font": "Segoe UI"},
}


class _Translator(QObject):
    changed = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._lang = "en"

    @property
    def lang(self) -> str:
        return self._lang

    def set_language(self, lang: str) -> None:
        lang = lang if lang in LANGUAGES else "en"
        if lang == self._lang:
            return
        self._lang = lang
        self.changed.emit(lang)

    def t(self, en: str, ar: str) -> str:
        return ar if self._lang == "ar" else en


_translator = _Translator()


def translator() -> _Translator:
    return _translator


def t(en: str, ar: str) -> str:
    """Return the string for the active UI language."""
    return _translator.t(en, ar)


def current_language() -> str:
    return _translator.lang


def set_language(lang: str) -> None:
    _translator.set_language(lang)


def is_rtl() -> bool:
    return _translator.lang == "ar"


def layout_direction() -> Qt.LayoutDirection:
    return Qt.LayoutDirection.RightToLeft if is_rtl() else Qt.LayoutDirection.LeftToRight


def apply_language(app: QApplication, lang: str) -> None:
    set_language(lang)
    app.setLayoutDirection(layout_direction())


def language_label(code: str) -> str:
    return LANGUAGE_LABELS.get(code, code)


def word_language(code: str) -> str:
    return LANGUAGE_META.get(code, LANGUAGE_META["en"])["word"]


def text_direction(code: str) -> str:
    return LANGUAGE_META.get(code, LANGUAGE_META["en"])["dir"]


# Language choices offered for generated topics.
TOPIC_LANGUAGES: tuple[tuple[str, str, str], ...] = (
    ("ar", "Arabic", "العربية"),
    ("fr", "French", "Français"),
    ("en", "English", "English"),
)
