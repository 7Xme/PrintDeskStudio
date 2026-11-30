"""Main window: header, tabs, activity log and global wiring."""

from __future__ import annotations

import logging

from PySide6.QtCore import QByteArray, QSize, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __app_name__, __app_name_ar__, __version__, paths
from ..config import Settings
from ..core import chrome
from ..i18n import apply_language, t, translator
from ..logging_setup import LogEmitter
from .icons import app_icon, brand_pixmap, line_icon, tab_icon
from .image_tab import ImageTab
from .settings_dialog import SettingsDialog
from .theme import ACCENT, TEXT_MUTED
from .topic_tab import TopicTab
from .widgets import LogPanel, SegmentedControl

log = logging.getLogger("printdesk.ui")


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings, log_emitter: LogEmitter | None = None) -> None:
        super().__init__()
        self.settings = settings
        self._log_emitter = log_emitter
        self._applying_language = False

        self.setWindowTitle(__app_name__)
        self.setWindowIcon(app_icon())
        self.setMinimumSize(QSize(1120, 720))
        self.resize(1400, 900)
        self._restore_geometry()

        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_header())

        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 8, 0, 0)
        body_layout.setSpacing(4)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setIconSize(QSize(17, 17))
        self.tabs.currentChanged.connect(self._on_tab_changed)

        self.image_tab = ImageTab(settings, self)
        self.topic_tab = TopicTab(settings, self)
        self.tabs.addTab(self.image_tab, "")
        self.tabs.addTab(self.topic_tab, "")
        body_layout.addWidget(self.tabs, 1)

        self.log_panel = LogPanel()
        log_wrapper = QWidget()
        log_layout = QVBoxLayout(log_wrapper)
        log_layout.setContentsMargins(18, 0, 18, 8)
        log_layout.setSpacing(0)
        log_layout.addWidget(self.log_panel)
        body_layout.addWidget(log_wrapper)
        root.addWidget(body, 1)

        self.setCentralWidget(central)

        status = QStatusBar()
        status.setSizeGripEnabled(False)
        self.setStatusBar(status)
        self.version_label = QLabel(f"v{__version__}")
        self.version_label.setObjectName("Faint")
        status.addPermanentWidget(self.version_label)
        self.printer_label = QLabel()
        self.printer_label.setObjectName("Faint")
        status.addPermanentWidget(self.printer_label)
        status.showMessage(t("Ready.", "جاهز."))

        self.image_tab.status_changed.connect(self._on_status)
        self.topic_tab.status_changed.connect(self._on_status)
        if log_emitter is not None:
            log_emitter.message.connect(self.log_panel.append)
            log_emitter.message.connect(self._on_logged)

        self.retranslate()
        translator().changed.connect(self.retranslate)
        self._refresh_printer_label()

        QShortcut(QKeySequence("Ctrl+,"), self, activated=self.open_settings)
        QShortcut(QKeySequence("Ctrl+1"), self, activated=lambda: self.tabs.setCurrentIndex(0))
        QShortcut(QKeySequence("Ctrl+2"), self, activated=lambda: self.tabs.setCurrentIndex(1))
        QShortcut(QKeySequence("Ctrl+L"), self, activated=self.log_panel.toggle)

        if settings.first_run:
            settings.first_run = False
            settings.save()
            QTimer.singleShot(700, self._first_run_prompt)

    # ------------------------------------------------------------------ #
    # Header
    # ------------------------------------------------------------------ #
    def _build_header(self) -> QWidget:
        header = QFrame()
        header.setObjectName("AppHeader")
        layout = QHBoxLayout(header)
        layout.setContentsMargins(18, 11, 18, 11)
        layout.setSpacing(11)

        mark = QLabel()
        mark.setFixedSize(38, 38)
        mark.setPixmap(brand_pixmap(38))
        layout.addWidget(mark)

        titles = QVBoxLayout()
        titles.setContentsMargins(0, 0, 0, 0)
        titles.setSpacing(0)
        self.brand_title = QLabel()
        self.brand_title.setObjectName("BrandTitle")
        titles.addWidget(self.brand_title)
        self.brand_sub = QLabel()
        self.brand_sub.setObjectName("BrandSub")
        titles.addWidget(self.brand_sub)
        layout.addLayout(titles)

        layout.addSpacing(18)
        layout.addStretch(1)

        self.lang_segment = SegmentedControl(
            [("en", "EN", "EN"), ("ar", "AR", "ع")], self.settings.ui_language
        )
        self.lang_segment.setFixedWidth(104)
        self.lang_segment.setToolTip(t("Interface language", "لغة الواجهة"))
        self.lang_segment.changed.connect(self._on_language_changed)
        layout.addWidget(self.lang_segment)

        self.browser_button = QPushButton()
        self.browser_button.setProperty("variant", "ghost")
        self.browser_button.setIcon(line_icon("browser", TEXT_MUTED, 16))
        self.browser_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.browser_button.clicked.connect(self.open_visible_browser)
        layout.addWidget(self.browser_button)

        self.settings_button = QPushButton()
        self.settings_button.setProperty("variant", "soft")
        self.settings_button.setIcon(line_icon("settings", ACCENT, 16))
        self.settings_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_button.clicked.connect(self.open_settings)
        layout.addWidget(self.settings_button)

        return header

    # ------------------------------------------------------------------ #
    # Translation
    # ------------------------------------------------------------------ #
    def retranslate(self) -> None:
        self.setWindowTitle(t(__app_name__, __app_name_ar__))
        self.brand_title.setText(t(__app_name__, __app_name_ar__))
        self.brand_sub.setText(
            t("Print shop workspace", "مساحة عمل الطباعة")
        )
        self.browser_button.setText(t("Open Chrome", "فتح Chrome"))
        self.browser_button.setToolTip(
            t(
                "Open a normal Chrome window on the automation profile (sign-in, consent, CAPTCHA).",
                "فتح نافذة Chrome عادية بملف تعريف الأتمتة (تسجيل الدخول، الموافقة، CAPTCHA).",
            )
        )
        self.settings_button.setText(t("Settings", "الإعدادات"))
        self.settings_button.setToolTip(t("Settings (Ctrl+,)", "الإعدادات (Ctrl+,)"))
        self.lang_segment.setToolTip(t("Interface language", "لغة الواجهة"))
        self.tabs.setTabText(0, t("Images", "الصور"))
        self.tabs.setTabText(1, t("Topics", "المواضيع"))
        self._on_tab_changed(self.tabs.currentIndex())
        self._refresh_printer_label()

    def _on_tab_changed(self, index: int) -> None:
        names = ("image", "doc")
        for position, name in enumerate(names):
            active = position == index
            self.tabs.setTabIcon(position, tab_icon(name, active))

    def _on_language_changed(self, code: str) -> None:
        if self._applying_language or code == self.settings.ui_language:
            return
        self.settings.ui_language = code
        self.settings.save()
        self._apply_language(code)

    def _apply_language(self, code: str) -> None:
        self._applying_language = True
        try:
            app = QApplication.instance()
            if app is not None:
                apply_language(app, code)
            self.setLayoutDirection(
                Qt.LayoutDirection.RightToLeft if code == "ar" else Qt.LayoutDirection.LeftToRight
            )
            self.lang_segment.set_silent(code)
        finally:
            self._applying_language = False
        self._on_tab_changed(self.tabs.currentIndex())

    # ------------------------------------------------------------------ #
    # Actions
    # ------------------------------------------------------------------ #
    def open_settings(self) -> None:
        before = self.settings.ui_language
        dialog = SettingsDialog(self.settings, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if self.settings.ui_language != before:
            self._apply_language(self.settings.ui_language)
        else:
            self.lang_segment.set_silent(self.settings.ui_language)
        self.image_tab.refresh_printers()
        self.topic_tab.refresh_printers()
        self._refresh_printer_label()
        self.log_panel.append("INFO", t("Settings saved.", "تم حفظ الإعدادات."))
        self._on_status(t("Settings saved.", "تم حفظ الإعدادات."))

    def open_visible_browser(self) -> None:
        try:
            chrome.open_visible_browser(
                self.settings,
                ["https://gemini.google.com/app", "https://www.google.com/imghp"],
            )
        except chrome.BrowserError as exc:
            QMessageBox.warning(
                self, t("Browser not available", "المتصفح غير متاح"), str(exc)
            )
            return
        message = t(
            "Chrome opened with the automation profile. Sign in once, then close "
            "that window before searching or generating.",
            "تم فتح Chrome بملف تعريف الأتمتة. سجّل الدخول مرة واحدة، ثم أغلق "
            "النافذة قبل البحث أو الإنشاء.",
        )
        self._on_status(message)
        QMessageBox.information(
            self, t("Chrome opened", "تم فتح Chrome"), message
        )

    # ------------------------------------------------------------------ #
    # Status / log
    # ------------------------------------------------------------------ #
    def _on_status(self, message: str) -> None:
        self.statusBar().showMessage(message, 15000)
        self._refresh_printer_label()

    def _on_logged(self, level: str, text: str) -> None:
        if level in ("WARNING", "ERROR", "CRITICAL"):
            self.statusBar().showMessage(text, 20000)

    def _refresh_printer_label(self) -> None:
        printer = self.settings.printer_name
        self.printer_label.setText(
            (t("Printer: ", "الطابعة: ") + printer) if printer else ""
        )

    # ------------------------------------------------------------------ #
    # First run
    # ------------------------------------------------------------------ #
    def _first_run_prompt(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle(t("Welcome to PrintDesk Studio", "مرحبًا بك في استوديو الطباعة"))
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(
            t(
                "PrintDesk is ready. One quick setup step is recommended.",
                "استوديو الطباعة جاهز. يُنصح بخطوة إعداد سريعة واحدة.",
            )
        )
        box.setInformativeText(
            t(
                "Open the visible Chrome window once and sign in to Google. "
                "The same profile is reused afterwards, so image search and "
                "Gemini work without asking you again.\n\n"
                "You can repeat this any time from the header.",
                "افتح نافذة Chrome المرئية مرة واحدة وسجّل الدخول إلى Google. "
                "سيُعاد استخدام ملف التعريف نفسه لاحقًا، لذلك يعمل البحث عن الصور "
                "وGemini دون طلب تسجيل الدخول مجددًا.\n\n"
                "يمكنك تكرار ذلك في أي وقت من الشريط العلوي.",
            )
        )
        open_btn = box.addButton(
            t("Open Chrome now", "فتح Chrome الآن"), QMessageBox.ButtonRole.AcceptRole
        )
        box.addButton(t("Later", "لاحقًا"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() == open_btn:
            self.open_visible_browser()

    # ------------------------------------------------------------------ #
    # Geometry / shutdown
    # ------------------------------------------------------------------ #
    def _restore_geometry(self) -> None:
        raw = self.settings.window_geometry.strip()
        if not raw:
            self._center_on_screen()
            return
        try:
            restored = self.restoreGeometry(QByteArray.fromBase64(raw.encode("ascii")))
        except (ValueError, UnicodeEncodeError):
            restored = False
        if not restored:
            self._center_on_screen()

    def _center_on_screen(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        width = min(1400, max(1120, area.width() - 120))
        height = min(900, max(720, area.height() - 90))
        self.resize(width, height)
        self.move(
            area.x() + (area.width() - width) // 2,
            area.y() + (area.height() - height) // 2,
        )

    def _save_geometry(self) -> None:
        try:
            self.settings.window_geometry = bytes(self.saveGeometry().toBase64()).decode("ascii")
        except Exception:  # noqa: BLE001 - never block shutdown
            pass

    def closeEvent(self, event) -> None:  # noqa: N802
        log.info("Shutting down")
        try:
            self.image_tab.shutdown()
            self.topic_tab.shutdown()
        except Exception:  # noqa: BLE001
            log.exception("Error while stopping workers")
        self._save_geometry()
        self.settings.save()
        try:
            paths.clear_temp()
        except Exception:  # noqa: BLE001
            log.exception("Could not clear the temporary folder")
        event.accept()
