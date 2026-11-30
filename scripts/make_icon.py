"""Generate the Windows .ico used by the executable and shortcuts.

Usage::

    .\\.venv\\Scripts\\python.exe scripts\\make_icon.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from printdesk.ui.icons import brand_pixmap  # noqa: E402

SIZES = (16, 24, 32, 48, 64, 128, 256)


def main() -> int:
    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841
    assets = ROOT / "assets"
    assets.mkdir(parents=True, exist_ok=True)

    rendered: list[Image.Image] = []
    with tempfile.TemporaryDirectory(prefix="printdesk_icon_") as raw:
        folder = Path(raw)
        for size in SIZES:
            pixmap = brand_pixmap(size)
            png = folder / f"brand_{size}.png"
            if not pixmap.save(str(png), "PNG"):
                raise RuntimeError(f"Could not render icon at {size}px")
            rendered.append(Image.open(png).convert("RGBA").copy())

        largest = rendered[-1]
        ico_path = assets / "printdesk.ico"
        largest.save(ico_path, format="ICO", sizes=[(s, s) for s in SIZES])
        largest.save(assets / "printdesk.png", format="PNG")

    print(f"Wrote {ico_path} ({ico_path.stat().st_size // 1024} KB)")
    print(f"Wrote {assets / 'printdesk.png'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
