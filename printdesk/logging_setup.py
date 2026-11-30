"""Logging: rotating file log plus a Qt signal bridge for the in-app console."""

from __future__ import annotations

import logging
import logging.handlers
import sys
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from . import paths

LOGGER_NAME = "printdesk"


class LogEmitter(QObject):
    """Thread-safe bridge: any thread can log, the GUI thread renders it."""

    message = Signal(str, str)  # level name, formatted text


class _QtLogHandler(logging.Handler):
    def __init__(self, emitter: LogEmitter) -> None:
        super().__init__(level=logging.INFO)
        self._emitter = emitter
        self.setFormatter(logging.Formatter("%(asctime)s  %(message)s", datefmt="%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:  # noqa: D102
        try:
            self._emitter.message.emit(record.levelname, self.format(record))
        except RuntimeError:
            # Window already destroyed (shutdown race) - ignore.
            pass


_emitter: LogEmitter | None = None


def setup_logging(level: int = logging.INFO) -> LogEmitter:
    global _emitter
    if _emitter is not None:
        return _emitter

    paths.ensure_dirs()
    _emitter = LogEmitter()

    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)

    file_handler = logging.handlers.RotatingFileHandler(
        paths.LOG_DIR / "printdesk.log",
        maxBytes=2 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)-7s [%(threadName)s] %(name)s: %(message)s")
    )
    logger.addHandler(file_handler)

    qt_handler = _QtLogHandler(_emitter)
    qt_handler.setLevel(level)
    logger.addHandler(qt_handler)

    if sys.stderr is not None and sys.stderr.isatty():  # dev console only
        console = logging.StreamHandler()
        console.setLevel(level)
        console.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        logger.addHandler(console)

    logger.debug("Logging initialised at %s", paths.LOG_DIR / "printdesk.log")
    return _emitter


def get_logger(suffix: str = "") -> logging.Logger:
    return logging.getLogger(f"{LOGGER_NAME}.{suffix}" if suffix else LOGGER_NAME)


def log_file_path() -> Path:
    return paths.LOG_DIR / "printdesk.log"
