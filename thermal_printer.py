# -*- coding: utf-8 -*-
"""StokPro Kurumsal — 58mm / 80mm ESC/POS Termal Fiş Yazıcı & Kasa Çekmecesi Modülü (Ek paket gerektirmez)."""

from __future__ import annotations

import os
import socket
import subprocess
import tempfile
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from app_logger import get_logger
from models import format_currency, format_date_tr, format_qty

log = get_logger("thermal_printer")

PRINTER_MODES = (
    "Önizleme (Yazıcısız)",
    "Ağ Termal (TCP/IP 9100)",
    "Windows Yazıcı (RAW)",
    "Seri / USB Port (COM)",
)
PAPER_WIDTHS = ("80mm (48 krk)", "58mm (32 krk)")

# Standart ESC/POS komut baytları
ESC_INIT = b"\x1b\x40"
ESC_CODEPAGE_CP857 = b"\x1b\x74\x12"  # Türkçe PC857 kod sayfası
ESC_ALIGN_LEFT = b"\x1b\x61\x00"
ESC_ALIGN_CENTER = b"\x1b\x61\x01"
ESC_BOLD_ON = b"\x1b\x45\x01"
ESC_BOLD_OFF = b"\x1b\x45\x00"
ESC_DOUBLE_ON = b"\x1d\x21\x11"
ESC_DOUBLE_OFF = b"\x1d\x21\x00"
ESC_CUT_PARTIAL = b"\x1d\x56\x42\x00"
ESC_CASH_DRAWER_PIN2 = b"\x1b\x70\x00\x19\xfa"
ESC_CASH_DRAWER_PIN5 = b"\x1b\x70\x01\x19\xfa"

_TR_ASCII_MAP = str.maketrans("çÇğĞıİöÖşŞüÜ₺", "cCgGiIoOsSuUT")


def _cols_for_paper(paper_width: str) -> int:
    return 32 if "58" in (paper_width or "") else 48


def _line_lr(left: str, right: str, width: int) -> str:
    left_s, right_s = str(left), str(right)
    max_l = max(4, width - len(right_s) - 1)
    if len(left_s) > max_l:
        left_s = left_s[: max_l - 1] + "."
    gap = max(1, width - len(left_s) - len(right_s))
    return f"{left_s}{' ' * gap}{right_s}"


def _wrap_center(text: str, width: int) -> List[str]:
    text = str(text or "").strip()
    if not text:
        return []
    out: List[str] = []
    while len(text) > width:
        out.append(text[:width].center(width))
        text = text[width:]
    if text:
        out.append(text.center(width))
    return out


def _encode_escpos(text: str, ascii_fallback: bool = False) -> bytes:
    if ascii_fallback:
        return text.translate(_TR_ASCII_MAP).encode("ascii", errors="replace")
    try:
        return text.replace("₺", "TL").encode("cp857", errors="replace")
    except LookupError:
        return text.translate(_TR_ASCII_MAP).encode("ascii", errors="replace")


def render_receipt_text(
    company_name: str,
    invoice: Dict[str, Any],
    items: List[Dict[str, Any]],
    paper_width: str = PAPER_WIDTHS[0],
    footer_note: str = "Bizi tercih ettiğiniz için teşekkürler!",
) -> str:
    """58mm veya 80mm termal fişin birebir satır düzeninde metin önizlemesini oluşturur."""
    w = _cols_for_paper(paper_width)
    sep = "-" * w
    dsep = "=" * w
    lines: List[str] = []
    lines.extend(_wrap_center(company_name.upper(), w))
    lines.extend(_wrap_center("PERAKENDE SATIŞ FİŞİ", w))
    lines.append(dsep)
    lines.append(_line_lr("Belge No:", invoice.get("invoice_no", "-"), w))
    lines.append(_line_lr("Tarih:", f"{format_date_tr(invoice.get('invoice_date', ''))} {str(invoice.get('invoice_time', ''))[:5]}", w))
    lines.append(_line_lr("Müşteri:", str(invoice.get("party_name", "Perakende"))[: w - 10], w))
    lines.append(_line_lr("Ödeme:", invoice.get("payment_method", "Nakit"), w))
    lines.append(_line_lr("Kasiyer:", invoice.get("username", "-"), w))
    st = invoice.get("status") or "Tamamlandı"
    if st != "Tamamlandı":
        lines.append(_line_lr("DURUM:", st.upper(), w))
    lines.append(sep)
    lines.append(_line_lr("ÜRÜN / MİKTAR", "TUTAR", w))
    lines.append(sep)

    for it in items:
        nm = str(it.get("product_name", ""))
        if it.get("wholesale_applied"):
            nm = f"{nm} [TOPTAN]"
        lines.append(nm[:w])
        qty_s = f"  {format_qty(it.get('quantity', 0))} {it.get('unit', 'Adet')} x {format_currency(it.get('unit_price_excl_vat', 0))}"
        lines.append(_line_lr(qty_s, format_currency(it.get("line_total", 0)), w))
        if float(it.get("returned_qty") or 0) > 0:
            lines.append(f"  * İade: {format_qty(it['returned_qty'])} {it.get('unit', 'Adet')}")

    lines.append(sep)
    gross = float(invoice.get("gross_subtotal_excl_vat") or invoice.get("subtotal_excl_vat") or 0)
    disc = float(invoice.get("discount_amount") or 0)
    wh_sav = float(invoice.get("wholesale_savings") or 0)
    if wh_sav > 0.005:
        lines.append(_line_lr("Toptan Avantajı:", f"-{format_currency(wh_sav)}", w))
    if disc > 0.005:
        lines.append(_line_lr("Brüt Ara Toplam:", format_currency(gross), w))
        lines.append(_line_lr("Kasa İndirimi:", f"-{format_currency(disc)}", w))
    lines.append(_line_lr("KDV Hariç Net:", format_currency(invoice.get("subtotal_excl_vat", 0)), w))
    lines.append(_line_lr("Toplam KDV:", format_currency(invoice.get("vat_total", 0)), w))
    lines.append(dsep)
    lines.append(_line_lr("GENEL TOPLAM:", format_currency(invoice.get("grand_total", 0)), w))
    if float(invoice.get("refunded_amount") or 0) > 0:
        lines.append(_line_lr("İade Edilen:", f"-{format_currency(invoice['refunded_amount'])}", w))
    lines.append(dsep)
    lines.extend(_wrap_center(footer_note, w))
    lines.extend(_wrap_center(datetime.now().strftime("%d.%m.%Y %H:%M:%S"), w))
    return "\n".join(lines)


def build_escpos_receipt(
    company_name: str,
    invoice: Dict[str, Any],
    items: List[Dict[str, Any]],
    paper_width: str = PAPER_WIDTHS[0],
    auto_cut: bool = True,
    open_drawer: bool = False,
    footer_note: str = "Bizi tercih ettiğiniz için teşekkürler!",
) -> bytes:
    """Gerçek 58mm/80mm ESC/POS termal yazıcılar için ham ikili (binary) komut akışı oluşturur."""
    w = _cols_for_paper(paper_width)
    buf = bytearray()
    buf += ESC_INIT + ESC_CODEPAGE_CP857
    if open_drawer:
        buf += ESC_CASH_DRAWER_PIN2
    buf += ESC_ALIGN_CENTER + ESC_BOLD_ON + ESC_DOUBLE_ON
    buf += _encode_escpos(company_name.upper()[: max(16, w // 2)] + "\n")
    buf += ESC_DOUBLE_OFF + _encode_escpos("PERAKENDE SATIS FISI\n") + ESC_BOLD_OFF
    buf += ESC_ALIGN_LEFT
    txt = render_receipt_text(company_name, invoice, items, paper_width, footer_note)
    # İlk 2 başlık satırı zaten çift puntolu basıldığı için gövdeyi ekle
    body_lines = txt.splitlines()[2:]
    for ln in body_lines:
        if ln.startswith("GENEL TOPLAM"):
            buf += ESC_BOLD_ON + _encode_escpos(ln + "\n") + ESC_BOLD_OFF
        else:
            buf += _encode_escpos(ln + "\n")
    buf += b"\n\n\n"
    if auto_cut:
        buf += ESC_CUT_PARTIAL
    return bytes(buf)


def list_windows_printers() -> List[str]:
    """Windows üzerinde kurulu yazıcı adlarını döndürür (win32print yoksa PowerShell fallback)."""
    try:
        import win32print  # type: ignore

        flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
        return sorted({p[2] for p in win32print.EnumPrinters(flags) if len(p) >= 3 and p[2]})
    except Exception:
        pass
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", "Get-Printer | Select-Object -ExpandProperty Name"],
            timeout=3.5,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        return sorted({ln.strip() for ln in out.splitlines() if ln.strip()})
    except Exception:
        return []


def _send_raw_tcp(host: str, port: int, payload: bytes, timeout: float = 3.5) -> None:
    if not host.strip():
        raise ValueError("Ağ termal yazıcı IP adresi boş bırakılamaz (örn. 192.168.1.100).")
    with socket.create_connection((host.strip(), int(port)), timeout=timeout) as sock:
        sock.sendall(payload)


def _send_raw_windows(printer_name: str, payload: bytes) -> None:
    if not printer_name.strip():
        raise ValueError("Windows yazıcı adı seçilmelidir.")
    try:
        import win32print  # type: ignore

        h = win32print.OpenPrinter(printer_name.strip())
        try:
            win32print.StartDocPrinter(h, 1, ("YEK Stok Takip Fis", None, "RAW"))
            try:
                win32print.StartPagePrinter(h)
                win32print.WritePrinter(h, payload)
                win32print.EndPagePrinter(h)
            finally:
                win32print.EndDocPrinter(h)
        finally:
            win32print.ClosePrinter(h)
        return
    except ImportError:
        pass

    # pywin32 yoksa Windows spooler paylaşımı / geçici dosya üzerinden RAW gönderim dene
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".bin")
    try:
        tmp.write(payload)
        tmp.close()
        ps = (
            f"Get-Content -LiteralPath '{tmp.name}' -Encoding Byte -Raw | Out-Null; "
            f"Start-Process -FilePath 'cmd.exe' -ArgumentList '/c copy /b \"{tmp.name}\" \"\\\\localhost\\{printer_name.strip()}\"' -WindowStyle Hidden -Wait"
        )
        res = subprocess.run(["powershell", "-NoProfile", "-Command", ps], timeout=6, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(
                "Windows RAW yazdırma için `pip install pywin32` kurun veya Ağ Termal (TCP/IP 9100) modunu kullanın."
            )
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


def _send_raw_serial(com_port: str, payload: bytes) -> None:
    port = com_port.strip().upper()
    if not port:
        raise ValueError("Seri/USB COM port adı girilmelidir (örn. COM3).")
    try:
        import serial  # type: ignore

        with serial.Serial(port, baudrate=9600, timeout=2) as ser:
            ser.write(payload)
        return
    except ImportError:
        # Windows doğrudan COM cihazına yazma denemesi
        dev = f"\\\\.\\{port}" if os.name == "nt" else port
        with open(dev, "wb") as fh:
            fh.write(payload)


class ThermalPrinterService:
    """Veritabanı ayarlarına bağlı termal fiş yazdırma ve kasa çekmecesi servisi."""

    def __init__(self, db: Any) -> None:
        self.db = db

    def get_config(self) -> Dict[str, Any]:
        return {
            "mode": self.db.get_setting("printer_mode", PRINTER_MODES[0]),
            "paper_width": self.db.get_setting("printer_paper", PAPER_WIDTHS[0]),
            "host": self.db.get_setting("printer_host", "192.168.1.100"),
            "port": int(self.db.get_setting("printer_port", "9100") or "9100"),
            "printer_name": self.db.get_setting("printer_win_name", ""),
            "com_port": self.db.get_setting("printer_com_port", "COM3"),
            "auto_cut": self.db.get_setting("printer_auto_cut", "1") == "1",
            "open_drawer": self.db.get_setting("printer_open_drawer", "0") == "1",
            "footer_note": self.db.get_setting("printer_footer", "Bizi tercih ettiğiniz için teşekkürler!"),
        }

    def save_config(self, cfg: Dict[str, Any], actor_user: str, actor_role: str) -> None:
        port = max(1, min(65535, int(cfg.get("port", 9100))))
        for k, v in (
            ("printer_mode", cfg.get("mode", PRINTER_MODES[0])),
            ("printer_paper", cfg.get("paper_width", PAPER_WIDTHS[0])),
            ("printer_host", str(cfg.get("host", "")).strip()),
            ("printer_port", str(port)),
            ("printer_win_name", str(cfg.get("printer_name", "")).strip()),
            ("printer_com_port", str(cfg.get("com_port", "COM3")).strip()),
            ("printer_auto_cut", "1" if cfg.get("auto_cut", True) else "0"),
            ("printer_open_drawer", "1" if cfg.get("open_drawer", False) else "0"),
            ("printer_footer", str(cfg.get("footer_note", "")).strip() or "Teşekkürler!"),
        ):
            self.db.set_setting(k, v)
        self.db.log_audit(actor_user, actor_role, "Termal Yazıcı / Donanım", "Yazıcı Ayarları", f"Mod: {cfg.get('mode')} | Kağıt: {cfg.get('paper_width')}")

    def _dispatch(self, payload: bytes, cfg: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
        c = cfg or self.get_config()
        mode = c["mode"]
        if mode == PRINTER_MODES[0]:
            return False, "Yazıcı 'Önizleme (Yazıcısız)' modunda. Fiziksel yazdırma için Admin Paneli > Donanım sekmesinden Ağ/Windows/COM yazıcı seçin."
        if mode == PRINTER_MODES[1]:
            _send_raw_tcp(c["host"], int(c["port"]), payload)
            return True, f"Ağ termal yazıcıya gönderildi ({c['host']}:{c['port']})."
        if mode == PRINTER_MODES[2]:
            _send_raw_windows(c["printer_name"], payload)
            return True, f"Windows yazıcısına gönderildi ({c['printer_name']})."
        if mode == PRINTER_MODES[3]:
            _send_raw_serial(c["com_port"], payload)
            return True, f"Seri/USB porta gönderildi ({c['com_port']})."
        raise ValueError(f"Desteklenmeyen yazıcı modu: {mode}")

    def print_invoice_receipt(
        self, invoice: Dict[str, Any], items: List[Dict[str, Any]],
        actor_user: str, actor_role: str, force_open_drawer: Optional[bool] = None,
    ) -> Tuple[bool, str]:
        cfg = self.get_config()
        drawer = cfg["open_drawer"] if force_open_drawer is None else bool(force_open_drawer)
        payload = build_escpos_receipt(
            self.db.get_company_name(), invoice, items,
            paper_width=cfg["paper_width"], auto_cut=cfg["auto_cut"],
            open_drawer=drawer, footer_note=cfg["footer_note"],
        )
        ok, msg = self._dispatch(payload, cfg)
        if ok:
            log.info("Termal fiş yazdırıldı: %s (%s)", invoice.get("invoice_no"), msg)
            self.db.log_audit(actor_user, actor_role, "Termal Yazıcı / Donanım", invoice.get("invoice_no", "Fiş"), msg)
        return ok, msg

    def print_test_page(self, actor_user: str, actor_role: str) -> Tuple[bool, str]:
        now = datetime.now()
        sample_inv = {
            "invoice_no": "TEST-FIS-001", "invoice_date": now.strftime("%Y-%m-%d"),
            "invoice_time": now.strftime("%H:%M:%S"), "party_name": "Test Müşterisi",
            "payment_method": "Nakit", "username": actor_user, "subtotal_excl_vat": 100.0,
            "vat_total": 20.0, "grand_total": 120.0, "status": "Tamamlandı",
        }
        sample_items = [{"product_name": "YEK Termal Test Kalemi", "quantity": 1, "unit": "Adet", "unit_price_excl_vat": 100.0, "line_total": 120.0}]
        return self.print_invoice_receipt(sample_inv, sample_items, actor_user, actor_role, force_open_drawer=False)

    def open_cash_drawer(self, actor_user: str, actor_role: str) -> Tuple[bool, str]:
        cfg = self.get_config()
        ok, msg = self._dispatch(ESC_INIT + ESC_CASH_DRAWER_PIN2 + ESC_CASH_DRAWER_PIN5, cfg)
        if ok:
            log.info("Kasa çekmecesi tetiklendi (%s)", msg)
            self.db.log_audit(actor_user, actor_role, "Termal Yazıcı / Donanım", "Kasa Çekmecesi", f"Çekmece açma sinyali gönderildi ({msg})")
        return ok, msg
