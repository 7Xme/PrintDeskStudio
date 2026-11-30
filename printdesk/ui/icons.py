"""Vector line icons drawn with QPainter (no external assets needed)."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)

from .. import paths
from .theme import ACCENT, TEXT_MUTED

_SIZE = 24.0


def _line(p: QPainter, x1: float, y1: float, x2: float, y2: float) -> None:
    p.drawLine(QPointF(x1, y1), QPointF(x2, y2))


def _round(p: QPainter, x: float, y: float, w: float, h: float, r: float) -> None:
    p.drawRoundedRect(QRectF(x, y, w, h), r, r)


def _circle(p: QPainter, cx: float, cy: float, r: float) -> None:
    p.drawEllipse(QPointF(cx, cy), r, r)


def _poly(p: QPainter, points: list[tuple[float, float]], close: bool = False) -> None:
    path = QPainterPath()
    path.moveTo(*points[0])
    for x, y in points[1:]:
        path.lineTo(x, y)
    if close:
        path.closeSubpath()
    p.drawPath(path)


# --------------------------------------------------------------------------- #
# Icon drawings (24x24 coordinate space)
# --------------------------------------------------------------------------- #
def _search(p: QPainter) -> None:
    _circle(p, 10.6, 10.6, 6.4)
    _line(p, 15.3, 15.3, 20.4, 20.4)


def _image(p: QPainter) -> None:
    _round(p, 3.2, 4.4, 17.6, 15.2, 2.6)
    _circle(p, 8.4, 9.6, 1.6)
    _poly(p, [(4.4, 17.8), (9.4, 12.8), (12.7, 16.1), (15.4, 13.4), (19.6, 17.8)])


def _doc(p: QPainter) -> None:
    _poly(p, [(7, 3.4), (13.6, 3.4), (18, 7.8), (18, 20.6), (7, 20.6)], close=True)
    _poly(p, [(13.6, 3.4), (13.6, 7.8), (18, 7.8)])
    _line(p, 10, 12, 15, 12)
    _line(p, 10, 15.6, 15, 15.6)


def _printer(p: QPainter) -> None:
    _round(p, 4.4, 9.2, 15.2, 7.2, 1.6)
    _round(p, 7.4, 3.4, 9.2, 5.8, 1.0)
    _round(p, 7.4, 15.6, 9.2, 5.0, 1.0)
    _line(p, 10, 17.6, 14, 17.6)
    p.setBrush(QColor(p.pen().color()))
    _circle(p, 17.1, 11.6, 0.95)
    p.setBrush(Qt.BrushStyle.NoBrush)


def _settings(p: QPainter) -> None:
    for y, knob in ((7.0, 9.0), (12.0, 15.0), (17.0, 7.0)):
        _line(p, 3.2, y, 20.8, y)
        p.setBrush(QColor(p.pen().color()))
        _circle(p, knob, y, 2.1)
        p.setBrush(Qt.BrushStyle.NoBrush)


def _folder(p: QPainter) -> None:
    _poly(
        p,
        [(3.4, 7.2), (9.4, 7.2), (11.5, 9.4), (20.6, 9.4), (20.6, 19.2), (3.4, 19.2)],
        close=True,
    )


def _refresh(p: QPainter) -> None:
    p.drawArc(QRectF(4.4, 4.4, 15.2, 15.2), 40 * 16, 285 * 16)
    path = QPainterPath()
    path.moveTo(19.4, 3.4)
    path.lineTo(20.6, 9.2)
    path.lineTo(14.9, 8.0)
    path.closeSubpath()
    p.setBrush(QColor(p.pen().color()))
    p.drawPath(path)
    p.setBrush(Qt.BrushStyle.NoBrush)


def _check(p: QPainter) -> None:
    _poly(p, [(4.6, 12.6), (9.6, 17.2), (19.4, 6.8)])


def _close(p: QPainter) -> None:
    _line(p, 6.2, 6.2, 17.8, 17.8)
    _line(p, 17.8, 6.2, 6.2, 17.8)


def _trash(p: QPainter) -> None:
    _line(p, 4.2, 7, 19.8, 7)
    _poly(p, [(6.6, 7), (7.6, 20.2), (16.4, 20.2), (17.4, 7)])
    _line(p, 9.6, 7, 10.1, 4.4)
    _line(p, 14.4, 7, 13.9, 4.4)
    _line(p, 10.2, 10.8, 10.4, 16.6)
    _line(p, 13.8, 10.8, 13.6, 16.6)


def _external(p: QPainter) -> None:
    _poly(p, [(12.6, 4.2), (19.8, 4.2), (19.8, 11.4)])
    _line(p, 19.8, 4.2, 11.2, 12.8)
    _poly(p, [(4.2, 8.2), (4.2, 19.8), (15.8, 19.8), (15.8, 13.2)])


def _play(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(8.4, 5.4)
    path.lineTo(19.2, 12.0)
    path.lineTo(8.4, 18.6)
    path.closeSubpath()
    p.setBrush(QColor(p.pen().color()))
    p.drawPath(path)
    p.setBrush(Qt.BrushStyle.NoBrush)


def _sparkle(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(12, 2.8)
    path.cubicTo(13.2, 8.4, 15.6, 10.8, 21.2, 12)
    path.cubicTo(15.6, 13.2, 13.2, 15.6, 12, 21.2)
    path.cubicTo(10.8, 15.6, 8.4, 13.2, 2.8, 12)
    path.cubicTo(8.4, 10.8, 10.8, 8.4, 12, 2.8)
    p.setBrush(QColor(p.pen().color()))
    p.drawPath(path)
    p.setBrush(Qt.BrushStyle.NoBrush)


def _browser(p: QPainter) -> None:
    _circle(p, 12, 12, 8.4)
    _line(p, 3.6, 12, 20.4, 12)
    p.drawEllipse(QRectF(8.2, 3.6, 7.6, 16.8))


def _grid(p: QPainter) -> None:
    _round(p, 3.6, 3.6, 7.2, 7.2, 1.4)
    _round(p, 13.2, 3.6, 7.2, 7.2, 1.4)
    _round(p, 3.6, 13.2, 7.2, 7.2, 1.4)
    _round(p, 13.2, 13.2, 7.2, 7.2, 1.4)


def _alert(p: QPainter) -> None:
    _poly(p, [(12, 3.4), (21.2, 20.2), (2.8, 20.2)], close=True)
    _line(p, 12, 9.4, 12, 14.4)
    p.setBrush(QColor(p.pen().color()))
    _circle(p, 12, 17.2, 0.9)
    p.setBrush(Qt.BrushStyle.NoBrush)


def _eye(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(2.8, 12)
    path.cubicTo(6.4, 6.6, 17.6, 6.6, 21.2, 12)
    path.cubicTo(17.6, 17.4, 6.4, 17.4, 2.8, 12)
    p.drawPath(path)
    _circle(p, 12, 12, 2.9)


def _save(p: QPainter) -> None:
    _poly(
        p,
        [(4.2, 4.2), (16.4, 4.2), (19.8, 7.6), (19.8, 19.8), (4.2, 19.8)],
        close=True,
    )
    _poly(p, [(7.8, 4.2), (7.8, 9.2), (15.2, 9.2), (15.2, 4.2)])
    _round(p, 7.6, 13.2, 8.8, 6.6, 1.0)


def _chevron(p: QPainter) -> None:
    _poly(p, [(7.6, 9.8), (12, 14.2), (16.4, 9.8)])


def _plus(p: QPainter) -> None:
    _line(p, 12, 4.8, 12, 19.2)
    _line(p, 4.8, 12, 19.2, 12)


def _lock(p: QPainter) -> None:
    _round(p, 4.6, 10.4, 14.8, 9.8, 2.0)
    p.drawArc(QRectF(7.8, 4.2, 8.4, 9.6), 0, 180 * 16)
    p.setBrush(QColor(p.pen().color()))
    _circle(p, 12, 15.2, 1.2)
    p.setBrush(Qt.BrushStyle.NoBrush)


_DRAWERS = {
    "search": _search,
    "image": _image,
    "doc": _doc,
    "printer": _printer,
    "settings": _settings,
    "folder": _folder,
    "refresh": _refresh,
    "check": _check,
    "close": _close,
    "trash": _trash,
    "external": _external,
    "play": _play,
    "sparkle": _sparkle,
    "browser": _browser,
    "grid": _grid,
    "alert": _alert,
    "eye": _eye,
    "save": _save,
    "chevron": _chevron,
    "plus": _plus,
    "lock": _lock,
}


@lru_cache(maxsize=256)
def line_icon(name: str, color: str = TEXT_MUTED, size: int = 18, width: float = 1.8) -> QIcon:
    """Return a cached, high-DPI QIcon for one of the line drawings."""
    drawer = _DRAWERS.get(name)
    if drawer is None:
        return QIcon()

    dpr = 2.0
    pixmap = QPixmap(int(size * dpr), int(size * dpr))
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.scale(size / _SIZE, size / _SIZE)
    pen = QPen(QColor(color), width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    drawer(painter)
    painter.end()

    return QIcon(pixmap)


@lru_cache(maxsize=8)
def brand_pixmap(size: int = 34) -> QPixmap:
    """Rounded gradient square with a page/printer mark."""
    dpr = 2.0
    pixmap = QPixmap(int(size * dpr), int(size * dpr))
    pixmap.setDevicePixelRatio(dpr)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.scale(size / 34.0, size / 34.0)

    gradient = QLinearGradient(0, 0, 34, 34)
    gradient.setColorAt(0.0, QColor("#2F6BEA"))
    gradient.setColorAt(1.0, QColor("#123A8F"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(gradient)
    painter.drawRoundedRect(QRectF(0, 0, 34, 34), 10, 10)

    painter.setPen(QPen(QColor("#FFFFFF"), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    # sheet of paper
    painter.drawRoundedRect(QRectF(9.5, 7.0, 12.0, 13.5), 2.0, 2.0)
    painter.drawLine(QPointF(12.5, 11.0), QPointF(18.5, 11.0))
    painter.drawLine(QPointF(12.5, 14.0), QPointF(18.5, 14.0))
    # printer tray
    painter.setBrush(QColor("#FFFFFF"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(QRectF(6.0, 21.0, 22.0, 4.2), 1.6, 1.6)
    painter.end()
    return pixmap


def ensure_check_icon() -> str:
    """Write the white checkmark used by QSS checkboxes. Returns a file path."""
    folder = paths.CACHE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "check.png"
    target_2x = folder / "check@2x.png"
    if target.is_file() and target_2x.is_file():
        return str(target)

    def _render(px: int, path) -> None:
        pixmap = QPixmap(px, px)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.scale(px / 17.0, px / 17.0)
        pen = QPen(QColor("#FFFFFF"), 2.2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline(
            [QPointF(4.4, 9.0), QPointF(7.4, 12.2), QPointF(13.0, 5.6)]
        )
        painter.end()
        pixmap.save(str(path), "PNG")

    try:
        _render(17, target)
        _render(34, target_2x)
    except Exception:  # noqa: BLE001 - theme must never fail
        return ""
    return str(target)


def app_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(brand_pixmap(size))
    return icon


def tab_icon(name: str, active: bool = False) -> QIcon:
    return line_icon(name, ACCENT if active else TEXT_MUTED, 17, 1.7)
