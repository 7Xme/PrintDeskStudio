"""Application settings dialog (browser, search, folders, maintenance)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .. import paths
from ..config import Settings
from ..core import chrome
from ..i18n import t, translator
from .icons import line_icon
from .theme import ACCENT, TEXT_MUTED
from .widgets import SectionCard, hline, icon_label, repolish


class SettingsDialog(QDialog):
    """Edits a copy of the settings; :meth:`values` returns the result."""

    def __init__(self, settings: Settings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._draft = Settings.from_dict(settings.to_dict())
        self._source = settings
        self.setWindowTitle(t("Settings", "الإعدادات"))
        self.setModal(True)
        self.resize(660, 680)
        self.setMinimumWidth(600)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(9)
        header.addWidget(icon_label("settings", ACCENT, 19))
        title = QLabel(t("Settings", "الإعدادات"))
        title.setObjectName("SectionTitle")
        header.addWidget(title)
        header.addStretch(1)
        self.browser_state = QLabel()
        self.browser_state.setObjectName("PillMuted")
        header.addWidget(self.browser_state)
        root.addLayout(header)
        root.addWidget(hline())

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 2, 6, 2)
        body_layout.setSpacing(12)

        # -- general ------------------------------------------------------- #
        general = SectionCard("General", "عام", "settings")
        self.language_combo = QComboBox()
        self.language_combo.addItem("English", "en")
        self.language_combo.addItem("العربية", "ar")
        index = self.language_combo.findData(self._draft.ui_language)
        if index >= 0:
            self.language_combo.setCurrentIndex(index)
        general.add_field(
            "Interface language",
            "لغة الواجهة",
            self.language_combo,
            "The interface updates immediately after saving.",
            "تتغير الواجهة فورًا بعد الحفظ.",
        )

        self.output_edit = QLineEdit(self._draft.topic_output_dir)
        self.output_edit.setClearButtonEnabled(True)
        output_row = QWidget()
        output_layout = QHBoxLayout(output_row)
        output_layout.setContentsMargins(0, 0, 0, 0)
        output_layout.setSpacing(6)
        output_layout.addWidget(self.output_edit, 1)
        browse_output = QPushButton(t("Browse…", "استعراض…"))
        browse_output.setProperty("variant", "ghost")
        browse_output.clicked.connect(self._browse_output)
        output_layout.addWidget(browse_output)
        general.add_field(
            "Documents folder",
            "مجلد المستندات",
            output_row,
            "Generated .docx files are saved here.",
            "تُحفظ ملفات Word الناتجة هنا.",
        )
        body_layout.addWidget(general)

        # -- browser ------------------------------------------------------- #
        browser_card = SectionCard("Automation browser", "متصفح الأتمتة", "browser")
        self.channel_combo = QComboBox()
        self.channel_combo.addItem(t("Automatic", "تلقائي"), "auto")
        self.channel_combo.addItem("Google Chrome", "chrome")
        self.channel_combo.addItem("Microsoft Edge", "msedge")
        self.channel_combo.addItem(t("Playwright Chromium", "Chromium من Playwright"), "chromium")
        index = self.channel_combo.findData(self._draft.chrome_channel)
        if index >= 0:
            self.channel_combo.setCurrentIndex(index)
        browser_card.add_field("Browser", "المتصفح", self.channel_combo)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem(
            t("Hidden (fast, no window)", "مخفي (أسرع، بدون نافذة)"), True
        )
        self.mode_combo.addItem(
            t("Visible window (see everything)", "نافذة مرئية (لمتابعة كل خطوة)"), False
        )
        self.mode_combo.setCurrentIndex(0 if self._draft.headless else 1)
        browser_card.add_field(
            "Automation mode",
            "وضع التشغيل",
            self.mode_combo,
            "If a site shows a consent page or CAPTCHA, open the visible browser once.",
            "إذا ظهرت صفحة موافقة أو CAPTCHA، افتح المتصفح المرئي مرة واحدة.",
        )

        self.profile_edit = QLineEdit(self._draft.chrome_profile_dir)
        self.profile_edit.setClearButtonEnabled(True)
        profile_row = QWidget()
        profile_layout = QHBoxLayout(profile_row)
        profile_layout.setContentsMargins(0, 0, 0, 0)
        profile_layout.setSpacing(6)
        profile_layout.addWidget(self.profile_edit, 1)
        browse_profile = QPushButton(t("Browse…", "استعراض…"))
        browse_profile.setProperty("variant", "ghost")
        browse_profile.clicked.connect(self._browse_profile)
        profile_layout.addWidget(browse_profile)
        browser_card.add_field(
            "Chrome profile folder",
            "مجلد ملف تعريف Chrome",
            profile_row,
            "Keeps cookies and sign-ins between runs. Use a dedicated folder.",
            "يحفظ ملفات تعريف الارتباط وتسجيلات الدخول بين التشغيلات. استخدم مجلدًا مخصصًا.",
        )

        setup_row = QWidget()
        setup_layout = QHBoxLayout(setup_row)
        setup_layout.setContentsMargins(0, 2, 0, 0)
        setup_layout.setSpacing(8)
        self.open_browser_button = QPushButton(
            t("Setup / open visible Chrome", "إعداد / فتح Chrome مرئي")
        )
        self.open_browser_button.setProperty("variant", "soft")
        self.open_browser_button.setIcon(line_icon("external", ACCENT, 15))
        self.open_browser_button.clicked.connect(self._open_visible_chrome)
        setup_layout.addWidget(self.open_browser_button, 1)
        self.open_profile_folder_button = QPushButton(
            t("Profile folder", "مجلد الملف الشخصي")
        )
        self.open_profile_folder_button.setProperty("variant", "ghost")
        self.open_profile_folder_button.setIcon(line_icon("folder", TEXT_MUTED, 15))
        self.open_profile_folder_button.clicked.connect(self._open_profile_folder)
        setup_layout.addWidget(self.open_profile_folder_button)
        browser_card.add_widget(setup_row)

        self.close_browser_button = QPushButton(
            t("Close the automation Chrome window", "إغلاق نافذة Chrome الخاصة بالأتمتة")
        )
        self.close_browser_button.setProperty("variant", "ghost")
        self.close_browser_button.setIcon(line_icon("close", TEXT_MUTED, 14))
        self.close_browser_button.setToolTip(
            t(
                "Use this if Chrome is holding the profile open and searches cannot start.",
                "استخدم هذا إذا كان Chrome يحتفظ بملف التعريف ويمنع بدء البحث.",
            )
        )
        self.close_browser_button.clicked.connect(self._close_automation_browser)
        browser_card.add_widget(self.close_browser_button)

        self.browser_hint = QLabel()
        self.browser_hint.setObjectName("Faint")
        self.browser_hint.setWordWrap(True)
        browser_card.add_widget(self.browser_hint)
        body_layout.addWidget(browser_card)

        # -- search -------------------------------------------------------- #
        search_card = SectionCard("Image search", "البحث عن الصور", "search")
        self.engine_combo = QComboBox()
        self.engine_combo.addItem(t("Automatic (Google → Bing)", "تلقائي (Google ← Bing)"), "auto")
        self.engine_combo.addItem("Google Images", "google")
        self.engine_combo.addItem("Bing Images", "bing")
        index = self.engine_combo.findData(self._draft.search_engine)
        if index >= 0:
            self.engine_combo.setCurrentIndex(index)
        search_card.add_field("Default search engine", "محرك البحث الافتراضي", self.engine_combo)

        self.min_px_spin = QSpinBox()
        self.min_px_spin.setRange(80, 1200)
        self.min_px_spin.setSingleStep(20)
        self.min_px_spin.setSuffix(" px")
        self.min_px_spin.setValue(self._draft.min_image_px)

        self.max_mb_spin = QSpinBox()
        self.max_mb_spin.setRange(1, 60)
        self.max_mb_spin.setSuffix(" MB")
        self.max_mb_spin.setValue(self._draft.max_image_mb)
        search_card.add_row(self.min_px_spin, self.max_mb_spin)

        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(10, 180)
        self.timeout_spin.setSuffix(t(" s", " ث"))
        self.timeout_spin.setValue(self._draft.nav_timeout_s)

        self.gemini_timeout_spin = QSpinBox()
        self.gemini_timeout_spin.setRange(30, 600)
        self.gemini_timeout_spin.setSingleStep(15)
        self.gemini_timeout_spin.setSuffix(t(" s", " ث"))
        self.gemini_timeout_spin.setValue(self._draft.gemini_timeout_s)
        search_card.add_row(self.timeout_spin, self.gemini_timeout_spin)

        self.safe_search_check = QCheckBox(t("Safe search", "البحث الآمن"))
        self.safe_search_check.setChecked(self._draft.safe_search)
        search_card.add_widget(self.safe_search_check)

        self.auto_visible_check = QCheckBox(
            t(
                "Show the browser automatically when a site blocks the automation",
                "إظهار المتصفح تلقائيًا عندما يمنع الموقع الأتمتة",
            )
        )
        self.auto_visible_check.setChecked(self._draft.show_browser_on_block)
        search_card.add_widget(self.auto_visible_check)

        self.block_gemini_images_check = QCheckBox(
            t(
                "Skip images on Gemini (faster loading)",
                "تجاهل الصور في Gemini (تحميل أسرع)",
            )
        )
        self.block_gemini_images_check.setChecked(self._draft.block_gemini_images)
        search_card.add_widget(self.block_gemini_images_check)
        body_layout.addWidget(search_card)

        # -- maintenance --------------------------------------------------- #
        maintenance = SectionCard("Maintenance", "الصيانة", "folder")
        maintenance_row = QWidget()
        maintenance_layout = QHBoxLayout(maintenance_row)
        maintenance_layout.setContentsMargins(0, 0, 0, 0)
        maintenance_layout.setSpacing(8)
        clear_button = QPushButton(t("Clear temp cache", "مسح الملفات المؤقتة"))
        clear_button.setProperty("variant", "danger")
        clear_button.setIcon(line_icon("trash", TEXT_MUTED, 15))
        clear_button.clicked.connect(self._clear_temp)
        maintenance_layout.addWidget(clear_button)

        logs_button = QPushButton(t("Open log folder", "فتح مجلد السجلات"))
        logs_button.setProperty("variant", "ghost")
        logs_button.setIcon(line_icon("folder", TEXT_MUTED, 15))
        logs_button.clicked.connect(lambda: paths.open_in_explorer(paths.LOG_DIR))
        maintenance_layout.addWidget(logs_button)
        maintenance_layout.addStretch(1)
        maintenance.add_widget(maintenance_row)

        self.temp_label = QLabel()
        self.temp_label.setObjectName("Faint")
        self.temp_label.setWordWrap(True)
        maintenance.add_widget(self.temp_label)
        body_layout.addWidget(maintenance)

        body_layout.addStretch(1)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)

        root.addWidget(hline())
        footer = QHBoxLayout()
        footer.setSpacing(8)
        self.reset_button = QPushButton(t("Restore defaults", "استعادة الافتراضي"))
        self.reset_button.setProperty("variant", "ghost")
        self.reset_button.clicked.connect(self._restore_defaults)
        footer.addWidget(self.reset_button)
        footer.addStretch(1)

        cancel_button = QPushButton(t("Cancel", "إلغاء"))
        cancel_button.clicked.connect(self.reject)
        footer.addWidget(cancel_button)

        self.save_button = QPushButton(t("Save settings", "حفظ الإعدادات"))
        self.save_button.setProperty("variant", "primary")
        self.save_button.setIcon(line_icon("check", "#FFFFFF", 16))
        self.save_button.setMinimumHeight(34)
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self._save)
        footer.addWidget(self.save_button)
        root.addLayout(footer)

        translator().changed.connect(self.retranslate)
        self.retranslate()
        self._refresh_browser_state()
        self._refresh_temp_state()

    # ------------------------------------------------------------------ #
    # Values
    # ------------------------------------------------------------------ #
    def values(self) -> Settings:
        draft = self._draft
        draft.ui_language = self.language_combo.currentData() or "en"
        draft.topic_output_dir = self.output_edit.text().strip() or str(paths.DEFAULT_TOPICS_DIR)
        draft.chrome_channel = self.channel_combo.currentData() or "auto"
        draft.headless = bool(self.mode_combo.currentData())
        draft.chrome_profile_dir = self.profile_edit.text().strip() or str(
            paths.DEFAULT_CHROME_PROFILE
        )
        draft.search_engine = self.engine_combo.currentData() or "auto"
        draft.min_image_px = self.min_px_spin.value()
        draft.max_image_mb = self.max_mb_spin.value()
        draft.nav_timeout_s = self.timeout_spin.value()
        draft.gemini_timeout_s = self.gemini_timeout_spin.value()
        draft.safe_search = self.safe_search_check.isChecked()
        draft.show_browser_on_block = self.auto_visible_check.isChecked()
        draft.block_gemini_images = self.block_gemini_images_check.isChecked()
        return draft.normalize()

    def _apply_to_source(self) -> None:
        for field_name in self._draft.to_dict():
            setattr(self._source, field_name, getattr(self._draft, field_name))

    # ------------------------------------------------------------------ #
    # Slots
    # ------------------------------------------------------------------ #
    def _save(self) -> None:
        self._apply_to_source()
        self._source.save()
        self.accept()

    def _restore_defaults(self) -> None:
        defaults = Settings()
        defaults.chrome_profile_dir = self._draft.chrome_profile_dir
        defaults.topic_output_dir = self._draft.topic_output_dir
        defaults.ui_language = self._draft.ui_language
        self._draft = defaults

        self.language_combo.setCurrentIndex(
            max(0, self.language_combo.findData(defaults.ui_language))
        )
        self.output_edit.setText(defaults.topic_output_dir)
        self.channel_combo.setCurrentIndex(
            max(0, self.channel_combo.findData(defaults.chrome_channel))
        )
        self.mode_combo.setCurrentIndex(0 if defaults.headless else 1)
        self.profile_edit.setText(defaults.chrome_profile_dir)
        self.engine_combo.setCurrentIndex(
            max(0, self.engine_combo.findData(defaults.search_engine))
        )
        self.min_px_spin.setValue(defaults.min_image_px)
        self.max_mb_spin.setValue(defaults.max_image_mb)
        self.timeout_spin.setValue(defaults.nav_timeout_s)
        self.gemini_timeout_spin.setValue(defaults.gemini_timeout_s)
        self.safe_search_check.setChecked(defaults.safe_search)
        self.auto_visible_check.setChecked(defaults.show_browser_on_block)
        self.block_gemini_images_check.setChecked(defaults.block_gemini_images)
        self._refresh_browser_state()

    def _browse_output(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, t("Choose documents folder", "اختر مجلد المستندات"), self.output_edit.text()
        )
        if folder:
            self.output_edit.setText(folder)

    def _browse_profile(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, t("Choose Chrome profile folder", "اختر مجلد ملف تعريف Chrome"),
            self.profile_edit.text(),
        )
        if folder:
            self.profile_edit.setText(folder)
            self._refresh_browser_state()

    def _open_profile_folder(self) -> None:
        folder = Path(self.profile_edit.text().strip() or str(paths.DEFAULT_CHROME_PROFILE))
        folder.mkdir(parents=True, exist_ok=True)
        paths.open_in_explorer(folder)

    def _close_automation_browser(self) -> None:
        self.values()
        if not chrome.profile_in_use(self._draft):
            QMessageBox.information(
                self,
                t("Chrome is not running", "Chrome غير مفتوح"),
                t(
                    "No Chrome window is using the automation profile.",
                    "لا توجد نافذة Chrome تستخدم ملف تعريف الأتمتة.",
                ),
            )
            return
        closed = chrome.close_browser_for_profile(self._draft)
        self._refresh_browser_state()
        if closed:
            QMessageBox.information(
                self,
                t("Chrome closed", "تم إغلاق Chrome"),
                t(
                    "The automation Chrome window was closed. You can start a search now.",
                    "تم إغلاق نافذة Chrome الخاصة بالأتمتة. يمكنك بدء البحث الآن.",
                ),
            )
        else:
            QMessageBox.warning(
                self,
                t("Could not close Chrome", "تعذر إغلاق Chrome"),
                t(
                    "Close the Chrome window manually, then retry. If the problem persists, "
                    "choose a different profile folder.",
                    "أغلق نافذة Chrome يدويًا ثم أعد المحاولة. إذا استمرت المشكلة، "
                    "اختر مجلد ملف تعريف آخر.",
                ),
            )

    def _open_visible_chrome(self) -> None:
        self.values()
        try:
            path = chrome.open_visible_browser(self._draft)
        except chrome.BrowserError as exc:
            QMessageBox.warning(
                self, t("Browser not available", "المتصفح غير متاح"), str(exc)
            )
            return
        QMessageBox.information(
            self,
            t("Chrome opened", "تم فتح Chrome"),
            t(
                "A normal Chrome window is now using the automation profile.\n"
                "Sign in to Google and open Gemini once, then close that window "
                "before running a search or generating a topic.\n\n",
                "تستخدم نافذة Chrome الحالية ملف تعريف الأتمتة.\n"
                "سجّل الدخول إلى Google وافتح Gemini مرة واحدة، ثم أغلق النافذة "
                "قبل تشغيل البحث أو إنشاء موضوع.\n\n",
            )
            + path,
        )

    def _clear_temp(self) -> None:
        answer = QMessageBox.question(
            self,
            t("Clear temp cache", "مسح الملفات المؤقتة"),
            t(
                "Delete downloaded images, thumbnails and other temporary files?",
                "حذف الصور التي تم تنزيلها والصور المصغرة والملفات المؤقتة الأخرى؟",
            ),
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        paths.clear_temp()
        from .widgets import ThumbCache

        ThumbCache.clear()
        self._refresh_temp_state()
        QMessageBox.information(
            self,
            t("Cache cleared", "تم مسح الذاكرة المؤقتة"),
            t("Temporary files were removed.", "تم حذف الملفات المؤقتة."),
        )

    # ------------------------------------------------------------------ #
    # State
    # ------------------------------------------------------------------ #
    def _refresh_browser_state(self) -> None:
        self.values()
        availability = chrome.detect_browser(self._draft)
        if availability.ready:
            self.browser_state.setText(t("Browser ready", "المتصفح جاهز"))
            self.browser_state.setProperty("kind", "ok")
        else:
            self.browser_state.setText(t("Browser missing", "المتصفح غير مثبت"))
            self.browser_state.setProperty("kind", "warn")
        repolish(self.browser_state)

        lines = [availability.message]
        try:
            if chrome.profile_in_use(self._draft):
                lines.append(
                    t(
                        "The automation profile looks open right now. Close that Chrome window before searching.",
                        "يبدو أن ملف تعريف الأتمتة مفتوح الآن. أغلق نافذة Chrome قبل البحث.",
                    )
                )
        except OSError:
            pass
        self.browser_hint.setText("\n".join(lines))

    def _refresh_temp_state(self) -> None:
        try:
            entries = [entry for entry in paths.TEMP_ROOT.iterdir() if entry.is_dir()]
        except OSError:
            entries = []
        total = 0
        for entry in entries:
            try:
                total += sum(f.stat().st_size for f in entry.rglob("*") if f.is_file())
            except OSError:
                continue
        self.temp_label.setText(
            t(
                f"{len(entries)} session folder(s) · {paths.human_size(total)} of temporary data.",
                f"{len(entries)} مجلد جلسة · {paths.human_size(total)} من البيانات المؤقتة.",
            )
        )

    # ------------------------------------------------------------------ #
    def retranslate(self) -> None:
        self.setWindowTitle(t("Settings", "الإعدادات"))
        self.channel_combo.setItemText(0, t("Automatic", "تلقائي"))
        self.channel_combo.setItemText(3, t("Playwright Chromium", "Chromium من Playwright"))
        self.mode_combo.setItemText(0, t("Hidden (fast, no window)", "مخفي (أسرع، بدون نافذة)"))
        self.mode_combo.setItemText(1, t("Visible window (see everything)", "نافذة مرئية (لمتابعة كل خطوة)"))
        self.engine_combo.setItemText(0, t("Automatic (Google → Bing)", "تلقائي (Google ← Bing)"))
        self.safe_search_check.setText(t("Safe search", "البحث الآمن"))
        self.auto_visible_check.setText(
            t(
                "Show the browser automatically when a site blocks the automation",
                "إظهار المتصفح تلقائيًا عندما يمنع الموقع الأتمتة",
            )
        )
        self.block_gemini_images_check.setText(
            t(
                "Skip images on Gemini (faster loading)",
                "تجاهل الصور في Gemini (تحميل أسرع)",
            )
        )
        self.timeout_spin.setSuffix(t(" s", " ث"))
        self.gemini_timeout_spin.setSuffix(t(" s", " ث"))
        self.reset_button.setText(t("Restore defaults", "استعادة الافتراضي"))
        self.save_button.setText(t("Save settings", "حفظ الإعدادات"))
        self.open_browser_button.setText(t("Setup / open visible Chrome", "إعداد / فتح Chrome مرئي"))
        self.open_profile_folder_button.setText(t("Profile folder", "مجلد الملف الشخصي"))
        self.close_browser_button.setText(
            t("Close the automation Chrome window", "إغلاق نافذة Chrome الخاصة بالأتمتة")
        )
        self._refresh_temp_state()
