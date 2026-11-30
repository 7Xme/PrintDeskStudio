"""Full-sheet print preview and a simple image viewer."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtGui import QColor

from .. import paths
from ..core import sheet_render
from ..core.models import ImageItem, SheetOptions
from ..i18n import current_language, t
from .icons import line_icon
from .theme import BORDER, TEXT_MUTED
from .widgets import hline, icon_label


class _PreviewPage(QFrame):
    def __init__(self, page_index: int, total: int, pixmap: QPixmap, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("PreviewPage")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        image = QLabel()
        image.setPixmap(pixmap)
        image.setFixedSize(pixmap.size())
        layout.addWidget(image)

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(28)
        shadow.setColor(QColor(15, 23, 42, 55))
        shadow.setOffset(0, 6)
        self.setGraphicsEffect(shadow)
        self.setFixedSize(pixmap.size())


class SheetPreviewDialog(QDialog):
    print_requested = Signal()
    pdf_requested = Signal()

    def __init__(
        self,
        items: list[ImageItem],
        options: SheetOptions,
        start_page: int = 0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.items = items
        self.options = options
        self.start_page = max(0, start_page)
        self.pages = sheet_render.chunk(items, options.per_sheet)
        self.aspects = [item.aspect for item in items]
        self._render_index = 0
        self._page_widgets: list[QWidget] = []

        self.setWindowTitle(t("Print preview", "معاينة الطباعة"))
        self.setModal(True)
        self.resize(880, 820)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(8)
        header.addWidget(icon_label("grid", TEXT_MUTED, 18))
        title = QLabel(t("Print preview", "معاينة الطباعة"))
        title.setObjectName("SectionTitle")
        header.addWidget(title)
        summary = QLabel(options.describe(current_language()))
        summary.setObjectName("Hint")
        header.addWidget(summary)
        header.addStretch(1)
        self.progress_label = QLabel(t("Rendering…", "جارٍ العرض…"))
        self.progress_label.setObjectName("Faint")
        header.addWidget(self.progress_label)
        layout.addLayout(header)
        layout.addWidget(hline())

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setStyleSheet("background: #E9EDF3;")
        self.host = QWidget()
        self.host_layout = QVBoxLayout(self.host)
        self.host_layout.setContentsMargins(24, 24, 24, 24)
        self.host_layout.setSpacing(26)
        self.host_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.scroll.setWidget(self.host)
        layout.addWidget(self.scroll, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.page_label = QLabel(
            f"{len(self.pages)} " + t("sheet(s)", "صفحة")
        )
        self.page_label.setObjectName("Hint")
        footer.addWidget(self.page_label)
        footer.addStretch(1)

        pdf_button = QPushButton(t("Save PDF", "حفظ PDF"))
        pdf_button.setProperty("variant", "ghost")
        pdf_button.setIcon(line_icon("save", TEXT_MUTED, 15))
        pdf_button.clicked.connect(self._on_pdf)
        footer.addWidget(pdf_button)

        close_button = QPushButton(t("Close", "إغلاق"))
        close_button.clicked.connect(self.reject)
        footer.addWidget(close_button)

        print_button = QPushButton(t("Print", "طباعة"))
        print_button.setProperty("variant", "primary")
        print_button.setIcon(line_icon("printer", "#FFFFFF", 16))
        print_button.setMinimumHeight(34)
        print_button.clicked.connect(self._on_print)
        footer.addWidget(print_button)
        layout.addLayout(footer)

        QTimer.singleShot(30, self._render_next)

    # ------------------------------------------------------------------ #
    def _render_next(self) -> None:
        if self._render_index >= len(self.pages):
            self.progress_label.clear()
            self._scroll_to_start()
            return
        page_items = self.pages[self._render_index]
        image = sheet_render.render_page_image(
            [item.path for item in page_items], self.options, self.aspects, dpi=92
        )
        pixmap = QPixmap.fromImage(image)
        max_width = 640
        if pixmap.width() > max_width:
            pixmap = pixmap.scaledToWidth(
                max_width, Qt.TransformationMode.SmoothTransformation
            )

        wrapper = QWidget()
        wrapper_layout = QVBoxLayout(wrapper)
        wrapper_layout.setContentsMargins(0, 0, 0, 0)
        wrapper_layout.setSpacing(6)
        page = _PreviewPage(self._render_index, len(self.pages), pixmap)
        wrapper_layout.addWidget(page, 0, Qt.AlignmentFlag.AlignHCenter)
        caption = QLabel(
            f"{t('Page', 'صفحة')} {self._render_index + 1} / {len(self.pages)}"
        )
        caption.setObjectName("Hint")
        caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        wrapper_layout.addWidget(caption)

        self.host_layout.insertWidget(self.host_layout.count(), wrapper)
        self._page_widgets.append(wrapper)
        self._render_index += 1
        self.progress_label.setText(
            f"{self._render_index} / {len(self.pages)}"
        )
        QTimer.singleShot(0, self._render_next)

    def _scroll_to_start(self) -> None:
        if 0 <= self.start_page < len(self._page_widgets):
            self.scroll.ensureWidgetVisible(self._page_widgets[self.start_page], 0, 20)

    def _on_print(self) -> None:
        self.print_requested.emit()
        self.accept()

    def _on_pdf(self) -> None:
        self.pdf_requested.emit()
        self.accept()


class ImageViewerDialog(QDialog):
    def __init__(self, item: ImageItem, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.item = item
        self.setWindowTitle(t("Image viewer", "عارض الصور"))
        self.resize(940, 760)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel(f"{item.index:02d} · {item.width} × {item.height}")
        title.setObjectName("SectionTitle")
        header.addWidget(title)
        header.addStretch(1)

        reveal = QPushButton(t("Show in Explorer", "إظهار في المستكشف"))
        reveal.setProperty("variant", "ghost")
        reveal.setIcon(line_icon("folder", TEXT_MUTED, 15))
        reveal.clicked.connect(lambda: paths.open_in_explorer(Path(item.path)))
        header.addWidget(reveal)

        open_button = QPushButton(t("Open original", "فتح الأصل"))
        open_button.setProperty("variant", "soft")
        open_button.setIcon(line_icon("external", TEXT_MUTED, 15))
        open_button.clicked.connect(self._open_external)
        header.addWidget(open_button)

        close_button = QPushButton(t("Close", "إغلاق"))
        close_button.clicked.connect(self.reject)
        header.addWidget(close_button)
        layout.addLayout(header)

        self.view = QLabel()
        self.view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.view.setMinimumSize(400, 320)
        self.view.setStyleSheet(
            "background: #F7F9FC; border: 1px solid " + BORDER + "; border-radius: 10px;"
        )
        layout.addWidget(self.view, 1)

        self._pixmap = QPixmap(item.path)
        self._update_pixmap()

    def _update_pixmap(self) -> None:
        if self._pixmap.isNull():
            self.view.setText(t("Image unavailable", "الصورة غير متوفرة"))
            return
        target = self.view.size()
        target.setWidth(max(50, int(target.width() * 0.98)))
        target.setHeight(max(50, int(target.height() * 0.98)))
        self.view.setPixmap(
            self._pixmap.scaled(
                target,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._update_pixmap()

    def _open_external(self) -> None:
        import os

        os.startfile(self.item.path)  # noqa: S606
