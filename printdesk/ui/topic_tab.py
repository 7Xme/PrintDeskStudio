"""Topic generation, Word export and direct printing tab."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .. import paths
from ..config import Settings
from ..core import library, printers
from ..core.ai_models import (
    AUTO_MODEL_VALUES,
    best_free_model,
    provider_for_base,
    provider_label,
)
from ..core.models import SheetOptions, TopicDoc
from ..i18n import TOPIC_LANGUAGES, current_language, t, translator
from ..workers import ModelsWorker, OpenDocWorker, PrintWorker, TopicWorker
from .icons import line_icon
from .preview_html import topic_html
from .theme import ACCENT, BORDER, TEXT_MUTED
from .widgets import (
    Banner,
    EmptyState,
    SectionCard,
    SegmentedControl,
    hline,
    icon_label,
)


class TopicTab(QWidget):
    status_changed = Signal(str)

    def __init__(self, settings: Settings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.current_doc: TopicDoc | None = None
        self.current_path: Path | None = None
        self.raw_text = ""
        self.worker: TopicWorker | None = None
        self.print_worker: PrintWorker | None = None
        self.open_worker: OpenDocWorker | None = None
        self.models_worker: ModelsWorker | None = None
        self._fallback_routes: list[dict[str, str]] = []
        self._busy_flag = False
        self._skip_library = False

        self._build_ui()
        self._load_settings()
        self.refresh_printers()
        self.retranslate()
        translator().changed.connect(self.retranslate)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.generate)

    # ------------------------------------------------------------------ #
    # Layout
    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 12)
        root.setSpacing(16)
        root.addWidget(self._build_side_panel())
        root.addWidget(self._build_preview_panel(), 1)

    def _build_side_panel(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(400)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(12)

        topic_card = SectionCard("Topic", "الموضوع", "sparkle")
        self.topic_edit = QPlainTextEdit()
        self.topic_edit.setFixedHeight(74)
        self.topic_edit.setTabChangesFocus(True)
        topic_card.add_field("Topic / subject", "الموضوع / العنوان", self.topic_edit)

        self.language_combo = QComboBox()
        for code, en, ar in TOPIC_LANGUAGES:
            self.language_combo.addItem(f"{en} — {ar}", code)
        self.language_combo.currentIndexChanged.connect(self._on_language_changed)
        topic_card.add_field("Language", "اللغة", self.language_combo)

        self.length_combo = QComboBox()
        self.length_combo.addItem(t("Short — 3 sections", "قصير — ٣ أقسام"), "short")
        self.length_combo.addItem(t("Standard — 5 sections", "متوسط — ٥ أقسام"), "standard")
        self.length_combo.addItem(t("Long — 7 sections", "طويل — ٧ أقسام"), "long")
        topic_card.add_field("Length", "الطول", self.length_combo)

        self.instructions_edit = QPlainTextEdit()
        self.instructions_edit.setFixedHeight(66)
        self.instructions_edit.setTabChangesFocus(True)
        topic_card.add_field(
            "Extra instructions (optional)",
            "تعليمات إضافية (اختياري)",
            self.instructions_edit,
        )

        self.reuse_local_check = QCheckBox()
        self.reuse_local_check.setChecked(True)
        self.reuse_local_check.setToolTip(
            t(
                "When a similar topic was saved before, it is loaded from the local library instead of Gemini.",
                "عند وجود موضوع مشابه محفوظ سابقاً، يُجلب من المكتبة المحلية بدل Gemini.",
            )
        )
        topic_card.add_widget(self.reuse_local_check)

        generate_row = QHBoxLayout()
        generate_row.setSpacing(8)
        self.generate_button = QPushButton()
        self.generate_button.setProperty("variant", "primary")
        self.generate_button.setMinimumHeight(38)
        self.generate_button.setIcon(line_icon("sparkle", "#FFFFFF", 16))
        self.generate_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.generate_button.clicked.connect(self.generate)
        generate_row.addWidget(self.generate_button, 2)

        self.cancel_button = QPushButton()
        self.cancel_button.setProperty("variant", "danger")
        self.cancel_button.setMinimumHeight(38)
        self.cancel_button.clicked.connect(self.cancel_generation)
        self.cancel_button.setVisible(False)
        generate_row.addWidget(self.cancel_button, 1)
        topic_card.add_layout(generate_row)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)
        topic_card.add_widget(self.progress)

        self.status_label = QLabel()
        self.status_label.setObjectName("Hint")
        self.status_label.setWordWrap(True)
        topic_card.add_widget(self.status_label)
        layout.addWidget(topic_card)

        # -- AI source ----------------------------------------------------- #
        source_card = SectionCard("AI source", "مصدر الذكاء الاصطناعي", "sparkle")
        self.source = SegmentedControl(
            [
                ("automation", "Gemini browser", "متصفح Gemini"),
                ("api", "AI API", "واجهة API"),
            ],
            self.settings.topic_source,
        )
        self.source.changed.connect(self._on_source_changed)
        source_card.add_field("Write topics with", "كتابة المواضيع باستخدام", self.source)

        self.api_preset_combo = QComboBox()
        self.api_preset_combo.addItem(t("Custom", "مخصص"), "custom")
        self.api_preset_combo.addItem("OpenRouter", "openrouter")
        self.api_preset_combo.addItem(t("Google Gemini API", "واجهة Gemini من Google"), "gemini")
        self.api_preset_combo.addItem("OpenAI", "openai")
        self.api_preset_combo.currentIndexChanged.connect(self._on_api_preset)

        self.api_base_edit = QLineEdit()
        self.api_base_edit.setPlaceholderText("https://openrouter.ai/api/v1")
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("sk-or-…")

        self.api_model_combo = QComboBox()
        self.api_model_combo.setEditable(True)
        self.api_model_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.api_model_combo.setMinimumContentsLength(20)
        self.api_model_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        if self.api_model_combo.lineEdit() is not None:
            self.api_model_combo.lineEdit().setPlaceholderText(
                t("auto (best free model)", "تلقائي (أفضل نموذج مجاني)")
            )
        self._reset_model_choices()

        model_row = QWidget()
        model_layout = QHBoxLayout(model_row)
        model_layout.setContentsMargins(0, 0, 0, 0)
        model_layout.setSpacing(6)
        model_layout.addWidget(self.api_model_combo, 1)
        self.fetch_models_button = QPushButton()
        self.fetch_models_button.setProperty("variant", "ghost")
        self.fetch_models_button.setIcon(line_icon("refresh", TEXT_MUTED, 15))
        self.fetch_models_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fetch_models_button.clicked.connect(self.fetch_models)
        model_layout.addWidget(self.fetch_models_button)

        self.free_only_check = QCheckBox()
        self.free_only_check.setChecked(True)

        self.fallback_list = QListWidget()
        self.fallback_list.setFixedHeight(84)
        self.fallback_list.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.fallback_list.itemSelectionChanged.connect(self._update_fallback_buttons)

        self.api_timeout_spin = QSpinBox()
        self.api_timeout_spin.setRange(15, 600)
        self.api_timeout_spin.setSingleStep(15)
        self.api_timeout_spin.setSuffix(t(" s", " ث"))
        self.api_timeout_spin.setValue(self.settings.ai_timeout_s)

        self._api_widgets = [
            source_card.add_field("Provider preset", "مزوّد جاهز", self.api_preset_combo),
            source_card.add_field(
                "API base URL",
                "رابط الـ API",
                self.api_base_edit,
                "OpenAI-compatible URL, without /chat/completions",
                "رابط متوافق مع OpenAI، بدون /chat/completions",
            ),
            source_card.add_field("API key", "مفتاح الـ API", self.api_key_edit),
            source_card.add_field(
                "Model name",
                "اسم النموذج",
                model_row,
                "Leave it on Auto to use the best free model from the provider.",
                "اتركه على «تلقائي» لاستخدام أفضل نموذج مجاني من المزوّد.",
            ),
        ]
        source_card.add_widget(self.free_only_check)
        self._api_widgets.append(self.free_only_check)
        self._api_widgets.append(
            source_card.add_field("Request timeout", "مهلة الطلب", self.api_timeout_spin)
        )
        self._api_widgets.append(
            source_card.add_field(
                "Fallback providers",
                "مزوّدو الاحتياط",
                self.fallback_list,
                "Tried in this order when the primary provider fails. Configure a provider above, press “Add current”, then configure the next one.",
                "تُجرَّب بهذا الترتيب عند فشل المزوّد الأساسي. اضبط مزوّدًا بالأعلى واضغط «إضافة الحالي»، ثم اضبط المزوّد التالي.",
            )
        )

        fallback_buttons = QWidget()
        fallback_buttons_layout = QHBoxLayout(fallback_buttons)
        fallback_buttons_layout.setContentsMargins(0, 0, 0, 0)
        fallback_buttons_layout.setSpacing(6)
        self.add_fallback_button = QPushButton()
        self.add_fallback_button.setProperty("variant", "soft")
        self.add_fallback_button.clicked.connect(self._on_add_fallback)
        fallback_buttons_layout.addWidget(self.add_fallback_button, 1)
        self.remove_fallback_button = QPushButton()
        self.remove_fallback_button.setProperty("variant", "ghost")
        self.remove_fallback_button.clicked.connect(self._on_remove_fallback)
        fallback_buttons_layout.addWidget(self.remove_fallback_button)
        self.up_fallback_button = QPushButton()
        self.up_fallback_button.setProperty("variant", "ghost")
        self.up_fallback_button.clicked.connect(self._on_move_fallback_up)
        fallback_buttons_layout.addWidget(self.up_fallback_button)
        self.edit_fallback_button = QPushButton()
        self.edit_fallback_button.setProperty("variant", "ghost")
        self.edit_fallback_button.clicked.connect(self._on_edit_fallback)
        fallback_buttons_layout.addWidget(self.edit_fallback_button)
        source_card.add_widget(fallback_buttons)
        self._api_widgets.append(fallback_buttons)

        self.auto_fallback_check = QCheckBox()
        self.auto_fallback_check.setChecked(True)
        source_card.add_widget(self.auto_fallback_check)
        self._api_widgets.append(self.auto_fallback_check)

        api_hint = QLabel(
            t(
                "Any OpenAI-compatible API works. The key is stored in the app settings on this PC. "
                "Fetch models to list the provider's free models.",
                "أي API متوافق مع OpenAI يعمل. يُحفظ المفتاح في إعدادات التطبيق على هذا الجهاز. "
                "استخدم «جلب النماذج» لعرض النماذج المجانية من المزوّد.",
            )
        )
        api_hint.setObjectName("Faint")
        api_hint.setWordWrap(True)
        self._api_hint_pair = (
            "Any OpenAI-compatible API works. The key is stored in the app settings on this PC. "
            "Fetch models to list the provider's free models.",
            "أي API متوافق مع OpenAI يعمل. يُحفظ المفتاح في إعدادات التطبيق على هذا الجهاز. "
            "استخدم «جلب النماذج» لعرض النماذج المجانية من المزوّد.",
        )
        self._api_hint_label = api_hint
        source_card.add_widget(api_hint)
        self._api_widgets.append(api_hint)
        layout.addWidget(source_card)

        mode_card = SectionCard("Action", "الإجراء", "play")
        self.mode_group = QButtonGroup(self)
        self.mode_buttons: dict[str, QRadioButton] = {}
        self._mode_hints: dict[str, tuple[QLabel, tuple[str, str]]] = {}
        mode_defs = [
            ("preview", "Preview & choose", "معاينة ثم اختيار",
             "Generate, review the page, then open or print.",
             "أنشئ، راجع الصفحة، ثم افتح أو اطبع."),
            ("open", "Generate & open in Word", "إنشاء وفتح في Word",
             "Open the .docx as soon as it is ready.",
             "افتح ملف Word بمجرد جاهزيته."),
            ("print", "Generate & print directly", "إنشاء وطباعة مباشرة",
             "Send the document straight to the printer.",
             "أرسل المستند مباشرة إلى الطابعة."),
        ]
        self.mode_pairs: dict[str, tuple[str, str]] = {}
        for key, en, ar, hint_en, hint_ar in mode_defs:
            container = QWidget()
            container_layout = QVBoxLayout(container)
            container_layout.setContentsMargins(0, 2, 0, 6)
            container_layout.setSpacing(1)
            radio = QRadioButton()
            self.mode_group.addButton(radio)
            self.mode_buttons[key] = radio
            self.mode_pairs[key] = (en, ar)
            container_layout.addWidget(radio)
            hint = QLabel()
            hint.setObjectName("Faint")
            hint.setWordWrap(True)
            hint.setContentsMargins(26, 0, 0, 0)
            hint.setText(t(hint_en, hint_ar))
            container_layout.addWidget(hint)
            self._mode_hints[key] = (hint, (hint_en, hint_ar))
            mode_card.add_widget(container)
        layout.addWidget(mode_card)

        print_card = SectionCard("Printing", "الطباعة", "printer")
        self.color = SegmentedControl(
            [("color", "Color", "ملون"), ("mono", "Black & white", "أبيض وأسود")],
            self.settings.doc_color_mode,
        )
        print_card.add_field("Colour mode", "وضع الألوان", self.color)

        printer_row = QHBoxLayout()
        printer_row.setSpacing(6)
        self.printer_combo = QComboBox()
        self.printer_combo.setMinimumContentsLength(16)
        self.printer_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.printer_combo.currentIndexChanged.connect(self._on_printer_changed)
        printer_row.addWidget(self.printer_combo, 1)

        refresh_button = QPushButton()
        refresh_button.setProperty("variant", "ghost")
        refresh_button.setFixedSize(32, 32)
        refresh_button.setIcon(line_icon("refresh", TEXT_MUTED, 16))
        refresh_button.clicked.connect(self.refresh_printers)
        printer_row.addWidget(refresh_button)
        print_card.add_layout(printer_row)

        self.printer_hint = QLabel()
        self.printer_hint.setObjectName("Faint")
        self.printer_hint.setWordWrap(True)
        print_card.add_widget(self.printer_hint)

        self.folder_button = QPushButton()
        self.folder_button.setProperty("variant", "ghost")
        self.folder_button.setIcon(line_icon("folder", TEXT_MUTED, 15))
        self.folder_button.clicked.connect(self.open_output_folder)
        print_card.add_widget(self.folder_button)
        layout.addWidget(print_card)

        layout.addStretch(1)
        scroll.setWidget(panel)
        return scroll

    def _build_preview_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(8)
        header.addWidget(icon_label("doc", ACCENT, 17))
        self.preview_title = QLabel()
        self.preview_title.setObjectName("SectionTitle")
        header.addWidget(self.preview_title)

        self.sections_pill = QLabel()
        self.sections_pill.setObjectName("PillMuted")
        self.sections_pill.setVisible(False)
        header.addWidget(self.sections_pill)

        self.words_pill = QLabel()
        self.words_pill.setObjectName("PillMuted")
        self.words_pill.setVisible(False)
        header.addWidget(self.words_pill)
        header.addStretch(1)

        self.raw_button = QPushButton()
        self.raw_button.setProperty("variant", "ghost")
        self.raw_button.setIcon(line_icon("eye", TEXT_MUTED, 15))
        self.raw_button.clicked.connect(self.show_raw)
        header.addWidget(self.raw_button)

        self.reveal_button = QPushButton()
        self.reveal_button.setProperty("variant", "ghost")
        self.reveal_button.setIcon(line_icon("folder", TEXT_MUTED, 15))
        self.reveal_button.clicked.connect(self.reveal_document)
        header.addWidget(self.reveal_button)
        layout.addLayout(header)
        layout.addWidget(hline())

        self.banner = Banner()
        layout.addWidget(self.banner)

        self.stack = QStackedWidget()
        self.empty_state = EmptyState(
            "doc",
            "No document yet",
            "لا يوجد مستند بعد",
            "Write a topic on the left, choose a language, then press Generate. "
            "The AI writes it and PrintDesk formats a print-ready Word file.",
            "اكتب الموضوع على اليسار، اختر اللغة، ثم اضغط «إنشاء». "
            "يكتب الذكاء الاصطناعي المحتوى ويجهّز PrintDesk ملف Word جاهزًا للطباعة.",
        )
        self.stack.addWidget(self.empty_state)

        preview_area = QWidget()
        preview_area.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        preview_area.setStyleSheet("background: #E9EDF3; border-radius: 10px;")
        area_layout = QHBoxLayout(preview_area)
        area_layout.setContentsMargins(18, 18, 18, 18)
        area_layout.setSpacing(0)
        area_layout.addStretch(1)

        self.page_frame = QFrame()
        self.page_frame.setObjectName("PreviewPage")
        self.page_frame.setMaximumWidth(840)
        self.page_frame.setStyleSheet(
            f"QFrame#PreviewPage {{ background: #FFFFFF; border: 1px solid {BORDER}; "
            f"border-radius: 3px; }}"
        )
        page_layout = QVBoxLayout(self.page_frame)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)

        self.browser = QTextBrowser()
        self.browser.setObjectName("DocPreview")
        self.browser.setFrameShape(QFrame.Shape.NoFrame)
        self.browser.setStyleSheet("QTextBrowser { background: transparent; border: none; }")
        self.browser.setOpenExternalLinks(False)
        self.browser.document().setDocumentMargin(46)
        page_layout.addWidget(self.browser)

        shadow = QGraphicsDropShadowEffect(self.page_frame)
        shadow.setBlurRadius(30)
        shadow.setColor(QColor(15, 23, 42, 50))
        shadow.setOffset(0, 6)
        self.page_frame.setGraphicsEffect(shadow)

        area_layout.addWidget(self.page_frame, 12)
        area_layout.addStretch(1)
        self.stack.addWidget(preview_area)
        layout.addWidget(self.stack, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.path_label = QLabel()
        self.path_label.setObjectName("Faint")
        self.path_label.setWordWrap(False)
        footer.addWidget(self.path_label, 1)

        self.regenerate_button = QPushButton()
        self.regenerate_button.setProperty("variant", "ghost")
        self.regenerate_button.setIcon(line_icon("refresh", TEXT_MUTED, 15))
        self.regenerate_button.clicked.connect(self.regenerate)
        footer.addWidget(self.regenerate_button)

        self.open_button = QPushButton()
        self.open_button.setProperty("variant", "soft")
        self.open_button.setIcon(line_icon("external", ACCENT, 15))
        self.open_button.clicked.connect(self.open_in_word)
        footer.addWidget(self.open_button)

        self.print_button = QPushButton()
        self.print_button.setProperty("variant", "primary")
        self.print_button.setIcon(line_icon("printer", "#FFFFFF", 16))
        self.print_button.setMinimumHeight(34)
        self.print_button.clicked.connect(self.print_document)
        footer.addWidget(self.print_button)
        layout.addLayout(footer)

        return panel

    # ------------------------------------------------------------------ #
    # Translation / state
    # ------------------------------------------------------------------ #
    def retranslate(self) -> None:
        self.topic_edit.setPlaceholderText(
            t("e.g. Football / كرة القدم", "مثال: كرة القدم / Football")
        )
        self.instructions_edit.setPlaceholderText(
            t(
                "e.g. for grade 9, formal tone, 600 words, include examples…",
                "مثال: للسنة التاسعة، بأسلوب رسمي، ٦٠٠ كلمة، مع أمثلة…",
            )
        )
        self.generate_button.setText(t("Generate document", "إنشاء المستند"))
        self.cancel_button.setText(t("Cancel", "إلغاء"))
        self.reuse_local_check.setText(
            t("Reuse saved topics for similar phrases", "إعادة استخدام المواضيع المحفوظة للعبارات المشابهة")
        )
        for key, radio in self.mode_buttons.items():
            radio.setText(t(*self.mode_pairs[key]))
        for key, (hint, pair) in self._mode_hints.items():
            hint.setText(t(*pair))
        self.length_combo.setItemText(0, t("Short — 3 sections", "قصير — ٣ أقسام"))
        self.length_combo.setItemText(1, t("Standard — 5 sections", "متوسط — ٥ أقسام"))
        self.length_combo.setItemText(2, t("Long — 7 sections", "طويل — ٧ أقسام"))
        self.api_preset_combo.setItemText(0, t("Custom", "مخصص"))
        self.api_preset_combo.setItemText(2, t("Google Gemini API", "واجهة Gemini من Google"))
        self.api_timeout_spin.setSuffix(t(" s", " ث"))
        self._api_hint_label.setText(t(*self._api_hint_pair))
        self.fetch_models_button.setText(t("Fetch models", "جلب النماذج"))
        self.fetch_models_button.setToolTip(
            t(
                "Fetch the provider's model list and keep the free ones.",
                "جلب قائمة نماذج المزوّد والاحتفاظ بالمجانية منها.",
            )
        )
        self.api_model_combo.setItemText(
            0, t("Auto — best free model", "تلقائي — أفضل نموذج مجاني")
        )
        self.free_only_check.setText(t("Free models only", "النماذج المجانية فقط"))
        self.auto_fallback_check.setText(
            t(
                "If a provider fails, try the next one automatically",
                "إذا فشل مزوّد، جرّب المزوّد التالي تلقائيًا",
            )
        )
        self.add_fallback_button.setText(t("Add current", "إضافة الحالي"))
        self.remove_fallback_button.setText(t("Remove", "إزالة"))
        self.up_fallback_button.setText(t("Up", "أعلى"))
        self.edit_fallback_button.setText(t("Edit", "تحرير"))
        self._refresh_fallback_list()
        self.preview_title.setText(t("Document preview", "معاينة المستند"))
        self.raw_button.setText(t("Raw reply", "الرد الخام"))
        self.reveal_button.setText(t("Output folder", "مجلد الحفظ"))
        self.folder_button.setText(t("Open output folder", "فتح مجلد الحفظ"))
        self.open_button.setText(t("Open in Word", "فتح في Word"))
        self.print_button.setText(t("Print", "طباعة"))
        self.regenerate_button.setText(t("Regenerate", "إعادة الإنشاء"))
        self.empty_state.retranslate()
        if self.current_doc is not None:
            self._update_meta()
        self._update_actions()

    def _load_settings(self) -> None:
        s = self.settings
        index = self.language_combo.findData(s.topic_language)
        if index >= 0:
            self.language_combo.setCurrentIndex(index)
        index = self.length_combo.findData(s.topic_length)
        if index >= 0:
            self.length_combo.setCurrentIndex(index)
        self.instructions_edit.setPlainText(s.topic_instructions)
        self.reuse_local_check.setChecked(s.reuse_saved_topics)
        self.mode_buttons.get(s.topic_mode, self.mode_buttons["preview"]).setChecked(True)
        self.source.set_silent(s.topic_source)
        self.api_base_edit.setText(s.ai_api_base)
        self.api_key_edit.setText(s.ai_api_key)
        self._set_model_value(s.ai_model)
        self.api_timeout_spin.setValue(s.ai_timeout_s)
        self.auto_fallback_check.setChecked(s.ai_fallback_enabled)
        self._fallback_routes = [dict(route) for route in s.ai_fallbacks]
        self._refresh_fallback_list()
        preset = "custom"
        for key, (base, model) in self._api_presets().items():
            if base == s.ai_api_base:
                preset = key
                break
        index = self.api_preset_combo.findData(preset)
        if index >= 0:
            self.api_preset_combo.blockSignals(True)
            self.api_preset_combo.setCurrentIndex(index)
            self.api_preset_combo.blockSignals(False)
        self._on_source_changed()
        self._on_language_changed()

    @staticmethod
    def _api_presets() -> dict[str, tuple[str, str]]:
        from ..core.ai_api import API_PRESETS

        return API_PRESETS

    def _sync_settings(self) -> None:
        s = self.settings
        s.topic_language = self.language_combo.currentData() or "ar"
        s.topic_length = self.length_combo.currentData() or "standard"
        s.topic_instructions = self.instructions_edit.toPlainText().strip()
        s.topic_mode = self._mode()
        s.reuse_saved_topics = self.reuse_local_check.isChecked()
        s.doc_color_mode = self.color.value()
        s.printer_name = self.printer_combo.currentData() or ""
        s.topic_source = self.source.value()
        s.ai_api_base = self.api_base_edit.text().strip().rstrip("/")
        s.ai_api_key = self.api_key_edit.text().strip()
        s.ai_model = self._model_value()
        s.ai_timeout_s = self.api_timeout_spin.value()
        s.ai_fallback_enabled = self.auto_fallback_check.isChecked()
        s.ai_fallbacks = [dict(route) for route in self._fallback_routes]

    def _on_source_changed(self, *_args) -> None:
        is_api = self.source.value() == "api"
        for widget in self._api_widgets:
            widget.setVisible(is_api)
        self._api_hint_label.setVisible(is_api)
        if is_api:
            self.status_label.setText(
                t(
                    "AI API selected — set the base URL and key, keep the model on Auto, then press Generate.",
                    "تم اختيار واجهة API — اضبط الرابط والمفتاح، واترك النموذج على «تلقائي»، ثم اضغط «إنشاء».",
                )
            )

    def _on_api_preset(self, *_args) -> None:
        key = self.api_preset_combo.currentData() or "custom"
        preset = self._api_presets().get(key)
        if preset is None:
            return
        base, model = preset
        self.api_base_edit.setText(base)
        self._set_model_value(model)

    def _mode(self) -> str:
        for key, radio in self.mode_buttons.items():
            if radio.isChecked():
                return key
        return "preview"

    # ------------------------------------------------------------------ #
    # AI model discovery / fallback providers
    # ------------------------------------------------------------------ #
    def _reset_model_choices(self) -> None:
        self.api_model_combo.blockSignals(True)
        self.api_model_combo.clear()
        self.api_model_combo.addItem(
            t("Auto — best free model", "تلقائي — أفضل نموذج مجاني"), "auto"
        )
        self.api_model_combo.setCurrentIndex(0)
        self.api_model_combo.blockSignals(False)

    def _model_value(self) -> str:
        """Return the model id, or ``auto`` for the automatic choice."""
        index = self.api_model_combo.currentIndex()
        text = self.api_model_combo.currentText().strip()
        if index >= 0 and text == self.api_model_combo.itemText(index):
            data = self.api_model_combo.itemData(index)
            if isinstance(data, str) and data.strip():
                return data.strip()
        return text or "auto"

    def _set_model_value(self, value: str) -> None:
        value = (value or "").strip()
        if not value or value.lower() in AUTO_MODEL_VALUES:
            index = self.api_model_combo.findData("auto")
            self.api_model_combo.setCurrentIndex(max(0, index))
            return
        index = self.api_model_combo.findData(value)
        if index < 0:
            self.api_model_combo.addItem(value, value)
            index = self.api_model_combo.count() - 1
        self.api_model_combo.setCurrentIndex(index)

    def _route_label(self, route: dict[str, str]) -> str:
        provider = provider_for_base(route.get("base", ""))
        if provider == "custom":
            host = route.get("base", "").split("//")[-1].split("/")[0]
            label = host or provider_label(provider, current_language())
        else:
            label = provider_label(provider, current_language())
        model = (route.get("model") or "auto").strip()
        if model.lower() in AUTO_MODEL_VALUES:
            model = t("auto", "تلقائي")
        return f"{label} · {model}"

    def _refresh_fallback_list(self) -> None:
        if not hasattr(self, "fallback_list"):
            return
        selected = self.fallback_list.currentRow()
        self.fallback_list.blockSignals(True)
        self.fallback_list.clear()
        for route in self._fallback_routes:
            item = QListWidgetItem(self._route_label(route))
            model = route.get("model") or "auto"
            item.setToolTip(f"{route.get('base', '')}\nmodel: {model}")
            self.fallback_list.addItem(item)
        if 0 <= selected < self.fallback_list.count():
            self.fallback_list.setCurrentRow(selected)
        elif self.fallback_list.count():
            self.fallback_list.setCurrentRow(0)
        self.fallback_list.blockSignals(False)
        self._update_fallback_buttons()

    def _update_fallback_buttons(self) -> None:
        index = self.fallback_list.currentRow()
        has_selection = index >= 0 and index < len(self._fallback_routes)
        self.remove_fallback_button.setEnabled(has_selection)
        self.edit_fallback_button.setEnabled(has_selection)
        self.up_fallback_button.setEnabled(has_selection and index > 0)

    def _on_add_fallback(self) -> None:
        base = self.api_base_edit.text().strip().rstrip("/")
        if not base:
            self.banner.show_message(
                t("Enter an API base URL first.", "أدخل رابط الـ API أولًا."), "warning"
            )
            return
        model = self._model_value()
        route = {
            "label": "",
            "base": base,
            "key": self.api_key_edit.text().strip(),
            "model": model,
        }
        for existing in self._fallback_routes:
            if existing.get("base") == base and existing.get("model") == model:
                self.banner.show_message(
                    t("That provider is already in the list.", "هذا المزوّد موجود في القائمة بالفعل."),
                    "warning",
                )
                return
        self._fallback_routes.append(route)
        self._refresh_fallback_list()
        self.fallback_list.setCurrentRow(len(self._fallback_routes) - 1)
        self.banner.show_message(
            t("Fallback provider added.", "تمت إضافة مزوّد الاحتياط."), "success", 5000
        )

    def _on_remove_fallback(self) -> None:
        index = self.fallback_list.currentRow()
        if 0 <= index < len(self._fallback_routes):
            self._fallback_routes.pop(index)
            self._refresh_fallback_list()

    def _on_move_fallback_up(self) -> None:
        index = self.fallback_list.currentRow()
        if 1 <= index < len(self._fallback_routes):
            self._fallback_routes[index - 1], self._fallback_routes[index] = (
                self._fallback_routes[index],
                self._fallback_routes[index - 1],
            )
            self._refresh_fallback_list()
            self.fallback_list.setCurrentRow(index - 1)

    def _on_edit_fallback(self) -> None:
        index = self.fallback_list.currentRow()
        if not (0 <= index < len(self._fallback_routes)):
            return
        route = self._fallback_routes.pop(index)
        self.api_base_edit.setText(route.get("base", ""))
        self.api_key_edit.setText(route.get("key", ""))
        self._set_model_value(route.get("model") or "auto")
        self._refresh_fallback_list()
        self.banner.show_message(
            t(
                "Loaded into the fields above. Press “Add current” when done editing.",
                "تم التحميل في الحقول أعلاه. اضغط «إضافة الحالي» بعد الانتهاء.",
            ),
            "info",
            7000,
        )

    def fetch_models(self) -> None:
        if self._worker_running(self.models_worker):
            return
        base = self.api_base_edit.text().strip().rstrip("/")
        key = self.api_key_edit.text().strip()
        if not base:
            self.banner.show_message(
                t("Enter an API base URL first.", "أدخل رابط الـ API أولًا."), "warning"
            )
            return
        provider = provider_for_base(base)
        if provider == "gemini" and not key:
            self.banner.show_message(
                t(
                    "Gemini needs an API key to fetch its model list.",
                    "تحتاج Gemini إلى مفتاح API لجلب قائمة النماذج.",
                ),
                "warning",
            )
            return

        worker = ModelsWorker(
            base,
            key,
            timeout=min(35, max(15, self.api_timeout_spin.value())),
            free_only=self.free_only_check.isChecked(),
        )
        worker.completed.connect(self._on_models_fetched)
        worker.failed.connect(self._on_models_failed)
        worker.finished.connect(lambda w=worker: self._forget_worker("models_worker", w))
        worker.finished.connect(worker.deleteLater)
        self.models_worker = worker
        self._set_fetching(True)
        self.banner.show_message(
            t(
                f"Fetching models from {provider_label(provider)}…",
                f"جارٍ جلب النماذج من {provider_label(provider, 'ar')}…",
            ),
            "info",
        )
        self.status_label.setText(t("Fetching model list…", "جارٍ جلب قائمة النماذج…"))
        worker.start()

    def _set_fetching(self, busy: bool) -> None:
        self.fetch_models_button.setEnabled(not busy)
        self.fetch_models_button.setText(
            t("Fetching…", "جارٍ الجلب…") if busy else t("Fetch models", "جلب النماذج")
        )

    def _on_models_fetched(self, models: list) -> None:
        self._set_fetching(False)
        if not models:
            self.banner.show_message(
                t(
                    "No matching models were found. Try another provider or untick “Free models only”.",
                    "لم يتم العثور على نماذج مطابقة. جرّب مزوّدًا آخر أو أزل تحديد «النماذج المجانية فقط».",
                ),
                "warning",
            )
            return

        current = self._model_value()
        self.api_model_combo.blockSignals(True)
        self.api_model_combo.clear()
        self.api_model_combo.addItem(
            t("Auto — best free model", "تلقائي — أفضل نموذج مجاني"), "auto"
        )
        for model in models:
            index = self.api_model_combo.count()
            self.api_model_combo.addItem(model.display(), model.id)
            tooltip = f"{model.name}\n{model.id}"
            if model.note:
                tooltip += f"\n{model.note}"
            if model.context_label:
                tooltip += f"\n{model.context_label}"
            self.api_model_combo.setItemData(
                index, tooltip, Qt.ItemDataRole.ToolTipRole
            )
        target = self.api_model_combo.findData(current)
        if target < 0 and current and current.lower() not in AUTO_MODEL_VALUES:
            self.api_model_combo.addItem(current, current)
            target = self.api_model_combo.count() - 1
        self.api_model_combo.setCurrentIndex(max(0, target))
        self.api_model_combo.blockSignals(False)

        best = best_free_model(models) or models[0]
        message = t(
            f"Found {len(models)} model(s). Best free choice: {best.id}",
            f"تم العثور على {len(models)} نموذجًا. أفضل خيار مجاني: {best.id}",
        )
        self.banner.show_message(message, "success", 9000)
        self.status_label.setText(message)

    def _on_models_failed(self, message: str) -> None:
        self._set_fetching(False)
        self.banner.show_message(message, "error")
        self.status_label.setText(message)

    def _on_language_changed(self, *_args) -> None:
        language = self.language_combo.currentData() or "ar"
        rtl = language == "ar"
        direction = Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight
        for edit in (self.topic_edit, self.instructions_edit):
            edit.setLayoutDirection(direction)
            option = edit.document().defaultTextOption()
            option.setTextDirection(
                Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight
            )
            edit.document().setDefaultTextOption(option)

    def _on_printer_changed(self, *_args) -> None:
        name = self.printer_combo.currentData() or ""
        self.settings.printer_name = name
        if not name:
            self.printer_hint.setText(t("No printer selected.", "لم يتم اختيار طابعة."))
            return
        info = next((p for p in printers.list_printers() if p.name == name), None)
        if info and info.driver:
            text = info.driver
            if info.port:
                text += f" · {info.port}"
            self.printer_hint.setText(text)
        else:
            self.printer_hint.setText(name)

    @staticmethod
    def _worker_running(worker) -> bool:
        """``isRunning()`` that tolerates a worker deleted by ``deleteLater``."""
        if worker is None:
            return False
        try:
            return worker.isRunning()
        except RuntimeError:
            # shiboken raises once Qt has destroyed the underlying C++ object.
            return False

    def _forget_worker(self, name: str, worker) -> None:
        """Drop a stale worker reference before Qt deletes the C++ object."""
        if getattr(self, name) is worker:
            setattr(self, name, None)

    def _update_actions(self) -> None:
        has_doc = self.current_doc is not None and self.current_path is not None
        busy = self._busy_flag or self._worker_running(self.print_worker)
        self.open_button.setEnabled(has_doc and not busy)
        self.print_button.setEnabled(has_doc and not busy)
        self.reveal_button.setEnabled(has_doc)
        self.regenerate_button.setEnabled(not busy)
        self.raw_button.setEnabled(bool(self.raw_text))
        if has_doc and self.current_path is not None:
            self.path_label.setText(self.current_path.name)
            self.path_label.setToolTip(str(self.current_path))
        else:
            self.path_label.clear()

    def _update_meta(self) -> None:
        if self.current_doc is None:
            self.sections_pill.setVisible(False)
            self.words_pill.setVisible(False)
            return
        self.sections_pill.setVisible(True)
        self.words_pill.setVisible(True)
        self.sections_pill.setText(
            f"{len(self.current_doc.sections)} " + t("sections", "قسم")
        )
        self.words_pill.setText(
            f"{self.current_doc.word_count} " + t("words", "كلمة")
        )

    # ------------------------------------------------------------------ #
    # Generation
    # ------------------------------------------------------------------ #
    def generate(self) -> None:
        if self._busy_flag:
            return
        topic = self.topic_edit.toPlainText().strip()
        if not topic:
            self.banner.show_message(
                t("Please write a topic first.", "يرجى كتابة الموضوع أولاً."), "warning"
            )
            self.topic_edit.setFocus()
            return

        self._sync_settings()
        self.settings.save()
        language = self.settings.topic_language

        # Local library first: a similar phrase was generated before.
        # "Regenerate" sets _skip_library so the user really gets a new text.
        local = None
        if self.reuse_local_check.isChecked() and not self._skip_library:
            try:
                local = library.load_topic(topic, paper=self.settings.paper)
            except Exception:  # noqa: BLE001 - a broken folder must not block generation
                local = None
        if local is not None:
            document, path = local
            self._finish_document(document, path, local=True)
            return

        worker = TopicWorker(
            self.settings,
            topic,
            language,
            self.settings.topic_length,
            self.settings.topic_instructions,
            self.settings.topics_dir,
            source=self.settings.topic_source,
        )
        worker.status.connect(self._on_status)
        worker.completed.connect(self._on_completed)
        worker.failed.connect(self._on_failed)
        worker.cancelled.connect(self._on_cancelled)
        worker.finished.connect(lambda w=worker: self._forget_worker("worker", w))
        worker.finished.connect(worker.deleteLater)
        self.worker = worker
        self._set_busy(True)
        if self.settings.topic_source == "api":
            banner_text = t(
                "Asking the AI API to write the topic…",
                "جارٍ طلب كتابة الموضوع من واجهة الـ API…",
            )
        else:
            banner_text = t(
                "Opening Gemini and writing the topic… This usually takes 15–40 seconds.",
                "جارٍ فتح Gemini وكتابة الموضوع… يستغرق عادة ١٥–٤٠ ثانية.",
            )
        self.banner.show_message(banner_text, "info")
        self.status_label.setText(t("Starting…", "جارٍ البدء…"))
        worker.start()

    def regenerate(self) -> None:
        """Force a fresh AI generation, ignoring the local library."""
        self._skip_library = True
        try:
            self.generate()
        finally:
            self._skip_library = False

    def cancel_generation(self) -> None:
        if self._worker_running(self.worker):
            self.worker.cancel()
            self.cancel_button.setEnabled(False)
            self.cancel_button.setText(t("Cancelling…", "جارٍ الإلغاء…"))
            self.status_label.setText(t("Stopping…", "جارٍ التوقف…"))

    def _set_busy(self, busy: bool) -> None:
        self._busy_flag = busy
        self.generate_button.setEnabled(not busy)
        self.generate_button.setText(
            t("Generating…", "جارٍ الإنشاء…") if busy else t("Generate document", "إنشاء المستند")
        )
        self.cancel_button.setVisible(busy)
        self.cancel_button.setEnabled(True)
        self.cancel_button.setText(t("Cancel", "إلغاء"))
        self.progress.setVisible(busy)
        self.topic_edit.setEnabled(not busy)
        self.language_combo.setEnabled(not busy)
        self.length_combo.setEnabled(not busy)
        self.instructions_edit.setEnabled(not busy)
        self._update_actions()

    def _on_status(self, message: str) -> None:
        self.status_label.setText(message)
        self.status_changed.emit(message)

    def _on_completed(self, document: TopicDoc, path: str) -> None:
        self._busy_flag = False
        self._set_busy(False)
        self._finish_document(document, path, local=False)

    def _finish_document(self, document: TopicDoc, path: str | Path, *, local: bool) -> None:
        self.current_doc = document
        self.current_path = Path(path)
        self.raw_text = document.raw_text
        self._render_document()
        self._update_actions()
        name = self.current_path.name
        if local:
            self.banner.show_message(
                t("Loaded from the local library: ", "تم الجلب من المكتبة المحلية: ") + name,
                "success",
                9000,
            )
            self.status_label.setText(
                t("Library folder: ", "مجلد المكتبة: ") + str(self.current_path.parent)
            )
            self.status_changed.emit(
                t("Topic loaded from the local library.", "تم جلب الموضوع من المكتبة المحلية.")
            )
        else:
            self.banner.show_message(
                t("Document ready: ", "المستند جاهز: ") + name, "success", 9000
            )
            self.status_label.setText(
                t("Saved to ", "تم الحفظ في ") + str(self.current_path.parent)
            )
            self.status_changed.emit(t("Document generated.", "تم إنشاء المستند."))

        mode = self._mode()
        if mode == "open":
            QTimer.singleShot(250, self.open_in_word)
        elif mode == "print":
            QTimer.singleShot(350, self.print_document)

    def _on_failed(self, message: str) -> None:
        self._busy_flag = False
        self._set_busy(False)
        self.banner.show_message(message, "error")
        self.status_label.setText(message)
        self.status_changed.emit(message)
        if self.current_doc is None:
            self.stack.setCurrentIndex(0)

    def _on_cancelled(self) -> None:
        self._busy_flag = False
        self._set_busy(False)
        self.banner.show_message(
            t("Generation cancelled.", "تم إلغاء الإنشاء."), "warning", 5000
        )
        self.status_label.setText(t("Cancelled.", "تم الإلغاء."))

    def _render_document(self) -> None:
        if self.current_doc is None:
            self.stack.setCurrentIndex(0)
            return
        rtl = self.current_doc.language == "ar"
        self.browser.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight
        )
        option = self.browser.document().defaultTextOption()
        option.setTextDirection(
            Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight
        )
        self.browser.document().setDefaultTextOption(option)
        self.browser.setHtml(topic_html(self.current_doc))
        self.browser.verticalScrollBar().setValue(0)
        self._update_meta()
        self.stack.setCurrentIndex(1)

    # ------------------------------------------------------------------ #
    # Actions
    # ------------------------------------------------------------------ #
    def open_in_word(self) -> None:
        if self.current_path is None or not self.current_path.is_file():
            return
        if self._worker_running(self.open_worker):
            return
        self.banner.show_message(
            t("Opening the document in Word…", "جارٍ فتح المستند في Word…"), "info"
        )
        worker = OpenDocWorker(str(self.current_path))
        worker.completed.connect(self._on_open_done)
        worker.failed.connect(
            lambda message: self.banner.show_message(message, "error")
        )
        worker.finished.connect(lambda w=worker: self._forget_worker("open_worker", w))
        worker.finished.connect(worker.deleteLater)
        self.open_worker = worker
        worker.start()

    def _on_open_done(self, used_word: bool) -> None:
        if used_word:
            self.banner.show_message(
                t("Opened in Microsoft Word.", "تم الفتح في Microsoft Word."), "success", 5000
            )
        else:
            self.banner.show_message(
                t(
                    "Opened with the default .docx application.",
                    "تم الفتح بالتطبيق الافتراضي لملفات Word.",
                ),
                "info",
                5000,
            )

    def print_document(self) -> None:
        if self.current_path is None or not self.current_path.is_file():
            return
        if self._worker_running(self.print_worker):
            return
        printer = self.printer_combo.currentData() or ""
        if not printer:
            self.banner.show_message(
                t("No printer selected.", "لم يتم اختيار طابعة."), "error"
            )
            return

        mono = self.color.value() == "mono"
        details = (
            self.current_path.name
            + "\n"
            + t("Printer: ", "الطابعة: ")
            + printer
            + "\n"
            + t("Colour: ", "الألوان: ")
            + (t("Black & white", "أبيض وأسود") if mono else t("Color", "ملون"))
        )
        box = QMessageBox(self)
        box.setWindowTitle(t("Print document", "طباعة المستند"))
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(t("Send this document to the printer?", "إرسال هذا المستند إلى الطابعة؟"))
        box.setInformativeText(details)
        print_btn = box.addButton(t("Print", "طباعة"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(t("Cancel", "إلغاء"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() != print_btn:
            return

        self._sync_settings()
        self.settings.save()
        options = SheetOptions(
            paper=self.settings.paper,
            orientation=self.settings.orientation,
            color_mode="mono" if mono else "color",
            printer=printer,
        )
        worker = PrintWorker(
            kind="docx",
            options=options,
            docx_path=str(self.current_path),
            mono=mono,
        )
        worker.completed.connect(self._on_print_done)
        worker.failed.connect(self._on_print_failed)
        worker.cancelled.connect(self._on_print_cancelled)
        worker.finished.connect(lambda w=worker: self._forget_worker("print_worker", w))
        worker.finished.connect(worker.deleteLater)
        self.print_worker = worker
        self.print_button.setEnabled(False)
        self.print_button.setText(t("Printing…", "جارٍ الطباعة…"))
        self.banner.show_message(
            t("Sending the document to Word…", "جارٍ إرسال المستند إلى Word…"), "info"
        )
        worker.start()

    def _on_print_done(self, pages: int, note: str) -> None:
        self.print_button.setEnabled(True)
        self.print_button.setText(t("Print", "طباعة"))
        message = t(
            "The document was sent to the printer.", "تم إرسال المستند إلى الطابعة."
        )
        if note:
            message += " " + note
        self.banner.show_message(message, "success", 9000)
        self.status_changed.emit(message)
        self._update_actions()

    def _on_print_failed(self, message: str) -> None:
        self.print_button.setEnabled(True)
        self.print_button.setText(t("Print", "طباعة"))
        self.banner.show_message(message, "error")
        box = QMessageBox(self)
        box.setWindowTitle(t("Print failed", "فشلت الطباعة"))
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(t("The document could not be printed.", "تعذرت طباعة المستند."))
        box.setInformativeText(message)
        box.exec()
        self._update_actions()

    def _on_print_cancelled(self) -> None:
        self.print_button.setEnabled(True)
        self.print_button.setText(t("Print", "طباعة"))
        self.banner.show_message(
            t("Print job cancelled.", "تم إلغاء مهمة الطباعة."), "warning", 5000
        )
        self._update_actions()

    def reveal_document(self) -> None:
        if self.current_path is not None and self.current_path.exists():
            paths.open_in_explorer(self.current_path)
        else:
            folder = library.topics_root()
            folder.mkdir(parents=True, exist_ok=True)
            paths.open_in_explorer(folder)

    def open_output_folder(self) -> None:
        folder = library.topics_root()
        folder.mkdir(parents=True, exist_ok=True)
        paths.open_in_explorer(folder)

    def show_raw(self) -> None:
        if not self.raw_text:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(t("Raw AI reply", "رد الذكاء الاصطناعي الخام"))
        dialog.resize(760, 600)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(14, 14, 14, 12)
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setPlainText(self.raw_text)
        view.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        layout.addWidget(view, 1)
        close = QPushButton(t("Close", "إغلاق"))
        close.clicked.connect(dialog.accept)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(close)
        layout.addLayout(row)
        dialog.exec()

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
                tooltip += f" · {info.port}"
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
                index = self.printer_combo.findData(printers.default_printer())
            if index < 0:
                index = 0
            self.printer_combo.setCurrentIndex(index)
        self.printer_combo.blockSignals(False)
        self._on_printer_changed()
        self._update_actions()

    # ------------------------------------------------------------------ #
    def shutdown(self) -> None:
        self._sync_settings()
        for worker in (self.worker, self.models_worker, self.print_worker, self.open_worker):
            if not self._worker_running(worker):
                continue
            try:
                worker.cancel()
                worker.wait(7000)
            except RuntimeError:
                # Qt may delete the C++ object while we are shutting down.
                pass
