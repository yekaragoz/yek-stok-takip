# -*- coding: utf-8 -*-
"""Yusuf Efe Karagöz'ün Stok Takip Programı — Uygulama Başlatıcı (Entry Point)."""

from __future__ import annotations

import sys

from app_logger import get_logger, setup_logging


def main() -> None:
    setup_logging()
    log = get_logger("main")
    try:
        from branding import ensure_brand_assets, install_toplevel_icon_patch, set_windows_app_id

        set_windows_app_id()
        ensure_brand_assets()
        install_toplevel_icon_patch()
    except Exception as exc:
        log.warning("Marka varlıkları başlatılırken uyarı: %s", exc)

    try:
        from ui import StokTakipApp
    except ModuleNotFoundError as exc:
        msg = (
            f"Eksik kütüphane tespit edildi: {exc.name}\n"
            "Lütfen aşağıdaki komutu çalıştırarak gerekli paketleri kurunuz:\n"
            "pip install -r requirements.txt"
        )
        log.error(msg)
        print(msg)
        sys.exit(1)

    log.info("Yusuf Efe Karagöz'ün Stok Takip Programı başlatılıyor...")
    app = StokTakipApp()
    app.mainloop()
    log.info("Uygulama normal biçimde kapatıldı.")


if __name__ == "__main__":
    main()
