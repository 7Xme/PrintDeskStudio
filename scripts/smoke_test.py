"""Offline smoke test: layout rendering, PDF export, docx building, parsing.

Run with the project virtualenv::

    .\\.venv\\Scripts\\python.exe scripts\\smoke_test.py

It never touches the network or a real printer, so it is safe to run after
every change.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from pathlib import Path

# The Windows console defaults to a legacy code page (cp1252 on many systems),
# which cannot print the Arabic file names generated below. Force UTF-8 output
# so this self-test is reliable from PowerShell, cmd and build.ps1 alike.
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from printdesk.core import sheet_render  # noqa: E402
from printdesk.core.docx_builder import build_topic_docx  # noqa: E402
from printdesk.core.models import ImageItem, Section, SheetOptions, TopicDoc  # noqa: E402
from printdesk.core.topic_parse import topic_from_text  # noqa: E402
from printdesk.ui.preview_html import topic_html  # noqa: E402

SAMPLES = {
    "ar": {
        "title": "كرة القدم",
        "introduction": "كرة القدم من أشهر الرياضات في العالم، ويحبها الملايين.",
        "sections": [
            Section(
                heading="تاريخ اللعبة",
                paragraphs=["نشأت كرة القدم الحديثة في إنجلترا خلال القرن التاسع عشر."],
                bullet_points=["قوانين موحدة", "انتشار سريع"],
            ),
            Section(
                heading="فوائد الرياضة",
                paragraphs=["تُحسّن اللياقة البدنية وتُقوّي روح الفريق."],
                bullet_points=[],
            ),
        ],
        "conclusion": "تبقى كرة القدم رياضة تجمع الشعوب وتُلهم الأجيال.",
    },
    "fr": {
        "title": "L'intelligence artificielle",
        "introduction": "L'intelligence artificielle transforme notre quotidien.",
        "sections": [
            Section(
                heading="Définition",
                paragraphs=["L'IA regroupe des techniques qui imitent le raisonnement humain."],
                bullet_points=["Apprentissage automatique", "Traitement du langage"],
            )
        ],
        "conclusion": "L'IA reste un outil puissant qui demande un usage responsable.",
    },
    "en": {
        "title": "The water cycle",
        "introduction": "Water moves constantly between the oceans, the air and the land.",
        "sections": [
            Section(
                heading="Evaporation",
                paragraphs=["Heat from the sun turns liquid water into vapour."],
                bullet_points=["Sunlight", "Temperature"],
            )
        ],
        "conclusion": "The water cycle keeps ecosystems alive and stable.",
    },
}


def make_images(folder: Path, count: int = 7) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    colours = [
        (31, 90, 214),
        (11, 122, 83),
        (190, 42, 42),
        (168, 91, 7),
        (88, 60, 160),
        (15, 118, 140),
        (70, 70, 70),
    ]
    for index in range(count):
        width = 900 + index * 40
        height = 600 + (index % 3) * 180
        image = Image.new("RGB", (width, height), colours[index % len(colours)])
        # Add a light band so "contain" vs "cover" is visibly different.
        for x in range(0, width, 24):
            for y in range(0, height, 24):
                if (x // 24 + y // 24) % 2 == 0:
                    image.putpixel((x, y), (245, 245, 245))
        path = folder / f"sample_{index + 1:02d}.jpg"
        image.save(path, quality=88)
        paths.append(path)
    return paths


def check_docx(folder: Path) -> None:
    for language, payload in SAMPLES.items():
        document = TopicDoc(language=language, **payload)
        path = build_topic_docx(document, folder, paper="A4")
        assert path.is_file(), f"missing docx for {language}"
        size = path.stat().st_size
        assert size > 6_000, f"docx too small for {language}: {size} bytes"
        print(f"  docx {language}: {path.name} ({size // 1024} KB)")

        html = topic_html(document)
        import html as html_module

        assert "<h1" in html and html_module.escape(document.title) in html
        print(f"  html {language}: {len(html)} chars")


def check_layout(folder: Path, images: list[Path]) -> None:
    app = QApplication.instance() or QApplication([])  # noqa: F841
    aspects = []
    for path in images:
        with Image.open(path) as handle:
            aspects.append(handle.width / handle.height)

    combos = [
        (2, "portrait", "contain"),
        (4, "portrait", "cover"),
        (6, "landscape", "contain"),
        (9, "portrait", "contain"),
    ]
    for per_sheet, orientation, fit in combos:
        options = SheetOptions(
            per_sheet=per_sheet,
            paper="A4",
            orientation=orientation,
            fit=fit,
            margin_mm=8,
            gap_mm=4,
            cut_guides=True,
        )
        pages = sheet_render.total_pages(len(images), per_sheet)
        image = sheet_render.render_page_image(images[:per_sheet], options, aspects[:per_sheet], dpi=70)
        assert not image.isNull(), f"render failed for {per_sheet}/{orientation}/{fit}"
        print(f"  render {per_sheet}/sheet {orientation} {fit}: {pages} page(s), {image.width()}x{image.height()}")

    pdf_path = folder / "sheets.pdf"
    options = SheetOptions(per_sheet=4, paper="A4", orientation="portrait")
    written = sheet_render.export_pdf(images, options, pdf_path, aspects)
    assert pdf_path.is_file() and pdf_path.stat().st_size > 10_000
    print(f"  pdf: {written} page(s), {pdf_path.stat().st_size // 1024} KB")


def check_png_pages(folder: Path, images: list[Path]) -> None:
    """The print flow: render sheets to PNG, then print them via QPrinter."""
    from PySide6.QtGui import QPageSize
    from PySide6.QtPdf import QPdfDocument
    from PySide6.QtPrintSupport import QPrinter

    app = QApplication.instance() or QApplication([])  # noqa: F841
    aspects = []
    for path in images:
        with Image.open(path) as handle:
            aspects.append(handle.width / handle.height)

    options = SheetOptions(per_sheet=4, paper="A4", orientation="portrait", color_mode="color")
    pages = sheet_render.save_page_pngs(
        [str(path) for path in images[:4]], options, aspects[:4], folder / "pages", dpi=110
    )
    assert len(pages) == 1, f"expected one page, got {len(pages)}"
    assert pages[0].is_file() and pages[0].stat().st_size > 0
    with Image.open(pages[0]) as png:
        ratio = png.width / png.height
        assert abs(ratio - 210 / 297) < 0.01, f"not A4 portrait: {png.width}x{png.height}"
        rgb = png.convert("RGB")
        samples = [
            rgb.getpixel((x, y))
            for x in range(0, rgb.width, 17)
            for y in range(0, rgb.height, 17)
        ]
        colourful = sum(1 for r, g, b in samples if max(r, g, b) - min(r, g, b) > 25)
        assert colourful > len(samples) // 10, f"colour lost in PNG ({colourful}/{len(samples)})"
    print(f"  png page: {pages[0].name} ({pages[0].stat().st_size // 1024} KB)")

    pdf_path = folder / "printed.pdf"
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(str(pdf_path))
    printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    printer.setResolution(110)
    printed = sheet_render.print_png_files([str(path) for path in pages], printer)
    assert printed == len(pages)
    assert pdf_path.is_file() and pdf_path.stat().st_size > 1_000

    document = QPdfDocument()
    document.load(str(pdf_path))
    assert document.pageCount() == len(pages), document.pageCount()
    size = document.pagePointSize(0)
    assert abs(size.width() - 595) < 3 and abs(size.height() - 842) < 3
    document.close()
    print(f"  printed png -> pdf: {printed} page(s), {pdf_path.stat().st_size // 1024} KB")


def check_parsing() -> None:
    payload = """Here is the JSON you asked for:
```json
{
  "title": "Test topic",
  "language": "en",
  "introduction": "Intro paragraph.",
  "sections": [
    {"heading": "First", "paragraphs": ["One.", "Two."], "bullet_points": ["A", "B"]}
  ],
  "conclusion": "Done."
}
```
Trailing commentary that must be ignored.
"""
    document = topic_from_text(payload, fallback_language="ar")
    assert document is not None
    assert document.title == "Test topic"
    assert document.language == "en"
    assert len(document.sections) == 1
    assert document.sections[0].bullet_points == ["A", "B"]
    print(f"  parsed: {document.summary()}")

    broken = '{"title": "Partial", "sections": [{"heading": "H", "paragraphs": ["p"]}'
    recovered = topic_from_text(broken, fallback_language="ar")
    assert recovered is not None and recovered.title == "Partial"
    print(f"  repaired: {recovered.summary()}")


def check_items(folder: Path, images: list[Path]) -> None:
    items = [
        ImageItem(
            index=index + 1,
            url=f"https://example.com/{path.name}",
            path=str(path),
            thumb=str(path),
            width=Image.open(path).width,
            height=Image.open(path).height,
        )
        for index, path in enumerate(images)
    ]
    chunked = sheet_render.chunk(items, 4)
    assert len(chunked) == 2
    assert len(chunked[-1]) == 3
    print(f"  items: {len(items)} -> {len(chunked)} chunks")


def check_topic_api() -> None:
    """The AI API client against a local OpenAI-compatible mock endpoint."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from printdesk.config import Settings
    from printdesk.core.ai_api import AIAPIClient, AIAPIError

    article = {
        "title": "API topic",
        "language": "ar",
        "introduction": "مقدمة قصيرة.",
        "sections": [
            {"heading": "قسم", "paragraphs": ["فقرة."], "bullet_points": ["أ", "ب"]}
        ],
        "conclusion": "خاتمة.",
    }
    seen: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", 0))
            seen.append(json.loads(self.rfile.read(length)))
            assert self.headers.get("Authorization") == "Bearer test-key"
            content = json.dumps(article, ensure_ascii=False)
            reply = json.dumps(
                {"choices": [{"message": {"role": "assistant", "content": content}}]}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

        def log_message(self, *_args) -> None:  # noqa: D102
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        settings = Settings(
            topic_source="api",
            ai_api_base=f"http://127.0.0.1:{server.server_port}",
            ai_api_key="test-key",
            ai_model="test-model",
            ai_timeout_s=20,
        )
        document, _raw = AIAPIClient(settings).generate("كرة القدم", "ar", "short", "")
        assert document.title == "API topic"
        assert document.language == "ar"
        assert len(document.sections) == 1
        assert seen and seen[0]["model"] == "test-model"
        print(f"  ai api: {document.summary()}")

        no_key = Settings(
            topic_source="api",
            ai_api_base=f"http://127.0.0.1:{server.server_port}",
            ai_api_key="",
            ai_model="test-model",
        )
        try:
            AIAPIClient(no_key).generate("topic", "en", "short", "")
        except AIAPIError as exc:
            assert "API key" in str(exc)
        else:
            raise AssertionError("missing API key was not reported")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def check_model_ranking() -> None:
    """The auto-picker must prefer the strongest free chat model."""
    from printdesk.core.ai_models import ModelInfo, best_free_model, provider_for_base

    models = [
        ModelInfo(
            id="paid/very-strong-model",
            name="Paid",
            provider="openrouter",
            base="https://openrouter.ai/api/v1",
            free=False,
            context_length=1_000_000,
            score=999,
        ),
        ModelInfo(
            id="tiny/free-model",
            name="Tiny",
            provider="openrouter",
            base="https://openrouter.ai/api/v1",
            free=True,
            context_length=8_192,
            score=10,
        ),
        ModelInfo(
            id="nvidia/nemotron-3.5-super-vl:free",
            name="Nemotron",
            provider="openrouter",
            base="https://openrouter.ai/api/v1",
            free=True,
            context_length=1_000_000,
            score=140,
        ),
    ]
    best = best_free_model(models)
    assert best is not None and best.id == "nvidia/nemotron-3.5-super-vl:free", best
    assert provider_for_base("https://openrouter.ai/api/v1") == "openrouter"
    assert provider_for_base("https://generativelanguage.googleapis.com/v1beta/openai") == "gemini"
    print(f"  model ranking: {best.id}")


def check_topic_fallback() -> None:
    """A failing primary provider must fall through to the configured fallback."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from printdesk.config import Settings
    from printdesk.core.ai_api import AIAPIClient

    article = {
        "title": "Fallback topic",
        "language": "en",
        "introduction": "From the second provider.",
        "sections": [
            {"heading": "Section", "paragraphs": ["Body."], "bullet_points": ["A"]}
        ],
        "conclusion": "Done.",
    }

    class FailingHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            self.send_response(503)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error": {"message": "quota exceeded"}}')

        def log_message(self, *_args) -> None:  # noqa: D102
            pass

    class GoodHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            assert self.headers.get("Authorization") == "Bearer fallback-key"
            content = json.dumps(article, ensure_ascii=False)
            reply = json.dumps(
                {"choices": [{"message": {"role": "assistant", "content": content}}]}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

        def log_message(self, *_args) -> None:  # noqa: D102
            pass

    first = ThreadingHTTPServer(("127.0.0.1", 0), FailingHandler)
    second = ThreadingHTTPServer(("127.0.0.1", 0), GoodHandler)
    threads = [
        threading.Thread(target=server.serve_forever, daemon=True)
        for server in (first, second)
    ]
    for thread in threads:
        thread.start()
    try:
        settings = Settings(
            topic_source="api",
            ai_api_base=f"http://127.0.0.1:{first.server_port}",
            ai_api_key="primary-key",
            ai_model="primary-model",
            ai_timeout_s=20,
            ai_fallback_enabled=True,
            ai_fallbacks=[
                {
                    "label": "",
                    "base": f"http://127.0.0.1:{second.server_port}",
                    "key": "fallback-key",
                    "model": "fallback-model",
                }
            ],
        )
        document, _raw = AIAPIClient(settings).generate("test", "en", "short", "")
        assert document.title == "Fallback topic", document.title
        print(f"  fallback: {document.summary()}")
    finally:
        for server in (first, second):
            server.shutdown()
            server.server_close()
        for thread in threads:
            thread.join(timeout=3)


def check_auto_model_fallback() -> None:
    """Auto mode must try the next free model when the best one fails."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from printdesk.config import Settings
    from printdesk.core.ai_api import AIAPIClient

    article = {
        "title": "Second model",
        "language": "en",
        "introduction": "The backup model answered.",
        "sections": [
            {"heading": "Section", "paragraphs": ["Body."], "bullet_points": ["A"]}
        ],
        "conclusion": "Done.",
    }
    seen: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if not self.path.startswith("/models"):
                self.send_response(404)
                self.end_headers()
                return
            body = json.dumps(
                {
                    "data": [
                        {"id": "best-model", "context_length": 1_000_000},
                        {"id": "backup-model", "context_length": 262_144},
                    ]
                }
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length))
            seen.append(payload["model"])
            if payload["model"] == "best-model":
                body = b'{"error": {"message": "model is temporarily unavailable"}}'
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            content = json.dumps(article, ensure_ascii=False)
            body = json.dumps(
                {"choices": [{"message": {"role": "assistant", "content": content}}]}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args) -> None:  # noqa: D102
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        settings = Settings(
            topic_source="api",
            ai_api_base=f"http://127.0.0.1:{server.server_port}",
            ai_api_key="test-key",
            ai_model="auto",
            ai_timeout_s=20,
            ai_fallback_enabled=False,
        )
        document, _raw = AIAPIClient(settings).generate("test", "en", "short", "")
        assert document.title == "Second model", document.title
        assert seen == ["best-model", "backup-model"], seen
        print(f"  auto model fallback: {document.title} via {seen[-1]}")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def check_topic_worker_guard() -> None:
    """A deleted QThread must not crash the Topics tab when it is inspected."""
    import shiboken6
    from PySide6.QtCore import QThread

    from printdesk.config import Settings
    from printdesk.ui.topic_tab import TopicTab

    class QuickThread(QThread):
        def run(self) -> None:
            return

    tab = TopicTab(Settings())
    worker = QuickThread()
    worker.start()
    worker.wait()
    tab.print_worker = worker
    delete = getattr(shiboken6, "delete", None)
    if delete is not None:
        delete(worker)
    # This used to raise: libshiboken: Internal C++ object already deleted.
    tab._set_busy(False)
    assert tab._worker_running(tab.print_worker) is False
    tab.print_worker = None
    print("  topic worker guard: deleted worker handled safely")


def main() -> int:
    print("PrintDesk Studio smoke test")
    with tempfile.TemporaryDirectory(prefix="printdesk_smoke_") as raw:
        folder = Path(raw)
        images = make_images(folder / "images")
        print(f"created {len(images)} sample images")
        check_items(folder, images)
        check_layout(folder, images)
        check_png_pages(folder, images)
        check_docx(folder / "docs")
        check_parsing()
        check_topic_api()
        check_model_ranking()
        check_topic_fallback()
        check_auto_model_fallback()
        check_topic_worker_guard()
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
