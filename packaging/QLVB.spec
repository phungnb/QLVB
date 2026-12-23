# -*- mode: python ; coding: utf-8 -*-
# Cấu hình đóng gói PyInstaller dùng chung cho máy lập trình và GitHub Actions.
# Chạy từ gốc repo:  pyinstaller --noconfirm packaging/QLVB.spec
import os

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))  # noqa: F821 - SPECPATH do PyInstaller cấp
SRC = os.path.join(ROOT, "src")

datas = [(os.path.join(SRC, "qlvb", "web"), "qlvb/web")]
binaries = []
hiddenimports = collect_submodules("uvicorn") + collect_submodules("qlvb")
wv_datas, wv_bins, wv_hidden = collect_all("webview")
datas += wv_datas
binaries += wv_bins
hiddenimports += wv_hidden

a = Analysis(  # noqa: F821
    [os.path.join(ROOT, "packaging", "run_qlvb.py")],
    pathex=[SRC],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["tkinter", "pytest", "webview.platforms.android"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz, a.scripts, [], exclude_binaries=True, name="QLVB", console=False,
    icon=None, upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="QLVB", upx=False)  # noqa: F821
