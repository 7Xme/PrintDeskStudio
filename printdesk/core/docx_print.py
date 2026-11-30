"""Open or print a generated .docx through Microsoft Word (with fallbacks)."""

from __future__ import annotations

import logging
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import printers

log = logging.getLogger("printdesk.docx_print")


class DocxPrintError(RuntimeError):
    """Word could not print the document."""


@dataclass
class PrintOutcome:
    used_word: bool
    note: str = ""


def open_in_word(path: str | Path) -> bool:
    """Open the file in Word (visible). Returns True when Word was used."""
    path = Path(path)
    if not path.is_file():
        raise DocxPrintError("The document file no longer exists.")
    if printers.word_installed():
        try:
            import pythoncom  # type: ignore
            import win32com.client  # type: ignore

            pythoncom.CoInitialize()
            try:
                app = win32com.client.DispatchEx("Word.Application")
                app.Visible = True
                app.DisplayAlerts = 0
                app.Documents.Open(str(path), ReadOnly=False, AddToRecentFiles=True)
                return True
            finally:
                pythoncom.CoUninitialize()
        except Exception as exc:  # noqa: BLE001
            log.warning("Word COM open failed, falling back to shell: %s", exc)
    os.startfile(str(path))  # noqa: S606 - intentional
    return False


def print_docx(
    path: str | Path,
    printer_name: str,
    mono: bool = False,
    copies: int = 1,
) -> PrintOutcome:
    """Print ``path`` to ``printer_name`` using Word, falling back to the shell."""
    path = Path(path)
    if not path.is_file():
        raise DocxPrintError("The document file no longer exists.")
    if not printer_name:
        raise DocxPrintError("No printer selected.")

    guard = printers.apply_print_defaults(printer_name, mono=mono)
    try:
        if printers.word_installed():
            try:
                return _print_with_word(path, printer_name, copies, guard)
            except Exception as exc:  # noqa: BLE001
                log.warning("Word printing failed, trying the shell handler: %s", exc)
        return _print_with_shell(path, guard)
    finally:
        guard.restore()


def _print_with_word(path: Path, printer_name: str, copies: int, guard) -> PrintOutcome:
    import pythoncom  # type: ignore
    import win32com.client  # type: ignore

    pythoncom.CoInitialize()
    app = None
    previous_printer = None
    try:
        app = win32com.client.DispatchEx("Word.Application")
        app.Visible = False
        app.DisplayAlerts = 0
        try:
            previous_printer = app.ActivePrinter
        except Exception:  # noqa: BLE001
            previous_printer = None
        try:
            app.ActivePrinter = printer_name
        except Exception as exc:  # noqa: BLE001
            log.warning("Word refused ActivePrinter=%r: %s", printer_name, exc)

        document = app.Documents.Open(
            str(path), ReadOnly=False, AddToRecentFiles=False, Visible=False
        )
        try:
            document.PrintOut(Background=False, Range=0, Item=0, Copies=max(1, copies))
        finally:
            document.Close(SaveChanges=0)

        note = "Printed with Microsoft Word."
        if guard.changed:
            note += " Colour mode applied through the printer driver."
        return PrintOutcome(used_word=True, note=note)
    except Exception as exc:  # noqa: BLE001
        raise DocxPrintError(f"Microsoft Word could not print the document: {exc}") from exc
    finally:
        try:
            if app is not None:
                if previous_printer:
                    try:
                        app.ActivePrinter = previous_printer
                    except Exception:  # noqa: BLE001
                        pass
                app.Quit(SaveChanges=0)
        except Exception:  # noqa: BLE001
            pass
        pythoncom.CoUninitialize()


def _print_with_shell(path: Path, guard) -> PrintOutcome:
    try:
        os.startfile(str(path), "print")  # noqa: S606 - intentional shell verb
    except OSError as exc:
        raise DocxPrintError(
            "No application is registered to print .docx files. Install Microsoft Word "
            "or open the document and print it manually."
        ) from exc
    note = "Sent to the default .docx handler (Microsoft Word is not installed)."
    if not guard.changed:
        note += " The printer's colour setting could not be changed automatically."
    return PrintOutcome(used_word=False, note=note)


def open_in_explorer(path: Path) -> None:
    if path.is_dir():
        os.startfile(str(path))  # noqa: S606
    else:
        subprocess.Popen(["explorer", "/select,", str(path)])
