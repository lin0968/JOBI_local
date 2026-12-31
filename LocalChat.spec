# -*- mode: python ; coding: utf-8 -*-
"""LocalChat（九嗶 JOBI）PyInstaller 6+ onedir 打包設定檔。

用法：
  pyinstaller --noconfirm LocalChat.spec

說明：
- 執行時期檔案（engine\\、models\\、skills\\、web\\、certs\\、data\\）依 app\\paths.py
  設計放在與 LocalChat.exe 同層，不應包進 _internal\\ 內（保持可移植與使用者可替換技能/模型）。
- _internal\\ 僅放置 Python 3.12 直譯器、標準函式庫、PySide6、numpy、sherpa_onnx、pypinyin。
"""

import shutil
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

SPEC_ROOT = Path(SPECPATH)

# sherpa_onnx 與 pypinyin 需保留動態連結庫與詞庫/字典資料檔
sherpa_datas, sherpa_binaries, sherpa_hidden = collect_all("sherpa_onnx")
pinyin_datas, pinyin_binaries, pinyin_hidden = collect_all("pypinyin")

a = Analysis(
    ["main.py"],
    pathex=[str(SPEC_ROOT)],
    binaries=sherpa_binaries + pinyin_binaries,
    datas=sherpa_datas + pinyin_datas,
    hiddenimports=sherpa_hidden + pinyin_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "scipy", "PIL", "pytest"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="LocalChat",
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
    contents_directory="_internal",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="LocalChat",
)

# 將與 LocalChat.exe 同層的執行資源（不包含 models/ 與 data/）複製至輸出目錄
out_dir = Path(DISTPATH) / "LocalChat"
for folder in ("web", "skills", "certs", "engine"):
    src = SPEC_ROOT / folder
    dst = out_dir / folder
    if src.is_dir():
        shutil.copytree(src, dst, dirs_exist_ok=True)
readme = SPEC_ROOT / "README.md"
if readme.is_file():
    shutil.copy2(readme, out_dir / "README.md")
