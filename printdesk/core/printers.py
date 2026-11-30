"""Windows printer discovery and DEVMODE colour control.

Word / ShellExecute printing uses the printer's default DEVMODE, so we patch
the *per-user* default DEVMODE (PRINTER_INFO_9) for the duration of a job and
restore it afterwards.  Every failure degrades gracefully: the job still
prints, the log explains why.

Note: Qt's Windows print engine reads the global DEVMODE and only changes
``dmColor``; some drivers keep their real colour switch in the private DEVMODE
extension.  Native image printing therefore uses :mod:`win32_print`, which
builds a fully driver-normalised DEVMODE instead.
"""

from __future__ import annotations

import ctypes
import logging
import winreg
from ctypes import POINTER, byref, c_void_p, cast, create_string_buffer
from ctypes import wintypes
from dataclasses import dataclass, field
from typing import Iterable

log = logging.getLogger("printdesk.printers")

# --------------------------------------------------------------------------- #
# Win32 constants
# --------------------------------------------------------------------------- #
PRINTER_ENUM_LOCAL = 0x00000002
PRINTER_ENUM_CONNECTIONS = 0x00000004
PRINTER_ACCESS_USE = 0x00000008

DM_ORIENTATION = 0x00000001
DM_PAPERSIZE = 0x00000002
DM_COLOR = 0x00000800
DM_IN_BUFFER = 0x00000008
DM_OUT_BUFFER = 0x00000002

DMCOLOR_COLOR = 1
DMCOLOR_MONOCHROME = 2
DMPAPER_LETTER = 1
DMPAPER_A4 = 9
DMORIENT_PORTRAIT = 1
DMORIENT_LANDSCAPE = 2


class DEVMODEW(ctypes.Structure):
    """Mirror of the Windows DEVMODEW structure (printer branch)."""

    _fields_ = [
        ("dmDeviceName", ctypes.c_wchar * 32),
        ("dmSpecVersion", ctypes.c_ushort),
        ("dmDriverVersion", ctypes.c_ushort),
        ("dmSize", ctypes.c_ushort),
        ("dmDriverExtra", ctypes.c_ushort),
        ("dmFields", ctypes.c_ulong),
        ("dmOrientation", ctypes.c_short),
        ("dmPaperSize", ctypes.c_short),
        ("dmPaperLength", ctypes.c_short),
        ("dmPaperWidth", ctypes.c_short),
        ("dmScale", ctypes.c_short),
        ("dmCopies", ctypes.c_short),
        ("dmDefaultSource", ctypes.c_short),
        ("dmPrintQuality", ctypes.c_short),
        ("dmColor", ctypes.c_short),
        ("dmDuplex", ctypes.c_short),
        ("dmYResolution", ctypes.c_short),
        ("dmTTOption", ctypes.c_short),
        ("dmCollate", ctypes.c_short),
        ("dmFormName", ctypes.c_wchar * 32),
        ("dmLogPixels", ctypes.c_ushort),
        ("dmBitsPerPel", ctypes.c_ulong),
        ("dmPelsWidth", ctypes.c_ulong),
        ("dmPelsHeight", ctypes.c_ulong),
        ("dmDisplayFlags", ctypes.c_ulong),
        ("dmDisplayFrequency", ctypes.c_ulong),
        ("dmICMMethod", ctypes.c_ulong),
        ("dmICMIntent", ctypes.c_ulong),
        ("dmMediaType", ctypes.c_ulong),
        ("dmDitherType", ctypes.c_ulong),
        ("dmReserved1", ctypes.c_ulong),
        ("dmReserved2", ctypes.c_ulong),
        ("dmPanningWidth", ctypes.c_ulong),
        ("dmPanningHeight", ctypes.c_ulong),
    ]


class PRINTER_INFO_9(ctypes.Structure):
    _fields_ = [("pDevMode", POINTER(DEVMODEW))]


class PRINTER_DEFAULTS(ctypes.Structure):
    _fields_ = [
        ("pDatatype", wintypes.LPWSTR),
        ("pDevMode", c_void_p),
        ("DesiredAccess", wintypes.DWORD),
    ]


class PRINTER_INFO_4(ctypes.Structure):
    _fields_ = [
        ("pPrinterName", wintypes.LPWSTR),
        ("pServerName", wintypes.LPWSTR),
        ("Attributes", wintypes.DWORD),
    ]


class PRINTER_INFO_2(ctypes.Structure):
    _fields_ = [
        ("pServerName", wintypes.LPWSTR),
        ("pPrinterName", wintypes.LPWSTR),
        ("pShareName", wintypes.LPWSTR),
        ("pPortName", wintypes.LPWSTR),
        ("pDriverName", wintypes.LPWSTR),
        ("pComment", wintypes.LPWSTR),
        ("pLocation", wintypes.LPWSTR),
        ("pDevMode", POINTER(DEVMODEW)),
        ("pSepFile", wintypes.LPWSTR),
        ("pPrintProcessor", wintypes.LPWSTR),
        ("pDatatype", wintypes.LPWSTR),
        ("pParameters", wintypes.LPWSTR),
        ("pSecurityDescriptor", c_void_p),
        ("Attributes", wintypes.DWORD),
        ("Priority", wintypes.DWORD),
        ("DefaultPriority", wintypes.DWORD),
        ("StartTime", wintypes.DWORD),
        ("UntilTime", wintypes.DWORD),
        ("Status", wintypes.DWORD),
        ("cJobs", wintypes.DWORD),
        ("AveragePPM", wintypes.DWORD),
    ]


_winspool = ctypes.WinDLL("winspool.drv", use_last_error=True)
_winspool.OpenPrinterW.argtypes = [wintypes.LPWSTR, POINTER(c_void_p), c_void_p]
_winspool.OpenPrinterW.restype = wintypes.BOOL
_winspool.ClosePrinter.argtypes = [c_void_p]
_winspool.ClosePrinter.restype = wintypes.BOOL
_winspool.GetPrinterW.argtypes = [
    c_void_p,
    wintypes.DWORD,
    c_void_p,
    wintypes.DWORD,
    POINTER(wintypes.DWORD),
]
_winspool.GetPrinterW.restype = wintypes.BOOL
_winspool.SetPrinterW.argtypes = [c_void_p, wintypes.DWORD, c_void_p, wintypes.DWORD]
_winspool.SetPrinterW.restype = wintypes.BOOL
_winspool.EnumPrintersW.argtypes = [
    wintypes.DWORD,
    wintypes.LPWSTR,
    wintypes.DWORD,
    c_void_p,
    wintypes.DWORD,
    POINTER(wintypes.DWORD),
    POINTER(wintypes.DWORD),
]
_winspool.EnumPrintersW.restype = wintypes.BOOL
_winspool.DocumentPropertiesW.argtypes = [
    ctypes.c_void_p,
    c_void_p,
    wintypes.LPWSTR,
    c_void_p,
    c_void_p,
    wintypes.DWORD,
]
_winspool.DocumentPropertiesW.restype = ctypes.c_long
_winspool.GetDefaultPrinterW.argtypes = [wintypes.LPWSTR, POINTER(wintypes.DWORD)]
_winspool.GetDefaultPrinterW.restype = wintypes.BOOL


# --------------------------------------------------------------------------- #
# Public data
# --------------------------------------------------------------------------- #
@dataclass
class PrinterInfo:
    name: str
    is_default: bool = False
    driver: str = ""
    port: str = ""

    @property
    def label(self) -> str:
        return f"★ {self.name}" if self.is_default else self.name


@dataclass
class DevmodeGuard:
    """Remembers the original DEVMODEs (per-user and global) so they can be restored."""

    printer: str = ""
    snapshots: list[tuple[int, bytes]] = field(default_factory=list)
    changed: bool = False
    note: str = ""
    _handle: int = field(default=0, repr=False)

    def restore(self) -> None:
        for level, raw in self.snapshots:
            if not self._handle:
                break
            try:
                buffer = create_string_buffer(raw, len(raw))
                info = PRINTER_INFO_9()
                info.pDevMode = cast(buffer, POINTER(DEVMODEW))
                ok = _winspool.SetPrinterW(self._handle, level, byref(info), 0)
                log.debug(
                    "Restored DEVMODE on %s (level %s): %s", self.printer, level, bool(ok)
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("Could not restore DEVMODE on %s: %s", self.printer, exc)
        self._close()

    def _close(self) -> None:
        if self._handle:
            try:
                _winspool.ClosePrinter(self._handle)
            except Exception:  # noqa: BLE001
                pass
            self._handle = 0


# --------------------------------------------------------------------------- #
# Enumeration
# --------------------------------------------------------------------------- #
def _default_printer_name() -> str:
    try:
        buffer = ctypes.create_unicode_buffer(512)
        size = wintypes.DWORD(len(buffer))
        if _winspool.GetDefaultPrinterW(buffer, byref(size)) and buffer.value:
            return buffer.value
    except Exception:  # noqa: BLE001
        pass
    # Registry fallback: "PrinterName,winspool,Ne03:"
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows NT\CurrentVersion\Windows"
        )
        with key:
            device = winreg.QueryValueEx(key, "Device")[0]
        if device:
            return str(device).split(",")[0]
    except OSError:
        pass
    return ""


def list_printers(include_virtual: bool = True) -> list[PrinterInfo]:
    """Enumerate local + network printers for the current user."""
    flags = PRINTER_ENUM_LOCAL | PRINTER_ENUM_CONNECTIONS
    needed = wintypes.DWORD(0)
    returned = wintypes.DWORD(0)
    _winspool.EnumPrintersW(flags, None, 4, None, 0, byref(needed), byref(returned))
    if needed.value == 0:
        return _fallback_printers()

    buffer = create_string_buffer(needed.value)
    if not _winspool.EnumPrintersW(
        flags, None, 4, buffer, needed.value, byref(needed), byref(returned)
    ):
        return _fallback_printers()

    default_name = _default_printer_name().casefold()
    array_type = PRINTER_INFO_4 * returned.value
    entries = cast(buffer, POINTER(array_type)).contents

    printers: list[PrinterInfo] = []
    seen: set[str] = set()
    for entry in entries:
        name = entry.pPrinterName or ""
        if not name or name.casefold() in seen:
            continue
        seen.add(name.casefold())
        info = PrinterInfo(name=name, is_default=name.casefold() == default_name)
        driver, port = _driver_and_port(name)
        info.driver, info.port = driver, port
        if not include_virtual and _is_virtual(name):
            continue
        printers.append(info)

    printers.sort(key=lambda p: (not p.is_default, p.name.casefold()))
    return printers


def _fallback_printers() -> list[PrinterInfo]:
    try:
        from PySide6.QtPrintSupport import QPrinterInfo

        default = QPrinterInfo.defaultPrinterName()
        result = []
        for info in QPrinterInfo.availablePrinters():
            result.append(
                PrinterInfo(name=info.printerName(), is_default=info.printerName() == default)
            )
        result.sort(key=lambda p: (not p.is_default, p.name.casefold()))
        return result
    except Exception:  # noqa: BLE001
        return []


def _is_virtual(name: str) -> bool:
    lowered = name.lower()
    return any(
        token in lowered
        for token in ("onenote", "pdf", "xps", "fax", "anydesk", "cute", "snagit")
    )


def _driver_and_port(name: str) -> tuple[str, str]:
    handle = _open_printer(name)
    if not handle:
        return "", ""
    try:
        needed = wintypes.DWORD(0)
        _winspool.GetPrinterW(handle, 2, None, 0, byref(needed))
        if needed.value == 0:
            return "", ""
        buffer = create_string_buffer(needed.value)
        if not _winspool.GetPrinterW(handle, 2, buffer, needed.value, byref(needed)):
            return "", ""
        info = cast(buffer, POINTER(PRINTER_INFO_2)).contents
        return (info.pDriverName or ""), (info.pPortName or "")
    finally:
        _winspool.ClosePrinter(handle)


def default_printer() -> str:
    return _default_printer_name()


def printer_exists(name: str) -> bool:
    return any(p.name.casefold() == name.casefold() for p in list_printers())


# --------------------------------------------------------------------------- #
# DEVMODE patching
# --------------------------------------------------------------------------- #
def _open_printer(name: str) -> int:
    handle = c_void_p()
    if _winspool.OpenPrinterW(name, byref(handle), None):
        return int(handle.value or 0)
    defaults = PRINTER_DEFAULTS(None, None, PRINTER_ACCESS_USE)
    if _winspool.OpenPrinterW(name, byref(handle), byref(defaults)):
        return int(handle.value or 0)
    return 0


def _read_level(handle: int, level: int) -> tuple[bytes, int] | None:
    """Return (raw DEVMODE bytes, dmSize) for a printer info level."""
    needed = wintypes.DWORD(0)
    _winspool.GetPrinterW(handle, level, None, 0, byref(needed))
    if needed.value == 0:
        return None
    buffer = create_string_buffer(needed.value)
    if not _winspool.GetPrinterW(handle, level, buffer, needed.value, byref(needed)):
        return None
    if level in (8, 9):
        info = cast(buffer, POINTER(PRINTER_INFO_9)).contents
    else:
        info = cast(buffer, POINTER(PRINTER_INFO_2)).contents
    pointer = info.pDevMode
    if not pointer:
        return None
    header = cast(pointer, POINTER(DEVMODEW)).contents
    total = int(header.dmSize) + int(header.dmDriverExtra)
    if total <= 0 or total > 65536:
        return None
    raw = ctypes.string_at(pointer, total)
    return raw, int(header.dmSize)


def _patch(raw: bytes, mono: bool | None, paper: str | None, orientation: str | None) -> bytes:
    buffer = create_string_buffer(raw, len(raw))
    devmode = cast(buffer, POINTER(DEVMODEW)).contents

    if mono is not None:
        devmode.dmColor = DMCOLOR_MONOCHROME if mono else DMCOLOR_COLOR
        devmode.dmFields |= DM_COLOR
    if paper:
        devmode.dmPaperSize = DMPAPER_A4 if paper == "A4" else DMPAPER_LETTER
        devmode.dmFields |= DM_PAPERSIZE
    if orientation:
        devmode.dmOrientation = DMORIENT_LANDSCAPE if orientation == "landscape" else DMORIENT_PORTRAIT
        devmode.dmFields |= DM_ORIENTATION

    return ctypes.string_at(buffer, len(raw))


def _validate(handle: int, name: str, raw: bytes) -> bytes:
    """Let the driver normalise the DEVMODE (best effort)."""
    try:
        buffer = create_string_buffer(raw, len(raw))
        result = _winspool.DocumentPropertiesW(
            None, handle, name, buffer, buffer, DM_IN_BUFFER | DM_OUT_BUFFER
        )
        if result >= 0:
            return ctypes.string_at(buffer, len(raw))
    except Exception:  # noqa: BLE001
        pass
    return raw


def apply_print_defaults(
    printer_name: str,
    mono: bool | None = None,
    paper: str | None = None,
    orientation: str | None = None,
) -> DevmodeGuard:
    """Temporarily patch the per-user default DEVMODE. Caller must restore()."""
    guard = DevmodeGuard(printer=printer_name)
    if not printer_name:
        guard.note = "no printer selected"
        return guard

    handle = _open_printer(printer_name)
    if not handle:
        guard.note = "printer could not be opened"
        log.warning("DEVMODE: cannot open printer %s", printer_name)
        return guard

    snapshots: list[tuple[int, bytes]] = []
    try:
        # Patch *both* the per-user (9) and global (8) defaults.  Qt and Win32
        # applications do not all read the same one; leaving either one in
        # monochrome makes colour jobs come out black & white.
        for level in (9, 8):
            data = _read_level(handle, level)
            if not data:
                continue
            raw, dm_size = data
            if dm_size <= 0:
                continue
            patched = _validate(handle, printer_name, _patch(raw, mono, paper, orientation))
            buffer = create_string_buffer(patched, len(patched))
            info = PRINTER_INFO_9()
            info.pDevMode = cast(buffer, POINTER(DEVMODEW))
            if _winspool.SetPrinterW(handle, level, byref(info), 0):
                snapshots.append((level, raw))
                log.info(
                    "Applied print defaults on %s (level %s, mono=%s, paper=%s)",
                    printer_name,
                    level,
                    mono,
                    paper,
                )

        if snapshots:
            guard.snapshots = snapshots
            guard.changed = True
            guard._handle = handle
            guard.note = "DEVMODE updated (levels " + ", ".join(str(level) for level, _ in snapshots) + ")"
            return guard

        guard.note = "driver does not allow DEVMODE changes"
        log.info("DEVMODE: %s - %s", printer_name, guard.note)
        return guard
    except Exception as exc:  # noqa: BLE001
        guard.note = f"DEVMODE error: {exc}"
        log.warning("DEVMODE patch failed for %s: %s", printer_name, exc)
        return guard
    finally:
        if not guard.changed:
            try:
                _winspool.ClosePrinter(handle)
            except Exception:  # noqa: BLE001
                pass


def describe_capabilities(printer_name: str) -> str:
    """Short human-readable summary used in the settings dialog."""
    if not printer_name:
        return "No printer selected"
    handle = _open_printer(printer_name)
    if not handle:
        return "Printer unavailable"
    try:
        data = _read_level(handle, 9) or _read_level(handle, 2)
        if not data:
            return "No DEVMODE available"
        raw, _ = data
        devmode = cast(create_string_buffer(raw, len(raw)), POINTER(DEVMODEW)).contents
        color = "Monochrome" if devmode.dmColor == DMCOLOR_MONOCHROME else "Color"
        return f"{color} default · driver DEVMODE available"
    finally:
        _winspool.ClosePrinter(handle)


# --------------------------------------------------------------------------- #
# Word detection
# --------------------------------------------------------------------------- #
def word_installed() -> bool:
    """True when Microsoft Word is registered on this machine."""
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CLASSES_ROOT, r"Word.Application\CLSID"
        )
        winreg.CloseKey(key)
        return True
    except OSError:
        pass
    for candidate in (
        r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE",
        r"C:\Program Files (x86)\Microsoft Office\root\Office16\WINWORD.EXE",
        r"C:\Program Files\Microsoft Office\Office16\WINWORD.EXE",
    ):
        try:
            import os

            if os.path.isfile(candidate):
                return True
        except OSError:
            continue
    return False


def names(printers: Iterable[PrinterInfo]) -> list[str]:
    return [p.name for p in printers]
