# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
import sys


bundled_binaries = []
bundled_datas = [("THIRD_PARTY_NOTICES.md", ".")]
if sys.platform == "win32":
    ffmpeg = Path(__file__).parent / "vendor" / "ffmpeg" / "ffmpeg.exe"
    if not ffmpeg.is_file():
        raise SystemExit("Windows builds require vendor/ffmpeg/ffmpeg.exe (LGPL static build).")
    bundled_binaries.append((str(ffmpeg), "ffmpeg"))
    build_info = ffmpeg.with_name("build-info.txt")
    if build_info.is_file():
        bundled_datas.append((str(build_info), "ffmpeg"))

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=bundled_binaries,
    datas=bundled_datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="DubbingStudio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
