# -*- coding: utf-8 -*-
"""StokPro Kurumsal — Merkezi Hata Günlüğü (logs/app.log) ve Paylaşılan DB Yapılandırması."""

from __future__ import annotations

import json
import logging
import os
import sys
import traceback
from logging.handlers import RotatingFileHandler
from typing import Any, Dict, Optional

_LOGGER_NAME = "stokpro"
_CONFIGURED = False


def get_app_root() -> str:
    """PyInstaller .exe (frozen) veya normal Python çalışma klasörünü döndürür."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def get_log_path() -> str:
    log_dir = os.path.join(get_app_root(), "logs")
    os.makedirs(log_dir, exist_ok=True)
    return os.path.join(log_dir, "app.log")


def get_db_config_path() -> str:
    return os.path.join(get_app_root(), "db_config.json")


def load_db_config() -> Dict[str, Any]:
    """Paylaşılan / ağ veritabanı yapılandırmasını okur (yoksa yerel varsayılan döner)."""
    path = get_db_config_path()
    default = {"mode": "local", "db_path": ""}
    if not os.path.isfile(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return {"mode": str(data.get("mode", "local")), "db_path": str(data.get("db_path", "")).strip()}
    except Exception:
        pass
    return default


def save_db_config(mode: str, db_path: str = "") -> str:
    """Paylaşılan veya yerel veritabanı yolunu db_config.json dosyasına kaydeder."""
    clean_mode = "shared" if mode == "shared" and db_path.strip() else "local"
    clean_path = db_path.strip() if clean_mode == "shared" else ""
    cfg_path = get_db_config_path()
    with open(cfg_path, "w", encoding="utf-8") as fh:
        json.dump({"mode": clean_mode, "db_path": clean_path}, fh, ensure_ascii=False, indent=2)
    return cfg_path


def resolve_configured_db_path(default_path: str) -> str:
    """db_config.json içinde geçerli bir paylaşılan DB yolu varsa onu, yoksa varsayılan yolu döndürür."""
    cfg = load_db_config()
    if cfg["mode"] == "shared" and cfg["db_path"]:
        target = cfg["db_path"]
        parent = os.path.dirname(os.path.abspath(target))
        if parent and os.path.isdir(parent):
            return target
    return default_path


def setup_logging() -> logging.Logger:
    """Dönen UTF-8 hata günlüğünü (logs/app.log, 2MB x 3 yedek) ve yakalanmayan hata kancasını kurar."""
    global _CONFIGURED
    logger = logging.getLogger(_LOGGER_NAME)
    if _CONFIGURED:
        return logger

    logger.setLevel(logging.INFO)
    try:
        handler = RotatingFileHandler(get_log_path(), maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)-7s | %(name)s | %(message)s", "%Y-%m-%d %H:%M:%S"))
        logger.addHandler(handler)
    except Exception:
        logger.addHandler(logging.NullHandler())

    orig_hook = sys.excepthook

    def _excepthook(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            orig_hook(exc_type, exc_value, exc_tb)
            return
        logger.critical("Yakalanmayan istisna:\n%s", "".join(traceback.format_exception(exc_type, exc_value, exc_tb)))
        orig_hook(exc_type, exc_value, exc_tb)

    sys.excepthook = _excepthook
    _CONFIGURED = True
    logger.info("StokPro günlük sistemi başlatıldı (%s).", get_log_path())
    return logger


def get_logger(name: Optional[str] = None) -> logging.Logger:
    setup_logging()
    return logging.getLogger(f"{_LOGGER_NAME}.{name}" if name else _LOGGER_NAME)


def read_recent_logs(max_lines: int = 200) -> str:
    path = get_log_path()
    if not os.path.isfile(path):
        return "Henüz günlük kaydı bulunmuyor."
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
        return "".join(lines[-max_lines:]) if lines else "Günlük dosyası boş."
    except Exception as exc:
        return f"Günlük okunamadı: {exc}"


def clear_logs() -> None:
    path = get_log_path()
    try:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("")
        get_logger("system").info("Sistem günlük dosyası yönetici tarafından temizlendi.")
    except Exception:
        pass
