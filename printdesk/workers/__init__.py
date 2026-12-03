"""Background worker threads (never block the GUI thread)."""

from __future__ import annotations

import logging
import traceback
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from ..core.models import ImageItem, SheetOptions, TopicDoc

log = logging.getLogger("printdesk.workers")


class WorkerCancelled(Exception):
    """Raised inside a worker when the user pressed Cancel."""


class BaseWorker(QThread):
    """Common signal surface + safe run wrapper."""

    log_message = Signal(str, str)   # level, text
    status = Signal(str)             # one-line status for the UI
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._cancel_requested = False
        self._name = self.__class__.__name__

    # -- cancellation ----------------------------------------------------- #
    def cancel(self) -> None:
        self._cancel_requested = True

    def is_cancelled(self) -> bool:
        return self._cancel_requested

    # -- helpers ---------------------------------------------------------- #
    def log(self, level: str, message: str) -> None:
        getattr(log, level if level in ("debug", "info", "warning", "error") else "info")(
            "[%s] %s", self._name, message
        )
        self.log_message.emit(level, message)

    def note(self, message: str) -> None:
        self.status.emit(message)

    # -- QThread ---------------------------------------------------------- #
    def run(self) -> None:  # noqa: D102
        try:
            self.work()
        except WorkerCancelled:
            self.log("info", "Cancelled by the user.")
            self.cancelled.emit()
        except Exception as exc:  # noqa: BLE001
            log.error("%s failed: %s\n%s", self._name, exc, traceback.format_exc())
            self.failed.emit(str(exc) or exc.__class__.__name__)

    def work(self) -> None:  # pragma: no cover - abstract
        raise NotImplementedError


class SearchWorker(BaseWorker):
    """Scrape + download images for one query."""

    item_ready = Signal(object)          # ImageItem
    progress = Signal(int, int, str)     # done, target, message
    completed = Signal(list, str)        # list[ImageItem], session_dir

    def __init__(
        self,
        settings,
        query: str,
        count: int,
        session_dir: str | Path,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.query = query
        self.count = count
        self.session_dir = Path(session_dir)

    def work(self) -> None:
        from ..core.image_search import ImageSearchJob, SearchCancelled, SearchError

        job = ImageSearchJob(
            self.settings,
            self.query,
            self.count,
            self.session_dir,
            on_status=self.note,
            on_progress=lambda done, total, message: self.progress.emit(done, total, message),
            on_item=lambda item: self.item_ready.emit(item),
            on_log=self.log,
            cancel=self.is_cancelled,
        )
        try:
            items: list[ImageItem] = job.run()
        except SearchCancelled as exc:
            # Keep whatever was already downloaded: the UI keeps partial cards.
            raise WorkerCancelled() from exc
        except SearchError:
            raise

        if self.is_cancelled():
            raise WorkerCancelled()
        self.completed.emit(items, str(self.session_dir))


class TopicWorker(BaseWorker):
    """Generate a topic (Gemini automation or AI API), then build the .docx."""

    completed = Signal(object, str)      # TopicDoc, docx path

    def __init__(
        self,
        settings,
        topic: str,
        language: str,
        length: str,
        instructions: str,
        output_dir: str | Path,
        *,
        source: str = "automation",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.settings = settings
        self.topic = topic
        self.language = language
        self.length = length
        self.instructions = instructions
        self.output_dir = Path(output_dir)
        self.source = source

    def work(self) -> None:
        from ..core.docx_builder import build_topic_docx

        if self.source == "api":
            from ..core.ai_api import AIAPICancelled, AIAPIClient

            client = AIAPIClient(
                self.settings, on_status=self.note, on_log=self.log, cancel=self.is_cancelled
            )
            cancelled_error = AIAPICancelled
        else:
            from ..core.gemini import GeminiCancelled, GeminiClient

            client = GeminiClient(
                self.settings, on_status=self.note, on_log=self.log, cancel=self.is_cancelled
            )
            cancelled_error = GeminiCancelled

        try:
            document, raw = client.generate(
                self.topic, self.language, self.length, self.instructions
            )
        except cancelled_error as exc:
            raise WorkerCancelled() from exc

        if self.is_cancelled():
            raise WorkerCancelled()

        # Keep the actual reply for the "Raw reply" dialog.
        document.raw_text = raw

        self.note("Building the Word document…")
        path = build_topic_docx(
            document,
            self.output_dir,
            paper=self.settings.paper,
            body_size=11.5,
        )
        # Keep a portable copy next to the EXE so the same phrase can be
        # reused later without calling Gemini again.
        try:
            from ..core import library

            path = library.save_topic(self.topic, document, path)
        except Exception as exc:  # noqa: BLE001 - never fail a good document
            self.log("warning", f"Could not copy the topic to the local library: {exc}")
        self.log("info", f"Saved document: {path}")
        self.completed.emit(document, str(path))


# Old name kept for callers that still import it; the worker now handles both
# generation sources.
GeminiWorker = TopicWorker


class ModelsWorker(BaseWorker):
    """Fetch the free model catalogue without blocking the GUI."""

    completed = Signal(object)           # list[ModelInfo]

    def __init__(
        self,
        base: str,
        api_key: str = "",
        *,
        timeout: float = 25.0,
        free_only: bool = True,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.base = base
        self.api_key = api_key
        self.timeout = timeout
        self.free_only = free_only

    def work(self) -> None:
        from ..core.ai_models import fetch_models

        models = fetch_models(
            self.base,
            self.api_key,
            timeout=self.timeout,
            free_only=self.free_only,
        )
        if self.is_cancelled():
            raise WorkerCancelled()
        self.completed.emit(models)



class SaveImagesWorker(BaseWorker):
    """Copy the selected images into the local library next to the EXE."""

    completed = Signal(str, int)         # folder, number of new images

    def __init__(self, query: str, items: list[ImageItem], parent=None) -> None:
        super().__init__(parent)
        self.query = query
        self.items = list(items)

    def work(self) -> None:
        from ..core import library

        folder, added = library.save_images(self.query, self.items)
        if self.is_cancelled():
            raise WorkerCancelled()
        self.completed.emit(str(folder), added)


class PrintWorker(BaseWorker):
    """Print a batch of images or a .docx without freezing the UI."""

    progress = Signal(int, int, str)
    completed = Signal(int, str)         # pages, note

    def __init__(
        self,
        *,
        kind: str,
        options: SheetOptions,
        image_paths: list[str] | None = None,
        aspects: list[float] | None = None,
        docx_path: str = "",
        mono: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.kind = kind
        self.options = options
        self.image_paths = image_paths or []
        self.aspects = aspects or []
        self.docx_path = docx_path
        self.mono = mono

    def work(self) -> None:
        from ..core import docx_print, printers, sheet_render, win32_print

        if self.kind == "docx":
            self.note("Sending the document to the printer…")
            outcome = docx_print.print_docx(
                self.docx_path, self.options.printer, mono=self.mono, copies=1
            )
            self.completed.emit(1, outcome.note)
            return

        if not self.image_paths:
            raise RuntimeError("No images selected.")
        guard = printers.apply_print_defaults(
            self.options.printer, mono=self.mono, paper=self.options.paper,
            orientation=self.options.orientation,
        )
        on_page = lambda page, total: self.progress.emit(
            page, total, f"Printing page {page} / {total}…"
        )
        try:
            try:
                # Use the GDI path: Qt's Windows engine ignores the driver's
                # private colour setting, which makes colour jobs print B&W.
                pages = win32_print.print_images(
                    self.image_paths,
                    self.options,
                    self.aspects,
                    on_page=on_page,
                    cancel=self.is_cancelled,
                )
            except sheet_render.PrintError as exc:
                if str(exc) == "Cancelled":
                    raise
                self.log("warning", f"GDI print path failed ({exc}); using Qt engine.")
                pages = sheet_render.print_images(
                    self.image_paths,
                    self.options,
                    self.aspects,
                    on_page=on_page,
                    cancel=self.is_cancelled,
                )
        except sheet_render.PrintError as exc:
            if str(exc) == "Cancelled":
                raise WorkerCancelled() from exc
            raise
        finally:
            guard.restore()

        note = "Sent to the printer."
        if guard.changed:
            note += " Colour mode applied through the printer driver."
        elif self.mono:
            note += " Driver-level colour change was not available; grayscale was applied in software."
        self.completed.emit(pages, note)


class SheetPngWorker(BaseWorker):
    """Render the selected sheets to PNG files for the native print dialog."""

    progress = Signal(int, int, str)
    completed = Signal(list)             # list[str] PNG paths

    def __init__(
        self,
        *,
        options: SheetOptions,
        image_paths: list[str],
        aspects: list[float],
        out_dir: str | Path,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.options = options
        self.image_paths = list(image_paths)
        self.aspects = list(aspects)
        self.out_dir = Path(out_dir)

    def work(self) -> None:
        from ..core import sheet_render

        def on_page(page: int, total: int) -> None:
            self.progress.emit(page, total, f"Preparing page {page} / {total}…")

        try:
            paths = sheet_render.save_page_pngs(
                self.image_paths,
                self.options,
                self.aspects,
                self.out_dir,
                on_page=on_page,
                cancel=self.is_cancelled,
            )
        except sheet_render.PrintError as exc:
            if str(exc) == "Cancelled":
                raise WorkerCancelled() from exc
            raise
        if self.is_cancelled():
            raise WorkerCancelled()
        self.completed.emit([str(path) for path in paths])


class OpenDocWorker(BaseWorker):
    """Open a .docx in Word (COM can take a few seconds)."""

    completed = Signal(bool)

    def __init__(self, path: str, parent=None) -> None:
        super().__init__(parent)
        self.path = path

    def work(self) -> None:
        from ..core.docx_print import open_in_word

        used_word = open_in_word(self.path)
        self.completed.emit(used_word)


class PreviewRenderWorker(BaseWorker):
    """Render the sheet preview thumbnails without blocking the GUI thread."""

    page_rendered = Signal(int, object)  # page index, QImage

    def __init__(
        self,
        pages: list[list],
        options,
        aspects: list[float],
        dpi: int = 64,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.pages = pages
        self.options = options
        self.aspects = aspects
        self.dpi = dpi

    def work(self) -> None:
        from ..core import sheet_render

        for index, page_paths in enumerate(self.pages):
            if self.is_cancelled():
                raise WorkerCancelled()
            image = sheet_render.render_page_image(
                page_paths, self.options, self.aspects, dpi=self.dpi
            )
            if self.is_cancelled():
                raise WorkerCancelled()
            self.page_rendered.emit(index, image)


class PdfExportWorker(BaseWorker):
    """Export the exact image layout to PDF."""

    progress = Signal(int, int, str)
    completed = Signal(str)

    def __init__(
        self,
        options: SheetOptions,
        image_paths: list[str],
        aspects: list[float],
        out_path: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.options = options
        self.image_paths = image_paths
        self.aspects = aspects
        self.out_path = out_path

    def work(self) -> None:
        from ..core import sheet_render

        pages = sheet_render.export_pdf(
            self.image_paths,
            self.options,
            self.out_path,
            self.aspects,
            on_page=lambda page, total: self.progress.emit(
                page, total, f"Exporting page {page} / {total}…"
            ),
            cancel=self.is_cancelled,
        )
        self.completed.emit(self.out_path)
        self.log("info", f"PDF exported ({pages} pages): {self.out_path}")
