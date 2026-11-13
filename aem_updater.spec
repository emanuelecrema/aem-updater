# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec: single-file windowed executable -> dist/aem-updater[.exe]
# Run it through build.py (python build.py) rather than calling PyInstaller directly.
#
# Playwright (Node.js driver) and CustomTkinter (themes) ship their own
# PyInstaller hooks, so only our own resources need to be listed here.

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[("aem_updater/resources", "aem_updater/resources")],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["PIL", "pytest", "ruff"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="aem-updater",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # UPX-packed executables are often flagged by antivirus software
    runtime_tmpdir=None,
    console=False,  # GUI application: no terminal window on Windows
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
