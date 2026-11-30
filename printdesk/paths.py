"""Filesystem locations used by PrintDesk Studio.

Everything writable lives under ``%LOCALAPPDATA%\\PrintDeskStudio`` so the
application works from a read-only install folder (Program Files) as well.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import sys
from pathlib import Path

APP_DIR_NAME = "PrintDeskStudio"
TOPICS_FOLDER_NAME = "PrintDesk_Topics"


# --------------------------------------------------------------------------- #
# Windows known folders
# --------------------------------------------------------------------------- #
class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _known_folder(folder_id: str) -> Path | None:
    """Resolve a KNOWNFOLDERID with SHGetKnownFolderPath (OneDrive aware)."""
    if os.name != "nt":
        return None
    import uuid

    buffer = ctypes.c_wchar_p()
    try:
        guid = _GUID.from_buffer_copy(uuid.UUID(folder_id).bytes_le)
        shell32 = ctypes.windll.shell32
        shell32.SHGetKnownFolderPath.argtypes = [
            ctypes.POINTER(_GUID),
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_wchar_p),
        ]
        shell32.SHGetKnownFolderPath.restype = ctypes.c_long
        result = shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(buffer))
        if result != 0 or not buffer.value:
            return None
        return Path(buffer.value)
    except Exception:
        return None
    finally:
        if buffer:
            try:
                ctypes.windll.ole32.CoTaskMemFree(buffer)
            except Exception:
                pass


def documents_dir() -> Path:
    """The user's real Documents folder (handles OneDrive redirection)."""
    # FOLDERID_Documents
    resolved = _known_folder("{FDD39AD0-238F-46AF-ADB4-6C85480369C7}")
    if resolved and resolved.is_dir():
        return resolved
    fallback = Path.home() / "Documents"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def local_app_data() -> Path:
    root = os.environ.get("LOCALAPPDATA")
    if root:
        return Path(root) / APP_DIR_NAME
    return Path.home() / f".{APP_DIR_NAME.lower()}"


# --------------------------------------------------------------------------- #
# App directories
# --------------------------------------------------------------------------- #
APP_DATA = local_app_data()
CONFIG_FILE = APP_DATA / "settings.json"
LOG_DIR = APP_DATA / "logs"
TEMP_ROOT = APP_DATA / "temp"
CACHE_DIR = APP_DATA / "cache"
THUMB_CACHE = CACHE_DIR / "thumbs"
DEFAULT_TOPICS_DIR = documents_dir() / TOPICS_FOLDER_NAME
DEFAULT_CHROME_PROFILE = APP_DATA / "chrome_profile"


def ensure_dirs() -> None:
    for folder in (APP_DATA, LOG_DIR, TEMP_ROOT, CACHE_DIR, THUMB_CACHE):
        folder.mkdir(parents=True, exist_ok=True)


def new_session_dir(prefix: str = "session") -> Path:
    """Create a unique working folder for one scrape/generate run."""
    import time
    import uuid

    ensure_dirs()
    stamp = time.strftime("%Y%m%d_%H%M%S")
    folder = TEMP_ROOT / f"{prefix}_{stamp}_{uuid.uuid4().hex[:6]}"
    (folder / "full").mkdir(parents=True, exist_ok=True)
    (folder / "thumbs").mkdir(parents=True, exist_ok=True)
    return folder


def is_session_dir(path: Path | str | None) -> bool:
    """True only for a throw-away folder created by :func:`new_session_dir`.

    Guards ``shutil.rmtree`` calls: a search result may come from the local
    library next to the EXE, and that folder must never be deleted.
    """
    if path is None:
        return False
    try:
        candidate = Path(path).resolve()
        candidate.relative_to(TEMP_ROOT.resolve())
        return candidate != TEMP_ROOT.resolve()
    except (OSError, ValueError):
        return False


def prune_temp(max_age_hours: float = 24.0, keep: Path | None = None) -> int:
    """Delete stale session folders. Returns number of folders removed."""
    import time

    if not TEMP_ROOT.is_dir():
        return 0
    cutoff = time.time() - max_age_hours * 3600
    removed = 0
    for entry in TEMP_ROOT.iterdir():
        try:
            if entry == keep or not entry.is_dir():
                continue
            if entry.stat().st_mtime >= cutoff:
                continue
            shutil.rmtree(entry, ignore_errors=True)
            removed += 1
        except OSError:
            continue
    return removed


def clear_temp(keep: Path | None = None) -> None:
    """Remove every temporary session folder (and cached thumbnails)."""
    if TEMP_ROOT.is_dir():
        for entry in TEMP_ROOT.iterdir():
            if entry == keep:
                continue
            shutil.rmtree(entry, ignore_errors=True) if entry.is_dir() else _unlink(entry)
    if THUMB_CACHE.is_dir():
        for entry in THUMB_CACHE.iterdir():
            _unlink(entry)


def _unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def resource_path(relative: str) -> Path:
    """Path to a bundled resource, both in source and PyInstaller builds."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / relative
    return Path(__file__).resolve().parent.parent / relative


def human_size(num_bytes: int) -> str:
    value = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def open_in_explorer(path: Path) -> None:
    """Reveal a file/folder in Windows Explorer."""
    if os.name == "nt":
        if path.is_dir():
            os.startfile(str(path))  # noqa: S606 - intentional shell open
        else:
            import subprocess

            subprocess.Popen(["explorer", "/select,", str(path)])
    else:  # pragma: no cover - development convenience
        import subprocess

        subprocess.Popen(["xdg-open", str(path if path.is_dir() else path.parent)])
