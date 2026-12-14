# -*- coding: utf-8 -*-
"""StokPro Kurumsal — Toplu Excel/CSV İçe Aktarma, Ürün Fotoğrafı Yönetimi ve 5 Günlük Otomatik Yedekleme."""

from __future__ import annotations

import csv
import os
import re
import sqlite3
import uuid
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

from database import DatabaseManager
from finance import CURRENCIES, FinanceService
from models import (
    UNITS,
    parse_date_iso,
    parse_decimal,
    parse_quantity,
    turkish_lower,
)

DESKTOP_AUDIT_ACTIONS = ("Toplu Ürün Aktarımı", "Ürün Fotoğrafı", "Otomatik Yedekleme")

IMPORT_TEMPLATE_HEADERS = [
    "Barkod *",
    "SKU",
    "Ürün Adı *",
    "Marka",
    "Varyant",
    "Kategori *",
    "Tedarikçi",
    "Birim",
    "Para Birimi",
    "KDV %",
    "Alış Fiyatı *",
    "Satış Fiyatı *",
    "Başlangıç Stoğu",
    "Kritik Sınır",
    "Hedef Stok",
    "Parti / Lot No",
    "Seri No",
    "SKT (GG.AA.YYYY)",
    "Raf Konumu",
]

# Esnek Türkçe / İngilizce sütun başlığı eşlemesi
_HEADER_ALIASES: Dict[str, str] = {
    "barkod": "barcode",
    "barcode": "barcode",
    "sku": "sku",
    "stokkodu": "sku",
    "urunkodu": "sku",
    "urunadi": "name",
    "urun": "name",
    "name": "name",
    "ad": "name",
    "marka": "brand",
    "brand": "brand",
    "varyant": "variant",
    "variant": "variant",
    "renkbeden": "variant",
    "kategori": "category",
    "category": "category",
    "tedarikci": "supplier",
    "supplier": "supplier",
    "birim": "unit",
    "olcubirimi": "unit",
    "unit": "unit",
    "parabirimi": "currency",
    "kur": "currency",
    "currency": "currency",
    "kdv": "vat_rate",
    "kdvorani": "vat_rate",
    "vatrate": "vat_rate",
    "alisfiyati": "purchase_price",
    "alis": "purchase_price",
    "purchaseprice": "purchase_price",
    "satisfiyati": "sale_price",
    "satis": "sale_price",
    "saleprice": "sale_price",
    "baslangicstogu": "quantity",
    "baslangicstok": "quantity",
    "mevcutstok": "quantity",
    "stok": "quantity",
    "adet": "quantity",
    "miktar": "quantity",
    "quantity": "quantity",
    "kritiksinir": "critical_level",
    "kritikstok": "critical_level",
    "criticallevel": "critical_level",
    "hedefstok": "target_level",
    "targetlevel": "target_level",
    "partilotno": "lot_number",
    "lotno": "lot_number",
    "lot": "lot_number",
    "lotnumber": "lot_number",
    "serino": "serial_number",
    "seri": "serial_number",
    "serialnumber": "serial_number",
    "skt": "expiry_date",
    "sonkullanmatarihi": "expiry_date",
    "sktggaayyyy": "expiry_date",
    "expirydate": "expiry_date",
    "rafkonumu": "shelf_location",
    "raf": "shelf_location",
    "shelflocation": "shelf_location",
}

_UNIT_LOOKUP = {turkish_lower(u): u for u in UNITS}
_CUR_LOOKUP = {c.lower(): c for c in CURRENCIES}


def _normalize_header(raw: Any) -> str:
    txt = turkish_lower(str(raw or ""))
    tr_map = str.maketrans("çğıöşü", "cgiosu")
    txt = txt.translate(tr_map)
    return re.sub(r"[^a-z0-9]", "", txt)


# ------------------------------------------------------------------
# 1. Şema Göçü (products.image_path)
# ------------------------------------------------------------------
def ensure_image_column(db: DatabaseManager) -> None:
    """Mevcut products tablosuna çakışmasız şekilde image_path sütununu ekler."""
    with db._connect() as conn:
        db._ensure_columns(conn, "products", [("image_path", "TEXT NOT NULL DEFAULT ''")])


def set_product_image_path(
    db: DatabaseManager,
    product_id: int,
    image_path: str,
    actor_user: str,
    actor_role: str,
) -> None:
    """Ürünün görsel yolunu veritabanında günceller ve denetim kaydı işler."""
    with db._connect() as conn:
        prod = conn.execute("SELECT name FROM products WHERE id = ?", (product_id,)).fetchone()
        if not prod:
            raise ValueError("Ürün bulunamadı.")
        conn.execute("UPDATE products SET image_path = ? WHERE id = ?", (image_path or "", product_id))
        detail = f"Görsel atandı: {image_path}" if image_path else "Ürün fotoğrafı kaldırıldı."
        db._log_audit_conn(conn, actor_user, actor_role, "Ürün Fotoğrafı", prod["name"], detail)


# ------------------------------------------------------------------
# 2. Hazır Excel Şablonu İndirme ve Toplu Excel / CSV İçeri Aktarma
# ------------------------------------------------------------------
def generate_import_template_excel(filepath: str) -> None:
    """Kullanıcının doldurup toplu ürün yükleyebileceği biçimlendirilmiş Excel şablonu oluşturur."""
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Urun_Sablonu"

    thin = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    hdr_fill = PatternFill("solid", fgColor="1E3A8A")
    hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    req_fill = PatternFill("solid", fgColor="1D4ED8")
    sample_fill = PatternFill("solid", fgColor="F8FAFC")

    ws.append(IMPORT_TEMPLATE_HEADERS)
    for idx, title in enumerate(IMPORT_TEMPLATE_HEADERS, start=1):
        cell = ws.cell(row=1, column=idx)
        cell.fill = req_fill if "*" in title else hdr_fill
        cell.font = hdr_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border
    ws.row_dimensions[1].height = 28

    samples = [
        ["8699900001001", "ELK-901", "Kablosuz Ergonomik Mouse", "LogiTech", "Siyah", "Elektronik", "TeknoMax Tedarik A.Ş.", "Adet", "USD", 20, 18.50, 29.90, 25, 8, 40, "LOT-2026-M1", "SN-9001", "", "A-04"],
        ["8699900001002", "GDA-902", "Organik Filtre Kahve 500g", "RoastPro", "Orta Kavrum", "Gıda", "Ege Gıda Dağıtım", "Paket", "TL", 1, 145.00, 225.00, 30, 10, 50, "LOT-K2609", "", "31.12.2026", "B-02"],
    ]
    for r_idx, row in enumerate(samples, start=2):
        ws.append(row)
        for c_idx in range(1, len(IMPORT_TEMPLATE_HEADERS) + 1):
            c = ws.cell(row=r_idx, column=c_idx)
            c.fill = sample_fill
            c.border = border
            c.alignment = Alignment(vertical="center")
            if c_idx == 1:
                c.number_format = "@"

    for c_idx, title in enumerate(IMPORT_TEMPLATE_HEADERS, start=1):
        max_len = max([len(title)] + [len(str(s[c_idx - 1])) for s in samples])
        ws.column_dimensions[get_column_letter(c_idx)].width = min(max(max_len + 4, 13), 30)
    ws.freeze_panes = "A2"

    # İkinci sekme: Doldurma Kılavuzu
    guide = wb.create_sheet("Doldurma_Kilavuzu")
    guide.append(["Alan", "Zorunlu", "Açıklama / Geçerli Değerler"])
    for c_idx in range(1, 4):
        c = guide.cell(row=1, column=c_idx)
        c.fill = hdr_fill
        c.font = hdr_font
    guide_rows = [
        ("Barkod *", "Evet", "Benzersiz barkod numarası (sistemde varsa satır atlanır)."),
        ("SKU", "Hayır", "Boş bırakılırsa otomatik üretilir (ör. SKU-0025)."),
        ("Ürün Adı *", "Evet", "Ürünün tam adı."),
        ("Kategori *", "Evet", "Ürün kategorisi (Elektronik, Gıda, Kırtasiye vb.)."),
        ("Birim", "Hayır", f"Boşsa 'Adet' olur. Geçerli değerler: {', '.join(UNITS)}"),
        ("Para Birimi", "Hayır", f"Boşsa 'TL' olur. Geçerli değerler: {', '.join(CURRENCIES)}"),
        ("KDV %", "Hayır", "Boşsa 20 olur. Örnek: 0, 1, 10, 20."),
        ("Alış / Satış Fiyatı *", "Evet", "Sıfır veya pozitif sayısal değer (nokta veya virgül desteklenir)."),
        ("Başlangıç Stoğu", "Hayır", "Boşsa 0 olur. Adet/Koli/Paket için tam sayı, Kg/Litre için ondalıklı olabilir."),
        ("SKT (GG.AA.YYYY)", "Hayır", "İsteğe bağlı son kullanma tarihi (GG.AA.YYYY veya YYYY-AA-GG)."),
        ("Hatalı Satırlar", "Bilgi", "İçe aktarma sırasında hatalı satırlar otomatik atlanır, geçerli tüm ürünler aktarılır."),
    ]
    for gr in guide_rows:
        guide.append(list(gr))
    guide.column_dimensions["A"].width = 24
    guide.column_dimensions["B"].width = 12
    guide.column_dimensions["C"].width = 74
    wb.save(filepath)


def _read_tabular_file(filepath: str) -> Tuple[List[str], List[Tuple[int, List[Any]]]]:
    """Excel (.xlsx) veya CSV dosyasından (başlıklar, [(satır_no, değerler), ...]) okur."""
    ext = os.path.splitext(filepath)[1].lower()
    if ext == ".xlsx":
        import openpyxl

        wb = openpyxl.load_workbook(filepath, data_only=True)
        ws = wb.active
        all_rows = list(ws.iter_rows(values_only=True))
        if not all_rows:
            return [], []
        headers = [str(c or "").strip() for c in all_rows[0]]
        data_rows = [(idx, list(r)) for idx, r in enumerate(all_rows[1:], start=2)]
        return headers, data_rows

    if ext == ".csv":
        raw_text = ""
        for enc in ("utf-8-sig", "utf-8", "cp1254", "latin-1"):
            try:
                with open(filepath, "r", encoding=enc, newline="") as fh:
                    raw_text = fh.read()
                break
            except UnicodeDecodeError:
                continue
        if not raw_text.strip():
            return [], []
        first_line = raw_text.splitlines()[0]
        delimiter = ";" if first_line.count(";") >= first_line.count(",") else ","
        reader = list(csv.reader(raw_text.splitlines(), delimiter=delimiter))
        headers = [str(c or "").strip() for c in reader[0]]
        data_rows = [(idx, list(r)) for idx, r in enumerate(reader[1:], start=2)]
        return headers, data_rows

    raise ValueError("Desteklenmeyen dosya formatı! Yalnızca .xlsx (Excel) veya .csv dosyaları aktarılabilir.")


def _cell_to_str(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, (datetime, date)):
        return val.strftime("%d.%m.%Y")
    if isinstance(val, float) and val.is_integer():
        # Excel'in barkodları 8690001.0 şeklinde sayıya çevirmesini temizle
        return str(int(val))
    return str(val).strip()


def bulk_import_products(
    db: DatabaseManager,
    finance: FinanceService,
    filepath: str,
    actor_user: str,
    actor_role: str,
) -> Dict[str, Any]:
    """Excel/CSV dosyasındaki ürünleri doğrular; hatalı satırları atlayıp geçerli ürünleri toplu kaydeder."""
    headers, raw_rows = _read_tabular_file(filepath)
    if not headers:
        raise ValueError("Seçilen dosya boş veya başlık satırı okunamadı.")

    col_map: Dict[int, str] = {}
    for idx, h in enumerate(headers):
        key = _HEADER_ALIASES.get(_normalize_header(h))
        if key and key not in col_map.values():
            col_map[idx] = key

    missing_cols = [label for field, label in (("barcode", "Barkod"), ("name", "Ürün Adı"), ("category", "Kategori")) if field not in col_map.values()]
    if missing_cols:
        raise ValueError(
            f"Dosyada zorunlu sütun başlıkları eksik: {', '.join(missing_cols)}.\n"
            "Lütfen 'Excel Şablonu İndir' butonuyla oluşturulan şablonu kullanınız."
        )

    default_crit = db.get_default_critical_level()
    imported = 0
    skipped = 0
    total_nonempty = 0
    errors: List[str] = []

    for row_num, values in raw_rows:
        row_dict: Dict[str, str] = {}
        for idx, field in col_map.items():
            raw_v = values[idx] if idx < len(values) else None
            row_dict[field] = _cell_to_str(raw_v)

        # Tamamen boş satırları sessizce atla
        if not any(v.strip() for v in row_dict.values()):
            continue

        total_nonempty += 1
        bc = row_dict.get("barcode", "").strip()
        nm = row_dict.get("name", "").strip()
        cat = row_dict.get("category", "").strip()
        row_label = f"Satır {row_num} ({bc or nm or '-'})"

        try:
            if not bc:
                raise ValueError("Barkod boş bırakılamaz.")
            if not nm:
                raise ValueError("Ürün Adı boş bırakılamaz.")
            if not cat:
                raise ValueError("Kategori boş bırakılamaz.")

            raw_unit = row_dict.get("unit", "").strip()
            if raw_unit:
                unit = _UNIT_LOOKUP.get(turkish_lower(raw_unit))
                if not unit:
                    raise ValueError(f"Geçersiz birim '{raw_unit}'. İzin verilenler: {', '.join(UNITS)}")
            else:
                unit = "Adet"

            raw_cur = row_dict.get("currency", "").strip()
            if raw_cur:
                currency = _CUR_LOOKUP.get(raw_cur.lower())
                if not currency:
                    raise ValueError(f"Geçersiz para birimi '{raw_cur}'. İzin verilenler: {', '.join(CURRENCIES)}")
            else:
                currency = "TL"

            raw_vat = row_dict.get("vat_rate", "").replace("%", "").strip()
            vat_rate = parse_decimal(raw_vat, "KDV %", allow_zero=True) if raw_vat else 20.0
            if vat_rate > 100:
                raise ValueError("KDV oranı %100'den büyük olamaz.")

            buy_str = row_dict.get("purchase_price", "").strip()
            sell_str = row_dict.get("sale_price", "").strip()
            if not buy_str or not sell_str:
                raise ValueError("Alış Fiyatı ve Satış Fiyatı zorunludur.")
            buy_price = parse_decimal(buy_str, "Alış Fiyatı", allow_zero=True)
            sell_price = parse_decimal(sell_str, "Satış Fiyatı", allow_zero=True)

            qty = parse_quantity(row_dict.get("quantity", "") or "0", unit, "Başlangıç Stoğu", allow_zero=True)
            crit = parse_quantity(row_dict.get("critical_level", "") or str(default_crit), unit, "Kritik Sınır", allow_zero=True)
            target_raw = row_dict.get("target_level", "").strip()
            target = parse_quantity(target_raw, unit, "Hedef Stok", allow_zero=True) if target_raw else max(crit * 2, 10)
            expiry_iso = parse_date_iso(row_dict.get("expiry_date", ""), "SKT", allow_empty=True)

            prod_data = {
                "barcode": bc,
                "sku": row_dict.get("sku", "").strip().upper(),
                "name": nm,
                "brand": row_dict.get("brand", "").strip(),
                "variant": row_dict.get("variant", "").strip(),
                "category": cat,
                "supplier": row_dict.get("supplier", "").strip(),
                "unit": unit,
                "conversion_unit": "",
                "conversion_factor": 1.0,
                "vat_rate": vat_rate,
                "purchase_price": buy_price,
                "sale_price": sell_price,
                "quantity": qty,
                "critical_level": crit,
                "target_level": target,
                "lot_number": row_dict.get("lot_number", "").strip(),
                "serial_number": row_dict.get("serial_number", "").strip(),
                "expiry_date": expiry_iso,
                "shelf_location": row_dict.get("shelf_location", "").strip().upper() or "A-01",
            }
            pid = db.add_product(prod_data, actor_user, actor_role)
            finance.set_product_currency_and_log_price(pid, currency, None, actor_user, actor_role)
            imported += 1
        except Exception as exc:
            skipped += 1
            errors.append(f"{row_label}: {exc}")

    db.log_audit(
        actor_user,
        actor_role,
        "Toplu Ürün Aktarımı",
        os.path.basename(filepath),
        f"Toplam: {total_nonempty} | Aktarılan: {imported} | Atlanan (Hatalı): {skipped}",
    )
    return {
        "total_rows": total_nonempty,
        "imported": imported,
        "skipped": skipped,
        "errors": errors,
    }


# ------------------------------------------------------------------
# 3. Ürün Fotoğrafı Yönetimi (images/ klasörü + Varsayılan Boş Simge)
# ------------------------------------------------------------------
class ProductImageManager:
    """Ürün fotoğraflarını proje içindeki images/ klasörüne güvenli kopyalar ve küçük önizlemeleri önbellekler."""

    ALLOWED_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}

    def __init__(self, project_dir: str) -> None:
        self.project_dir = os.path.abspath(project_dir)
        self.images_dir = os.path.join(self.project_dir, "images")
        os.makedirs(self.images_dir, exist_ok=True)
        self._tk_cache: Dict[Tuple[str, Tuple[int, int], bool, float], Any] = {}
        self._ctk_cache: Dict[Tuple[str, Tuple[int, int], bool, float], Any] = {}

    def resolve_path(self, rel_or_abs: str) -> Optional[str]:
        raw = str(rel_or_abs or "").strip()
        if not raw:
            return None
        candidate = raw if os.path.isabs(raw) else os.path.join(self.project_dir, raw)
        return candidate if os.path.isfile(candidate) else None

    def copy_product_image(self, source_path: str, hint: str = "urun") -> str:
        """Seçilen görseli doğrular, güvenli boyutta images/ klasörüne kopyalar ve göreli yolu döner."""
        if not source_path or not os.path.isfile(source_path):
            raise ValueError("Seçilen görsel dosyası bulunamadı.")
        ext = os.path.splitext(source_path)[1].lower()
        if ext not in self.ALLOWED_EXTS:
            raise ValueError(f"Desteklenmeyen görsel türü '{ext}'. PNG, JPG, WEBP veya BMP seçiniz.")

        from PIL import Image, ImageOps

        try:
            with Image.open(source_path) as im:
                im = ImageOps.exif_transpose(im)
                im.thumbnail((960, 960))
                safe_hint = re.sub(r"[^a-zA-Z0-9_-]", "", hint or "urun")[:20] or "urun"
                fname = f"{safe_hint}_{uuid.uuid4().hex[:8]}.png"
                os.makedirs(self.images_dir, exist_ok=True)
                dest_abs = os.path.join(self.images_dir, fname)
                if im.mode not in ("RGB", "RGBA"):
                    im = im.convert("RGBA")
                im.save(dest_abs, format="PNG", optimize=True)
        except Exception as exc:
            raise ValueError(f"Görsel dosyası okunamadı veya bozuk: {exc}") from exc

        return os.path.join("images", fname).replace("\\", "/")

    @staticmethod
    def _build_placeholder_image(size: Tuple[int, int], dark: bool) -> Any:
        """Fotoğrafı olmayan ürünler için temiz varsayılan boş kutu/kamera simgesi çizer."""
        from PIL import Image, ImageDraw

        w, h = size
        bg = (30, 41, 59, 255) if dark else (226, 232, 240, 255)
        border = (71, 85, 105, 255) if dark else (148, 163, 184, 255)
        fg = (148, 163, 184, 255) if dark else (100, 116, 139, 255)

        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        radius = max(4, min(w, h) // 6)
        draw.rounded_rectangle((1, 1, w - 2, h - 2), radius=radius, fill=bg, outline=border, width=1)

        # Minimalist ürün kutusu + resim dağ/güneş ikonu
        pad = max(5, min(w, h) // 5)
        bx0, by0, bx1, by1 = pad, pad + 1, w - pad, h - pad - 1
        if bx1 - bx0 >= 8 and by1 - by0 >= 8:
            draw.rectangle((bx0, by0, bx1, by1), outline=fg, width=1)
            mx = (bx0 + bx1) // 2
            my = by0 + int((by1 - by0) * 0.65)
            draw.polygon([(bx0 + 2, by1 - 2), (bx0 + int((bx1 - bx0) * 0.36), by0 + int((by1 - by0) * 0.42)), (mx + 2, by1 - 2)], fill=fg)
            draw.polygon([(mx - 2, by1 - 2), (bx0 + int((bx1 - bx0) * 0.68), my - 2), (bx1 - 2, by1 - 2)], fill=fg)
            r = max(2, min(w, h) // 11)
            cx = bx1 - pad // 2 - r
            cy = by0 + r + 2
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=fg)
        return img

    def _load_pil_square(self, image_path: str, size: Tuple[int, int], dark: bool) -> Tuple[Any, str, float]:
        from PIL import Image, ImageOps

        abs_path = self.resolve_path(image_path)
        if abs_path:
            try:
                mtime = os.path.getmtime(abs_path)
                with Image.open(abs_path) as im:
                    im = ImageOps.exif_transpose(im).convert("RGBA")
                    fitted = ImageOps.contain(im, size)
                    bg_rgba = (30, 41, 59, 255) if dark else (255, 255, 255, 255)
                    canvas = Image.new("RGBA", size, bg_rgba)
                    ox = (size[0] - fitted.width) // 2
                    oy = (size[1] - fitted.height) // 2
                    canvas.paste(fitted, (ox, oy), fitted)
                    return canvas, abs_path, mtime
            except Exception:
                pass
        return self._build_placeholder_image(size, dark), "__placeholder__", 0.0

    def get_tk_thumbnail(self, image_path: str, size: Tuple[int, int] = (30, 30), dark: bool = False) -> Any:
        """Treeview satırları için önbellekli Tkinter PhotoImage döner; bozuk/eksik görselde varsayılan simge kullanır."""
        from PIL import ImageTk

        abs_path = self.resolve_path(image_path)
        mtime = os.path.getmtime(abs_path) if abs_path else 0.0
        cache_key = (abs_path or "__placeholder__", size, dark, mtime)
        if cache_key not in self._tk_cache:
            pil_img, _, _ = self._load_pil_square(image_path, size, dark)
            self._tk_cache[cache_key] = ImageTk.PhotoImage(pil_img)
        return self._tk_cache[cache_key]

    def get_ctk_preview(self, image_path: str, size: Tuple[int, int] = (72, 72), dark: bool = False) -> Any:
        """Ürün kartı ve POS önizlemesi için önbellekli CTkImage döner."""
        import customtkinter as ctk

        abs_path = self.resolve_path(image_path)
        mtime = os.path.getmtime(abs_path) if abs_path else 0.0
        cache_key = (abs_path or "__placeholder__", size, dark, mtime)
        if cache_key not in self._ctk_cache:
            pil_light, _, _ = self._load_pil_square(image_path, size, dark=False)
            pil_dark, _, _ = self._load_pil_square(image_path, size, dark=True)
            self._ctk_cache[cache_key] = ctk.CTkImage(light_image=pil_light, dark_image=pil_dark, size=size)
        return self._ctk_cache[cache_key]


# ------------------------------------------------------------------
# 4. Program Kapanışında Otomatik 5 Günlük SQLite Yedekleme (backups/)
# ------------------------------------------------------------------
class AutoBackupManager:
    """Program kapatılırken backups/ klasörüne günlük SQLite yedeği alır ve son 5 günü otomatik korur."""

    FILE_PREFIX = "auto_backup_"
    FILE_SUFFIX = ".db"

    def __init__(self, db_path: str, backups_dir: str, keep_days: int = 5) -> None:
        self.db_path = os.path.abspath(db_path)
        self.backups_dir = os.path.abspath(backups_dir)
        self.keep_days = max(1, int(keep_days))

    def list_auto_backups(self) -> List[str]:
        if not os.path.isdir(self.backups_dir):
            return []
        found = []
        for fn in os.listdir(self.backups_dir):
            if fn.startswith(self.FILE_PREFIX) and fn.endswith(self.FILE_SUFFIX):
                found.append(os.path.join(self.backups_dir, fn))
        found.sort(reverse=True)
        return found

    def run_exit_backup(self, reference_date: Optional[date] = None) -> Tuple[Optional[str], List[str]]:
        """Bugünün otomatik SQLite yedeğini güvenli biçimde alır ve 5 günden eski otomatik yedekleri temizler."""
        if not os.path.isfile(self.db_path):
            return None, []
        today = reference_date or date.today()
        os.makedirs(self.backups_dir, exist_ok=True)
        target_name = f"{self.FILE_PREFIX}{today.strftime('%Y-%m-%d')}{self.FILE_SUFFIX}"
        target_path = os.path.join(self.backups_dir, target_name)
        tmp_path = f"{target_path}.tmp"

        src = dst = None
        try:
            src = sqlite3.connect(self.db_path, timeout=5)
            dst = sqlite3.connect(tmp_path)
            src.backup(dst)
            dst.close(); dst = None
            src.close(); src = None
            os.replace(tmp_path, target_path)
        except Exception:
            for c in (dst, src):
                if c is not None:
                    try:
                        c.close()
                    except Exception:
                        pass
            if os.path.isfile(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
            return None, []

        deleted = self._prune_old_backups(today)
        return target_path, deleted

    def _prune_old_backups(self, today: date) -> List[str]:
        cutoff = today - timedelta(days=self.keep_days - 1)
        dated_files: List[Tuple[date, str]] = []
        for path in self.list_auto_backups():
            fn = os.path.basename(path)
            stamp = fn[len(self.FILE_PREFIX):-len(self.FILE_SUFFIX)]
            try:
                fdate = datetime.strptime(stamp, "%Y-%m-%d").date()
                dated_files.append((fdate, path))
            except ValueError:
                continue

        dated_files.sort(key=lambda x: x[0], reverse=True)
        deleted: List[str] = []
        for idx, (fdate, path) in enumerate(dated_files):
            if fdate < cutoff or idx >= self.keep_days:
                try:
                    os.remove(path)
                    deleted.append(path)
                except OSError:
                    pass
        return deleted
