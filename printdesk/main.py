"""Application bootstrap shared by ``python main.py`` and the frozen build."""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import traceback

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from . import __app_name__, __version__, paths
from .config import Settings
from .i18n import apply_language
from .logging_setup import setup_logging
from .ui.main_window import MainWindow
from .ui.theme import apply_theme

log = logging.getLogger("printdesk.main")


def _enable_high_dpi() -> None:
    if hasattr(Qt, "HighDpiScaleFactorRoundingPolicy"):
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )


def _set_app_user_model_id() -> None:
    if os.name != "nt":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "PrintDesk.Studio.1"
        )
    except Exception:  # noqa: BLE001 - cosmetic only
        pass


def _install_excepthook() -> None:
    previous = sys.excepthook

    def _hook(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            previous(exc_type, exc_value, exc_tb)
            return
        text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        log.critical("Unhandled exception:\n%s", text)
        try:
            box = QMessageBox()
            box.setIcon(QMessageBox.Icon.Critical)
            box.setWindowTitle(f"{__app_name__} — unexpected error")
            box.setText("PrintDesk Studio hit an unexpected error.")
            box.setInformativeText(
                "The app will try to keep running. Details were written to the log file."
            )
            box.setDetailedText(text)
            box.exec()
        except Exception:  # noqa: BLE001 - never recurse
            pass

    sys.excepthook = _hook


def main(argv: list[str] | None = None) -> int:
    _enable_high_dpi()
    _set_app_user_model_id()
    paths.ensure_dirs()
    paths.prune_temp(24)

    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(__app_name__)
    app.setApplicationDisplayName(__app_name__)
    app.setOrganizationName("PrintDesk")
    app.setApplicationVersion(__version__)
    app.setQuitOnLastWindowClosed(True)

    settings = Settings.load()
    apply_theme(app)
    apply_language(app, settings.ui_language)

    emitter = setup_logging()
    log.info("%s %s starting (Python %s)", __app_name__, __version__, sys.version.split()[0])
    _install_excepthook()

    window = MainWindow(settings, emitter)
    window.show()

    if settings.first_run:
        # MainWindow flips the flag; persist the language choice too.
        settings.save()

    return app.exec()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
