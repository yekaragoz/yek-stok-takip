# -*- coding: utf-8 -*-
"""Yusuf Efe Karagöz'ün Stok Takip Programı — Tek Tıkla Bağımsız Windows .EXE Paketleyici (PyInstaller)."""

from __future__ import annotations

import os
import subprocess
import sys

APP_NAME = "YEK_Stok_Takip"
PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))

HIDDEN_IMPORTS = [
    "customtkinter",
    "PIL._tkinter_finder",
    "matplotlib.backends.backend_tkagg",
    "openpyxl",
    "reportlab",
    "barcode",
    "qrcode",
    "analytics",
    "app_logger",
    "branding",
    "commerce",
    "database",
    "demo_data",
    "desktop_extras",
    "finance",
    "fx_live",
    "integrations",
    "lan_sync",
    "models",
    "reports",
    "scanner",
    "thermal_printer",
    "ui",
    "ui_dialogs_pro",
]


def build(onefile: bool = False) -> int:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("PyInstaller kurulu değil. Kurmak için:\n  pip install pyinstaller")
        return 1

    from branding import ensure_brand_assets
    assets = ensure_brand_assets()
    ico_path = assets.get("ico", "")
    assets_dir = os.path.join(PROJECT_DIR, "assets")

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        f"--name={APP_NAME}",
        "--onefile" if onefile else "--onedir",
        "--collect-data=customtkinter",
        "--collect-submodules=customtkinter",
    ]
    if ico_path and os.path.isfile(ico_path):
        cmd.append(f"--icon={ico_path}")
    if os.path.isdir(assets_dir):
        sep = ";" if os.name == "nt" else ":"
        cmd.append(f"--add-data={assets_dir}{sep}assets")
    for mod in HIDDEN_IMPORTS:
        cmd.append(f"--hidden-import={mod}")

    # Opsiyonel kütüphaneler kuruluysa dahil et
    for opt in ("sklearn", "cv2", "pyzbar", "win32print"):
        try:
            __import__(opt)
            cmd.append(f"--hidden-import={opt}")
        except ImportError:
            pass

    cmd.append(os.path.join(PROJECT_DIR, "main.py"))
    print("PyInstaller çalıştırılıyor:\n ", " ".join(cmd))
    res = subprocess.run(cmd, cwd=PROJECT_DIR)
    if res.returncode == 0:
        out_path = os.path.join(PROJECT_DIR, "dist", f"{APP_NAME}.exe" if onefile else os.path.join(APP_NAME, f"{APP_NAME}.exe"))
        print(f"\n[BAŞARILI] Bağımsız Windows uygulaması üretildi:\n  {out_path}")
    return res.returncode


if __name__ == "__main__":
    sys.exit(build(onefile="--onefile" in sys.argv))
