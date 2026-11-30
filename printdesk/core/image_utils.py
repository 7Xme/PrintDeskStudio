"""Image validation, normalisation, thumbnails and Qt loading helpers."""

from __future__ import annotations

import io
import threading
from collections import OrderedDict
from pathlib import Path

from PIL import Image, ImageOps, ImageStat
from PySide6.QtCore import QRectF, QSize
from PySide6.QtGui import QImage, QImageReader, QPainter

SUPPORTED_FORMATS = {"JPEG", "PNG", "WEBP", "AVIF", "BMP", "GIF", "TIFF"}
MAX_PIXELS = 50_000_000
_BAD_URL_HINTS = ("pixel", "spacer", "blank.gif", "1x1", "transparent.png", "sprite", "favicon")


class ImageRejected(Exception):
    """Raised when a downloaded payload is not a usable picture."""


def looks_like_tracker(url: str) -> bool:
    lowered = url.lower()
    return any(hint in lowered for hint in _BAD_URL_HINTS)


def decode_image(data: bytes, min_px: int = 180) -> Image.Image:
    """Validate raw bytes and return an upright RGB image (or raise)."""
    if not data or len(data) < 1024:
        raise ImageRejected("payload too small")
    try:
        probe = Image.open(io.BytesIO(data))
        if probe.width * probe.height > MAX_PIXELS:
            raise ImageRejected(f"image too large ({probe.width}x{probe.height})")
        probe.load()
    except ImageRejected:
        raise
    except Exception as exc:  # noqa: BLE001 - PIL raises many types
        raise ImageRejected(f"unreadable image ({exc.__class__.__name__})") from exc

    if probe.format and probe.format.upper() not in SUPPORTED_FORMATS:
        raise ImageRejected(f"unsupported format {probe.format}")

    try:
        image = ImageOps.exif_transpose(probe)
    except Exception:  # noqa: BLE001
        image = probe

    if image.width < min_px or image.height < min_px:
        raise ImageRejected(f"too small ({image.width}x{image.height})")

    ratio = image.width / max(1, image.height)
    if ratio > 8 or ratio < 0.125:
        raise ImageRejected("extreme aspect ratio")

    # Flatten transparency onto white so prints never show black boxes.
    if image.mode in ("RGBA", "LA", "P"):
        image = image.convert("RGBA")
        background = Image.new("RGB", image.size, (255, 255, 255))
        background.paste(image, mask=image.split()[-1])
        image = background
    else:
        image = image.convert("RGB")

    # Reject near-flat images (tracking pixels, solid banners).
    try:
        stats = ImageStat.Stat(image.convert("L").resize((32, 32)))
        if stats.stddev and stats.stddev[0] < 1.5:
            raise ImageRejected("flat / blank image")
    except ImageRejected:
        raise
    except Exception:  # noqa: BLE001
        pass

    return image


def save_image(image: Image.Image, full_path: Path, thumb_path: Path, quality: int = 92) -> tuple[int, int]:
    """Write the normalised image plus a gallery thumbnail. Returns (w, h)."""
    full_path.parent.mkdir(parents=True, exist_ok=True)
    thumb_path.parent.mkdir(parents=True, exist_ok=True)
    # Plain baseline JPEG is dramatically faster to encode than
    # optimize/progressive on multi-megapixel photos, with no visible print
    # difference (these files are an intermediate print source, not the web).
    image.save(full_path, "JPEG", quality=quality)

    thumb = image.copy()
    thumb.thumbnail((420, 420), Image.Resampling.LANCZOS)
    thumb.save(thumb_path, "JPEG", quality=86)
    return image.width, image.height


def make_thumbnail_file(source: Path, dest: Path, max_px: int = 420) -> Path | None:
    try:
        with Image.open(source) as image:
            image = ImageOps.exif_transpose(image)
            if image.mode not in ("RGB", "L"):
                image = image.convert("RGB")
            image.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
            dest.parent.mkdir(parents=True, exist_ok=True)
            image.save(dest, "JPEG", quality=86, optimize=True)
            return dest
    except Exception:  # noqa: BLE001
        return None


# --------------------------------------------------------------------------- #
# Qt loading (preview + print)
# --------------------------------------------------------------------------- #
class _ImageCache:
    def __init__(self, capacity: int = 40) -> None:
        self._items: OrderedDict[tuple, QImage] = OrderedDict()
        self._capacity = capacity
        self._lock = threading.Lock()

    def get(self, key: tuple) -> QImage | None:
        with self._lock:
            image = self._items.get(key)
            if image is not None:
                self._items.move_to_end(key)
            return image

    def put(self, key: tuple, image: QImage) -> None:
        with self._lock:
            self._items[key] = image
            self._items.move_to_end(key)
            while len(self._items) > self._capacity:
                self._items.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


_cache = _ImageCache()


def clear_image_cache() -> None:
    _cache.clear()


def _fit_size(size: QSize, box: QSize, cover: bool) -> QSize:
    if size.width() <= 0 or size.height() <= 0:
        return box
    scale_x = box.width() / size.width()
    scale_y = box.height() / size.height()
    scale = max(scale_x, scale_y) if cover else min(scale_x, scale_y)
    scale = max(0.01, min(scale, 6.0))
    return QSize(max(1, int(size.width() * scale)), max(1, int(size.height() * scale)))


def load_for_cell(path: str | Path, box_px: QSize, cover: bool, mono: bool) -> QImage | None:
    """Load an image at (roughly) the resolution needed for a layout cell."""
    path = Path(path)
    try:
        stat = path.stat()
    except OSError:
        return None
    key = (str(path), stat.st_mtime_ns, box_px.width(), box_px.height(), cover, mono)
    cached = _cache.get(key)
    if cached is not None:
        return cached

    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and size.width() > 0:
        reader.setScaledSize(_fit_size(size, box_px, cover))
    image = reader.read()
    if image.isNull():
        # Fall back to a plain QImage read (some CMYK JPEGs need it).
        image = QImage(str(path))
    if image.isNull():
        return None

    if mono:
        gray = image.convertToFormat(QImage.Format.Format_Grayscale8)
        image = gray.convertToFormat(QImage.Format.Format_RGB32)
    elif image.format() not in (QImage.Format.Format_RGB32, QImage.Format.Format_ARGB32_Premultiplied):
        image = image.convertToFormat(QImage.Format.Format_RGB32)

    _cache.put(key, image)
    return image


def draw_in_cell(painter: QPainter, image: QImage, cell: QRectF, cover: bool) -> None:
    """Draw ``image`` inside ``cell`` honouring contain/cover semantics."""
    if image.isNull():
        return
    source = image.size()
    cell_w = max(1.0, cell.width())
    cell_h = max(1.0, cell.height())
    scale_x = cell_w / max(1, source.width())
    scale_y = cell_h / max(1, source.height())
    scale = max(scale_x, scale_y) if cover else min(scale_x, scale_y)
    draw_w = source.width() * scale
    draw_h = source.height() * scale
    x = cell.x() + (cell_w - draw_w) / 2.0
    y = cell.y() + (cell_h - draw_h) / 2.0

    painter.save()
    if cover:
        painter.setClipRect(cell)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.drawImage(QRectF(x, y, draw_w, draw_h), image)
    painter.restore()
