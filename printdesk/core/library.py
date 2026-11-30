"""Local, portable library of saved images and topics.

Everything lives next to the application (``<exe>\\images`` and
``<exe>\\topics``) so a later search with a similar phrase can reuse the
folder instead of contacting Google/Bing or Gemini again.

* ``images/<phrase>/full``  – the selected images (JPEG)
* ``images/<phrase>/thumbs`` – gallery thumbnails
* ``images/<phrase>/library.json`` – query marker + content hashes
* ``topics/<phrase>/<title>.docx`` – the generated Word document
* ``topics/<phrase>/topic.json`` – the structured topic (instant preview)

Folder names are matched with a tolerant Arabic/Latin normaliser, so
"النظافة الشخصية", "النظافه الشخصيه" and "النظافة" all find the same folder.
If the EXE folder is read-only (Program Files), the library falls back to
``%LOCALAPPDATA%\\PrintDeskStudio``.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sys
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterable

from .models import ImageItem, Section, TopicDoc

IMAGES_FOLDER = "images"
TOPICS_FOLDER = "topics"
QUERY_MARKER = "query.txt"
MANIFEST = "library.json"
TOPIC_META = "topic.json"

IMAGE_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".jfif",
    ".png",
    ".webp",
    ".avif",
    ".bmp",
    ".gif",
    ".tif",
    ".tiff",
}

# A phrase must score at least this much to reuse an existing folder.
MATCH_THRESHOLD = 0.70

_INVALID_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")

_resolved: dict[str, Path] = {}


# --------------------------------------------------------------------------- #
# Locations
# --------------------------------------------------------------------------- #
def app_dir() -> Path:
    """The folder that holds the EXE (or the project root when run from source)."""
    override = os.environ.get("PRINTDESK_LIBRARY_DIR")
    if override:
        return Path(override).expanduser()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def _is_writable(folder: Path) -> bool:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".printdesk_write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def library_root() -> Path:
    """Base folder for the library (EXE folder, or app data if read-only)."""
    cached = _resolved.get("root")
    if cached is not None:
        return cached
    primary = app_dir()
    if _is_writable(primary):
        root = primary
    else:
        from .. import paths

        root = paths.APP_DATA
        root.mkdir(parents=True, exist_ok=True)
    _resolved["root"] = root
    return root


def _kind_root(name: str) -> Path:
    cached = _resolved.get(name)
    if cached is not None:
        return cached
    root = library_root() / name
    if not _is_writable(root):
        from .. import paths

        root = paths.APP_DATA / name
        root.mkdir(parents=True, exist_ok=True)
    _resolved[name] = root
    return root


def images_root() -> Path:
    return _kind_root(IMAGES_FOLDER)


def topics_root() -> Path:
    return _kind_root(TOPICS_FOLDER)


# --------------------------------------------------------------------------- #
# Phrase normalisation / fuzzy matching
# --------------------------------------------------------------------------- #
def normalize_name(text: str) -> str:
    """Lowercase, strip Arabic diacritics and unify letter variants."""
    value = unicodedata.normalize("NFKC", text or "").casefold()
    value = _DIACRITICS.sub("", value)
    value = value.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    value = value.replace("ى", "ي").replace("ة", "ه")
    value = value.replace("ؤ", "و").replace("ئ", "ي")
    value = re.sub(r"[^\w]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _token_coverage(source: list[str], target: list[str]) -> float:
    if not source or not target:
        return 0.0
    total = 0.0
    for token in source:
        best = 0.0
        for other in target:
            if token == other:
                best = 1.0
                break
            ratio = SequenceMatcher(None, token, other).ratio()
            if ratio > best:
                best = ratio
        if best >= 0.84:
            total += 1.0
        elif best >= 0.65:
            total += best * 0.5
    return total / len(source)


def similarity(left: str, right: str) -> float:
    """0..1 score between two search phrases (Arabic/Latin tolerant)."""
    a = normalize_name(left)
    b = normalize_name(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if len(a) >= 3 and len(b) >= 3 and (a in b or b in a):
        return 0.93
    tokens_a = a.split()
    tokens_b = b.split()
    token_score = (
        _token_coverage(tokens_a, tokens_b) + _token_coverage(tokens_b, tokens_a)
    ) / 2.0
    sequence_score = SequenceMatcher(None, a, b).ratio() * 0.70
    return max(token_score, sequence_score)


def _folder_phrases(folder: Path) -> list[str]:
    names = [folder.name]
    marker = folder / QUERY_MARKER
    if marker.is_file():
        try:
            text = marker.read_text(encoding="utf-8").strip()
            if text:
                names.append(text)
        except OSError:
            pass
    return names


def _folder_score(folder: Path, query: str) -> float:
    return max((similarity(query, name) for name in _folder_phrases(folder)), default=0.0)


def _ranked_folders(root: Path, query: str) -> list[Path]:
    if not root.is_dir():
        return []
    ranked: list[tuple[float, Path]] = []
    try:
        entries = list(root.iterdir())
    except OSError:
        return []
    for entry in entries:
        try:
            if not entry.is_dir():
                continue
        except OSError:
            continue
        score = _folder_score(entry, query)
        if score >= MATCH_THRESHOLD:
            ranked.append((score, entry))
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    return [folder for _score, folder in ranked]


def safe_folder_name(text: str, fallback: str = "untitled", max_length: int = 80) -> str:
    cleaned = _INVALID_NAME.sub(" ", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if not cleaned:
        cleaned = fallback
    return cleaned[:max_length].rstrip(" .") or fallback


def _write_marker(folder: Path, query: str) -> None:
    try:
        marker = folder / QUERY_MARKER
        if marker.is_file():
            try:
                if marker.read_text(encoding="utf-8").strip():
                    return
            except OSError:
                pass
        marker.write_text(query.strip(), encoding="utf-8")
    except OSError:
        pass


def _ensure_folder(root: Path, query: str) -> Path:
    """Create/reuse ``<root>/<phrase>`` without duplicating similar folders."""
    name = safe_folder_name(query)
    target = root / name
    if target.is_dir():
        if _folder_score(target, query) >= MATCH_THRESHOLD:
            _write_marker(target, query)
            return target
        # Same filename but an unrelated phrase: never merge the two.
        for counter in range(2, 1000):
            candidate = root / f"{name} ({counter})"
            if not candidate.exists():
                candidate.mkdir(parents=True, exist_ok=True)
                _write_marker(candidate, query)
                return candidate
        candidate = root / f"{name} ({dt.datetime.now():%Y%m%d_%H%M%S})"
        candidate.mkdir(parents=True, exist_ok=True)
        _write_marker(candidate, query)
        return candidate

    # The exact name does not exist yet: reuse a similar phrase's folder.
    similar = _ranked_folders(root, query)
    if similar:
        _write_marker(similar[0], query)
        return similar[0]

    target.mkdir(parents=True, exist_ok=True)
    _write_marker(target, query)
    return target


# --------------------------------------------------------------------------- #
# Images
# --------------------------------------------------------------------------- #
def _image_files(folder: Path) -> list[Path]:
    full = folder / "full"
    base = full if full.is_dir() else folder
    try:
        files = [
            entry
            for entry in base.iterdir()
            if entry.is_file() and entry.suffix.lower() in IMAGE_EXTENSIONS
        ]
    except OSError:
        return []
    return sorted(files, key=lambda path: path.name.casefold())


def find_images_folder(query: str) -> Path | None:
    for folder in _ranked_folders(images_root(), query):
        if _image_files(folder):
            return folder
    return None


def _load_manifest(folder: Path) -> dict:
    try:
        data = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    if not isinstance(data.get("images"), dict):
        data["images"] = {}
    return data


def _write_manifest(folder: Path, data: dict) -> None:
    try:
        (folder / MANIFEST).write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError:
        pass


def _file_md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
        return True
    except (OSError, ValueError):
        return False


def _next_image_index(full_dir: Path) -> int:
    highest = 0
    try:
        for entry in full_dir.iterdir():
            match = re.fullmatch(r"img_(\d+)", entry.stem, re.IGNORECASE)
            if match:
                highest = max(highest, int(match.group(1)))
    except OSError:
        pass
    return highest + 1


def save_images(query: str, items: Iterable[ImageItem]) -> tuple[Path, int]:
    """Copy selected images into ``images/<query>/`` and return (folder, added)."""
    folder = _ensure_folder(images_root(), query)
    full_dir = folder / "full"
    thumb_dir = folder / "thumbs"
    full_dir.mkdir(parents=True, exist_ok=True)
    thumb_dir.mkdir(parents=True, exist_ok=True)

    manifest = _load_manifest(folder)
    known: dict = manifest["images"]
    next_index = _next_image_index(full_dir)
    added = 0

    for item in items:
        source = Path(item.path)
        if not source.is_file() or _inside(source, folder):
            continue
        try:
            digest = _file_md5(source)
        except OSError:
            continue
        if digest in known and (full_dir / str(known[digest])).is_file():
            continue

        suffix = source.suffix.lower()
        if suffix not in IMAGE_EXTENSIONS:
            suffix = ".jpg"
        name = f"img_{next_index:03d}{suffix}"
        next_index += 1
        destination = full_dir / name
        try:
            shutil.copy2(source, destination)
        except OSError:
            continue

        thumb_source = Path(item.thumb) if item.thumb else None
        thumb_destination = thumb_dir / name
        if thumb_source is not None and thumb_source.is_file() and not _inside(thumb_source, folder):
            try:
                shutil.copy2(thumb_source, thumb_destination)
            except OSError:
                pass
        if not thumb_destination.is_file():
            try:
                from .image_utils import make_thumbnail_file

                make_thumbnail_file(destination, thumb_destination)
            except Exception:  # noqa: BLE001 - thumbnails are optional
                pass

        known[digest] = name
        added += 1

    manifest["query"] = query
    manifest["updated"] = dt.datetime.now().isoformat(timespec="seconds")
    _write_manifest(folder, manifest)
    _write_marker(folder, query)
    return folder, added


def _image_size(path: Path) -> tuple[int, int]:
    try:
        from PIL import Image

        with Image.open(path) as image:
            return int(image.width), int(image.height)
    except Exception:  # noqa: BLE001 - corrupt files are skipped
        return 0, 0


def load_images(query: str) -> list[ImageItem]:
    """Return the images stored for a similar phrase (empty when none)."""
    folder = find_images_folder(query)
    if folder is None:
        return []
    thumb_dir = folder / "thumbs"
    thumb_dir.mkdir(parents=True, exist_ok=True)

    items: list[ImageItem] = []
    for path in _image_files(folder):
        width, height = _image_size(path)
        if width <= 0 or height <= 0:
            continue
        thumb = thumb_dir / path.name
        if not thumb.is_file():
            try:
                from .image_utils import make_thumbnail_file

                make_thumbnail_file(path, thumb)
            except Exception:  # noqa: BLE001
                pass
        if not thumb.is_file():
            thumb = path
        try:
            size_bytes = path.stat().st_size
        except OSError:
            size_bytes = 0
        items.append(
            ImageItem(
                index=len(items) + 1,
                url="",
                path=str(path),
                thumb=str(thumb),
                width=width,
                height=height,
                source="library",
                size_bytes=size_bytes,
            )
        )
    return items


# --------------------------------------------------------------------------- #
# Topics
# --------------------------------------------------------------------------- #
def topic_folder(query: str) -> Path:
    return _ensure_folder(topics_root(), query)


def save_topic(query: str, document: TopicDoc, docx_path: str | Path) -> Path:
    """Copy a generated .docx into ``topics/<query>/`` and store its JSON."""
    folder = topic_folder(query)
    source = Path(docx_path)
    # Name the library copy after the entered phrase (the folder is too).
    stem = safe_folder_name(query)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    destination = folder / f"{stem}_{stamp}.docx"
    counter = 2
    while destination.exists():
        destination = folder / f"{stem}_{stamp} ({counter}).docx"
        counter += 1
    try:
        shutil.copy2(source, destination)
    except OSError:
        destination = source

    payload = document.to_dict()
    payload["query"] = query
    payload["docx"] = destination.name
    payload["saved"] = dt.datetime.now().isoformat(timespec="seconds")
    try:
        (folder / TOPIC_META).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError:
        pass
    _write_marker(folder, query)
    return destination


def _topic_from_dict(data: dict) -> TopicDoc | None:
    try:
        sections: list[Section] = []
        for raw in data.get("sections") or []:
            if not isinstance(raw, dict):
                continue
            paragraphs = [str(text) for text in (raw.get("paragraphs") or []) if str(text).strip()]
            bullets = [
                str(text) for text in (raw.get("bullet_points") or []) if str(text).strip()
            ]
            heading = str(raw.get("heading") or "").strip()
            if heading or paragraphs or bullets:
                sections.append(
                    Section(heading=heading, paragraphs=paragraphs, bullet_points=bullets)
                )
        title = str(data.get("title") or "").strip()
        if not title and not sections:
            return None
        language = str(data.get("language") or "ar").lower()
        if language not in ("ar", "fr", "en"):
            language = "ar"
        return TopicDoc(
            title=title or ("بدون عنوان" if language == "ar" else "Untitled"),
            language=language,
            introduction=str(data.get("introduction") or ""),
            sections=sections,
            conclusion=str(data.get("conclusion") or ""),
            raw_text=json.dumps(data, ensure_ascii=False),
        )
    except (TypeError, ValueError):
        return None


def _topic_from_docx(path: Path) -> TopicDoc | None:
    """Last-resort reader when ``topic.json`` is missing."""
    try:
        from docx import Document

        paragraphs = [p.text.strip() for p in Document(str(path)).paragraphs if p.text.strip()]
    except Exception:  # noqa: BLE001
        return None
    if not paragraphs:
        return None
    title = paragraphs[0]
    body = "\n\n".join(paragraphs[1:])
    language = "ar" if re.search(r"[\u0600-\u06FF]", title + body) else "en"
    return TopicDoc(
        title=title,
        language=language,
        introduction=body,
        sections=[],
        conclusion="",
        raw_text="\n".join(paragraphs),
    )


def load_topic(query: str, paper: str = "A4") -> tuple[TopicDoc, Path] | None:
    """Return ``(document, docx_path)`` for a similar phrase, or ``None``."""
    for folder in _ranked_folders(topics_root(), query):
        document: TopicDoc | None = None
        docx_path: Path | None = None

        meta = folder / TOPIC_META
        if meta.is_file():
            try:
                data = json.loads(meta.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = None
            if isinstance(data, dict):
                document = _topic_from_dict(data)
                name = data.get("docx")
                if isinstance(name, str) and name:
                    candidate = folder / name
                    if candidate.is_file():
                        docx_path = candidate

        if docx_path is None:
            try:
                candidates = sorted(
                    folder.glob("*.docx"),
                    key=lambda path: path.stat().st_mtime,
                    reverse=True,
                )
            except OSError:
                candidates = []
            if candidates:
                docx_path = candidates[0]

        if document is None and docx_path is not None:
            document = _topic_from_docx(docx_path)
        if document is None:
            continue

        if docx_path is None or not docx_path.is_file():
            try:
                from .docx_builder import build_topic_docx

                docx_path = build_topic_docx(document, folder, paper=paper)
            except Exception:  # noqa: BLE001 - preview can still work
                continue
        return document, docx_path
    return None


def clear_cached_roots() -> None:
    """Testing helper: forget resolved locations (e.g. after changing the env)."""
    _resolved.clear()
