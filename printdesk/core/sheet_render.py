"""Grid layout, on-screen preview, PDF export and direct printing of images."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Callable, Sequence

from PySide6.QtCore import QMarginsF, QRect, QRectF, QSize, QSizeF, Qt
from PySide6.QtGui import QColor, QImage, QPageLayout, QPageSize, QPainter, QPen
from PySide6.QtPrintSupport import QPrinter

from .image_utils import draw_in_cell, load_for_cell
from .models import SheetOptions

MM_TO_PT = 72.0 / 25.4
PREVIEW_DPI = 112
PRINT_DPI = 300

GUIDE_COLOR = QColor(176, 182, 192)


class PrintError(RuntimeError):
    """Raised when the print subsystem refuses the job."""


# --------------------------------------------------------------------------- #
# Geometry
# --------------------------------------------------------------------------- #
def page_size_pt(opts: SheetOptions) -> QSizeF:
    width_mm, height_mm = opts.page_size_mm
    return QSizeF(width_mm * MM_TO_PT, height_mm * MM_TO_PT)


def choose_grid(
    count: int,
    page_w: float,
    page_h: float,
    margin_mm: float,
    gap_mm: float,
    aspect: float = 1.0,
) -> tuple[int, int]:
    """Pick the column/row split that gives the largest usable image area."""
    count = max(1, count)
    margin = margin_mm * MM_TO_PT
    gap = gap_mm * MM_TO_PT
    avail_w = max(1.0, page_w - 2 * margin)
    avail_h = max(1.0, page_h - 2 * margin)
    aspect = max(0.2, min(5.0, aspect or 1.0))

    best: tuple[float, int, int] | None = None
    for cols in range(1, count + 1):
        if count % cols:
            continue
        rows = count // cols
        cell_w = (avail_w - gap * (cols - 1)) / cols
        cell_h = (avail_h - gap * (rows - 1)) / rows
        if cell_w <= 1 or cell_h <= 1:
            continue
        fitted_h = min(cell_h, cell_w / aspect)
        area = aspect * fitted_h * fitted_h
        balance = min(cell_w, cell_h) / max(cell_w, cell_h)
        score = area * (0.92 + 0.08 * balance)
        if best is None or score > best[0]:
            best = (score, cols, rows)
    if best is None:
        return 1, count
    return best[1], best[2]


def compute_cells(
    opts: SheetOptions, count: int, aspect: float = 1.0
) -> tuple[list[QRectF], int, int]:
    """Return cell rectangles in points, top-left origin, plus (cols, rows).

    The grid is always derived from ``opts.per_sheet`` so every page of a job
    shares identical geometry; a short final page simply leaves empty cells.
    """
    page_w, page_h = page_size_pt(opts).toTuple()
    margin = opts.margin_mm * MM_TO_PT
    gap = opts.gap_mm * MM_TO_PT
    grid_count = max(1, min(9, opts.per_sheet))
    if grid_count == 1:
        # Single-image mode: the picture owns the whole sheet.  Margins,
        # gaps and grid geometry do not apply; the Fit/Fill choice still
        # decides whether the whole image is shown or cropped to the edges.
        return [QRectF(0.0, 0.0, page_w, page_h)], 1, 1
    cols, rows = choose_grid(grid_count, page_w, page_h, opts.margin_mm, opts.gap_mm, aspect)
    avail_w = page_w - 2 * margin
    avail_h = page_h - 2 * margin
    cell_w = (avail_w - gap * (cols - 1)) / cols
    cell_h = (avail_h - gap * (rows - 1)) / rows

    cells: list[QRectF] = []
    for row in range(rows):
        for col in range(cols):
            if len(cells) >= max(1, min(count, grid_count)):
                break
            x = margin + col * (cell_w + gap)
            y = margin + row * (cell_h + gap)
            cells.append(QRectF(x, y, cell_w, cell_h))
    return cells, cols, rows


def total_pages(count: int, per_sheet: int) -> int:
    per_sheet = max(1, per_sheet)
    return max(0, math.ceil(count / per_sheet))


def chunk(items: Sequence, size: int) -> list[list]:
    size = max(1, size)
    return [list(items[i : i + size]) for i in range(0, len(items), size)]


def _representative_aspect(aspects: Sequence[float] | None) -> float:
    if not aspects:
        return 1.0
    values = sorted(a for a in aspects if a and a > 0)
    if not values:
        return 1.0
    return values[len(values) // 2]


# --------------------------------------------------------------------------- #
# Drawing
# --------------------------------------------------------------------------- #
def draw_page_content(
    painter: QPainter,
    paths: Sequence[str | Path],
    opts: SheetOptions,
    aspects: Sequence[float] | None = None,
    page_w: float | None = None,
    page_h: float | None = None,
    with_page_border: bool = False,
) -> None:
    """Paint one page in point coordinates (0,0)-(page_w,page_h)."""
    size = page_size_pt(opts)
    page_w = page_w or size.width()
    page_h = page_h or size.height()
    page_rect = QRectF(0, 0, page_w, page_h)

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.fillRect(page_rect, QColor(255, 255, 255))

    if not paths:
        painter.restore()
        return

    cells, _cols, _rows = compute_cells(opts, len(paths), _representative_aspect(aspects))
    scale = painter.transform().m11() or 1.0
    dpi = max(72.0, scale * 72.0)

    for cell, path in zip(cells, paths):
        box_px = QSize(
            max(8, int(cell.width() / 72.0 * dpi)),
            max(8, int(cell.height() / 72.0 * dpi)),
        )
        image = load_for_cell(path, box_px, opts.fit == "cover", opts.is_mono)
        if image is not None:
            draw_in_cell(painter, image, cell, opts.fit == "cover")
        else:
            missing_pen = QPen(QColor(214, 218, 224), 0.6)
            missing_pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(missing_pen)
            painter.setBrush(QColor(247, 248, 250))
            painter.drawRect(cell)
            painter.setBrush(Qt.BrushStyle.NoBrush)

        if opts.cut_guides and opts.per_sheet > 1:
            # A full-page image has nothing to cut around.
            guide = QPen(GUIDE_COLOR, 0.45)
            guide.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(guide)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(cell)

    if with_page_border:
        painter.setPen(QPen(QColor(206, 211, 219), 0.5))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRectF(0.4, 0.4, page_w - 0.8, page_h - 0.8))

    painter.restore()


# --------------------------------------------------------------------------- #
# Preview
# --------------------------------------------------------------------------- #
def render_page_image(
    paths: Sequence[str | Path],
    opts: SheetOptions,
    aspects: Sequence[float] | None = None,
    dpi: int = PREVIEW_DPI,
) -> QImage:
    """Render a page to a QImage at ``dpi`` for the live preview."""
    size = page_size_pt(opts)
    width_px = max(40, int(size.width() / 72.0 * dpi))
    height_px = max(40, int(size.height() / 72.0 * dpi))
    image = QImage(width_px, height_px, QImage.Format.Format_RGB32)
    image.setDotsPerMeterX(int(dpi / 0.0254))
    image.setDotsPerMeterY(int(dpi / 0.0254))
    image.fill(QColor(255, 255, 255))

    painter = QPainter(image)
    try:
        painter.scale(dpi / 72.0, dpi / 72.0)
        draw_page_content(
            painter,
            paths,
            opts,
            aspects,
            page_w=size.width(),
            page_h=size.height(),
            with_page_border=True,
        )
    finally:
        painter.end()
    return image


def save_page_pngs(
    paths: Sequence[str | Path],
    opts: SheetOptions,
    aspects: Sequence[float] | None,
    out_dir: str | Path,
    dpi: int = PRINT_DPI,
    on_page: Callable[[int, int], None] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> list[Path]:
    """Render every sheet to a PNG file in ``out_dir``.

    The files are handed to the native print dialog, so the printer driver
    (not this app) decides the final colour mode.
    """
    if not paths:
        raise PrintError("No images selected")
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    pages = chunk(list(paths), max(1, opts.per_sheet))
    saved: list[Path] = []
    for index, page_paths in enumerate(pages, start=1):
        if cancel is not None and cancel():
            raise PrintError("Cancelled")
        image = render_page_image(page_paths, opts, aspects, dpi=dpi)
        destination = target_dir / f"page_{index:02d}.png"
        if not image.save(str(destination), "PNG"):
            raise PrintError(f"Could not write {destination.name}")
        saved.append(destination)
        if on_page is not None:
            on_page(index, len(pages))
    return saved


# --------------------------------------------------------------------------- #
# Printer plumbing
# --------------------------------------------------------------------------- #
def _configure_printer(opts: SheetOptions, pdf_path: Path | None = None) -> QPrinter:
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setResolution(PRINT_DPI)
    printer.setDocName("PrintDesk Studio")
    printer.setCreator("PrintDesk Studio")

    page_id = QPageSize.PageSizeId.A4 if opts.paper == "A4" else QPageSize.PageSizeId.Letter
    printer.setPageSize(QPageSize(page_id))
    printer.setPageOrientation(
        QPageLayout.Orientation.Landscape
        if opts.orientation == "landscape"
        else QPageLayout.Orientation.Portrait
    )
    printer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Millimeter)
    printer.setFullPage(True)

    if pdf_path is not None:
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(pdf_path))
    else:
        if not opts.printer:
            raise PrintError("No printer selected")
        printer.setPrinterName(opts.printer)

    # Colour mode must be set *after* the printer/output format.  Changing
    # either one swaps Qt's print engine and silently resets the colour mode
    # to the driver default (which is often monochrome).
    printer.setColorMode(
        QPrinter.ColorMode.GrayScale if opts.is_mono else QPrinter.ColorMode.Color
    )
    return printer


def _apply_page_transform(painter: QPainter, printer: QPrinter, opts: SheetOptions) -> None:
    size = page_size_pt(opts)
    resolution = max(72, printer.resolution())
    rect = printer.pageLayout().paintRectPixels(resolution)
    if rect.width() <= 0 or rect.height() <= 0:
        rect = QRect(
            0,
            0,
            int(size.width() / 72.0 * resolution),
            int(size.height() / 72.0 * resolution),
        )
    painter.setViewport(rect)
    painter.setWindow(QRect(0, 0, int(round(size.width())), int(round(size.height()))))


def _run_job(
    paths: Sequence[str | Path],
    opts: SheetOptions,
    aspects: Sequence[float] | None,
    pdf_path: Path | None,
    on_page: Callable[[int, int], None] | None,
    cancel: Callable[[], bool] | None,
) -> int:
    if not paths:
        raise PrintError("No images selected")

    per_sheet = max(1, opts.per_sheet)
    pages = chunk(list(paths), per_sheet)
    printer = _configure_printer(opts, pdf_path)

    painter = QPainter()
    if not painter.begin(printer):
        state = getattr(printer, "printerState", lambda: None)()
        raise PrintError(
            f"Could not start the print job on '{opts.printer or 'PDF'}'. "
            f"Printer state: {state}."
        )
    try:
        for page_index, page_paths in enumerate(pages, start=1):
            if cancel is not None and cancel():
                raise PrintError("Cancelled")
            if page_index > 1 and not printer.newPage():
                raise PrintError("The printer rejected a new page (paper size mismatch?)")
            _apply_page_transform(painter, printer, opts)
            draw_page_content(painter, page_paths, opts, aspects)
            if on_page is not None:
                on_page(page_index, len(pages))
    finally:
        painter.end()

    state = getattr(printer, "printerState", lambda: None)()
    if state is not None and str(state).lower().endswith("error"):
        raise PrintError("The printer reported an error. Check paper, toner and the queue.")
    return len(pages)


def print_images(
    paths: Sequence[str | Path],
    opts: SheetOptions,
    aspects: Sequence[float] | None = None,
    on_page: Callable[[int, int], None] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> int:
    """Send every sheet to the selected printer. Returns the page count."""
    return _run_job(paths, opts, aspects, None, on_page, cancel)


def print_png_files(
    png_paths: Sequence[str | Path],
    printer: QPrinter,
    on_page: Callable[[int, int], None] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> int:
    """Print already-rendered page PNGs through a configured ``QPrinter``.

    The printer is the one returned by the native print dialog, so the colour
    mode chosen by the user in the driver's Preferences window is respected.
    """
    if not png_paths:
        raise PrintError("No pages to print")

    # The page images already contain their own margins.  Full page keeps the
    # painter origin at the top-left of the paper, so the image maps 1:1.
    printer.setFullPage(True)
    painter = QPainter()
    if not painter.begin(printer):
        state = getattr(printer, "printerState", lambda: None)()
        raise PrintError(f"Could not start the print job. Printer state: {state}.")
    try:
        resolution = max(72, printer.resolution())
        rect = printer.pageLayout().paintRectPixels(resolution)
        if rect.width() <= 0 or rect.height() <= 0:
            fallback = printer.pageRect(QPrinter.Unit.DevicePixel)
            rect = QRect(0, 0, max(1, fallback.width()), max(1, fallback.height()))

        for index, path in enumerate(png_paths, start=1):
            if cancel is not None and cancel():
                raise PrintError("Cancelled")
            if index > 1 and not printer.newPage():
                raise PrintError("The printer rejected a new page (paper size mismatch?)")

            image = QImage(str(path))
            if image.isNull():
                raise PrintError(f"Could not read {Path(path).name}")

            # Fit the page image inside the paper without distorting it.
            image_aspect = image.width() / max(1, image.height())
            rect_aspect = rect.width() / max(1, rect.height())
            viewport = rect
            if image_aspect > rect_aspect:
                height = max(1, int(round(rect.width() / image_aspect)))
                viewport = QRect(
                    rect.x(), rect.y() + (rect.height() - height) // 2, rect.width(), height
                )
            elif image_aspect < rect_aspect:
                width = max(1, int(round(rect.height() * image_aspect)))
                viewport = QRect(
                    rect.x() + (rect.width() - width) // 2, rect.y(), width, rect.height()
                )

            painter.setViewport(viewport)
            painter.setWindow(QRect(0, 0, image.width(), image.height()))
            painter.drawImage(0, 0, image)
            if on_page is not None:
                on_page(index, len(png_paths))
    finally:
        painter.end()

    state = getattr(printer, "printerState", lambda: None)()
    if state is not None and str(state).lower().endswith("error"):
        raise PrintError("The printer reported an error. Check paper, toner and the queue.")
    return len(png_paths)


def export_pdf(
    paths: Sequence[str | Path],
    opts: SheetOptions,
    out_path: str | Path,
    aspects: Sequence[float] | None = None,
    on_page: Callable[[int, int], None] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> int:
    """Write the same layout to a PDF file (preview, archiving, tests)."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    return _run_job(paths, opts, aspects, out, on_page, cancel)
