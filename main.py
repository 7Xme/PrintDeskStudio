"""PrintDesk Studio launcher (source checkout and PyInstaller entry point)."""

from __future__ import annotations

import sys

from printdesk.main import main

if __name__ == "__main__":
    sys.exit(main())
