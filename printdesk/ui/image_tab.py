"""Image search, selection, grid layout and printing tab."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QPageLayout, QPageSize, QPixmap, QShortcut
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import paths
from ..config import Settings
from ..core import library, printers, sheet_render
from ..core.models import ImageItem, SheetOptions
from ..i18n import t, translator
from ..workers import (
    PdfExportWorker,
    PreviewRenderWorker,
    SaveImagesWorker,
    SearchWorker,
    SheetPngWorker,
)
from .icons import line_icon
from .preview_dialog import ImageViewerDialog, SheetPreviewDialog
from .theme import ACCENT, DANGER, TEXT_MUTED
from .widgets import (
    Banner,
    EmptyState,
    FlowLayout,
    ImageCard,
    PageThumb,
    SectionCard,
    SegmentedControl,
    icon_label,
)


class ImageTab(QWidget):
    status_changed = Signal(str)

    def __init__(self, settings: Settings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.items: list[ImageItem] = []
        self.selected: set[int] = set()
        self.cards: dict[int, ImageCard] = {}
        self.session_dir: Path | None = None
        self.worker: SearchWorker | None = None
        self.print_worker: SheetPngWorker | None = None
        self.pdf_worker: PdfExportWorker | None = None
        self.preview_worker: PreviewRenderWorker | None = None
        self.library_worker: SaveImagesWorker | None = None
        self.preview_pages: list[list[ImageItem]] = []
        self._preview_gen = 0
        self._search_active = False
        self._query = ""
        self._library_pending = False
        self._closing = False
        self._print_active = False
        self._print_session: Path | None = None

        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(160)
        self._preview_timer.timeout.connect(self._rebuild_preview)

        # Save selected images shortly after the user stops clicking.
        self._library_timer = QTimer(self)
        self._library_timer.setSingleShot(True)
        self._library_timer.setInterval(900)
        self._library_timer.timeout.connect(self._save_selected_to_library)

        self._build_ui()
        self._load_settings()
        self.refresh_printers()
        self.retranslate()
        translator().changed.connect(self.retranslate)

        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.query_edit.setFocus)
        QShortcut(QKeySequence("Ctrl+P"), self, activated=self.print_selected)

    # ------------------------------------------------------------------ #
    # Layout
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 12)
        root.setSpacing(16)
        root.addWidget(self._build_side_panel())
        root.addWidget(self._build_main_panel(), 1)

    def _build_side_panel(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(374)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(12)

        # -- search ------------------------------------------------------- #
        search_card = SectionCard("Search images", "البحث عن الصور", "search")
        self.query_edit = QLineEdit()
        self.query_edit.setPlaceholderText(t("football, كرة القدم, intelligence artificielle…", "كرة القدم، football، intelligence artificielle…"))
        self.query_edit.setClearButtonEnabled(True)
        self.query_edit.returnPressed.connect(self.start_search)
        search_card.add_field("Search term", "كلمة البحث", self.query_edit)

        self.count_spin = QSpinBox()
        self.count_spin.setRange(10, 40)
        self.count_spin.setSingleStep(2)
        self.count_spin.setValue(self.settings.default_count)
        self.count_spin.setSuffix(t(" images", " صورة"))
        self.count_spin.setToolTip(t("How many images to download (10–40)", "عدد الصور المطلوب تنزيلها (١٠–٤٠)"))

        self.engine_combo = QComboBox()
        self.engine_combo.addItem(t("Auto (Google → Bing)", "تلقائي (Google ← Bing)"), "auto")
        self.engine_combo.addItem("Google Images", "google")
        self.engine_combo.addItem("Bing Images", "bing")
        search_card.add_row(self.count_spin, self.engine_combo)

        button_row = QHBoxLayout()
        button_row.setSpacing(8)
        self.search_button = QPushButton(t("Search & Scrape", "بحث وتنزيل"))
        self.search_button.setProperty("variant", "primary")
        self.search_button.setIcon(line_icon("search", "#FFFFFF", 16))
        self.search_button.setMinimumHeight(36)
        self.search_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.search_button.clicked.connect(self.start_search)
        button_row.addWidget(self.search_button, 2)

        self.cancel_button = QPushButton(t("Cancel", "إلغاء"))
        self.cancel_button.setProperty("variant", "danger")
        self.cancel_button.setMinimumHeight(36)
        self.cancel_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_button.clicked.connect(self.cancel_search)
        self.cancel_button.setVisible(False)
        button_row.addWidget(self.cancel_button, 1)
        search_card.add_layout(button_row)

        self.progress = QProgressBar()
        self.progress.setRange(0, 24)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        search_card.add_widget(self.progress)

        self.reuse_local_check = QCheckBox()
        self.reuse_local_check.setChecked(True)
        self.reuse_local_check.setToolTip(
            t(
                "When a similar phrase was saved before, its images are loaded from the local library instead of the internet.",
                "عند وجود عبارة مشابهة محفوظة سابقاً، تُجلب صورها من المكتبة المحلية بدل الإنترنت.",
            )
        )
        search_card.add_widget(self.reuse_local_check)

        self.search_status = QLabel()
        self.search_status.setObjectName("Hint")
        self.search_status.setWordWrap(True)
        self.search_status.setText(
            t("Ready. Sign in once from the header if a site asks for it.", "جاهز. سجّل الدخول مرة واحدة من الشريط العلوي إذا طلب الموقع ذلك.")
        )
        search_card.add_widget(self.search_status)
        layout.addWidget(search_card)

        # -- layout ------------------------------------------------------- #
        layout_card = SectionCard("Sheet layout", "تنسيق الصفحة", "grid")
        self.per_sheet = SegmentedControl(
            [
                ("1", "1", "١"),
                ("2", "2", "٢"),
                ("4", "4", "٤"),
                ("6", "6", "٦"),
                ("9", "9", "٩"),
            ],
            str(self.settings.per_sheet),
        )
        self.per_sheet.changed.connect(self._on_layout_changed)
        layout_card.add_field(
            "Images per sheet",
            "عدد الصور في الصفحة",
            self.per_sheet,
            "1 = full-page image · 2 = 1×2 or 2×1 · 4 = 2×2 · 6 = 2×3 · 9 = 3×3",
            "١ = صورة كاملة الصفحة · ٢ = ١×٢ أو ٢×١ · ٤ = ٢×٢ · ٦ = ٢×٣ · ٩ = ٣×٣",
        )

        self.paper_combo = QComboBox()
        self.paper_combo.addItem("A4 (210 × 297 mm)", "A4")
        self.paper_combo.addItem("Letter (8.5 × 11 in)", "Letter")
        layout_card.add_field("Paper size", "حجم الورق", self.paper_combo)

        self.orientation = SegmentedControl(
            [("portrait", "Portrait", "طولي"), ("landscape", "Landscape", "عرضي")],
            self.settings.orientation,
        )
        self.orientation.changed.connect(self._on_layout_changed)
        layout_card.add_field("Orientation", "الاتجاه", self.orientation)

        self.fit = SegmentedControl(
            [("contain", "Fit", "احتواء"), ("cover", "Fill", "ملء")],
            self.settings.fit,
        )
        self.fit.setToolTip(
            t(
                "Fit shows the whole image; Fill crops the edges to fill the cell.",
                "احتواء يعرض الصورة كاملة؛ ملء يقصّ الحواف لتغطية الخلية.",
            )
        )
        self.fit.changed.connect(self._on_layout_changed)
        layout_card.add_field(
            "Image scaling",
            "مقاس الصورة",
            self.fit,
            "Fit = no cropping · Fill = edge-to-edge",
            "احتواء = بدون قص · ملء = حتى الحواف",
        )

        self.margin_spin = QDoubleSpinBox()
        self.margin_spin.setRange(0, 30)
        self.margin_spin.setSingleStep(1)
        self.margin_spin.setDecimals(1)
        self.margin_spin.setSuffix(" mm")
        self.margin_spin.valueChanged.connect(self._on_layout_changed)

        self.gap_spin = QDoubleSpinBox()
        self.gap_spin.setRange(0, 20)
        self.gap_spin.setSingleStep(1)
        self.gap_spin.setDecimals(1)
        self.gap_spin.setSuffix(" mm")
        self.gap_spin.valueChanged.connect(self._on_layout_changed)
        layout_card.add_row(self.margin_spin, self.gap_spin)

        self.guides_combo = QComboBox()
        self.guides_combo.addItem(t("Cut guides on", "خطوط القص مفعّلة"), True)
        self.guides_combo.addItem(t("Cut guides off", "خطوط القص معطّلة"), False)
        self.guides_combo.currentIndexChanged.connect(self._on_layout_changed)
        layout_card.add_field("Cut guides", "خطوط القص", self.guides_combo)
        layout.addWidget(layout_card)

        # -- output ------------------------------------------------------- #
        output_card = SectionCard("Output & printer", "الطباعة والطابعة", "printer")
        self.color = SegmentedControl(
            [("color", "Color", "ملون"), ("mono", "Black & white", "أبيض وأسود")],
            self.settings.color_mode,
        )
        self.color.changed.connect(self._on_layout_changed)
        output_card.add_field("Colour mode", "وضع الألوان", self.color)

        printer_row = QHBoxLayout()
        printer_row.setSpacing(6)
        self.printer_combo = QComboBox()
        self.printer_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.printer_combo.setMinimumContentsLength(16)
        self.printer_combo.currentIndexChanged.connect(self._on_printer_changed)
        printer_row.addWidget(self.printer_combo, 1)

        self.refresh_printers_button = QPushButton()
        self.refresh_printers_button.setProperty("variant", "ghost")
        self.refresh_printers_button.setFixedSize(32, 32)
        self.refresh_printers_button.setIcon(line_icon("refresh", TEXT_MUTED, 16))
        self.refresh_printers_button.setToolTip(t("Refresh printer list", "تحديث قائمة الطابعات"))
        self.refresh_printers_button.clicked.connect(self.refresh_printers)
        printer_row.addWidget(self.refresh_printers_button)
        output_card.add_layout(printer_row)

        self.printer_hint = QLabel()
        self.printer_hint.setObjectName("Faint")
        self.printer_hint.setWordWrap(True)
        output_card.add_widget(self.printer_hint)
        layout.addWidget(output_card)

        layout.addStretch(1)
        scroll.setWidget(panel)
        return scroll

    def _build_main_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        toolbar.addWidget(icon_label("image", ACCENT, 17))
        self.results_title = QLabel()
        self.results_title.setObjectName("SectionTitle")
        toolbar.addWidget(self.results_title)

        self.count_pill = QLabel()
        self.count_pill.setObjectName("PillMuted")
        toolbar.addWidget(self.count_pill)

        self.selected_pill = QLabel()
        self.selected_pill.setObjectName("Pill")
        toolbar.addWidget(self.selected_pill)
        toolbar.addStretch(1)

        self.select_all_button = QPushButton()
        self.select_all_button.setProperty("variant", "ghost")
        self.select_all_button.clicked.connect(self.select_all)
        toolbar.addWidget(self.select_all_button)

        self.deselect_button = QPushButton()
        self.deselect_button.setProperty("variant", "ghost")
        self.deselect_button.clicked.connect(self.deselect_all)
        toolbar.addWidget(self.deselect_button)

        self.clear_button = QPushButton()
        self.clear_button.setProperty("variant", "ghost")
        self.clear_button.setIcon(line_icon("trash", TEXT_MUTED, 15))
        self.clear_button.clicked.connect(self.clear_results)
        toolbar.addWidget(self.clear_button)

        self.library_button = QPushButton()
        self.library_button.setProperty("variant", "ghost")
        self.library_button.setIcon(line_icon("folder", TEXT_MUTED, 15))
        self.library_button.clicked.connect(self.open_library_folder)
        toolbar.addWidget(self.library_button)
        layout.addLayout(toolbar)

        # -- gallery ------------------------------------------------------ #
        self.stack = QStackedWidget()
        self.empty_state = EmptyState(
            "image",
            "No images yet",
            "لا توجد صور بعد",
            "Type a search term and press Search & Scrape. Images appear here as they download.",
            "اكتب كلمة البحث واضغط «بحث وتنزيل». ستظهر الصور هنا أثناء التنزيل.",
        )
        self.stack.addWidget(self.empty_state)

        self.gallery_scroll = QScrollArea()
        self.gallery_scroll.setWidgetResizable(True)
        self.gallery_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.flow_host = QWidget()
        self.flow = FlowLayout(self.flow_host, margin=4, h_spacing=12, v_spacing=12)
        self.gallery_scroll.setWidget(self.flow_host)
        self.stack.addWidget(self.gallery_scroll)
        layout.addWidget(self.stack, 1)

        # -- preview strip ------------------------------------------------ #
        preview_card = QFrame()
        preview_card.setObjectName("Card")
        preview_layout = QVBoxLayout(preview_card)
        preview_layout.setContentsMargins(14, 10, 14, 12)
        preview_layout.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(8)
        header.addWidget(icon_label("grid", ACCENT, 16))
        self.preview_title = QLabel()
        self.preview_title.setObjectName("SectionTitle")
        header.addWidget(self.preview_title)

        self.preview_summary = QLabel()
        self.preview_summary.setObjectName("Hint")
        header.addWidget(self.preview_summary)
        header.addStretch(1)

        self.preview_button = QPushButton()
        self.preview_button.setProperty("variant", "soft")
        self.preview_button.setIcon(line_icon("eye", ACCENT, 15))
        self.preview_button.clicked.connect(lambda: self.open_preview(0))
        header.addWidget(self.preview_button)

        self.pdf_button = QPushButton()
        self.pdf_button.setProperty("variant", "ghost")
        self.pdf_button.setIcon(line_icon("save", TEXT_MUTED, 15))
        self.pdf_button.clicked.connect(self.export_pdf)
        header.addWidget(self.pdf_button)

        self.print_button = QPushButton()
        self.print_button.setProperty("variant", "primary")
        self.print_button.setIcon(line_icon("printer", "#FFFFFF", 16))
        self.print_button.setMinimumHeight(34)
        self.print_button.clicked.connect(self.print_selected)
        header.addWidget(self.print_button)
        preview_layout.addLayout(header)

        self.banner = Banner()
        preview_layout.addWidget(self.banner)

        self.preview_scroll = QScrollArea()
        self.preview_scroll.setWidgetResizable(True)
        self.preview_scroll.setFixedHeight(196)
        self.preview_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.preview_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.preview_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.preview_host = QWidget()
        self.preview_layout = QHBoxLayout(self.preview_host)
        self.preview_layout.setContentsMargins(2, 2, 2, 2)
        self.preview_layout.setSpacing(10)
        self.preview_scroll.setWidget(self.preview_host)
        preview_layout.addWidget(self.preview_scroll)

        self.preview_placeholder = QLabel()
        self.preview_placeholder.setObjectName("Hint")
        self.preview_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_placeholder.setWordWrap(True)
        self.preview_layout.addWidget(self.preview_placeholder, 1)

        layout.addWidget(preview_card)
        return panel

    # ------------------------------------------------------------------ #
    # Translation / state
    # ------------------------------------------------------------------ #
    def retranslate(self) -> None:
        self.query_edit.setPlaceholderText(
            t(
                "football, كرة القدم, intelligence artificielle…",
                "كرة القدم، football، intelligence artificielle…",
            )
        )
        self.count_spin.setSuffix(t(" images", " صورة"))
        self.engine_combo.setItemText(0, t("Auto (Google → Bing)", "تلقائي (Google ← Bing)"))
        self.search_button.setText(t("Search & Scrape", "بحث وتنزيل"))
        self.cancel_button.setText(t("Cancel", "إلغاء"))
        self.reuse_local_check.setText(
            t("Reuse saved images for similar terms", "إعادة استخدام الصور المحفوظة للعبارات المشابهة")
        )
        self.guides_combo.setItemText(0, t("Cut guides on", "خطوط القص مفعّلة"))
        self.guides_combo.setItemText(1, t("Cut guides off", "خطوط القص معطّلة"))
        self.results_title.setText(t("Results", "النتائج"))
        self.preview_title.setText(t("Sheet preview", "معاينة الصفحات"))
        self.select_all_button.setText(t("Select all", "تحديد الكل"))
        self.deselect_button.setText(t("Deselect", "إلغاء التحديد"))
        self.clear_button.setText(t("Clear", "مسح"))
        self.library_button.setText(t("Library", "المكتبة"))
        self.preview_button.setText(t("Full preview", "معاينة كاملة"))
        self.pdf_button.setText(t("Save PDF", "حفظ PDF"))
        self.print_button.setText(t("Print", "طباعة"))
        self.empty_state.retranslate()
        self._update_selection_state()

    def _load_settings(self) -> None:
        s = self.settings
        self.count_spin.setValue(s.default_count)
        index = self.engine_combo.findData(s.search_engine)
        if index >= 0:
            self.engine_combo.setCurrentIndex(index)
        index = self.paper_combo.findData(s.paper)
        if index >= 0:
            self.paper_combo.setCurrentIndex(index)
        self.margin_spin.setValue(s.margin_mm)
        self.gap_spin.setValue(s.gap_mm)
        self.guides_combo.setCurrentIndex(0 if s.cut_guides else 1)
        self.reuse_local_check.setChecked(s.reuse_saved_images)
        self._update_preview_placeholder()

    def _sync_settings(self) -> None:
        self._sync_layout_settings()
        self.settings.printer_name = self.printer_combo.currentData() or ""

    def _sync_layout_settings(self) -> None:
        s = self.settings
        s.default_count = self.count_spin.value()
        s.search_engine = self.engine_combo.currentData() or "auto"
        s.per_sheet = int(self.per_sheet.value())
        s.paper = self.paper_combo.currentData() or "A4"
        s.orientation = self.orientation.value()
        s.fit = self.fit.value()
        s.margin_mm = self.margin_spin.value()
        s.gap_mm = self.gap_spin.value()
        s.cut_guides = bool(self.guides_combo.currentData())
        s.color_mode = self.color.value()
        s.reuse_saved_images = self.reuse_local_check.isChecked()

    def _on_layout_changed(self, *_args) -> None:
        self._sync_layout_settings()
        self._update_selection_state()
        self._preview_timer.start()

    def _on_printer_changed(self, *_args) -> None:
        name = self.printer_combo.currentData() or ""
        self.settings.printer_name = name
        if not name:
            self.printer_hint.setText(t("No printer selected.", "لم يتم اختيار طابعة."))
            return
        info = next((p for p in printers.list_printers() if p.name == name), None)
        if info:
            parts = [info.driver or t("Unknown driver", "برنامج تشغيل غير معروف")]
            if info.port:
                parts.append(info.port)
            self.printer_hint.setText(" · ".join(parts))
        else:
            self.printer_hint.setText(name)

    def _update_selection_state(self) -> None:
        selected = len(self.selected)
        total = len(self.items)
        self.count_pill.setText(f"{total} " + t("images", "صورة"))
        self.selected_pill.setText(f"{selected} " + t("selected", "محددة"))
        self.selected_pill.setVisible(total > 0)

        opts = self.current_options()
        pages = sheet_render.total_pages(selected, opts.per_sheet)
        orientation = t("Portrait", "طولي") if opts.orientation == "portrait" else t("Landscape", "عرضي")
        fit = t("Fit", "احتواء") if opts.fit == "contain" else t("Fill", "ملء")
        color = t("B&W", "أبيض وأسود") if opts.is_mono else t("Color", "ملون")
        self.preview_summary.setText(
            f"{pages} " + t("sheet(s)", "صفحة") + f" · {opts.paper} {orientation} · {fit} · {color}"
        )

        can_act = selected > 0 and not self._busy() and not self._printing()
        self.preview_button.setEnabled(can_act)
        self.pdf_button.setEnabled(can_act)
        self.print_button.setEnabled(can_act)
        self.select_all_button.setEnabled(total > 0 and selected < total)
        self.deselect_button.setEnabled(selected > 0)
        self.clear_button.setEnabled(total > 0 or self.session_dir is not None)

        if selected == 0:
            self._update_preview_placeholder()

    def _busy(self) -> bool:
        return self._search_active

    def _printing(self) -> bool:
        return bool(
            self._print_active
            or (self.print_worker and self.print_worker.isRunning())
            or (self.pdf_worker and self.pdf_worker.isRunning())
        )

    def _forget_worker(self, name: str, worker) -> None:
        """Drop the reference to a QThread after deleteLater() removed it."""
        if getattr(self, name) is worker:
            setattr(self, name, None)

    def _update_preview_placeholder(self) -> None:
        if self.selected:
            self.preview_placeholder.setVisible(False)
        else:
            self.preview_placeholder.setVisible(True)
            self.preview_placeholder.setText(
                t(
                    "Select images to see the exact printed sheets.",
                    "حدّد الصور لمعاينة الصفحات التي ستُطبع بالضبط.",
                )
            )

    # ------------------------------------------------------------------ #
    # Options
    # ------------------------------------------------------------------ #
    def current_options(self) -> SheetOptions:
        return SheetOptions(
            per_sheet=int(self.per_sheet.value()),
            paper=self.paper_combo.currentData() or "A4",
            orientation=self.orientation.value(),
            fit=self.fit.value(),
            margin_mm=self.margin_spin.value(),
            gap_mm=self.gap_spin.value(),
            cut_guides=bool(self.guides_combo.currentData()),
            color_mode=self.color.value(),
            printer=self.printer_combo.currentData() or "",
        )

    def selected_items(self) -> list[ImageItem]:
        return [item for item in self.items if item.index in self.selected]

    # ------------------------------------------------------------------ #
    # Search
    # ------------------------------------------------------------------ #
    def start_search(self) -> None:
        if self._busy():
            return
        query = self.query_edit.text().strip()
        if not query:
            self.banner.show_message(
                t("Please type a search term first.", "يرجى كتابة كلمة البحث أولاً."), "warning"
            )
            self.query_edit.setFocus()
            return
        if not self.printer_combo.count():
            self.refresh_printers()

        self.clear_results(silent=True)
        self._query = query
        # Local library first: a similar phrase is instant and needs no internet.
        if self.reuse_local_check.isChecked() and self._load_local_images(query):
            return

        self.session_dir = paths.new_session_dir("search")
        self.progress.setRange(0, self.count_spin.value())
        self.progress.setValue(0)
        self._set_busy(True)
        self.banner.clear()
        self.search_status.setText(t("Opening the browser…", "جارٍ فتح المتصفح…"))
        self.empty_state.set_texts(
            "Searching…",
            "جارٍ البحث…",
            "Images appear here as soon as they are downloaded.",
            "ستظهر الصور هنا بمجرد تنزيلها.",
        )
        self.stack.setCurrentIndex(0)

        worker = SearchWorker(self.settings, query, self.count_spin.value(), self.session_dir)
        worker.item_ready.connect(self._on_item)
        worker.progress.connect(self._on_progress)
        worker.status.connect(self._on_status)
        worker.completed.connect(self._on_search_done)
        worker.failed.connect(self._on_search_failed)
        worker.cancelled.connect(self._on_search_cancelled)
        worker.finished.connect(worker.deleteLater)
        worker.finished.connect(lambda w=worker: self._forget_worker("worker", w))
        self.worker = worker
        self._search_active = True
        worker.start()

    def cancel_search(self) -> None:
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.cancel_button.setEnabled(False)
            self.cancel_button.setText(t("Cancelling…", "جارٍ الإلغاء…"))
            self.search_status.setText(t("Stopping…", "جارٍ التوقف…"))

    def _set_busy(self, busy: bool) -> None:
        self.search_button.setEnabled(not busy)
        self.search_button.setText(
            t("Searching…", "جارٍ البحث…") if busy else t("Search & Scrape", "بحث وتنزيل")
        )
        self.cancel_button.setVisible(busy)
        self.cancel_button.setEnabled(True)
        self.cancel_button.setText(t("Cancel", "إلغاء"))
        self.progress.setVisible(busy)
        self.query_edit.setEnabled(not busy)
        self.count_spin.setEnabled(not busy)
        self.engine_combo.setEnabled(not busy)
        self.reuse_local_check.setEnabled(not busy)
        self._update_selection_state()

    def _on_status(self, message: str) -> None:
        self.search_status.setText(message)
        self.status_changed.emit(message)

    def _on_progress(self, done: int, total: int, message: str) -> None:
        self.progress.setMaximum(max(1, total))
        self.progress.setValue(done)
        self.search_status.setText(message)
        self.status_changed.emit(message)

    def _on_item(self, item: ImageItem) -> None:
        if item.index in self.cards:
            return
        self.items.append(item)
        # New images start unselected; the user chooses what to print.
        card = ImageCard(item, selected=False)
        card.toggled.connect(self._on_card_toggled)
        card.activated.connect(self._open_viewer)
        card.context_requested.connect(self._show_card_menu)
        self.flow.addWidget(card)
        self.cards[item.index] = card
        if self.stack.currentIndex() == 0:
            self.stack.setCurrentIndex(1)
        self._update_selection_state()

    def _on_card_toggled(self, index: int, checked: bool) -> None:
        if checked:
            self.selected.add(index)
            # Persist the choice in the local library (debounced).
            self._library_timer.start()
        else:
            self.selected.discard(index)
        self._update_selection_state()
        self._preview_timer.start()

    def _load_local_images(self, query: str) -> bool:
        """Show a saved folder for this phrase instead of searching online."""
        try:
            items = library.load_images(query)
        except Exception:  # noqa: BLE001 - a broken folder must not block search
            items = []
        if not items:
            return False
        self._search_active = False
        self._set_busy(False)
        self._apply_results(items, None, local=True)
        return True

    def _on_search_done(self, items: list, session_dir: str) -> None:
        self._search_active = False
        self._set_busy(False)
        self._apply_results(items, Path(session_dir) if session_dir else None, local=False)

    def _apply_results(
        self, items: list, session_dir: Path | None, *, local: bool
    ) -> None:
        for item in items:
            if item.index not in self.cards:
                self._on_item(item)
        self.items = [item for item in items]
        completed = {item.index for item in self.items}
        for index in list(self.cards):
            if index not in completed:
                card = self.cards.pop(index)
                self.flow.removeWidget(card)
                card.deleteLater()
        # Keep only selections the user made, and never select images for them.
        self.selected.intersection_update(completed)
        for index, card in self.cards.items():
            should_be_selected = index in self.selected
            if card.is_selected() != should_be_selected:
                card.set_selected(should_be_selected)
        self.session_dir = session_dir
        if not self.items:
            self.stack.setCurrentIndex(0)
            self.empty_state.set_texts(
                "No images found",
                "لم يتم العثور على صور",
                "Try a different term, or open Chrome from the header and accept the site's consent screen.",
                "جرّب كلمة أخرى، أو افتح Chrome من الشريط العلوي ووافق على شاشة الموافقة.",
            )
            self.banner.show_message(
                t("No images could be downloaded.", "لم يتم تنزيل أي صورة."), "warning"
            )
            return
        self.stack.setCurrentIndex(1)
        requested = self.count_spin.value()
        if local:
            note = t(
                f"Loaded {len(self.items)} images from the local library (no internet used).",
                f"تم جلب {len(self.items)} صورة من المكتبة المحلية دون استخدام الإنترنت.",
            )
        else:
            note = t(
                f"Ready — {len(self.items)} images downloaded.",
                f"جاهز — تم تنزيل {len(self.items)} صورة.",
            )
            if len(self.items) < requested:
                note += t(
                    f" Only {len(self.items)} of {requested} were usable.",
                    f" فقط {len(self.items)} من {requested} كانت صالحة.",
                )
        self.banner.show_message(note, "success", 6000)
        self.search_status.setText(note)
        self.status_changed.emit(note)
        self._update_selection_state()
        self._preview_timer.start()

    def _on_search_failed(self, message: str) -> None:
        self._search_active = False
        self._set_busy(False)
        self.banner.show_message(message, "error")
        self.search_status.setText(message)
        self.status_changed.emit(message)
        self.empty_state.set_texts(
            "Search failed",
            "فشل البحث",
            "Check the activity log for details, then try again.",
            "راجع سجل النشاط للتفاصيل ثم حاول مرة أخرى.",
        )
        if not self.items:
            self.stack.setCurrentIndex(0)

    def _on_search_cancelled(self) -> None:
        self._search_active = False
        self._set_busy(False)
        self.banner.show_message(
            t("Search cancelled. Partial results were kept.", "تم إلغاء البحث. تم الاحتفاظ بالنتائج الجزئية."),
            "warning",
            5000,
        )
        self.search_status.setText(t("Cancelled.", "تم الإلغاء."))
        if not self.items:
            self.stack.setCurrentIndex(0)
        self._update_selection_state()

    # ------------------------------------------------------------------ #
    # Local library
    # ------------------------------------------------------------------ #
    def _save_selected_to_library(self) -> None:
        items = self.selected_items()
        if not items or not self._query:
            return
        try:
            if self.library_worker is not None and self.library_worker.isRunning():
                self._library_pending = True
                return
        except RuntimeError:
            self.library_worker = None

        worker = SaveImagesWorker(self._query, items)
        worker.completed.connect(self._on_library_saved)
        worker.finished.connect(worker.deleteLater)
        worker.finished.connect(self._on_library_finished)
        self.library_worker = worker
        self._library_pending = False
        worker.start()

    def _on_library_saved(self, folder: str, added: int) -> None:
        if added <= 0 or self._closing:
            return
        message = t(
            f"Saved {added} selected image(s) in the local library.",
            f"تم حفظ {added} صورة مختارة في المكتبة المحلية.",
        )
        self.banner.show_message(message, "success", 3500)
        self.status_changed.emit(message)

    def _on_library_finished(self) -> None:
        self.library_worker = None
        if self._closing:
            return
        if self._library_pending:
            self._library_pending = False
            self._library_timer.start()

    def _flush_library_save(self) -> None:
        """Make sure the current selection is copied before temp files vanish."""
        self._library_timer.stop()
        try:
            if self.library_worker is not None and self.library_worker.isRunning():
                self.library_worker.wait(15000)
        except RuntimeError:
            self.library_worker = None
        items = self.selected_items()
        if not items or not self._query:
            return
        try:
            library.save_images(self._query, items)
        except Exception:  # noqa: BLE001 - closing must never fail
            pass

    def open_library_folder(self) -> None:
        folder = library.find_images_folder(self._query) if self._query else None
        if folder is None:
            folder = library.images_root()
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        paths.open_in_explorer(folder)

    # ------------------------------------------------------------------ #
    # Selection helpers
    # ------------------------------------------------------------------ #
    def select_all(self) -> None:
        for index, card in self.cards.items():
            card.set_selected(True)
            self.selected.add(index)
        self._update_selection_state()
        self._preview_timer.start()
        self._library_timer.start()

    def deselect_all(self) -> None:
        for card in self.cards.values():
            card.set_selected(False)
        self.selected.clear()
        self._update_selection_state()
        self._preview_timer.start()

    def remove_item(self, index: int) -> None:
        card = self.cards.pop(index, None)
        if card is not None:
            self.flow.removeWidget(card)
            card.deleteLater()
        self.items = [item for item in self.items if item.index != index]
        self.selected.discard(index)
        if not self.items:
            self.stack.setCurrentIndex(0)
        self._update_selection_state()
        self._preview_timer.start()

    def clear_results(self, silent: bool = False) -> None:
        if self._busy():
            if not silent:
                self.banner.show_message(
                    t("Cancel the running search first.", "ألغِ البحث الجاري أولاً."), "warning"
                )
            return
        # Copy the current selection to the library before the temp folder goes.
        self._flush_library_save()
        self.flow.clear()
        self.cards.clear()
        self.items.clear()
        self.selected.clear()
        self._clear_preview_widgets()
        self.stack.setCurrentIndex(0)
        self.empty_state.set_texts(
            "No images yet",
            "لا توجد صور بعد",
            "Type a search term and press Search & Scrape. Images appear here as they download.",
            "اكتب كلمة البحث واضغط «بحث وتنزيل». ستظهر الصور هنا أثناء التنزيل.",
        )
        if self.session_dir is not None:
            import shutil

            if paths.is_session_dir(self.session_dir):
                shutil.rmtree(self.session_dir, ignore_errors=True)
            self.session_dir = None
        self._update_selection_state()

    # ------------------------------------------------------------------ #
    # Preview
    # ------------------------------------------------------------------ #
    def _clear_preview_widgets(self) -> None:
        while self.preview_layout.count():
            item = self.preview_layout.takeAt(0)
            widget = item.widget()
            if widget is not None and widget is not self.preview_placeholder:
                widget.deleteLater()
        self.preview_placeholder.setParent(self.preview_host)
        self.preview_layout.addWidget(self.preview_placeholder, 1)

    def _rebuild_preview(self) -> None:
        self._preview_gen += 1
        generation = self._preview_gen
        if self.preview_worker is not None:
            self.preview_worker.cancel()
        self._clear_preview_widgets()
        items = self.selected_items()
        if not items:
            self.preview_worker = None
            self._update_preview_placeholder()
            return

        self.preview_placeholder.setVisible(False)
        opts = self.current_options()
        aspects = [item.aspect for item in items]
        pages = sheet_render.chunk(items, opts.per_sheet)
        self.preview_pages = pages
        limit = min(len(pages), 10)
        page_paths = [[item.path for item in page] for page in pages[:limit]]
        worker = PreviewRenderWorker(page_paths, opts, aspects, dpi=64, parent=self)
        worker.page_rendered.connect(
            lambda index, image, gen=generation: self._on_preview_page(gen, index, image)
        )
        worker.finished.connect(
            lambda w=worker, gen=generation: self._on_preview_finished(gen, w)
        )
        self.preview_worker = worker
        worker.start()

    def _on_preview_page(self, generation: int, index: int, image) -> None:
        if generation != self._preview_gen:
            return
        thumb = PageThumb(index)
        thumb.set_pixmap(QPixmap.fromImage(image))
        thumb.clicked.connect(self.open_preview)
        self.preview_layout.addWidget(thumb)

    def _on_preview_finished(self, generation: int, worker) -> None:
        if generation == self._preview_gen:
            extra = len(self.preview_pages) - min(len(self.preview_pages), 10)
            if extra > 0:
                more = QLabel(f"+{extra}")
                more.setObjectName("Hint")
                more.setAlignment(Qt.AlignmentFlag.AlignCenter)
                self.preview_layout.addWidget(more)
            self.preview_layout.addStretch(1)
        self._forget_worker("preview_worker", worker)

    def open_preview(self, start_index: int = 0) -> None:
        items = self.selected_items()
        if not items:
            self.banner.show_message(
                t("Select at least one image.", "حدّد صورة واحدة على الأقل."), "warning"
            )
            return
        opts = self.current_options()
        dialog = SheetPreviewDialog(items, opts, int(start_index), self)
        dialog.print_requested.connect(self.print_selected)
        dialog.pdf_requested.connect(self.export_pdf)
        dialog.exec()

    def _open_viewer(self, index: int) -> None:
        item = next((i for i in self.items if i.index == index), None)
        if item is None:
            return
        ImageViewerDialog(item, self).exec()

    def _show_card_menu(self, index: int, global_pos: QPoint) -> None:
        item = next((i for i in self.items if i.index == index), None)
        if item is None:
            return
        menu = QMenu(self)
        open_action = menu.addAction(line_icon("eye", TEXT_MUTED, 15), t("View image", "عرض الصورة"))
        reveal_action = menu.addAction(
            line_icon("folder", TEXT_MUTED, 15), t("Show in Explorer", "إظهار في المستكشف")
        )
        menu.addSeparator()
        remove_action = menu.addAction(
            line_icon("trash", DANGER, 15), t("Remove from list", "إزالة من القائمة")
        )
        chosen = menu.exec(global_pos)
        if chosen == open_action:
            self._open_viewer(index)
        elif chosen == reveal_action:
            paths.open_in_explorer(Path(item.path))
        elif chosen == remove_action:
            self.remove_item(index)

    # ------------------------------------------------------------------ #
    # Print / export
    # ------------------------------------------------------------------ #
    def print_selected(self) -> None:
        if self._busy():
            self.banner.show_message(
                t("Wait for the search to finish first.", "انتظر انتهاء البحث أولاً."), "warning"
            )
            return
        if self._printing():
            return
        items = self.selected_items()
        if not items:
            self.banner.show_message(
                t("Select at least one image to print.", "حدّد صورة واحدة على الأقل للطباعة."), "warning"
            )
            return
        if not (self.current_options().printer or printers.default_printer()):
            self.banner.show_message(
                t(
                    "No printer is installed. Add one in Windows Settings first.",
                    "لا توجد طابعة مثبتة. أضف طابعة من إعدادات Windows أولاً.",
                ),
                "error",
            )
            return

        self._sync_settings()
        self.settings.save()
        self._save_selected_to_library()

        # A new print replaces the previous PNG session.
        self._cleanup_print_session()
        session = paths.new_session_dir("print")
        self._print_session = session
        opts = self.current_options()

        worker = SheetPngWorker(
            options=opts,
            image_paths=[item.path for item in items],
            aspects=[item.aspect for item in items],
            out_dir=session,
        )
        worker.progress.connect(self._on_print_progress)
        worker.completed.connect(self._on_png_ready)
        worker.failed.connect(self._on_print_failed)
        worker.cancelled.connect(self._on_print_cancelled)
        worker.finished.connect(worker.deleteLater)
        worker.finished.connect(lambda w=worker: self._forget_worker("print_worker", w))
        self.print_worker = worker
        self._print_active = True
        self._set_printing(
            True,
            t(
                "Preparing the pages as PNG images… The Windows print dialog will open next.",
                "جارٍ تجهيز الصفحات كصور PNG… ستُفتح نافذة الطباعة في Windows بعدها.",
            ),
        )
        worker.start()

    def _on_png_ready(self, png_paths: list) -> None:
        if self._closing:
            return
        if not png_paths:
            self._on_print_failed(t("No pages were rendered.", "لم يتم تجهيز أي صفحة."))
            return
        self._set_printing(
            True,
            t(
                "Choose the printer in the Windows print window. If the driver is set to black & white, press Preferences and pick Color.",
                "اختر الطابعة في نافذة الطباعة. إذا كانت الطابعة مضبوطة على الأبيض والأسود، اضغط «تفضيلات» واختر «ملون».",
            ),
        )
        try:
            result = self._print_pngs_with_dialog([str(path) for path in png_paths])
        except Exception as exc:  # noqa: BLE001 - show the real driver error
            self._on_print_failed(str(exc))
            return
        if result is None:
            self._on_print_cancelled()
            return
        pages, printer_name = result
        self._on_print_done(pages, "", printer_name)

    def _print_pngs_with_dialog(self, png_paths: list[str]) -> tuple[int, str] | None:
        """Show the native Windows print dialog, then print the PNG pages.

        The colour mode is deliberately left to the driver: the pages are
        already rendered in colour (or greyscale), and the user picks the
        printer and its colour setting in the familiar Windows dialog.  This
        avoids the driver-private DEVMODE fields that silently forced B&W.
        """
        opts = self.current_options()
        name = opts.printer or printers.default_printer()

        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setDocName("PrintDesk Studio")
        printer.setCreator("PrintDesk Studio")
        if name:
            printer.setPrinterName(name)
        page_id = QPageSize.PageSizeId.A4 if opts.paper == "A4" else QPageSize.PageSizeId.Letter
        printer.setPageSize(QPageSize(page_id))
        printer.setPageOrientation(
            QPageLayout.Orientation.Landscape
            if opts.orientation == "landscape"
            else QPageLayout.Orientation.Portrait
        )
        printer.setFullPage(True)

        dialog = QPrintDialog(printer, self)
        dialog.setWindowTitle(t("Print", "طباعة"))
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None

        # Keep whatever the user chose in the driver UI (printer, paper, colour).
        printer.setFullPage(True)
        self._set_printing(
            True, t("Sending the pages to the printer…", "جارٍ إرسال الصفحات إلى الطابعة…")
        )
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            pages = sheet_render.print_png_files(
                png_paths, printer, on_page=self._on_png_page
            )
        finally:
            QApplication.restoreOverrideCursor()
        return pages, printer.printerName() or name

    def _on_png_page(self, page: int, total: int) -> None:
        self.print_button.setText(f"{page}/{total}")
        message = t(
            f"Sending page {page} / {total}…", f"جارٍ إرسال الصفحة {page} / {total}…"
        )
        self.banner.show_message(message, "info")
        self.status_changed.emit(message)

    def _set_printing(self, printing: bool, message: str = "") -> None:
        self.print_button.setEnabled(not printing and bool(self.selected))
        self.pdf_button.setEnabled(not printing and bool(self.selected))
        self.preview_button.setEnabled(not printing and bool(self.selected))
        self.print_button.setText(
            t("Print", "طباعة") if not printing else t("Printing…", "جارٍ الطباعة…")
        )
        if message:
            self.banner.show_message(message, "info")
            self.search_status.setText(message)
            self.status_changed.emit(message)

    def _on_print_progress(self, page: int, total: int, message: str) -> None:
        self.print_button.setText(f"{page}/{total}")
        localized = t(
            f"Preparing page {page} / {total}…", f"جارٍ تجهيز الصفحة {page} / {total}…"
        )
        self.banner.show_message(localized, "info")
        self.status_changed.emit(localized)

    def _on_print_done(self, pages: int, note: str = "", printer_name: str = "") -> None:
        self._print_active = False
        self._set_printing(False)
        target = printer_name or self.current_options().printer or t("the printer", "الطابعة")
        message = t(
            f"Sent {pages} sheet(s) to {target}.",
            f"تم إرسال {pages} صفحة إلى {target}.",
        )
        if note:
            message += " " + note
        self.banner.show_message(message, "success", 9000)
        self.search_status.setText(message)
        self.status_changed.emit(message)

    def _on_print_failed(self, message: str) -> None:
        self._print_active = False
        self._set_printing(False)
        self.banner.show_message(message, "error")
        self.search_status.setText(message)
        self.status_changed.emit(message)
        box = QMessageBox(self)
        box.setWindowTitle(t("Print failed", "تعذرت الطباعة"))
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(t("The print job could not be started.", "تعذر بدء مهمة الطباعة."))
        box.setInformativeText(message)
        box.exec()

    def _on_print_cancelled(self) -> None:
        self._print_active = False
        self._set_printing(False)
        self.banner.show_message(
            t("Print job cancelled.", "تم إلغاء مهمة الطباعة."), "warning", 5000
        )
        self.status_changed.emit(t("Print cancelled.", "تم إلغاء الطباعة."))

    def _cleanup_print_session(self) -> None:
        session = self._print_session
        self._print_session = None
        if session is None:
            return
        if paths.is_session_dir(session):
            import shutil

            shutil.rmtree(session, ignore_errors=True)

    def export_pdf(self) -> None:
        if self._busy() or self._printing():
            return
        items = self.selected_items()
        if not items:
            self.banner.show_message(
                t("Select at least one image first.", "حدّد صورة واحدة على الأقل أولاً."), "warning"
            )
            return
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
        suggested = paths.documents_dir() / "PrintDesk_PDF" / f"sheets_{stamp}.pdf"
        filename, _ = QFileDialog.getSaveFileName(
            self,
            t("Save sheets as PDF", "حفظ الصفحات كملف PDF"),
            str(suggested),
            "PDF (*.pdf)",
        )
        if not filename:
            return
        if not filename.lower().endswith(".pdf"):
            filename += ".pdf"

        opts = self.current_options()
        self._save_selected_to_library()
        worker = PdfExportWorker(
            opts,
            [item.path for item in items],
            [item.aspect for item in items],
            filename,
        )
        worker.progress.connect(
            lambda page, total, _message: self.banner.show_message(
                t(
                    f"Exporting page {page} / {total}…",
                    f"جارٍ تصدير الصفحة {page} / {total}…",
                ),
                "info",
            )
        )
        worker.completed.connect(self._on_pdf_done)
        worker.failed.connect(self._on_pdf_failed)
        worker.cancelled.connect(self._on_pdf_cancelled)
        worker.finished.connect(worker.deleteLater)
        worker.finished.connect(lambda w=worker: self._forget_worker("pdf_worker", w))
        self.pdf_worker = worker
        self._set_printing(True, t("Exporting PDF…", "جارٍ تصدير PDF…"))
        worker.start()

    def _on_pdf_failed(self, message: str) -> None:
        self._set_printing(False)
        self.banner.show_message(message, "error")
        self.search_status.setText(message)
        self.status_changed.emit(message)

    def _on_pdf_cancelled(self) -> None:
        self._set_printing(False)
        self.banner.show_message(
            t("PDF export cancelled.", "تم إلغاء تصدير PDF."), "warning", 5000
        )

    def _on_pdf_done(self, filename: str) -> None:
        self._set_printing(False)
        self.banner.show_message(
            t("PDF saved: ", "تم حفظ PDF: ") + filename, "success", 8000
        )
        self.status_changed.emit(t("PDF saved.", "تم حفظ PDF."))
        box = QMessageBox(self)
        box.setWindowTitle(t("PDF saved", "تم حفظ PDF"))
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(t("The sheets were exported to PDF.", "تم تصدير الصفحات إلى PDF."))
        box.setInformativeText(filename)
        open_btn = box.addButton(t("Open PDF", "فتح PDF"), QMessageBox.ButtonRole.AcceptRole)
        folder_btn = box.addButton(
            t("Show folder", "إظهار المجلد"), QMessageBox.ButtonRole.ActionRole
        )
        box.addButton(t("Close", "إغلاق"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() == open_btn:
            import os

            os.startfile(filename)  # noqa: S606
        elif box.clickedButton() == folder_btn:
            paths.open_in_explorer(Path(filename))

    # ------------------------------------------------------------------ #
    # Printers
    # ------------------------------------------------------------------ #
    def refresh_printers(self) -> None:
        current = self.printer_combo.currentData() or self.settings.printer_name
        infos = printers.list_printers()
        self.printer_combo.blockSignals(True)
        self.printer_combo.clear()
        for info in infos:
            self.printer_combo.addItem(info.name, info.name)
            tooltip = info.driver or ""
            if info.port:
                tooltip += f"  ·  {info.port}"
            if info.is_default:
                tooltip += t("  (Windows default)", "  (الافتراضية في ويندوز)")
            self.printer_combo.setItemData(
                self.printer_combo.count() - 1, tooltip, Qt.ItemDataRole.ToolTipRole
            )

        if not infos:
            self.printer_combo.addItem(t("No printers found", "لا توجد طابعات"), "")
            self.printer_hint.setText(
                t("Windows reports no installed printers.", "لا توجد طابعات مثبتة في ويندوز.")
            )
        else:
            index = self.printer_combo.findData(current)
            if index < 0:
                default_name = printers.default_printer()
                index = self.printer_combo.findData(default_name)
            if index < 0:
                index = 0
            self.printer_combo.setCurrentIndex(index)
        self.printer_combo.blockSignals(False)
        self._on_printer_changed()
        self._update_selection_state()

    # ------------------------------------------------------------------ #
    # Shutdown
    # ------------------------------------------------------------------ #
    def shutdown(self) -> None:
        self._closing = True
        self._sync_settings()
        self._flush_library_save()
        for worker in (self.worker, self.print_worker, self.pdf_worker, self.library_worker):
            try:
                if worker is not None and worker.isRunning():
                    worker.cancel()
                    worker.wait(7000)
            except RuntimeError:
                # Qt may have already deleted the C++ object during shutdown.
                pass
        if self.session_dir is not None:
            import shutil

            if paths.is_session_dir(self.session_dir):
                shutil.rmtree(self.session_dir, ignore_errors=True)
            self.session_dir = None
        self._print_active = False
        self._cleanup_print_session()
