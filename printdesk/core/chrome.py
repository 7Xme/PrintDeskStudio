"""Chrome detection and Playwright persistent-profile sessions."""

from __future__ import annotations

import logging
import os
import subprocess
import time
import winreg
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..config import Settings

log = logging.getLogger("printdesk.chrome")

CREATE_NEW_PROCESS_GROUP = 0x00000200
DETACHED_PROCESS = 0x00000008

_CHROME_PATHS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
)
_EDGE_PATHS = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)

_INIT_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
window.chrome = window.chrome || { runtime: {} };
Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en', 'ar'] });
"""


class BrowserError(RuntimeError):
    """Human-friendly browser startup failure."""


@dataclass
class BrowserAvailability:
    ready: bool
    channel: str          # chrome | msedge | chromium
    path: str
    message: str


def _registry_app_path(exe_name: str) -> str | None:
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            key = winreg.OpenKey(
                root,
                rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}",
            )
            with key:
                value = winreg.QueryValueEx(key, "")[0]
            if value and Path(value).is_file():
                return str(value)
        except OSError:
            continue
    return None


def find_chrome() -> str | None:
    found = _registry_app_path("chrome.exe")
    if found:
        return found
    for pattern in _CHROME_PATHS:
        candidate = Path(os.path.expandvars(pattern))
        if candidate.is_file():
            return str(candidate)
    return None


def find_edge() -> str | None:
    found = _registry_app_path("msedge.exe")
    if found:
        return found
    for pattern in _EDGE_PATHS:
        candidate = Path(os.path.expandvars(pattern))
        if candidate.is_file():
            return str(candidate)
    return None


def playwright_browsers_dir() -> Path:
    override = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if override:
        return Path(override)
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "ms-playwright"


def bundled_chromium_available() -> bool:
    root = playwright_browsers_dir()
    if not root.is_dir():
        return False
    try:
        return any(entry.name.startswith("chromium") for entry in root.iterdir())
    except OSError:
        return False


def detect_browser(settings: Settings) -> BrowserAvailability:
    """Decide which browser Playwright should drive."""
    preference = settings.chrome_channel
    chrome = find_chrome()
    edge = find_edge()

    if preference in ("chrome", "auto") and chrome:
        return BrowserAvailability(True, "chrome", chrome, "Google Chrome detected")
    if preference == "msedge":
        if edge:
            return BrowserAvailability(True, "msedge", edge, "Microsoft Edge detected")
        return BrowserAvailability(False, "msedge", "", "Microsoft Edge is not installed")
    if preference == "chromium":
        if bundled_chromium_available():
            return BrowserAvailability(True, "chromium", "", "Playwright Chromium detected")
        return BrowserAvailability(
            False,
            "chromium",
            "",
            "Playwright Chromium is not installed. Run: playwright install chromium",
        )
    # auto, chrome not found
    if edge:
        return BrowserAvailability(True, "msedge", edge, "Microsoft Edge will be used (Chrome not found)")
    if bundled_chromium_available():
        return BrowserAvailability(True, "chromium", "", "Playwright Chromium will be used")
    return BrowserAvailability(
        False,
        "none",
        "",
        "No Chrome/Edge found. Install Google Chrome, or run: playwright install chromium",
    )


def launch_kwargs(settings: Settings, headless: bool | None = None) -> dict:
    availability = detect_browser(settings)
    if not availability.ready:
        raise BrowserError(availability.message)

    profile = settings.chrome_profile
    profile.mkdir(parents=True, exist_ok=True)

    kwargs: dict = {
        "user_data_dir": str(profile),
        "headless": settings.headless if headless is None else headless,
        "accept_downloads": True,
        "ignore_https_errors": True,
        "args": [
            "--disable-blink-features=AutomationControlled",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=Translate,OptimizationHints",
            "--disable-infobars",
            "--lang=en-US",
        ],
        "locale": "en-US",
    }
    if availability.channel in ("chrome", "msedge"):
        kwargs["channel"] = availability.channel
    if not kwargs["headless"]:
        kwargs["args"].append("--start-maximized")
        kwargs["viewport"] = None
    else:
        kwargs["viewport"] = {"width": 1440, "height": 960}
    return kwargs


def profile_in_use(settings: Settings) -> bool:
    """Cheap heuristic: Chrome leaves a lock file while the profile is open."""
    profile = settings.chrome_profile
    for name in ("SingletonLock", "lockfile"):
        if (profile / name).exists():
            return True
    return False


def open_visible_browser(settings: Settings, urls: list[str] | None = None) -> str:
    """Open a normal Chrome window on the automation profile (setup/login)."""
    availability = detect_browser(settings)
    if not availability.path:
        raise BrowserError(availability.message)
    profile = settings.chrome_profile
    profile.mkdir(parents=True, exist_ok=True)
    args = [
        availability.path,
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--start-maximized",
    ]
    if settings.block_gemini_images:
        args.append("--blink-settings=imagesEnabled=false")
    args.extend(urls or ["https://gemini.google.com/app"])
    try:
        subprocess.Popen(args, close_fds=True, creationflags=CREATE_NEW_PROCESS_GROUP)
    except OSError as exc:
        raise BrowserError(f"Could not start the browser: {exc}") from exc
    log.info("Opened visible browser with profile %s", profile)
    return availability.path


def close_browser_for_profile(settings: Settings, timeout_s: float = 6.0) -> bool:
    """Ask the user's Chrome windows on our profile to close (best effort)."""
    profile = str(settings.chrome_profile).casefold()
    try:
        import psutil  # type: ignore
    except Exception:  # noqa: BLE001
        return False
    killed = False
    for process in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            name = (process.info.get("name") or "").lower()
            if "chrome" not in name and "msedge" not in name:
                continue
            cmdline = " ".join(process.info.get("cmdline") or []).casefold()
            if profile in cmdline:
                process.terminate()
                killed = True
        except Exception:  # noqa: BLE001
            continue
    if killed:
        deadline = time.time() + timeout_s
        while time.time() < deadline and profile_in_use(settings):
            time.sleep(0.2)
    return killed


class BrowserSession:
    """Owns a Playwright instance plus one persistent Chrome context."""

    def __init__(
        self,
        settings: Settings,
        *,
        on_status: Callable[[str], None] | None = None,
        cancel: Callable[[], bool] | None = None,
        block_images: bool = False,
    ) -> None:
        self.settings = settings
        self._on_status = on_status or (lambda _msg: None)
        self._cancel = cancel or (lambda: False)
        self.block_images = block_images
        self._playwright = None
        self.context = None
        self.headless = settings.headless

    # -- lifecycle -------------------------------------------------------- #
    def __enter__(self) -> "BrowserSession":
        from playwright.sync_api import sync_playwright

        availability = detect_browser(self.settings)
        if not availability.ready:
            raise BrowserError(availability.message)

        self._playwright = sync_playwright().start()
        try:
            self._launch(self.headless)
        except Exception:
            self._shutdown_playwright()
            raise
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def _launch(self, headless: bool) -> None:
        kwargs = launch_kwargs(self.settings, headless)
        log.info(
            "Launching %s (headless=%s) with profile %s",
            kwargs.get("channel", "chromium"),
            headless,
            kwargs["user_data_dir"],
        )
        try:
            self.context = self._playwright.chromium.launch_persistent_context(**kwargs)
        except Exception as exc:  # noqa: BLE001
            message = str(exc)
            lowered = message.lower()
            if "processsingleton" in lowered or "user data directory is already in use" in lowered:
                raise BrowserError(
                    "The automation Chrome profile is already open. Close the Chrome window "
                    "that uses this profile (or choose another profile in Settings) and try again."
                ) from exc
            if "executable doesn't exist" in lowered or "executable does not exist" in lowered:
                raise BrowserError(
                    "The automation browser is missing. Install Google Chrome, or run "
                    "'playwright install chromium' and retry."
                ) from exc
            if "target page, context or browser has been closed" in lowered:
                if profile_in_use(self.settings):
                    raise BrowserError(
                        "The automation profile is still open in another Chrome window. "
                        "Close that window (or use Settings → Close the automation Chrome "
                        "window), then retry."
                    ) from exc
                raise BrowserError("The browser closed unexpectedly. Please retry.") from exc
            raise BrowserError(f"Could not start Chrome: {message}") from exc

        self.context.add_init_script(_INIT_SCRIPT)
        self.context.set_default_timeout(30_000)
        self.context.set_default_navigation_timeout(self.settings.nav_timeout_s * 1000)
        if self.block_images:
            self._block_image_requests()
        self.headless = headless

    def _block_image_requests(self) -> None:
        """Abort image requests so pages (e.g. Gemini) load faster."""
        if self.context is None:
            return

        def _handle(route) -> None:  # pragma: no cover - Playwright callback
            try:
                if route.request.resource_type == "image":
                    route.abort()
                else:
                    route.continue_()
            except Exception:  # noqa: BLE001
                pass

        self.context.route("**/*", _handle)
        log.info("Image loading disabled for this browser session")

    def new_page(self):
        if self.context is None:
            raise BrowserError("Browser session is not running")
        pages = self.context.pages
        page = pages[0] if pages else self.context.new_page()
        try:
            page.bring_to_front()
        except Exception:  # noqa: BLE001
            pass
        return page

    def relaunch_visible(self, reason: str):
        """Restart the same profile in a visible window (login/CAPTCHA help)."""
        self._on_status(reason)
        log.info("Switching browser to visible mode: %s", reason)
        self.close_context()
        self._launch(headless=False)
        page = self.new_page()
        return page

    def close_context(self) -> None:
        if self.context is not None:
            try:
                self.context.close()
            except Exception:  # noqa: BLE001
                pass
            self.context = None

    def close(self) -> None:
        self.close_context()
        self._shutdown_playwright()

    def _shutdown_playwright(self) -> None:
        if self._playwright is not None:
            try:
                self._playwright.stop()
            except Exception:  # noqa: BLE001
                pass
            self._playwright = None

    # -- helpers ---------------------------------------------------------- #
    def wait_while(self, seconds: float) -> None:
        """Sleep in small slices so cancellation stays responsive."""
        deadline = time.time() + seconds
        while time.time() < deadline:
            if self._cancel():
                raise BrowserError("Cancelled")
            time.sleep(0.1)
