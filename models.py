# -*- coding: utf-8 -*-
"""Yusuf Efe Karagöz'ün Stok Takip Programı — Ortak Sabitler, Veri Kuralları, Güvenlik ve Yardımcılar."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import date, datetime
from typing import Optional, Tuple

APP_NAME = "YEK ERP | Akıllı Stok, POS ve Cari Yönetim Sistemi"
APP_SHORT_NAME = "YEK ERP"
APP_OWNER = "Yusuf Efe Karagöz"
APP_DEVELOPER_FOOTER = "Geliştirici: Yusuf Efe Karagöz"
APP_VERSION = "4.6.0"
DB_FILENAME = "stok_takip.db"
DEFAULT_COMPANY_NAME = APP_NAME
# Eski sürümlerin varsayılan işletme adları (yeni SaaS markasına otomatik taşınır; elle girilmiş adlara dokunulmaz)
LEGACY_COMPANY_NAMES = (
    "StokPro Kurumsal",
    "StokPro Kurumsal A.Ş.",
    "StokPro Kurumsal A.S.",
    "Yusuf Efe Karagöz'ün Stok Takip Programı",
)
DEFAULT_CRITICAL_LEVEL = 10

ROLE_ADMIN = "Yönetici"
ROLE_STAFF = "Personel"
ROLES = (ROLE_ADMIN, ROLE_STAFF)
ACCOUNT_TYPES = ("Bireysel / Şahıs", "Kurumsal (Ltd. / A.Ş.)")

DEFAULT_ADMIN_USER = "yek_admin"
DEFAULT_ADMIN_PASS = "YekAdmin!2026"
DEFAULT_STAFF_USER = "yek_personel"
DEFAULT_STAFF_PASS = "YekPers!2026"

UNITS = ("Adet", "Kg", "Litre", "Koli", "Paket")
DECIMAL_UNITS = {"Kg", "Litre"}
VAT_RATES = (0, 1, 10, 20)
PAYMENT_METHODS = ("Nakit", "Kredi Kartı", "Havale / EFT")
MARKETPLACE_PLATFORMS = ("Trendyol", "Hepsiburada")

MOV_PURCHASE = "Satın Alma"
MOV_SALE = "Satış"
MOV_RETURN = "Müşteri İadesi"
MOV_WASTE = "Fire / Zayi"
MOV_COUNT = "Sayım Düzeltme"
MOV_TRANSFER = "Depo Transferi"
MOV_PROD_OUT = "Üretim Tüketimi"
MOV_PROD_IN = "Üretim Girişi"

MOVEMENT_TYPES = (
    MOV_PURCHASE,
    MOV_SALE,
    MOV_RETURN,
    MOV_WASTE,
    MOV_COUNT,
    MOV_TRANSFER,
    MOV_PROD_OUT,
    MOV_PROD_IN,
)
MANUAL_MOVEMENT_TYPES = (MOV_PURCHASE, MOV_SALE, MOV_RETURN, MOV_WASTE, MOV_COUNT)
QUICK_MOVEMENT_TYPES = (MOV_PURCHASE, MOV_SALE, MOV_RETURN, MOV_WASTE)
MOVEMENT_DIRECTION_MAP = {
    MOV_PURCHASE: "IN",
    MOV_SALE: "OUT",
    MOV_RETURN: "IN",
    MOV_WASTE: "OUT",
    MOV_PROD_IN: "IN",
    MOV_PROD_OUT: "OUT",
    MOV_TRANSFER: "TRANSFER",
}

AUDIT_ACTIONS = (
    "Tümü",
    "Giriş Yapıldı",
    "Demo Girişi",
    "Çıkış Yapıldı",
    "Yeni Kayıt",
    "Ürün Ekleme",
    "Ürün Güncelleme",
    "Ürün Silme",
    "Stok Hareketi",
    "Depo Transferi",
    "POS Satış",
    "e-Belge Oluşturma",
    "Stok Sayım Düzeltme",
    "Üretim Reçetesi",
    "Üretim Kaydı",
    "Pazaryeri Eşitleme",
    "Depo Yönetimi",
    "Tedarikçi Yönetimi",
    "Kullanıcı Yönetimi",
    "Ayar Güncelleme",
    "Veritabanı Yedekleme",
    "Veritabanı Geri Yükleme",
)

TR_MONTHS = (
    "", "Oca", "Şub", "Mar", "Nis", "May", "Haz",
    "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara",
)

# (Açık Tema, Koyu Tema) renk çiftleri
COLORS = {
    "bg": ("#F1F5F9", "#0F172A"),
    "sidebar": ("#FFFFFF", "#111C2E"),
    "surface": ("#FFFFFF", "#1E293B"),
    "surface_alt": ("#F8FAFC", "#273549"),
    "border": ("#CBD5E1", "#334155"),
    "text": ("#0F172A", "#F8FAFC"),
    "text_muted": ("#475569", "#94A3B8"),
    "primary": ("#2563EB", "#3B82F6"),
    "primary_hover": ("#1D4ED8", "#2563EB"),
    "success": ("#16A34A", "#22C55E"),
    "success_hover": ("#15803D", "#16A34A"),
    "danger": ("#DC2626", "#EF4444"),
    "danger_hover": ("#B91C1C", "#DC2626"),
    "warning": ("#D97706", "#F59E0B"),
    "warning_hover": ("#B45309", "#D97706"),
    "purple": ("#7C3AED", "#8B5CF6"),
    "purple_hover": ("#6D28D9", "#7C3AED"),
    "teal": ("#0D9488", "#14B8A6"),
    "teal_hover": ("#0F766E", "#0D9488"),
    "nav_hover": ("#E2E8F0", "#1E293B"),
    "critical_row_light": "#FEE2E2",
    "critical_row_dark": "#451A1A",
    "warn_row_light": "#FEF3C7",
    "warn_row_dark": "#452A0A",
    "normal_row_even_light": "#FFFFFF",
    "normal_row_odd_light": "#F8FAFC",
    "normal_row_even_dark": "#1E293B",
    "normal_row_odd_dark": "#243247",
}

CHART_PALETTE = [
    "#3B82F6", "#10B981", "#F59E0B", "#8B5CF6",
    "#EC4899", "#06B6D4", "#EF4444", "#84CC16",
]


def get_database_path() -> str:
    """Veritabanını modüllerin (veya .exe paketinin) bulunduğu klasörde sabitler."""
    import sys as _sys
    base = os.path.dirname(os.path.abspath(_sys.executable)) if getattr(_sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, DB_FILENAME)


def hash_password(password: str, salt: Optional[str] = None, iterations: int = 120_000) -> str:
    """Şifreyi PBKDF2-HMAC-SHA256 + rastgele tuz ile güvenli biçimde özetler."""
    salt_hex = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_hex.encode("utf-8"), iterations)
    return f"pbkdf2_sha256${iterations}${salt_hex}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """PBKDF2 (v2/v3 3 parçalı ve v4 4 parçalı) ile eski SHA-256 kayıtlarını güvenli doğrular."""
    if not stored_hash:
        return False
    if stored_hash.startswith("pbkdf2_sha256$"):
        parts = stored_hash.split("$")
        if len(parts) == 4:
            _, iter_str, salt_hex, expected_hex = parts
            try:
                iterations = int(iter_str)
            except ValueError:
                return False
        elif len(parts) == 3:
            # v2/v3 uyumluluğu: pbkdf2_sha256$<salt>$<digest> (120.000 iterasyon)
            _, salt_hex, expected_hex = parts
            iterations = 120_000
        else:
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_hex.encode("utf-8"), iterations)
        return hmac.compare_digest(dk.hex(), expected_hex)
    if len(stored_hash) == 64:
        legacy = hashlib.sha256(password.encode("utf-8")).hexdigest()
        return hmac.compare_digest(legacy, stored_hash)
    return hmac.compare_digest(password, stored_hash)


def is_critical_stock(quantity: float, critical_level: float) -> bool:
    return float(quantity) <= float(critical_level)


def format_currency(value: float) -> str:
    formatted = f"{float(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{formatted} ₺"


def format_qty(value: float, unit: str = "Adet") -> str:
    val = float(value)
    if unit in DECIMAL_UNITS and abs(val - round(val)) > 1e-6:
        return f"{val:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{int(round(val)):,}".replace(",", ".")


def format_qty_with_unit(value: float, unit: str = "Adet") -> str:
    return f"{format_qty(value, unit)} {unit or 'Adet'}"


def format_filesize(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0:
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} TB"


def validate_tc_kimlik(tc_no: str) -> str:
    """11 haneli resmi Türkiye Cumhuriyeti Kimlik Numarası kuralını doğrular."""
    tc = "".join(ch for ch in str(tc_no or "").strip() if ch.isdigit())
    if len(tc) != 11 or tc[0] == "0":
        raise ValueError("Geçerli 11 haneli bir TC Kimlik Numarası giriniz (0 ile başlayamaz).")
    digits = [int(c) for c in tc]
    d10 = ((sum(digits[0:9:2]) * 7) - sum(digits[1:8:2])) % 10
    d11 = sum(digits[0:10]) % 10
    if digits[9] != d10 or digits[10] != d11:
        raise ValueError("TC Kimlik Numarası doğrulaması geçersiz. Lütfen doğru 11 haneli TC numaranızı giriniz.")
    return tc


def validate_vkn(vkn_raw: str) -> str:
    """10 haneli resmi Türkiye Gelir İdaresi Başkanlığı (GİB) Vergi Kimlik Numarası (VKN) algoritmasını doğrular."""
    vkn = "".join(ch for ch in str(vkn_raw or "").strip() if ch.isdigit())
    if len(vkn) != 10:
        raise ValueError("Kurumsal kayıt için geçerli 10 haneli Vergi Kimlik Numarası (VKN) giriniz.")
    digits = [int(c) for c in vkn]
    total = 0
    for i in range(9):
        tmp = (digits[i] + (9 - i)) % 10
        val = (tmp * (2 ** (9 - i))) % 9
        if tmp != 0 and val == 0:
            val = 9
        total += val
    check = (10 - (total % 10)) % 10
    if digits[9] != check:
        raise ValueError("Vergi Kimlik Numarası (VKN) doğrulaması geçersiz. Lütfen doğru 10 haneli VKN numaranızı giriniz.")
    return vkn


def validate_tckn_or_vkn(raw: str, account_type: str = "") -> Tuple[str, str]:
    """Hesap türüne göre 11 haneli TCKN (Bireysel/Şahıs) veya 10 haneli VKN (Kurumsal Ltd./A.Ş.) doğrular."""
    digits_only = "".join(ch for ch in str(raw or "").strip() if ch.isdigit())
    at_low = turkish_lower(str(account_type or "").strip())
    if "kurumsal" in at_low or "vkn" in at_low or "ltd" in at_low or "a.ş" in at_low:
        return validate_vkn(digits_only), ACCOUNT_TYPES[1]
    if "bireysel" in at_low or "şahıs" in at_low or "sahis" in at_low or "tckn" in at_low:
        return validate_tc_kimlik(digits_only), ACCOUNT_TYPES[0]
    if len(digits_only) == 10:
        return validate_vkn(digits_only), ACCOUNT_TYPES[1]
    if len(digits_only) == 11:
        return validate_tc_kimlik(digits_only), ACCOUNT_TYPES[0]
    raise ValueError("Geçerli 11 haneli TCKN (Bireysel/Şahıs) veya 10 haneli VKN (Kurumsal Ltd./A.Ş.) giriniz.")


def turkish_lower(text: str) -> str:
    """Türkçe + İngilizce aramalar için büyük/küçük harf normalizasyonu."""
    mapping = str.maketrans({"İ": "i", "I": "i", "ı": "i", "Ğ": "ğ", "Ü": "ü", "Ş": "ş", "Ö": "ö", "Ç": "ç"})
    return str(text or "").translate(mapping).lower()


def parse_decimal(raw: str, field_name: str, allow_zero: bool = True, allow_negative: bool = False) -> float:
    cleaned = str(raw or "").strip().replace("₺", "").replace(" ", "")
    if not cleaned:
        raise ValueError(f"'{field_name}' alanı boş bırakılamaz.")
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    else:
        cleaned = cleaned.replace(",", ".")
    try:
        value = float(cleaned)
    except ValueError as exc:
        raise ValueError(f"'{field_name}' alanına geçerli bir sayı giriniz.") from exc
    if not allow_negative and value < 0:
        raise ValueError(f"'{field_name}' negatif olamaz.")
    if not allow_zero and not allow_negative and value == 0:
        raise ValueError(f"'{field_name}' sıfırdan büyük olmalıdır.")
    return round(value, 4)


def parse_quantity(raw: str, unit: str, field_name: str = "Miktar", allow_zero: bool = False) -> float:
    value = parse_decimal(raw, field_name, allow_zero=allow_zero, allow_negative=False)
    if unit not in DECIMAL_UNITS and abs(value - round(value)) > 1e-6:
        raise ValueError(f"'{unit}' birimi için '{field_name}' tam sayı olmalıdır.")
    return round(value, 3) if unit in DECIMAL_UNITS else float(int(round(value)))


def parse_integer(raw: str, field_name: str, allow_zero: bool = True) -> int:
    cleaned = str(raw or "").strip()
    if not cleaned:
        raise ValueError(f"'{field_name}' alanı boş bırakılamaz.")
    try:
        value = int(cleaned)
    except ValueError as exc:
        raise ValueError(f"'{field_name}' alanına geçerli bir tam sayı giriniz.") from exc
    if value < 0 or (not allow_zero and value == 0):
        raise ValueError(f"'{field_name}' için geçerli bir pozitif tam sayı giriniz.")
    return value


def parse_date_iso(raw: str, field_name: str = "Son Kullanma Tarihi", allow_empty: bool = True) -> str:
    """GG.AA.YYYY veya YYYY-MM-DD tarihini doğrular ve YYYY-MM-DD döndürür."""
    cleaned = str(raw or "").strip()
    if not cleaned or cleaned == "-":
        if allow_empty:
            return ""
        raise ValueError(f"'{field_name}' alanı boş bırakılamaz.")
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(cleaned, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise ValueError(f"'{field_name}' formatı GG.AA.YYYY veya YYYY-MM-DD olmalıdır (örn. 31.12.2026).")


def format_date_tr(iso_date: str) -> str:
    raw = str(iso_date or "").strip()
    if not raw or raw == "-":
        return "-"
    try:
        return datetime.strptime(raw[:10], "%Y-%m-%d").strftime("%d.%m.%Y")
    except ValueError:
        return raw


def days_until_date(iso_date: str) -> Optional[int]:
    raw = str(iso_date or "").strip()
    if not raw or raw == "-":
        return None
    try:
        target = datetime.strptime(raw[:10], "%Y-%m-%d").date()
        return (target - date.today()).days
    except ValueError:
        return None


def calc_vat_amounts(unit_price_excl_vat: float, qty: float, vat_rate: float) -> Tuple[float, float, float]:
    """KDV hariç birim fiyattan (ara_toplam, kdv_tutari, kdv_dahil_toplam) hesaplar."""
    subtotal = round(float(unit_price_excl_vat) * float(qty), 2)
    vat_amount = round(subtotal * (float(vat_rate) / 100.0), 2)
    return subtotal, vat_amount, round(subtotal + vat_amount, 2)


def ui_font(size: int = 13, weight: str = "normal") -> Tuple[str, int, str]:
    return ("Segoe UI", size, weight)
