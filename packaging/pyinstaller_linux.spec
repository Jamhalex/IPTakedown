# -*- mode: python ; coding: utf-8 -*-
import pathlib

from PyInstaller.building.build_main import Analysis, COLLECT, EXE, PYZ

block_cipher = None

here = pathlib.Path(__file__).resolve().parents[1]

datas = []
for resource in ("registry", "schemas", "docs", "adapters"):
    path = here / resource
    if path.exists():
        datas.append((str(path), resource))

a = Analysis(
    ["run_desktop.py"],
    pathex=[str(here)],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="IPTakedownDesktop",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    name="IPTakedownDesktop",
    distpath=str(here / "dist" / "IPTakedownDesktop"),
)
