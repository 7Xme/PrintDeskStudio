"""Native Windows printing with an explicit, fully-normalised DEVMODE.

Qt's Windows print engine builds its DEVMODE from ``GetPrinter(..., 2, ...)``
(the global default) and, when ``QPrinter.setColorMode(Color)`` is called, only
flips ``dmColor``.  Many drivers (including the Konica Minolta PCL driver) keep
their real colour switch in the *private* part of the DEVMODE, so Qt jobs come
out monochrome even though the app requested colour.

Here we build the DEVMODE ourselves, let ``DocumentProperties`` normalise it
(which updates both ``dmColor`` and the driver-private colour field), and hand
that DEVMODE directly to ``CreateDC``.  The rendered sheets are then blitted to
the printer DC with GDI, so the colour setting actually reaches the driver.
"""

from __future__ import annotations

import ctypes
from ctypes import POINTER, byref, cast, wintypes
from typing import Callable, Sequence

from PySide6.QtGui import QImage

from . import printers
from .models import SheetOptions
from .sheet_render import PrintError, chunk, render_page_image

# Win32 GDI constants
LOGPIXELSX = 88
LOGPIXELSY = 90
HORZRES = 8
VERTRES = 10
DIB_RGB_COLORS = 0
BI_RGB = 0
SRCCOPY = 0x00CC0020
GDI_ERROR = 0xFFFFFFFF

_gdi = ctypes.WinDLL("gdi32", use_last_error=True)
_gdi.CreateDCW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.LPVOID,
]
_gdi.CreateDCW.restype = wintypes.HDC
_gdi.DeleteDC.argtypes = [wintypes.HDC]
_gdi.DeleteDC.restype = wintypes.BOOL
_gdi.GetDeviceCaps.argtypes = [wintypes.HDC, ctypes.c_int]
_gdi.GetDeviceCaps.restype = ctypes.c_int
_gdi.StartDocW.argtypes = [wintypes.HDC, wintypes.LPVOID]
_gdi.StartDocW.restype = ctypes.c_int
_gdi.StartPage.argtypes = [wintypes.HDC]
_gdi.StartPage.restype = ctypes.c_int
_gdi.EndPage.argtypes = [wintypes.HDC]
_gdi.EndPage.restype = ctypes.c_int
_gdi.EndDoc.argtypes = [wintypes.HDC]
_gdi.EndDoc.restype = ctypes.c_int
_gdi.StretchDIBits.argtypes = [
    wintypes.HDC,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.LPVOID,
    wintypes.LPVOID,
    wintypes.UINT,
    wintypes.DWORD,
]
_gdi.StretchDIBits.restype = ctypes.c_int


class DOCINFOW(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_int),
        ("lpszDocName", wintypes.LPCWSTR),
        ("lpszOutput", wintypes.LPCWSTR),
        ("lpszDatatype", wintypes.LPCWSTR),
        ("fwType", wintypes.DWORD),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


def _printer_devmode(handle: int, name: str, opts: SheetOptions) -> bytes:
    """Return a DEVMODE normalised by the driver for the requested colour mode."""
    data = printers._read_level(handle, 9) or printers._read_level(handle, 2)
    if data is None:
        raise PrintError(f"No DEVMODE available for '{name}'")
    raw, _dm_size = data
    paper = opts.paper if opts.paper in ("A4", "Letter") else None
    orientation = opts.orientation if opts.orientation in ("portrait", "landscape") else None
    return printers._validate(handle, name, printers._patch(raw, opts.is_mono, paper, orientation))


def _blit_page(hdc: int, image: QImage, width_px: int, height_px: int) -> None:
    """Stretch one RGB page image onto the printable area of the printer DC."""
    image = image.convertToFormat(QImage.Format.Format_RGB32)
    info = BITMAPINFO()
    info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    info.bmiHeader.biWidth = image.width()
    info.bmiHeader.biHeight = -image.height()  # top-down DIB
    info.bmiHeader.biPlanes = 1
    info.bmiHeader.biBitCount = 32
    info.bmiHeader.biCompression = BI_RGB
    info.bmiHeader.biSizeImage = image.sizeInBytes()

    bits = bytes(image.constBits())
    result = _gdi.StretchDIBits(
        hdc,
        0,
        0,
        width_px,
        height_px,
        0,
        0,
        image.width(),
        image.height(),
        bits,
        byref(info),
        DIB_RGB_COLORS,
        SRCCOPY,
    )
    if result in (0, GDI_ERROR):
        raise PrintError("GDI could not send a page to the printer.")


def print_images(
    paths: Sequence[str],
    opts: SheetOptions,
    aspects: Sequence[float] | None = None,
    on_page: Callable[[int, int], None] | None = None,
    cancel: Callable[[], bool] | None = None,
    output_file: str | None = None,
) -> int:
    """Send every sheet to the printer with the requested colour mode."""
    if not paths:
        raise PrintError("No images selected")
    if not opts.printer:
        raise PrintError("No printer selected")

    name = opts.printer
    handle = printers._open_printer(name)
    if not handle:
        raise PrintError(f"Could not open printer '{name}'")

    try:
        devmode = _printer_devmode(handle, name, opts)
        devmode_buf = ctypes.create_string_buffer(devmode, len(devmode))
        hdc = _gdi.CreateDCW(None, name, None, cast(devmode_buf, wintypes.LPVOID))
        if not hdc:
            raise PrintError(f"Could not create a printer device context for '{name}'.")
        try:
            dpi = max(72, _gdi.GetDeviceCaps(hdc, LOGPIXELSX))
            # Rendering a whole sheet at the driver's native resolution (often
            # 600 DPI) builds a ~140 MB QImage per page and is very slow. 300
            # DPI is ample for photo sheets and is ~4x faster/ lighter. The
            # result is still stretched to the device's full width below.
            dpi = min(dpi, 300)
            width_px = max(1, _gdi.GetDeviceCaps(hdc, HORZRES))
            height_px = max(1, _gdi.GetDeviceCaps(hdc, VERTRES))

            doc = DOCINFOW()
            doc.cbSize = ctypes.sizeof(DOCINFOW)
            doc.lpszDocName = "PrintDesk Studio"
            doc.lpszOutput = output_file
            if _gdi.StartDocW(hdc, byref(doc)) <= 0:
                raise PrintError("The printer rejected the print job.")

            pages = chunk(list(paths), max(1, opts.per_sheet))
            try:
                for page_index, page_paths in enumerate(pages, start=1):
                    if cancel is not None and cancel():
                        raise PrintError("Cancelled")
                    if _gdi.StartPage(hdc) <= 0:
                        raise PrintError("The printer rejected a new page (paper size mismatch?)")
                    try:
                        image = render_page_image(page_paths, opts, aspects, dpi=dpi)
                        _blit_page(hdc, image, width_px, height_px)
                    finally:
                        _gdi.EndPage(hdc)
                    if on_page is not None:
                        on_page(page_index, len(pages))
            finally:
                _gdi.EndDoc(hdc)
            return len(pages)
        finally:
            _gdi.DeleteDC(hdc)
    finally:
        printers._winspool.ClosePrinter(handle)
