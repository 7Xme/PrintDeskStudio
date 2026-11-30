"""Reusable UI building blocks."""

from __future__ import annotations

import html
from collections import OrderedDict
from pathlib import Path
from typing import Iterable

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..i18n import t, translator
from ..core.models import ImageItem
from .icons import line_icon
from .theme import (
    ACCENT,
    ACCENT_SOFT,
    DANGER,
    SURFACE,
    SURFACE_SUNK,
    TEXT,
    TEXT_FAINT,
    TEXT_MUTED,
    WARN,
)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def repolish(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def hline() -> QFrame:
    line = QFrame()
    line.setObjectName("HeaderRule")
    line.setFixedHeight(1)
    line.setFrameShape(QFrame.Shape.NoFrame)
    return line


def icon_label(name: str, color: str = TEXT_MUTED, size: int = 18) -> QLabel:
    label = QLabel()
    label.setFixedSize(size, size)
    label.setPixmap(line_icon(name, color, size).pixmap(size, size))
    return label


class FlowLayout(QLayout):
    """Wrapping grid layout that mirrors itself in RTL mode."""

    def __init__(
        self,
        parent: QWidget | None = None,
        margin: int = 0,
        h_spacing: int = 12,
        v_spacing: int = 12,
    ) -> None:
        super().__init__(parent)
        self._items: list = []
        self._h_spacing = h_spacing
        self._v_spacing = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):  # noqa: N802
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int):  # noqa: N802
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(margins.left() + margins.right(), margins.top() + margins.bottom())
        return size

    def clear(self) -> None:
        while self._items:
            item = self._items.pop()
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        margins = self.contentsMargins()
        effective = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        x = effective.x()
        y = effective.y()
        line_height = 0
        parent = self.parentWidget()
        rtl = parent is not None and parent.layoutDirection() == Qt.LayoutDirection.RightToLeft

        for item in self._items:
            widget = item.widget()
            if widget is not None and widget.isHidden():
                continue
            hint = item.sizeHint()
            next_x = x + hint.width() + self._h_spacing
            if next_x - self._h_spacing > effective.right() + 1 and line_height > 0:
                x = effective.x()
                y = y + line_height + self._v_spacing
                next_x = x + hint.width() + self._h_spacing
                line_height = 0
            if not test_only:
                if rtl:
                    mirrored_x = effective.x() + effective.width() - (x - effective.x()) - hint.width()
                    item.setGeometry(QRect(QPoint(mirrored_x, y), hint))
                else:
                    item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_height = max(line_height, hint.height())

        return y + line_height - rect.y() + margins.bottom()


class ThumbCache:
    """Small LRU cache of scaled gallery pixmaps."""

    _cache: "OrderedDict[tuple, QPixmap]" = OrderedDict()
    _limit = 240

    @classmethod
    def get(cls, path: str, size: QSize, dpr: float) -> QPixmap:
        try:
            stamp = Path(path).stat().st_mtime_ns
        except OSError:
            stamp = 0
        key = (path, stamp, size.width(), size.height(), dpr)
        cached = cls._cache.get(key)
        if cached is not None:
            cls._cache.move_to_end(key)
            return cached

        canvas = QPixmap(int(size.width() * dpr), int(size.height() * dpr))
        canvas.setDevicePixelRatio(dpr)
        canvas.fill(QColor(SURFACE_SUNK))

        source = QPixmap(path)
        if not source.isNull():
            scaled = source.scaled(
                int(size.width() * dpr),
                int(size.height() * dpr),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            painter = QPainter(canvas)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawPixmap(
                (canvas.width() - scaled.width()) // 2,
                (canvas.height() - scaled.height()) // 2,
                scaled,
            )
            painter.end()
        else:
            painter = QPainter(canvas)
            painter.setPen(QColor(TEXT_FAINT))
            painter.drawText(canvas.rect(), Qt.AlignmentFlag.AlignCenter, "?")
            painter.end()

        cls._cache[key] = canvas
        cls._cache.move_to_end(key)
        while len(cls._cache) > cls._limit:
            cls._cache.popitem(last=False)
        return canvas

    @classmethod
    def clear(cls) -> None:
        cls._cache.clear()


# --------------------------------------------------------------------------- #
# Section card with a labelled body
# --------------------------------------------------------------------------- #
class SectionCard(QFrame):
    def __init__(
        self,
        title_en: str,
        title_ar: str,
        icon: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._title_pair = (title_en, title_ar)
        self._fields: list[tuple[QLabel, tuple[str, str]]] = []
        self._hints: list[tuple[QLabel, tuple[str, str]]] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 14)
        outer.setSpacing(9)

        header = QHBoxLayout()
        header.setSpacing(8)
        self._icon_name = icon
        if icon:
            self._icon_label = icon_label(icon, ACCENT, 17)
            header.addWidget(self._icon_label)
        self.title_label = QLabel()
        self.title_label.setObjectName("SectionTitle")
        header.addWidget(self.title_label)
        header.addStretch(1)
        outer.addLayout(header)

        self.body = QVBoxLayout()
        self.body.setSpacing(8)
        outer.addLayout(self.body)

        self.retranslate()
        translator().changed.connect(self.retranslate)

    def retranslate(self) -> None:
        self.title_label.setText(t(*self._title_pair))
        for label, pair in self._fields:
            label.setText(t(*pair))
        for label, pair in self._hints:
            label.setText(t(*pair))

    # -- field helpers ---------------------------------------------------- #
    def add_field(
        self,
        label_en: str,
        label_ar: str,
        widget: QWidget,
        hint_en: str = "",
        hint_ar: str = "",
    ) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        label = QLabel()
        label.setObjectName("Hint")
        label.setContentsMargins(1, 0, 1, 0)
        self._fields.append((label, (label_en, label_ar)))
        label.setText(t(label_en, label_ar))
        layout.addWidget(label)
        layout.addWidget(widget)
        if hint_en or hint_ar:
            hint = QLabel()
            hint.setObjectName("Faint")
            hint.setWordWrap(True)
            self._hints.append((hint, (hint_en, hint_ar)))
            hint.setText(t(hint_en, hint_ar))
            layout.addWidget(hint)
        self.body.addWidget(container)
        return container

    def add_row(self, *widgets: QWidget, spacing: int = 8) -> QWidget:
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(spacing)
        for widget in widgets:
            layout.addWidget(widget, 1)
        self.body.addWidget(container)
        return container

    def add_widget(self, widget: QWidget) -> None:
        self.body.addWidget(widget)

    def add_layout(self, layout) -> None:
        self.body.addLayout(layout)


# --------------------------------------------------------------------------- #
# Segmented control
# --------------------------------------------------------------------------- #
class SegmentedControl(QFrame):
    changed = Signal(str)

    def __init__(
        self,
        options: Iterable[tuple[str, str, str]],
        value: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SegmentHost")
        self._pairs: dict[str, tuple[str, str]] = {}
        self._buttons: dict[str, QPushButton] = {}

        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)
        group = QButtonGroup(self)
        group.setExclusive(True)

        for key, en, ar in options:
            self._pairs[key] = (en, ar)
            button = QPushButton()
            button.setCheckable(True)
            button.setProperty("segment", "true")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            button.clicked.connect(lambda _checked=False, k=key: self._on_click(k))
            group.addButton(button)
            layout.addWidget(button, 1)
            self._buttons[key] = button

        first = value if value in self._buttons else next(iter(self._buttons), "")
        if first:
            self._buttons[first].setChecked(True)
        self._value = first
        self.retranslate()
        translator().changed.connect(self.retranslate)

    def _on_click(self, key: str) -> None:
        if key != self._value:
            self._value = key
            self.changed.emit(key)

    def value(self) -> str:
        return self._value

    def set_value(self, key: str) -> None:
        if key in self._buttons and key != self._value:
            self._value = key
            self._buttons[key].setChecked(True)
            self.changed.emit(key)

    def set_silent(self, key: str) -> None:
        if key in self._buttons:
            self._value = key
            self._buttons[key].setChecked(True)

    def retranslate(self) -> None:
        for key, button in self._buttons.items():
            button.setText(t(*self._pairs[key]))


# --------------------------------------------------------------------------- #
# Image card
# --------------------------------------------------------------------------- #
class ImageCard(QFrame):
    toggled = Signal(int, bool)
    activated = Signal(int)
    context_requested = Signal(int, QPoint)

    CARD_W = 176
    CARD_H = 198
    THUMB_W = 162
    THUMB_H = 138

    def __init__(self, item: ImageItem, selected: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.item = item
        self._selected = selected
        self.setObjectName("ImageCard")
        self.setFixedSize(self.CARD_W, self.CARD_H)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(
            lambda pos: self.context_requested.emit(self.item.index, self.mapToGlobal(pos))
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(5)

        self.thumb = QLabel()
        self.thumb.setFixedSize(self.THUMB_W, self.THUMB_H)
        self.thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.thumb.setStyleSheet("background: transparent;")
        self._load_thumb()
        layout.addWidget(self.thumb)

        footer = QHBoxLayout()
        footer.setContentsMargins(2, 0, 2, 0)
        footer.setSpacing(4)
        self.meta = QLabel()
        self.meta.setObjectName("Faint")
        self.meta.setText(
            f"{self.item.index:02d} · {self.item.width}×{self.item.height}"
        )
        self.meta.setToolTip(
            t("Resolution", "الدقة")
            + f": {self.item.width}×{self.item.height}\n"
            + t("Source", "المصدر")
            + f": {self.item.url}"
        )
        footer.addWidget(self.meta, 1)

        self.checkbox = QCheckBox()
        self.checkbox.setCursor(Qt.CursorShape.PointingHandCursor)
        self.checkbox.setChecked(selected)
        self.checkbox.setToolTip(t("Select image", "تحديد الصورة"))
        self.checkbox.toggled.connect(self._on_checkbox)
        footer.addWidget(self.checkbox, 0, Qt.AlignmentFlag.AlignRight)
        layout.addLayout(footer)

        self._apply_selected()
        translator().changed.connect(self._retranslate)

    # -- state ------------------------------------------------------------ #
    def _load_thumb(self) -> None:
        dpr = self.devicePixelRatioF() or 1.0
        pixmap = ThumbCache.get(
            self.item.thumb, QSize(self.THUMB_W, self.THUMB_H), dpr
        )
        self.thumb.setPixmap(pixmap)

    def _retranslate(self) -> None:
        self.checkbox.setToolTip(t("Select image", "تحديد الصورة"))
        self.meta.setToolTip(
            t("Resolution", "الدقة")
            + f": {self.item.width}×{self.item.height}\n"
            + t("Source", "المصدر")
            + f": {self.item.url}"
        )

    def _on_checkbox(self, checked: bool) -> None:
        if checked != self._selected:
            self._selected = checked
            self._apply_selected()
            self.toggled.emit(self.item.index, checked)

    def is_selected(self) -> bool:
        return self._selected

    def set_selected(self, selected: bool, emit: bool = False) -> None:
        if selected == self._selected:
            return
        self._selected = selected
        self.checkbox.blockSignals(True)
        self.checkbox.setChecked(selected)
        self.checkbox.blockSignals(False)
        self._apply_selected()
        if emit:
            self.toggled.emit(self.item.index, selected)

    def _apply_selected(self) -> None:
        self.setProperty("selected", "true" if self._selected else "false")
        repolish(self)

    # -- interaction ------------------------------------------------------ #
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.set_selected(not self._selected, emit=True)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(self.item.index)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.set_selected(not self._selected, emit=True)
            event.accept()
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event) -> None:  # noqa: N802
        self.setProperty("focused", "true")
        repolish(self)
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:  # noqa: N802
        self.setProperty("focused", "false")
        repolish(self)
        super().focusOutEvent(event)


# --------------------------------------------------------------------------- #
# Page thumbnail
# --------------------------------------------------------------------------- #
class PageThumb(QFrame):
    clicked = Signal(int)

    def __init__(self, page_index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.page_index = page_index
        self.setObjectName("PageThumb")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(124, 176)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(4)

        self.image = QLabel()
        self.image.setFixedSize(112, 146)
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setStyleSheet(f"background: {SURFACE_SUNK}; border-radius: 3px;")
        layout.addWidget(self.image)

        self.caption = QLabel()
        self.caption.setObjectName("Faint")
        self.caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.caption.setText(f"{t('Page', 'صفحة')} {page_index + 1}")
        layout.addWidget(self.caption)

        translator().changed.connect(self._retranslate)

    def _retranslate(self) -> None:
        self.caption.setText(f"{t('Page', 'صفحة')} {self.page_index + 1}")

    def set_pixmap(self, pixmap: QPixmap) -> None:
        self.image.setPixmap(
            pixmap.scaled(
                self.image.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.page_index)
            event.accept()
            return
        super().mousePressEvent(event)


# --------------------------------------------------------------------------- #
# Empty state
# --------------------------------------------------------------------------- #
class EmptyState(QWidget):
    def __init__(
        self,
        icon: str,
        title_en: str,
        title_ar: str,
        hint_en: str,
        hint_ar: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._pairs = {
            "title": (title_en, title_ar),
            "hint": (hint_en, hint_ar),
        }

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 40, 24, 40)
        layout.setSpacing(12)
        layout.addStretch(1)

        badge = QLabel()
        badge.setFixedSize(76, 76)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setStyleSheet(
            f"background: {ACCENT_SOFT}; border-radius: 38px;"
        )
        badge.setPixmap(line_icon(icon, ACCENT, 34, 1.6).pixmap(34, 34))
        layout.addWidget(badge, 0, Qt.AlignmentFlag.AlignHCenter)

        self.title = QLabel()
        self.title.setObjectName("PageTitle")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.title)

        self.hint = QLabel()
        self.hint.setObjectName("Hint")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint.setWordWrap(True)
        self.hint.setMaximumWidth(420)
        layout.addWidget(self.hint, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)

        self.retranslate()
        translator().changed.connect(self.retranslate)

    def retranslate(self) -> None:
        self.title.setText(t(*self._pairs["title"]))
        self.hint.setText(t(*self._pairs["hint"]))

    def set_texts(self, title_en: str, title_ar: str, hint_en: str, hint_ar: str) -> None:
        self._pairs["title"] = (title_en, title_ar)
        self._pairs["hint"] = (hint_en, hint_ar)
        self.retranslate()


# --------------------------------------------------------------------------- #
# Inline banner
# --------------------------------------------------------------------------- #
class Banner(QFrame):
    _ICONS = {
        "info": ("sparkle", ACCENT),
        "success": ("check", "#0B7A53"),
        "warning": ("alert", WARN),
        "error": ("alert", DANGER),
    }

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Banner")
        self.setProperty("kind", "info")
        self.setVisible(False)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 9, 8, 9)
        layout.setSpacing(9)

        self.icon = QLabel()
        self.icon.setFixedSize(18, 18)
        layout.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)

        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.label, 1)

        self.close_button = QPushButton()
        self.close_button.setProperty("variant", "ghost")
        self.close_button.setFixedSize(24, 24)
        self.close_button.setIcon(line_icon("close", TEXT_MUTED, 13))
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.clicked.connect(self.clear)
        layout.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.clear)

    def show_message(self, text: str, kind: str = "info", auto_hide_ms: int = 0) -> None:
        kind = kind if kind in self._ICONS else "info"
        self.setProperty("kind", kind)
        name, color = self._ICONS[kind]
        self.icon.setPixmap(line_icon(name, color, 18, 1.9).pixmap(18, 18))
        self.label.setText(text)
        self.label.setStyleSheet(f"color: {TEXT};")
        self.setVisible(True)
        repolish(self)
        self._timer.stop()
        if auto_hide_ms > 0:
            self._timer.start(auto_hide_ms)

    def clear(self) -> None:
        self._timer.stop()
        self.setVisible(False)
        self.label.clear()


# --------------------------------------------------------------------------- #
# Activity log
# --------------------------------------------------------------------------- #
class LogPanel(QFrame):
    _COLORS = {
        "ERROR": DANGER,
        "CRITICAL": DANGER,
        "WARNING": WARN,
        "INFO": TEXT_MUTED,
        "DEBUG": TEXT_FAINT,
    }

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._collapsed = True

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        header = QHBoxLayout()
        header.setSpacing(8)
        header.addWidget(icon_label("doc", TEXT_MUTED, 15))
        self.title = QLabel()
        self.title.setObjectName("Hint")
        self.title.setStyleSheet("font-weight: 600;")
        header.addWidget(self.title)
        header.addStretch(1)

        self.count_label = QLabel()
        self.count_label.setObjectName("Faint")
        header.addWidget(self.count_label)

        self.toggle_button = QPushButton()
        self.toggle_button.setProperty("variant", "ghost")
        self.toggle_button.setFixedHeight(26)
        self.toggle_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_button.clicked.connect(self.toggle)
        header.addWidget(self.toggle_button)

        self.clear_button = QPushButton()
        self.clear_button.setProperty("variant", "ghost")
        self.clear_button.setFixedHeight(26)
        self.clear_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_button.clicked.connect(self.clear)
        header.addWidget(self.clear_button)
        layout.addLayout(header)

        self.view = QTextEdit()
        self.view.setObjectName("LogView")
        self.view.setReadOnly(True)
        self.view.setMaximumHeight(148)
        self.view.setMinimumHeight(148)
        self.view.document().setMaximumBlockCount(600)
        self.view.setVisible(False)
        layout.addWidget(self.view)

        self._count = 0
        self.retranslate()
        translator().changed.connect(self.retranslate)

    def retranslate(self) -> None:
        self.title.setText(t("Activity log", "سجل النشاط"))
        self.clear_button.setText(t("Clear", "مسح"))
        self.toggle_button.setText(
            t("Show", "إظهار") if self._collapsed else t("Hide", "إخفاء")
        )
        self._update_count()

    def toggle(self) -> None:
        self._collapsed = not self._collapsed
        self.view.setVisible(not self._collapsed)
        self.retranslate()

    def clear(self) -> None:
        self.view.clear()
        self._count = 0
        self._update_count()

    def _update_count(self) -> None:
        self.count_label.setText(
            (f"{self._count} " + t("entries", "سجل")) if self._count else ""
        )

    def append(self, level: str, text: str) -> None:
        color = self._COLORS.get(level.upper(), TEXT_MUTED)
        safe = html.escape(text)
        scrollbar = self.view.verticalScrollBar()
        at_bottom = scrollbar.value() >= scrollbar.maximum() - 4
        self.view.append(f'<span style="color:{color};">{safe}</span>')
        self._count += 1
        self._update_count()
        if at_bottom:
            scrollbar.setValue(scrollbar.maximum())


# --------------------------------------------------------------------------- #
# Misc
# --------------------------------------------------------------------------- #
class ElidedLabel(QLabel):
    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full_text = text
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802
        self._full_text = text
        self.setToolTip(text)
        self._apply()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply()

    def _apply(self) -> None:
        metrics = self.fontMetrics()
        available = max(20, self.width() - 2)
        QLabel.setText(self, metrics.elidedText(self._full_text, Qt.TextElideMode.ElideMiddle, available))
