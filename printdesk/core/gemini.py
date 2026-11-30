"""Gemini web automation: prompt -> strict JSON -> TopicDoc."""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Callable, TYPE_CHECKING

from .. import paths
from ..config import Settings
from .chrome import BrowserError, BrowserSession
from .models import TopicDoc
from .topic_parse import _balanced_object, topic_from_text

if TYPE_CHECKING:  # pragma: no cover
    from playwright.sync_api import Page

log = logging.getLogger("printdesk.gemini")

GEMINI_URL = "https://gemini.google.com/app"

INPUT_SELECTORS = (
    'div.ql-editor[contenteditable="true"]',
    'rich-textarea div[contenteditable="true"]',
    'div[contenteditable="true"][role="textbox"]',
    'div[contenteditable="true"]',
    'textarea[aria-label]',
)

SEND_SELECTORS = (
    'button[aria-label*="Send" i]',
    'button[aria-label*="إرسال"]',
    'button.send-button',
    'button[mattooltip*="Send" i]',
    'button[type="submit"]',
)

# One JS evaluation instead of one Playwright round-trip per selector (~10x faster).
INPUT_PROBE_JS = """(selectors) => {
  for (const sel of selectors) {
    const nodes = document.querySelectorAll(sel);
    for (let i = 0; i < nodes.length; i++) {
      const r = nodes[i].getBoundingClientRect();
      if (r.width > 20 && r.height > 5) return [sel, i];
    }
  }
  return null;
}"""

BUTTON_PROBE_JS = """(selectors) => {
  for (const sel of selectors) {
    const nodes = document.querySelectorAll(sel);
    for (let i = nodes.length - 1; i >= 0; i--) {
      const e = nodes[i];
      const r = e.getBoundingClientRect();
      if (r.width > 5 && r.height > 5 && !e.disabled) return [sel, i];
    }
  }
  return null;
}"""

STOP_SELECTORS = (
    'button[aria-label*="Stop" i]',
    'button[aria-label*="إيقاف"]',
)

# Our prompt always starts with this line. Once submitted, Gemini echoes it in
# the user message bubble; if it is missing, the click did not actually send.
SUBMIT_MARKER = "Write a print-ready school article about:"

SUBMITTED_JS = """(marker) => {
  const input = document.querySelector('[contenteditable="true"]');
  const text = document.body.innerText || '';
  return {
    inputLen: input ? (input.innerText || '').length : 0,
    markers: text.split(marker).length - 1
  };
}"""

RESPONSE_JS = """
() => {
  const selectors = [
    'model-response message-content .markdown',
    'model-response .markdown',
    'model-response message-content',
    'model-response',
    '[data-test-id="response"] .markdown',
    '.model-response-text',
    'div.markdown'
  ];
  for (const sel of selectors) {
    const nodes = document.querySelectorAll(sel);
    for (let i = nodes.length - 1; i >= 0; i--) {
      const text = (nodes[i].innerText || '').trim();
      if (text) return text;
    }
  }
  return '';
}
"""

ERROR_REPLY_MARKERS = (
    "i encountered an error",
    "i'm unable to",
    "i am unable to",
    "having a hard time",
    "can i help you with",
    "something went wrong",
    "an error occurred",
    "try again",
    "حدث خطأ",
    "تعذر",
    "عذرًا",
    "عذرا",
)


def _is_error_reply(text: str) -> bool:
    """True when Gemini replied with an error instead of the requested article."""
    lowered = text.strip().lower()
    return len(lowered) < 300 and any(marker in lowered for marker in ERROR_REPLY_MARKERS)


def _complete_json(text: str) -> str | None:
    """Return the JSON object as soon as it is complete while Gemini streams."""
    start = text.find("{")
    if start < 0:
        return None
    block = _balanced_object(text, start)
    if not block or len(block) < 150:
        return None
    try:
        data = json.loads(block)
    except (json.JSONDecodeError, ValueError):
        return None
    if isinstance(data, dict) and data.get("sections"):
        return block
    return None

LANGUAGE_NAMES = {
    "ar": "Arabic (العربية)",
    "fr": "French (Français)",
    "en": "English",
}

LENGTH_PRESETS = {
    "short": {"sections": 3, "words": 350, "label": "short"},
    "standard": {"sections": 5, "words": 650, "label": "standard"},
    "long": {"sections": 7, "words": 1000, "label": "long"},
}


class GeminiError(RuntimeError):
    """Fatal Gemini automation problem (user-facing message)."""


class GeminiCancelled(RuntimeError):
    """The user pressed Cancel."""


def build_prompt(topic: str, language: str, length: str, instructions: str) -> str:
    preset = LENGTH_PRESETS.get(length, LENGTH_PRESETS["standard"])
    language_name = LANGUAGE_NAMES.get(language, LANGUAGE_NAMES["en"])
    extra = (instructions or "").strip()
    extra_block = f"\nAdditional requirements from the user: {extra}\n" if extra else ""

    # Short, explicit prompts start returning sooner on Gemini's web UI than
    # long instruction blocks. Keep the schema but drop redundant explanations.
    return f"""Write a print-ready school article about: {topic}

Language: {language_name}. About {preset['words']} words in total.
Structure: a title, a short introduction, exactly {preset['sections']} sections
(each: a heading, 1 paragraph, 3 bullet points), and a short conclusion.
{extra_block}
Return ONLY one JSON object, no markdown and no text before or after it:
{{"title":"...","language":"{language}","introduction":"...","sections":[{{"heading":"...","paragraphs":["..."],"bullet_points":["...","...","..."]}}],"conclusion":"..."}}

"sections" must contain exactly {preset['sections']} items. Start with {{ and end with }}."""


class GeminiClient:
    """Drives gemini.google.com inside the configured Chrome profile."""

    def __init__(
        self,
        settings: Settings,
        *,
        on_status: Callable[[str], None] | None = None,
        on_log: Callable[[str, str], None] | None = None,
        cancel: Callable[[], bool] | None = None,
    ) -> None:
        self.settings = settings
        self._status = on_status or (lambda _m: None)
        self._log = on_log or (lambda _lvl, _m: None)
        self._cancel = cancel or (lambda: False)
        self.session: BrowserSession | None = None

    # ------------------------------------------------------------------ #
    def generate(
        self,
        topic: str,
        language: str = "ar",
        length: str = "standard",
        instructions: str = "",
    ) -> tuple[TopicDoc, str]:
        """Return (document, raw model reply)."""
        if not topic.strip():
            raise GeminiError("Please enter a topic first.")

        self._status("Starting browser…")
        try:
            with BrowserSession(
                self.settings,
                on_status=self._status,
                cancel=self._cancel,
                block_images=self.settings.block_gemini_images,
            ) as session:
                self.session = session
                page = session.new_page()
                page = self._open_gemini(page)
                page = self._ensure_signed_in(page)

                last_raw = ""
                for attempt in range(1, 3):
                    if self._cancel():
                        raise GeminiCancelled()
                    if attempt > 1:
                        self._status("Retrying with a stricter JSON request…")
                        page = self._new_chat(page)
                    prompt = build_prompt(topic, language, length, instructions)
                    if attempt > 1:
                        prompt += (
                            "\n\nIMPORTANT: Your previous answer could not be parsed as JSON. "
                            "Return ONLY the raw JSON object this time, starting with { and ending with }."
                        )
                    self._status("Sending the request to Gemini…")
                    last_raw = self._ask_once(page, prompt)
                    self._dump(last_raw)
                    doc = topic_from_text(last_raw, language)
                    if doc is not None:
                        doc.language = language
                        if not doc.sections:
                            self._log("warning", "Gemini returned no sections; check the document.")
                        self._log("info", f"Parsed topic: {doc.summary()}")
                        return doc, last_raw
                    self._log(
                        "warning",
                        "Gemini's reply was not valid JSON (first 400 chars): "
                        + re.sub(r"\s+", " ", last_raw)[:400],
                    )

                raise GeminiError(
                    "Gemini did not return valid JSON after two attempts. "
                    "Open the browser to check the conversation, or try again."
                )
        except BrowserError as exc:
            raise GeminiError(str(exc)) from exc
        except GeminiCancelled:
            raise
        except GeminiError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("Gemini generation failed")
            raise GeminiError(f"Gemini automation failed: {exc}") from exc

    # ------------------------------------------------------------------ #
    # Navigation
    # ------------------------------------------------------------------ #
    def _open_gemini(self, page: "Page") -> "Page":
        try:
            page.goto(GEMINI_URL, wait_until="domcontentloaded",
                      timeout=self.settings.nav_timeout_s * 1000)
        except Exception as exc:  # noqa: BLE001
            raise GeminiError(
                "gemini.google.com could not be reached. Check the internet connection."
            ) from exc
        page.wait_for_timeout(1200)
        return page

    def _ensure_signed_in(self, page: "Page") -> "Page":
        if self._wait_for_input(page, timeout_s=25):
            return page

        if not self.settings.show_browser_on_block:
            raise GeminiError(
                "Gemini needs a signed-in session. Enable 'Open Chrome when a site asks for "
                "sign-in' in Settings, then use Setup / Open Chrome to sign in once."
            )

        page = self.session.relaunch_visible(
            "Gemini needs you to sign in. Complete the sign-in in the Chrome window — "
            "generation continues automatically."
        )
        page = self._open_gemini(page)
        self._status("Waiting for Gemini sign-in (up to 5 minutes)…")
        if self._wait_for_input(page, timeout_s=300, announce=True):
            self._log("info", "Gemini session ready.")
            return page
        raise GeminiError("Gemini sign-in was not completed in time.")

    def _new_chat(self, page: "Page") -> "Page":
        try:
            page.goto(GEMINI_URL, wait_until="domcontentloaded",
                      timeout=self.settings.nav_timeout_s * 1000)
        except Exception:  # noqa: BLE001
            try:
                page.reload(wait_until="domcontentloaded")
            except Exception:  # noqa: BLE001
                pass
        page.wait_for_timeout(1200)
        self._wait_for_input(page, timeout_s=20)
        return page

    def _wait_for_input(self, page: "Page", timeout_s: int, announce: bool = False) -> bool:
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if self._cancel():
                raise GeminiCancelled()
            locator = self._find_input(page)
            if locator is not None:
                return True
            if announce and int(deadline - time.time()) % 30 == 0:
                self._status("Still waiting for Gemini sign-in in Chrome…")
            try:
                page.wait_for_timeout(1000)
            except Exception:  # noqa: BLE001
                return False
        return False

    def _find_input(self, page: "Page"):
        # A single JS probe finds the visible editor. Measuring on a live page:
        # old selector loop ≈ 1.3 s, this probe ≈ 0.13 s.
        try:
            found = page.evaluate(INPUT_PROBE_JS, list(INPUT_SELECTORS))
            if found:
                return page.locator(found[0]).nth(int(found[1]))
        except Exception:  # noqa: BLE001
            pass
        for selector in INPUT_SELECTORS:
            try:
                locator = page.locator(selector).first
                if locator.count() and locator.is_visible():
                    return locator
            except Exception:  # noqa: BLE001
                continue
        return None

    # ------------------------------------------------------------------ #
    # Prompt submission
    # ------------------------------------------------------------------ #
    def _ask_once(self, page: "Page", prompt: str, timeout_s: float | None = None) -> str:
        """Submit a prompt and return its reply, recovering from short error replies."""
        self._submit(page, prompt)
        self._status("Gemini is writing…")
        text = self._wait_for_response(page, timeout_s)
        if _is_error_reply(text):
            # Gemini sometimes answers "I encountered an error…" instead of the
            # article. Re-ask in the same chat: a new chat costs a full page load.
            self._log("warning", "Gemini replied with an error; retrying in the same chat.")
            self._status("Gemini hit an error — retrying in the same chat…")
            self._submit(page, prompt)
            text = self._wait_for_response(page, timeout_s)
        return text

    def _marker_count(self, page: "Page") -> int:
        try:
            state = page.evaluate(SUBMITTED_JS, SUBMIT_MARKER)
            return int(state.get("markers", 0))
        except Exception:  # noqa: BLE001
            return 0

    def _wait_for_submission(self, page: "Page", before: int, timeout_s: float = 4.0) -> bool:
        """Confirm a *new* user bubble appeared; a click alone is not enough."""
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if self._marker_count(page) > before:
                return True
            try:
                page.wait_for_timeout(250)
            except Exception:  # noqa: BLE001
                return False
        return False

    def _submit(self, page: "Page", prompt: str) -> None:
        locator = self._find_input(page)
        if locator is None:
            raise GeminiError("The Gemini input box was not found. The page layout may have changed.")

        before = self._marker_count(page)
        for attempt in range(1, 4):
            try:
                locator.click(timeout=5000)
                page.wait_for_timeout(150)
                page.keyboard.insert_text(prompt)
            except Exception as exc:  # noqa: BLE001
                raise GeminiError(f"Could not type the request into Gemini: {exc}") from exc

            via = "Send button" if self._click_send(page) else "Enter"
            if via == "Enter":
                try:
                    page.keyboard.press("Enter")
                except Exception as exc:  # noqa: BLE001
                    raise GeminiError(f"Could not submit the request: {exc}") from exc

            if self._wait_for_submission(page, before, timeout_s=4.0):
                self._log("debug", f"Prompt submitted with the {via} (attempt {attempt}).")
                return

            # The click was accepted by the page but the prompt was not sent
            # (observed intermittently with Quill). Clear and try again.
            self._log("warning", f"Prompt was not sent (attempt {attempt}); retrying.")
            try:
                locator.fill("")
            except Exception:  # noqa: BLE001
                pass
            page.wait_for_timeout(300)

        raise GeminiError("Gemini did not accept the prompt. Please try again.")

    def _click_send(self, page: "Page") -> bool:
        # One JS probe instead of 5 selectors x 3 Playwright round-trips.
        try:
            found = page.evaluate(BUTTON_PROBE_JS, list(SEND_SELECTORS))
            if found:
                page.locator(found[0]).nth(int(found[1])).click(timeout=3000)
                return True
        except Exception:  # noqa: BLE001
            pass
        return False

    # ------------------------------------------------------------------ #
    # Response capture
    # ------------------------------------------------------------------ #
    def _wait_for_response(self, page: "Page", timeout_s: float | None = None) -> str:
        timeout = timeout_s or self.settings.gemini_timeout_s
        deadline = time.time() + timeout
        last_text = ""
        stable = 0
        started = time.time()
        last_error_check = 0.0

        while time.time() < deadline:
            if self._cancel():
                raise GeminiCancelled()
            try:
                text = page.evaluate(RESPONSE_JS) or ""
            except Exception:  # noqa: BLE001
                text = last_text

            if text:
                complete = _complete_json(text)
                if complete:
                    self._log(
                        "debug",
                        f"Complete JSON after {time.time() - started:.0f}s "
                        f"({len(complete)} chars).",
                    )
                    return complete
                stable = stable + 1 if len(text) == len(last_text) else 0
                last_text = text
                elapsed = time.time() - started
                if stable >= 2 and len(text) > 40 and not self._is_generating(page):
                    self._log("debug", f"Response complete after {elapsed:.0f}s ({len(text)} chars).")
                    return text
                if stable >= 4 and len(text) > 40 and elapsed > 8:
                    return text
            elif time.time() - started > 20:
                elapsed = time.time() - started
                if elapsed - last_error_check >= 5:
                    self._raise_if_error(page)
                    last_error_check = elapsed

            if int(time.time() - started) % 15 == 0:
                self._status(f"Gemini is writing… ({int(time.time() - started)}s)")
            try:
                page.wait_for_timeout(900)
            except Exception:  # noqa: BLE001
                break

        if last_text:
            self._log("warning", "Gemini response timed out but partial text was captured.")
            return last_text
        self._raise_if_error(page)
        raise GeminiError(
            "No response appeared from Gemini. Open the browser to inspect the page, then retry."
        )

    def _is_generating(self, page: "Page") -> bool:
        for selector in STOP_SELECTORS:
            try:
                locator = page.locator(selector).first
                if locator.count() and locator.is_visible():
                    return True
            except Exception:  # noqa: BLE001
                continue
        return False

    def _raise_if_error(self, page: "Page") -> None:
        try:
            body = page.inner_text("body", timeout=2000).lower()
        except Exception:  # noqa: BLE001
            return
        for marker in (
            "something went wrong",
            "an error occurred",
            "try again later",
            "حدث خطأ",
            "quota exceeded",
        ):
            if marker in body:
                raise GeminiError(
                    "Gemini reported an error. Open the browser once to check the session, "
                    "then try again."
                )

    def _dump(self, text: str) -> None:
        try:
            paths.LOG_DIR.mkdir(parents=True, exist_ok=True)
            (paths.LOG_DIR / "gemini_last_response.txt").write_text(text, encoding="utf-8")
        except OSError:
            pass
