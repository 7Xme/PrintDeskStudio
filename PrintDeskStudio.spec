# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller one-folder build for PrintDesk Studio.

Build with:  .\\build.ps1

One-folder (onedir) layout is used on purpose: the one-file bootloader has to
extract ~250 MB of DLLs (PySide6 + Playwright's Node driver) to %TEMP% on
*every* launch, which made the window take 50-70 seconds to appear. With a
one-folder build nothing is extracted at startup, so the window appears in a
few seconds.
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all

ROOT = Path(SPECPATH)

datas = []
binaries = []
hiddenimports = []

# Playwright ships a Node driver plus its package; python-docx ships a default
# template. Both must travel with the executable.
for package in ("playwright", "docx"):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

hiddenimports += [
    "win32com",
    "win32com.client",
    "pythoncom",
    "pywintypes",
    "win32print",
    "win32api",
    "PIL.Image",
    "PIL.ImageQt",
    "PIL.JpegImagePlugin",
    "PIL.PngImagePlugin",
    "PIL.WebPImagePlugin",
]

icon_file = ROOT / "assets" / "printdesk.ico"
version_file = ROOT / "version_info.txt"

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "numpy", "pandas", "pytest"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],                       # binaries/datas live beside the EXE, not inside it
    exclude_binaries=True,    # required for one-folder (onedir) builds
    name="PrintDeskStudio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    contents_directory="_internal",
    icon=str(icon_file) if icon_file.is_file() else None,
    version=str(version_file) if version_file.is_file() else None,
)

# One-folder output: dist\PrintDeskStudio\PrintDeskStudio.exe plus its
# dependencies in dist\PrintDeskStudio\_internal\.
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="PrintDeskStudio",
)
