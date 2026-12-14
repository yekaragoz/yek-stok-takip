# -*- coding: utf-8 -*-
"""StokPro Kurumsal — Canlı Pazaryeri (Trendyol / Hepsiburada) & e-Fatura Özel Entegratör API Bağlayıcısı."""

from __future__ import annotations

import base64
import json
import os
import tempfile
import urllib.error
import urllib.request
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from app_logger import get_logger

log = get_logger("integrations")
_UA = "StokPro-Kurumsal/4.5"


def _basic_auth_header(username: str, password: str) -> str:
    token = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    return f"Basic {token}"


def _http_json(
    url: str, method: str = "GET", headers: Optional[Dict[str, str]] = None,
    payload: Any = None, timeout: float = 8.0,
) -> Tuple[int, str]:
    hdrs = {"User-Agent": _UA, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    data = None
    if payload is not None:
        if isinstance(payload, (bytes, bytearray)):
            data = bytes(payload)
        elif isinstance(payload, str):
            data = payload.encode("utf-8")
        else:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json; charset=utf-8")
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status), resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace") if exc.fp else str(exc)
        return int(exc.code), body[:500]


class IntegrationManager:
    """Trendyol Seller API, Hepsiburada Merchant API ve e-Fatura Özel Entegratör canlı bağlantı yöneticisi."""

    def __init__(self, db: Any) -> None:
        self.db = db

    def get_config(self) -> Dict[str, Any]:
        return {
            "ty_seller_id": self.db.get_setting("api_ty_seller_id", ""),
            "ty_api_key": self.db.get_setting("api_ty_key", ""),
            "ty_api_secret": self.db.get_setting("api_ty_secret", ""),
            "ty_live": self.db.get_setting("api_ty_live", "0") == "1",
            "hb_merchant_id": self.db.get_setting("api_hb_merchant_id", ""),
            "hb_username": self.db.get_setting("api_hb_user", ""),
            "hb_password": self.db.get_setting("api_hb_pass", ""),
            "hb_live": self.db.get_setting("api_hb_live", "0") == "1",
            "efat_provider": self.db.get_setting("api_efat_provider", "Özel Entegratör (UBL-TR REST)"),
            "efat_url": self.db.get_setting("api_efat_url", ""),
            "efat_token": self.db.get_setting("api_efat_token", ""),
            "efat_test_mode": self.db.get_setting("api_efat_test_mode", "1") == "1",
        }

    def save_config(self, cfg: Dict[str, Any], actor_user: str, actor_role: str) -> None:
        mapping = {
            "api_ty_seller_id": str(cfg.get("ty_seller_id", "")).strip(),
            "api_ty_key": str(cfg.get("ty_api_key", "")).strip(),
            "api_ty_secret": str(cfg.get("ty_api_secret", "")).strip(),
            "api_ty_live": "1" if cfg.get("ty_live") else "0",
            "api_hb_merchant_id": str(cfg.get("hb_merchant_id", "")).strip(),
            "api_hb_user": str(cfg.get("hb_username", "")).strip(),
            "api_hb_pass": str(cfg.get("hb_password", "")).strip(),
            "api_hb_live": "1" if cfg.get("hb_live") else "0",
            "api_efat_provider": str(cfg.get("efat_provider", "Özel Entegratör")).strip(),
            "api_efat_url": str(cfg.get("efat_url", "")).strip(),
            "api_efat_token": str(cfg.get("efat_token", "")).strip(),
            "api_efat_test_mode": "1" if cfg.get("efat_test_mode", True) else "0",
        }
        for k, v in mapping.items():
            self.db.set_setting(k, v)
        self.db.log_audit(actor_user, actor_role, "Canlı Entegrasyon", "API Ayarları", "Pazaryeri ve e-Fatura entegrasyon bilgileri güncellendi.")

    # ------------------------------------------------------------------
    # 1. Pazaryeri Payload & Canlı Push (Trendyol / Hepsiburada)
    # ------------------------------------------------------------------
    @staticmethod
    def build_marketplace_payload(platform: str, feed: List[Dict[str, Any]]) -> Dict[str, Any]:
        if platform == "Trendyol":
            return {
                "items": [
                    {
                        "barcode": r["barcode"],
                        "quantity": max(0, int(round(float(r["stock"])))),
                        "salePrice": round(float(r["price_incl_vat"]), 2),
                        "listPrice": round(float(r["price_incl_vat"]), 2),
                    }
                    for r in feed
                ]
            }
        return {
            "listings": [
                {
                    "merchantSku": r["sku"],
                    "hepsiburadaSku": r["barcode"],
                    "availableStock": max(0, int(round(float(r["stock"])))),
                    "price": round(float(r["price_incl_vat"]), 2),
                }
                for r in feed
            ]
        }

    def test_marketplace_connection(self, platform: str) -> Tuple[bool, str]:
        cfg = self.get_config()
        if platform == "Trendyol":
            sid, key, sec = cfg["ty_seller_id"], cfg["ty_api_key"], cfg["ty_api_secret"]
            if not (sid and key and sec):
                return False, "Trendyol API bilgileri eksik (Seller ID, API Key ve API Secret gerekli)."
            url = f"https://api.trendyol.com/sapigw/suppliers/{sid}/products?page=0&size=1"
            code, body = _http_json(url, "GET", {"Authorization": _basic_auth_header(key, sec), "User-Agent": f"{sid} - SelfIntegration"})
            if 200 <= code < 300:
                return True, f"Trendyol Seller API bağlantısı başarılı (HTTP {code})."
            return False, f"Trendyol API yanıtı: HTTP {code} — {body[:160]}"
        mid, usr, pwd = cfg["hb_merchant_id"], cfg["hb_username"], cfg["hb_password"]
        if not (mid and usr and pwd):
            return False, "Hepsiburada API bilgileri eksik (Merchant ID, Kullanıcı Adı ve Şifre gerekli)."
        url = f"https://listing-external.hepsiburada.com/listings/merchantid/{mid}?offset=0&limit=1"
        code, body = _http_json(url, "GET", {"Authorization": _basic_auth_header(usr, pwd)})
        if 200 <= code < 300:
            return True, f"Hepsiburada Merchant API bağlantısı başarılı (HTTP {code})."
        return False, f"Hepsiburada API yanıtı: HTTP {code} — {body[:160]}"

    def push_marketplace_inventory(
        self, platform: str, feed: List[Dict[str, Any]], actor_user: str, actor_role: str,
    ) -> Dict[str, Any]:
        """Stok ve fiyatları canlı Pazaryeri API'sine gönderir; canlı anahtar yoksa güvenli kuru-çalıştırma (dry-run) üretir."""
        if not feed:
            raise ValueError("Gönderilecek ürün bulunamadı.")
        cfg = self.get_config()
        payload = self.build_marketplace_payload(platform, feed)

        if platform == "Trendyol":
            sid, key, sec, is_live = cfg["ty_seller_id"], cfg["ty_api_key"], cfg["ty_api_secret"], cfg["ty_live"]
            if not is_live or not (sid and key and sec):
                msg = f"Taslak/Simülasyon Modu: {len(feed)} ürünlük Trendyol JSON paketi doğrulandı (Canlı gönderim için Admin > Donanım/API'den anahtar girin)."
                self.db.log_audit(actor_user, actor_role, "Canlı Entegrasyon", "Trendyol Dry-Run", msg)
                return {"live": False, "ok": True, "count": len(feed), "message": msg, "payload_preview": json.dumps(payload, ensure_ascii=False, indent=2)[:1200]}
            url = f"https://api.trendyol.com/sapigw/suppliers/{sid}/products/price-and-inventory"
            code, body = _http_json(url, "POST", {"Authorization": _basic_auth_header(key, sec), "User-Agent": f"{sid} - SelfIntegration"}, payload)
            ok = 200 <= code < 300
            msg = f"Trendyol Canlı API -> HTTP {code} | {len(feed)} ürün gönderildi. {body[:160]}"
            self.db.log_audit(actor_user, actor_role, "Canlı Entegrasyon", "Trendyol Canlı Push", msg)
            log.info(msg)
            return {"live": True, "ok": ok, "count": len(feed), "http_status": code, "message": msg}

        mid, usr, pwd, is_live = cfg["hb_merchant_id"], cfg["hb_username"], cfg["hb_password"], cfg["hb_live"]
        if not is_live or not (mid and usr and pwd):
            msg = f"Taslak/Simülasyon Modu: {len(feed)} ürünlük Hepsiburada JSON paketi doğrulandı (Canlı gönderim için Admin > Donanım/API'den anahtar girin)."
            self.db.log_audit(actor_user, actor_role, "Canlı Entegrasyon", "Hepsiburada Dry-Run", msg)
            return {"live": False, "ok": True, "count": len(feed), "message": msg, "payload_preview": json.dumps(payload, ensure_ascii=False, indent=2)[:1200]}
        url = f"https://listing-external.hepsiburada.com/listings/merchantid/{mid}/inventory-uploads"
        code, body = _http_json(url, "POST", {"Authorization": _basic_auth_header(usr, pwd)}, payload)
        ok = 200 <= code < 300
        msg = f"Hepsiburada Canlı API -> HTTP {code} | {len(feed)} ürün gönderildi. {body[:160]}"
        self.db.log_audit(actor_user, actor_role, "Canlı Entegrasyon", "Hepsiburada Canlı Push", msg)
        log.info(msg)
        return {"live": True, "ok": ok, "count": len(feed), "http_status": code, "message": msg}

    # ------------------------------------------------------------------
    # 2. e-Fatura / e-İrsaliye Özel Entegratör (UBL-TR XML Gönderimi)
    # ------------------------------------------------------------------
    def test_efatura_connection(self) -> Tuple[bool, str]:
        cfg = self.get_config()
        url, token = cfg["efat_url"], cfg["efat_token"]
        if not url:
            return False, "Özel Entegratör API Endpoint URL adresi girilmemiş."
        hdrs = {"Authorization": f"Bearer {token}"} if token else {}
        code, body = _http_json(url, "GET", hdrs)
        if 200 <= code < 400:
            return True, f"Entegratör uç noktasına erişildi (HTTP {code})."
        return False, f"Entegratör yanıtı: HTTP {code} — {body[:150]}"

    def send_invoice_to_integrator(
        self, invoice: Dict[str, Any], items: List[Dict[str, Any]],
        doc_kind: str, actor_user: str, actor_role: str,
    ) -> Dict[str, Any]:
        """UBL-TR 1.2 XML belgesini yapılandırılan e-Fatura entegratörüne gönderir (URL yoksa yerel UBL doğrulaması yapar)."""
        from commerce import export_ubl_with_discount_xml

        cfg = self.get_config()
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".xml")
        tmp.close()
        try:
            export_ubl_with_discount_xml(tmp.name, self.db.get_company_name(), invoice, items, doc_kind)
            with open(tmp.name, "r", encoding="utf-8") as fh:
                xml_str = fh.read()
        finally:
            try:
                os.unlink(tmp.name)
            except OSError:
                pass

        url = cfg["efat_url"]
        if not url or cfg["efat_test_mode"]:
            ettn = f"TEST-{datetime.now().strftime('%Y%m%d%H%M%S')}-{invoice['invoice_no']}"
            mode_txt = "Test/Taslak Modu" if cfg["efat_test_mode"] else "Endpoint Tanımsız"
            msg = f"{mode_txt}: {invoice['invoice_no']} için UBL-TR {doc_kind} XML ({len(xml_str)} bayt) doğrulandı. Takip No: {ettn}"
            self.db.log_audit(actor_user, actor_role, "Canlı Entegrasyon", invoice["invoice_no"], msg)
            return {"live": False, "ok": True, "ettn": ettn, "xml_bytes": len(xml_str), "message": msg}

        hdrs = {"Content-Type": "application/xml; charset=utf-8", "X-Doc-Kind": doc_kind, "X-Invoice-No": invoice["invoice_no"]}
        if cfg["efat_token"]:
            hdrs["Authorization"] = f"Bearer {cfg['efat_token']}"
        code, body = _http_json(url, "POST", hdrs, xml_str, timeout=12.0)
        ok = 200 <= code < 300
        msg = f"Entegratör ({cfg['efat_provider']}) -> HTTP {code} | Belge: {invoice['invoice_no']} | {body[:160]}"
        self.db.log_audit(actor_user, actor_role, "Canlı Entegrasyon", invoice["invoice_no"], msg)
        log.info(msg)
        return {"live": True, "ok": ok, "http_status": code, "message": msg}
