"""Image search scraping through a persistent Chrome profile."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
import urllib.request
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path
from typing import Callable, TYPE_CHECKING
from urllib.parse import quote, urlparse

from ..config import Settings
from .chrome import BrowserError, BrowserSession
from .image_utils import ImageRejected, decode_image, looks_like_tracker, save_image
from .models import ImageItem

if TYPE_CHECKING:  # pragma: no cover
    from playwright.sync_api import Page

log = logging.getLogger("printdesk.search")

IMAGE_EXT_RE = re.compile(r"\.(?:jpe?g|jfif|png|webp|avif|gif|bmp|tiff?)(?:\?|$)", re.IGNORECASE)
_ESCAPES = (("\\u003d", "="), ("\\u0026", "&"), ("\\/", "/"), ("\\u002F", "/"), ("\\u0025", "%"))

_BAD_HOSTS = (
    "gstatic.com/images/branding",
    "www.gstatic.com/favicon",
    "google.com/logos",
    "youtube.com",
    "ytimg.com",
    "doubleclick.net",
    "google-analytics",
    "googletagmanager",
    "schema.org",
    "w3.org",
    "facebook.com/tr",
    "adservice",
)

_THUMB_HOSTS = ("encrypted-tbn", "tse1.mm.bing.net", "tse2.mm.bing.net", "tse3.mm.bing.net")

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


def _fetch_image_bytes(
    candidate: Candidate, timeout_s: float, max_bytes: int, cancel_event: threading.Event
) -> bytes:
    """Fetch one image on a worker thread.

    Playwright's *sync* API is bound to the thread that created it, so the
    downloads use a plain HTTP client instead.  That lets many images be
    fetched at once instead of waiting for each one in turn.
    """
    if cancel_event.is_set():
        return b""
    request = urllib.request.Request(
        candidate.url,
        headers={
            "User-Agent": _USER_AGENT,
            "Referer": candidate.referer or "https://www.google.com/",
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            declared = int(response.headers.get("Content-Length") or 0)
            if declared and declared > max_bytes:
                return b""
            data = response.read(max_bytes + 1)
    except Exception:  # noqa: BLE001 - network/CDN errors are expected
        return b""
    return b"" if len(data) > max_bytes else data


class SearchError(RuntimeError):
    """Fatal search problem with a user-facing message."""


class SearchCancelled(RuntimeError):
    """The user pressed Cancel."""


@dataclass
class Candidate:
    url: str
    width: int = 0
    height: int = 0
    source: str = ""
    referer: str = ""

    @property
    def area(self) -> int:
        return self.width * self.height

    @property
    def is_thumb(self) -> bool:
        lowered = self.url.lower()
        return any(host in lowered for host in _THUMB_HOSTS)


@dataclass
class _Stats:
    candidates: int = 0
    downloaded: int = 0
    rejected: int = 0
    failed: int = 0
    sources: list[str] = field(default_factory=list)


def _clean_url(raw: str) -> str:
    url = (raw or "").strip()
    for source, target in _ESCAPES:
        url = url.replace(source, target)
    url = url.replace("&amp;", "&")
    if url.startswith("//"):
        url = "https:" + url
    return url


def _usable_url(url: str, allow_no_ext: bool = False) -> bool:
    if not url or not url.lower().startswith(("http://", "https://")):
        return False
    lowered = url.lower()
    if not IMAGE_EXT_RE.search(url):
        # Google/Bing CDNs serve images from extension-less URLs
        # (encrypted-tbn*.gstatic.com/images?q=tbn:…, tse*.mm.bing.net/th?id=…).
        thumbish = any(host in lowered for host in _THUMB_HOSTS)
        if not (allow_no_ext or thumbish):
            return False
    if any(bad in lowered for bad in _BAD_HOSTS):
        return False
    if lowered.endswith(".svg"):
        return False
    return not looks_like_tracker(url)


def _host(url: str) -> str:
    try:
        return urlparse(url).netloc.lower()
    except ValueError:
        return ""


class ImageSearchJob:
    """Scrape, validate and download images for one query."""

    def __init__(
        self,
        settings: Settings,
        query: str,
        count: int,
        session_dir: str | Path,
        *,
        on_status: Callable[[str], None] | None = None,
        on_progress: Callable[[int, int, str], None] | None = None,
        on_item: Callable[[ImageItem], None] | None = None,
        on_log: Callable[[str, str], None] | None = None,
        cancel: Callable[[], bool] | None = None,
    ) -> None:
        self.settings = settings
        self.query = query.strip()
        self.count = max(1, min(60, int(count)))
        self.session_dir = Path(session_dir)
        self._status = on_status or (lambda _m: None)
        self._progress = on_progress or (lambda _d, _t, _m: None)
        self._item = on_item or (lambda _i: None)
        self._log = on_log or (lambda _lvl, _m: None)
        self._cancel = cancel or (lambda: False)
        self.stats = _Stats()
        self._seen_urls: set[str] = set()
        self._seen_hashes: set[str] = set()
        self.page = None

    # ------------------------------------------------------------------ #
    # Entry point
    # ------------------------------------------------------------------ #
    def run(self) -> list[ImageItem]:
        if not self.query:
            raise SearchError("Please enter a search term.")

        self._status("Starting browser…")
        try:
            with BrowserSession(
                self.settings, on_status=self._status, cancel=self._cancel
            ) as session:
                self.session = session
                page = session.new_page()
                self.page = page
                candidates: list[Candidate] = []

                engine = self.settings.search_engine
                if engine in ("auto", "google"):
                    self._status("Searching Google Images…")
                    candidates.extend(self._google(page))
                if engine == "bing" or (engine == "auto" and len(candidates) < 3):
                    if engine == "auto" and candidates:
                        self._log("info", "Supplementing Google results with Bing.")
                    self._status("Searching Bing Images…")
                    candidates.extend(self._bing(self.page))

                if not candidates and self.settings.show_browser_on_block:
                    candidates.extend(self._manual_fallback())

                candidates = self._dedupe_candidates(candidates)
                self.stats.candidates = len(candidates)
                if not candidates:
                    raise SearchError(
                        "No usable images were found. Try another search term, or open the "
                        "browser once from Settings to accept the site's consent screen."
                    )

                self._log(
                    "info",
                    f"Found {len(candidates)} candidate images "
                    f"({sum(1 for c in candidates if c.is_thumb)} thumbnails).",
                )
                items = self._download(session, candidates)
        except BrowserError as exc:
            raise SearchError(str(exc)) from exc
        except (SearchCancelled, SearchError):
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("Image search failed")
            raise SearchError(f"Search failed: {exc}") from exc

        if not items:
            raise SearchError(
                "Images were found but none could be downloaded. The sites may be blocking "
                "hot-links; try opening the browser visibly from Settings."
            )
        self._status(f"Done — {len(items)} images ready.")
        return items

    # ------------------------------------------------------------------ #
    # Search engines
    # ------------------------------------------------------------------ #
    def _google(self, page: "Page") -> list[Candidate]:
        url = (
            "https://www.google.com/search?q="
            + quote(self.query)
            + "&tbm=isch&hl="
            + self._search_lang()
            + "&gl="
            + self._search_region()
            + ("&safe=active" if self.settings.safe_search else "")
        )
        try:
            self._goto(page, url)
        except BrowserError:
            raise
        except Exception as exc:  # noqa: BLE001
            self._log("warning", f"Google could not be reached: {exc}")
            return []

        self._handle_consent(page)
        if self._google_blocked(page):
            self._log("warning", "Google requested verification for this automated session.")
            # In automatic mode fall through to Bing instead of making the user
            # solve a challenge; only an explicit Google search waits for it.
            if (
                self.settings.search_engine == "google"
                and self.settings.show_browser_on_block
                and self.settings.headless
            ):
                page = self._google_manual(page, url)
                if page is None:
                    return []
            else:
                return []

        self._scroll(page, rounds=7, count_js="document.querySelectorAll('img').length")
        candidates: list[Candidate] = []
        try:
            html = page.content()
        except Exception:  # noqa: BLE001
            html = ""

        # 1) Original URLs embedded in the results payload: ["https://…",w,h]
        for match in re.finditer(
            r'\["(https?://[^"\\\s]+?)",\s*(\d{2,5}),\s*(\d{2,5})\]', html
        ):
            raw, width, height = match.group(1), int(match.group(2)), int(match.group(3))
            candidate_url = _clean_url(raw)
            if _usable_url(candidate_url, allow_no_ext=True):
                candidates.append(
                    Candidate(candidate_url, width, height, "google", "https://www.google.com/")
                )

        # 2) Any absolute image URL in the page source (covers "ou" / "imgurl").
        for match in re.finditer(r'"(https?://[^"\\\s]+?\.(?:jpe?g|png|webp|gif|bmp))"', html, re.I):
            candidate_url = _clean_url(match.group(1))
            if _usable_url(candidate_url):
                candidates.append(Candidate(candidate_url, 0, 0, "google", "https://www.google.com/"))

        # 3) Visible thumbnails as a last resort.
        try:
            images = page.eval_on_selector_all(
                "img",
                """els => els.map(e => ({
                    src: e.currentSrc || e.src || e.getAttribute('data-src') || '',
                    w: e.naturalWidth || 0,
                    h: e.naturalHeight || 0
                }))""",
            )
        except Exception:  # noqa: BLE001
            images = []
        for entry in images:
            candidate_url = _clean_url(entry.get("src", ""))
            if _usable_url(candidate_url):
                candidates.append(
                    Candidate(
                        candidate_url,
                        int(entry.get("w") or 0),
                        int(entry.get("h") or 0),
                        "google-thumb",
                        "https://www.google.com/",
                    )
                )

        candidates = [c for c in candidates if c.is_thumb or c.width >= self.settings.min_image_px or c.width == 0]
        candidates.sort(key=lambda c: (c.is_thumb, -c.area))
        self._log("info", f"Google: {len(candidates)} candidate URLs.")
        return candidates

    def _bing(self, page: "Page") -> list[Candidate]:
        url = (
            "https://www.bing.com/images/search?q="
            + quote(self.query)
            + "&form=HDRSC2&first=1"
            + ("&adlt=strict" if self.settings.safe_search else "")
        )
        try:
            self._goto(page, url)
        except Exception as exc:  # noqa: BLE001
            self._log("warning", f"Bing could not be reached: {exc}")
            return []

        self._scroll(page, rounds=6, count_js="document.querySelectorAll('a.iusc').length")
        try:
            payloads = page.eval_on_selector_all(
                "a.iusc", "els => els.map(e => e.getAttribute('m'))"
            )
        except Exception:  # noqa: BLE001
            payloads = []

        candidates: list[Candidate] = []
        for payload in payloads:
            if not payload:
                continue
            try:
                data = json.loads(payload)
            except (json.JSONDecodeError, TypeError):
                continue
            original = _clean_url(data.get("murl") or "")
            thumb = _clean_url(data.get("turl") or "")
            if _usable_url(original, allow_no_ext=True):
                candidates.append(
                    Candidate(original, int(data.get("mw") or 0), int(data.get("mh") or 0),
                              "bing", "https://www.bing.com/")
                )
            elif _usable_url(thumb):
                candidates.append(Candidate(thumb, 0, 0, "bing-thumb", "https://www.bing.com/"))

        if not candidates:
            try:
                images = page.eval_on_selector_all(
                    "img.mimg, .imgpt img",
                    "els => els.map(e => e.currentSrc || e.src || '')",
                )
            except Exception:  # noqa: BLE001
                images = []
            for src in images:
                candidate_url = _clean_url(src)
                if _usable_url(candidate_url):
                    candidates.append(
                        Candidate(candidate_url, 0, 0, "bing-thumb", "https://www.bing.com/")
                    )

        candidates.sort(key=lambda c: (c.is_thumb, -c.area))
        self._log("info", f"Bing: {len(candidates)} candidate URLs.")
        return candidates

    # ------------------------------------------------------------------ #
    # Blocking / consent handling
    # ------------------------------------------------------------------ #
    def _google_blocked(self, page: "Page") -> bool:
        try:
            current = page.url.lower()
            if "sorry/index" in current or "/sorry" in current:
                return True
            if "consent.google.com" in current:
                return True
            text = (page.title() or "").lower()
            if "unusual traffic" in text or "before you continue" in text:
                return True
            body = page.inner_text("body", timeout=1500).lower()
            markers = (
                "unusual traffic",
                "automated queries",
                "not a robot",
                "before you continue",
                "التحقق من أنك لست روبوتًا",
            )
            return any(marker in body for marker in markers)
        except Exception:  # noqa: BLE001
            return False

    def _handle_consent(self, page: "Page") -> None:
        selectors = (
            'button:has-text("Accept all")',
            'button:has-text("I agree")',
            'button:has-text("Accept")',
            'button:has-text("قبول الكل")',
            'button:has-text("موافق")',
            'button[aria-label="Accept all"]',
            "#L2AGLb",
        )
        for selector in selectors:
            try:
                locator = page.locator(selector).first
                if locator.is_visible(timeout=900):
                    locator.click(timeout=2500)
                    page.wait_for_timeout(600)
                    return
            except Exception:  # noqa: BLE001
                continue

    def _google_manual(self, page: "Page", url: str) -> "Page | None":
        """Open a visible window and let the user clear the challenge."""
        try:
            page = self.session.relaunch_visible(
                "Google needs a verification step. Please solve it in the Chrome window; "
                "searching will continue automatically."
            )
            self._goto(page, url)
        except Exception as exc:  # noqa: BLE001
            self._log("warning", f"Could not open the visible browser: {exc}")
            return None

        deadline = time.time() + 240
        last_note = 0.0
        while time.time() < deadline:
            if self._cancel():
                raise SearchCancelled()
            if not self._google_blocked(page):
                self._log("info", "Verification cleared — continuing.")
                self._scroll(page, rounds=4)
                self.page = page
                return page
            if time.time() - last_note > 20:
                self._status("Waiting for you to finish the Google check in Chrome…")
                last_note = time.time()
            page.wait_for_timeout(1500)
        self._log("warning", "Timed out waiting for the Google verification step.")
        return None

    # ------------------------------------------------------------------ #
    # Manual fallback (no candidates at all)
    # ------------------------------------------------------------------ #
    def _manual_fallback(self) -> list[Candidate]:
        try:
            page = self.session.relaunch_visible(
                "No results were available. Chrome is open — search and scroll once, "
                "then automation will collect the images."
            )
            self._goto(page, "https://www.bing.com/images/search?q=" + quote(self.query))
            self.page = page
        except Exception as exc:  # noqa: BLE001
            self._log("warning", f"Visible fallback failed: {exc}")
            return []

        deadline = time.time() + 180
        while time.time() < deadline:
            if self._cancel():
                raise SearchCancelled()
            try:
                count = page.eval_on_selector_all("a.iusc", "els => els.length")
            except Exception:  # noqa: BLE001
                count = 0
            if count >= 8:
                self._scroll(page, rounds=3)
                return self._bing(page)
            page.wait_for_timeout(1500)
        return []

    # ------------------------------------------------------------------ #
    # Navigation / scrolling
    # ------------------------------------------------------------------ #
    def _goto(self, page: "Page", url: str) -> None:
        timeout = self.settings.nav_timeout_s * 1000
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=timeout)
        except Exception as exc:  # noqa: BLE001
            message = str(exc)
            if "net::ERR" in message:
                raise SearchError(
                    "The search site could not be reached. Check the internet connection."
                ) from exc
            raise
        try:
            page.wait_for_load_state("domcontentloaded", timeout=8000)
        except Exception:  # noqa: BLE001
            pass

    def _scroll(
        self,
        page: "Page",
        rounds: int = 6,
        count_js: str = "document.querySelectorAll('img').length",
    ) -> None:
        """Scroll until results stop growing (a fixed number of rounds wastes time).

        Google Images now loads its whole grid up front, so extra scrolling only
        adds ~320 ms per round without producing more candidates.
        """
        last_count = -1
        stable = 0
        for _ in range(rounds):
            if self._cancel():
                raise SearchCancelled()
            try:
                page.evaluate(
                    "() => { window.scrollBy(0, Math.max(900, window.innerHeight * 0.9)); }"
                )
                page.mouse.wheel(0, 900)
            except Exception:  # noqa: BLE001
                break
            page.wait_for_timeout(320)
            try:
                count = page.evaluate("() => " + count_js)
            except Exception:  # noqa: BLE001
                break
            if count == last_count:
                stable += 1
                if stable >= 2 and count >= 20:
                    break
            else:
                stable = 0
            last_count = count

    def _search_lang(self) -> str:
        if re.search(r"[\u0600-\u06FF]", self.query):
            return "ar"
        if re.search(r"[éèêàçùôîïœ]", self.query, re.I):
            return "fr"
        return "en"

    def _search_region(self) -> str:
        return "MA" if self._search_lang() == "ar" else "US"

    # ------------------------------------------------------------------ #
    # Download pipeline
    # ------------------------------------------------------------------ #
    def _dedupe_candidates(self, candidates: list[Candidate]) -> list[Candidate]:
        result: list[Candidate] = []
        seen: set[str] = set()
        for candidate in candidates:
            key = candidate.url.split("#")[0]
            if key in seen:
                continue
            seen.add(key)
            result.append(candidate)
        # Originals first, then thumbnails, each by resolution.
        result.sort(key=lambda c: (c.is_thumb, -c.area))
        limit = max(self.count * 6, 40)
        return result[:limit]

    def _download(self, session: BrowserSession, candidates: list[Candidate]) -> list[ImageItem]:
        """Fetch many images in parallel; decode/save/emit in this thread.

        Only the network requests are parallel.  Decoding, JPEG writing and the
        Qt signals all stay on the worker thread, so items keep their original
        order and indexing while the slow part (downloading) is speeded up.
        """
        items: list[ImageItem] = []
        max_bytes = self.settings.max_image_mb * 1024 * 1024
        timeout_s = max(2, float(self.settings.image_timeout_s))
        attempts = candidates[: min(len(candidates), max(self.count * 4, 30))]
        target = min(self.count, len(attempts))
        self._progress(0, target, f"Downloading 0 / {target}")

        cancel_event = threading.Event()
        workers = max(4, min(12, (os.cpu_count() or 4) * 2))
        in_flight_limit = workers * 2
        pending: set = set()
        future_map: dict = {}
        queue = iter(attempts)

        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="imgdl") as executor:
            def refill() -> None:
                for candidate in islice(queue, max(0, in_flight_limit - len(pending))):
                    future = executor.submit(
                        _fetch_image_bytes, candidate, timeout_s, max_bytes, cancel_event
                    )
                    pending.add(future)
                    future_map[future] = candidate

            try:
                refill()
                while pending:
                    if self._cancel():
                        cancel_event.set()
                        raise SearchCancelled()
                    if len(items) >= self.count:
                        cancel_event.set()
                        break
                    done, pending = wait(pending, return_when=FIRST_COMPLETED)
                    for future in done:
                        candidate = future_map.pop(future, None)
                        if candidate is None or len(items) >= self.count:
                            continue
                        self._status(f"Downloading image {len(items) + 1} / {target}…")
                        try:
                            data = future.result()
                        except Exception:  # noqa: BLE001
                            data = b""
                        if not data:
                            # Some CDNs only serve images to the browser session.
                            # Fall back to Playwright's request API on this thread.
                            try:
                                response = session.context.request.get(
                                    candidate.url,
                                    # Sequential fallback: keep it short so a dead
                                    # CDN cannot stall the whole search.
                                    timeout=int(min(timeout_s, 5) * 1000),
                                    headers={
                                        "Referer": candidate.referer or "https://www.google.com/",
                                        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
                                    },
                                    fail_on_status_code=False,
                                )
                                if response.ok:
                                    body = response.body()
                                    if 0 < len(body) <= max_bytes:
                                        data = body
                            except Exception:  # noqa: BLE001
                                data = b""
                        if not data:
                            self.stats.failed += 1
                            continue

                        digest = hashlib.md5(data).hexdigest()
                        if digest in self._seen_hashes:
                            continue
                        try:
                            image = decode_image(data, self.settings.min_image_px)
                        except ImageRejected as exc:
                            self.stats.rejected += 1
                            log.debug("Rejected %s: %s", candidate.url, exc)
                            continue
                        self._seen_hashes.add(digest)

                        index = len(items) + 1
                        full_path = self.session_dir / "full" / f"img_{index:03d}.jpg"
                        thumb_path = self.session_dir / "thumbs" / f"img_{index:03d}.jpg"
                        width, height = save_image(image, full_path, thumb_path)
                        items.append(
                            ImageItem(
                                index=index,
                                url=candidate.url,
                                path=str(full_path),
                                thumb=str(thumb_path),
                                width=width,
                                height=height,
                                source=candidate.source,
                                size_bytes=len(data),
                            )
                        )
                        self.stats.downloaded += 1
                        self._item(items[-1])
                        self._progress(
                            len(items), target, f"Downloading {len(items)} / {target}"
                        )
                    refill()
            finally:
                cancel_event.set()
                for future in list(pending):
                    future.cancel()

        self._log(
            "info",
            f"Download summary: {len(items)} kept, {self.stats.rejected} rejected, "
            f"{self.stats.failed} network errors.",
        )
        return items
