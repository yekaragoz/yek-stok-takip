# -*- coding: utf-8 -*-
"""Yusuf Efe Karagöz'ün Stok Takip Programı — SQLite Veritabanı, Otomatik Göç, RBAC ve İş Mantığı."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from models import (
    DEFAULT_ADMIN_PASS,
    DEFAULT_ADMIN_USER,
    DEFAULT_COMPANY_NAME,
    DEFAULT_CRITICAL_LEVEL,
    DEFAULT_STAFF_PASS,
    DEFAULT_STAFF_USER,
    LEGACY_COMPANY_NAMES,
    MOV_COUNT,
    MOV_PROD_IN,
    MOV_PROD_OUT,
    MOV_PURCHASE,
    MOV_RETURN,
    MOV_SALE,
    MOV_TRANSFER,
    MOV_WASTE,
    MOVEMENT_DIRECTION_MAP,
    ROLE_ADMIN,
    ROLE_STAFF,
    ROLES,
    TR_MONTHS,
    UNITS,
    calc_vat_amounts,
    days_until_date,
    format_qty_with_unit,
    get_database_path,
    hash_password,
    is_critical_stock,
    turkish_lower,
    validate_tc_kimlik,
    validate_tckn_or_vkn,
    verify_password,
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL, full_name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'Personel', is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT '', last_login TEXT NOT NULL DEFAULT '-'
);
CREATE TABLE IF NOT EXISTS suppliers (
    id INTEGER PRIMARY KEY AUTOINCREMENT, company_name TEXT UNIQUE NOT NULL,
    contact_person TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS warehouses (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL,
    code TEXT NOT NULL DEFAULT '', address TEXT NOT NULL DEFAULT '',
    is_default INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT, barcode TEXT UNIQUE NOT NULL,
    sku TEXT NOT NULL DEFAULT '', name TEXT NOT NULL,
    brand TEXT NOT NULL DEFAULT '', variant TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL, supplier TEXT NOT NULL DEFAULT '', supplier_id INTEGER,
    unit TEXT NOT NULL DEFAULT 'Adet', conversion_unit TEXT NOT NULL DEFAULT '',
    conversion_factor REAL NOT NULL DEFAULT 1, vat_rate REAL NOT NULL DEFAULT 20,
    purchase_price REAL NOT NULL DEFAULT 0, sale_price REAL NOT NULL DEFAULT 0,
    quantity REAL NOT NULL DEFAULT 0, critical_level REAL NOT NULL DEFAULT 10,
    target_level REAL NOT NULL DEFAULT 25, lot_number TEXT NOT NULL DEFAULT '',
    serial_number TEXT NOT NULL DEFAULT '', expiry_date TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    FOREIGN KEY (supplier_id) REFERENCES suppliers(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS warehouse_stocks (
    id INTEGER PRIMARY KEY AUTOINCREMENT, product_id INTEGER NOT NULL,
    warehouse_id INTEGER NOT NULL, shelf_location TEXT NOT NULL DEFAULT 'A-01',
    quantity REAL NOT NULL DEFAULT 0, UNIQUE(product_id, warehouse_id),
    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE,
    FOREIGN KEY (warehouse_id) REFERENCES warehouses(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS stock_movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT, product_id INTEGER,
    barcode TEXT NOT NULL, product_name TEXT NOT NULL,
    movement_type TEXT NOT NULL, direction TEXT NOT NULL DEFAULT 'IN',
    quantity REAL NOT NULL, unit TEXT NOT NULL DEFAULT 'Adet',
    previous_qty REAL NOT NULL DEFAULT 0, new_qty REAL NOT NULL DEFAULT 0,
    unit_cost REAL NOT NULL DEFAULT 0, unit_sale REAL NOT NULL DEFAULT 0,
    vat_rate REAL NOT NULL DEFAULT 20, warehouse_id INTEGER,
    warehouse_name TEXT NOT NULL DEFAULT 'Ana Depo',
    target_warehouse_name TEXT NOT NULL DEFAULT '',
    lot_number TEXT NOT NULL DEFAULT '', serial_number TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '', username TEXT NOT NULL DEFAULT 'admin',
    movement_date TEXT NOT NULL, movement_time TEXT NOT NULL, created_at TEXT NOT NULL,
    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT, invoice_no TEXT UNIQUE NOT NULL,
    doc_type TEXT NOT NULL DEFAULT 'Satış',
    party_name TEXT NOT NULL DEFAULT 'Perakende Müşteri',
    party_tax_no TEXT NOT NULL DEFAULT '11111111111',
    payment_method TEXT NOT NULL DEFAULT 'Nakit',
    warehouse_name TEXT NOT NULL DEFAULT 'Ana Depo',
    subtotal_excl_vat REAL NOT NULL DEFAULT 0, vat_total REAL NOT NULL DEFAULT 0,
    grand_total REAL NOT NULL DEFAULT 0, username TEXT NOT NULL DEFAULT 'admin',
    invoice_date TEXT NOT NULL, invoice_time TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS invoice_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT, invoice_id INTEGER NOT NULL,
    product_id INTEGER, sku TEXT NOT NULL DEFAULT '', barcode TEXT NOT NULL DEFAULT '',
    product_name TEXT NOT NULL, unit TEXT NOT NULL DEFAULT 'Adet',
    quantity REAL NOT NULL DEFAULT 0, unit_price_excl_vat REAL NOT NULL DEFAULT 0,
    vat_rate REAL NOT NULL DEFAULT 20, vat_amount REAL NOT NULL DEFAULT 0,
    line_total REAL NOT NULL DEFAULT 0,
    FOREIGN KEY (invoice_id) REFERENCES invoices(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS bom_recipes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, finished_product_id INTEGER UNIQUE NOT NULL,
    notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (finished_product_id) REFERENCES products(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS bom_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT, recipe_id INTEGER NOT NULL,
    material_product_id INTEGER NOT NULL, quantity_per_unit REAL NOT NULL DEFAULT 1,
    FOREIGN KEY (recipe_id) REFERENCES bom_recipes(id) ON DELETE CASCADE,
    FOREIGN KEY (material_product_id) REFERENCES products(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS production_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, recipe_id INTEGER, finished_product_id INTEGER,
    finished_product_name TEXT NOT NULL, quantity_produced REAL NOT NULL DEFAULT 0,
    warehouse_name TEXT NOT NULL DEFAULT 'Ana Depo', note TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL DEFAULT 'admin',
    run_date TEXT NOT NULL, run_time TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL,
    user_role TEXT NOT NULL DEFAULT '-', action_type TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '-', details TEXT NOT NULL DEFAULT '',
    log_date TEXT NOT NULL, log_time TEXT NOT NULL, created_at TEXT NOT NULL
);
"""


class DatabaseManager:
    """SQLite kalıcılık, otomatik şema göçü, RBAC yetki kontrolü ve denetim katmanı."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        if db_path:
            self.db_path = db_path
        else:
            from app_logger import resolve_configured_db_path
            self.db_path = resolve_configured_db_path(get_database_path())
        self._live_fx_rates: Optional[Dict[str, float]] = None
        self._initialize_database()

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 15000;")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def _now_parts() -> Tuple[str, str, str]:
        now = datetime.now()
        return now.strftime("%Y-%m-%d"), now.strftime("%H:%M:%S"), now.strftime("%Y-%m-%d %H:%M:%S")

    @staticmethod
    def _require_admin(user_role: str, action_label: str = "Bu işlem") -> None:
        if user_role != ROLE_ADMIN:
            raise PermissionError(f"{action_label} için Yönetici (Admin) yetkisi gereklidir.")

    @staticmethod
    def _filter_rows(
        rows: List[Dict[str, Any]], search: str, search_keys: Sequence[str],
        exact: Optional[Dict[str, str]] = None,
    ) -> List[Dict[str, Any]]:
        q = turkish_lower(search.strip())
        out = []
        for r in rows:
            if exact and any(val not in ("", "Tümü") and r.get(k) != val for k, val in exact.items()):
                continue
            if q and not any(q in turkish_lower(r.get(k, "")) for k in search_keys):
                continue
            out.append(r)
        return out

    def _log_audit_conn(self, conn: sqlite3.Connection, user: str, role: str, action: str, target: str, details: str) -> None:
        d, t, ts = self._now_parts()
        conn.execute(
            "INSERT INTO audit_logs (username, user_role, action_type, target, details, log_date, log_time, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (user or "sistem", role or "-", action, target or "-", details or "", d, t, ts),
        )

    def log_audit(self, user: str, role: str, action: str, target: str, details: str) -> None:
        with self._connect() as conn:
            self._log_audit_conn(conn, user, role, action, target, details)

    def _insert_movement_row(
        self, conn: sqlite3.Connection, prod: Any, mtype: str, direction: str, qty: float,
        prev_q: float, new_q: float, wh_id: Optional[int], wh_name: str, note: str, user: str,
        target_wh: str = "", ts_parts: Optional[Tuple[str, str, str]] = None,
    ) -> int:
        d, t, ts = ts_parts or self._now_parts()
        cur = conn.execute(
            """INSERT INTO stock_movements (
               product_id, barcode, product_name, movement_type, direction, quantity, unit,
               previous_qty, new_qty, unit_cost, unit_sale, vat_rate, warehouse_id, warehouse_name,
               target_warehouse_name, lot_number, serial_number, note, username, movement_date, movement_time, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (prod["id"], prod["barcode"], prod["name"], mtype, direction, qty, prod["unit"],
             prev_q, new_q, prod["purchase_price"], prod["sale_price"], prod["vat_rate"],
             wh_id, wh_name, target_wh, prod["lot_number"], prod["serial_number"], note, user, d, t, ts),
        )
        return cur.lastrowid

    # ------------------------------------------------------------------
    # Kurulum, Şema Göçü (v1/v2/v3 -> v4) ve Örnek Veriler
    # ------------------------------------------------------------------
    def _initialize_database(self) -> None:
        with self._connect() as conn:
            try:
                conn.execute("PRAGMA journal_mode = WAL;")
                conn.execute("PRAGMA synchronous = NORMAL;")
            except sqlite3.OperationalError:
                pass
            conn.executescript(SCHEMA_SQL)
            self._migrate_schema(conn)
            self._seed_initial_data(conn)

    @staticmethod
    def _ensure_columns(conn: sqlite3.Connection, table: str, specs: Iterable[Tuple[str, str]]) -> set:
        existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        added = set()
        for col, ddl in specs:
            if col not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
                added.add(col)
        return added

    def _migrate_schema(self, conn: sqlite3.Connection) -> None:
        _, _, now_str = self._now_parts()
        self._ensure_columns(conn, "users", [
            ("role", "TEXT NOT NULL DEFAULT 'Personel'"), ("is_active", "INTEGER NOT NULL DEFAULT 1"),
            ("created_at", "TEXT NOT NULL DEFAULT ''"), ("last_login", "TEXT NOT NULL DEFAULT '-'"),
            ("tc_no", "TEXT NOT NULL DEFAULT ''"), ("email", "TEXT NOT NULL DEFAULT ''"),
            ("phone", "TEXT NOT NULL DEFAULT ''"), ("company_name", "TEXT NOT NULL DEFAULT ''"),
            ("company_address", "TEXT NOT NULL DEFAULT ''"), ("company_description", "TEXT NOT NULL DEFAULT ''"),
            ("account_type", "TEXT NOT NULL DEFAULT 'Bireysel / Şahıs'"),
        ])
        conn.execute("UPDATE users SET role = ? WHERE LOWER(username) IN ('admin', ?) AND role != ?", (ROLE_ADMIN, DEFAULT_ADMIN_USER.lower(), ROLE_ADMIN))

        p_added = self._ensure_columns(conn, "products", [
            ("sku", "TEXT NOT NULL DEFAULT ''"), ("brand", "TEXT NOT NULL DEFAULT ''"),
            ("variant", "TEXT NOT NULL DEFAULT ''"), ("supplier_id", "INTEGER"),
            ("unit", "TEXT NOT NULL DEFAULT 'Adet'"), ("conversion_unit", "TEXT NOT NULL DEFAULT ''"),
            ("conversion_factor", "REAL NOT NULL DEFAULT 1"), ("vat_rate", "REAL NOT NULL DEFAULT 20"),
            ("target_level", "REAL NOT NULL DEFAULT 25"), ("lot_number", "TEXT NOT NULL DEFAULT ''"),
            ("serial_number", "TEXT NOT NULL DEFAULT ''"), ("expiry_date", "TEXT NOT NULL DEFAULT ''"),
        ])
        if "target_level" in p_added:
            conn.execute("UPDATE products SET target_level = MAX(critical_level * 2, 10)")
        conn.execute("UPDATE products SET unit = 'Adet' WHERE unit IS NULL OR TRIM(unit) = ''")
        conn.execute("UPDATE products SET conversion_factor = 1 WHERE conversion_factor IS NULL OR conversion_factor <= 0")
        conn.execute("UPDATE products SET vat_rate = 20 WHERE vat_rate IS NULL OR vat_rate < 0")
        for r in conn.execute("SELECT id FROM products WHERE sku IS NULL OR TRIM(sku) = ''").fetchall():
            conn.execute("UPDATE products SET sku = ? WHERE id = ?", (f"SKU-{r['id']:04d}", r["id"]))
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_products_sku ON products(sku) WHERE sku != ''")

        for r in conn.execute("SELECT DISTINCT TRIM(supplier) AS s FROM products WHERE TRIM(supplier) != ''").fetchall():
            conn.execute("INSERT OR IGNORE INTO suppliers (company_name, created_at, updated_at) VALUES (?, ?, ?)", (r["s"], now_str, now_str))
            sup = conn.execute("SELECT id FROM suppliers WHERE company_name = ?", (r["s"],)).fetchone()
            if sup:
                conn.execute("UPDATE products SET supplier_id = ? WHERE TRIM(supplier) = ? AND supplier_id IS NULL", (sup["id"], r["s"]))

        m_added = self._ensure_columns(conn, "stock_movements", [
            ("direction", "TEXT NOT NULL DEFAULT 'IN'"), ("unit", "TEXT NOT NULL DEFAULT 'Adet'"),
            ("unit_cost", "REAL NOT NULL DEFAULT 0"), ("unit_sale", "REAL NOT NULL DEFAULT 0"),
            ("vat_rate", "REAL NOT NULL DEFAULT 20"), ("warehouse_id", "INTEGER"),
            ("warehouse_name", "TEXT NOT NULL DEFAULT 'Ana Depo'"), ("target_warehouse_name", "TEXT NOT NULL DEFAULT ''"),
            ("lot_number", "TEXT NOT NULL DEFAULT ''"), ("serial_number", "TEXT NOT NULL DEFAULT ''"),
        ])
        if "direction" in m_added:
            conn.execute(
                """UPDATE stock_movements SET direction = CASE
                   WHEN movement_type IN ('Çıkış','Satış','Fire / Zayi','Üretim Tüketimi') THEN 'OUT'
                   WHEN movement_type = 'Depo Transferi' THEN 'TRANSFER'
                   WHEN movement_type = 'Sayım Düzeltme' AND new_qty < previous_qty THEN 'OUT' ELSE 'IN' END"""
            )
            conn.execute("UPDATE stock_movements SET movement_type = ? WHERE movement_type = 'Giriş'", (MOV_PURCHASE,))
            conn.execute("UPDATE stock_movements SET movement_type = ? WHERE movement_type = 'Çıkış'", (MOV_SALE,))
        if {"unit_cost", "unit_sale"} & m_added:
            conn.execute(
                """UPDATE stock_movements SET
                   unit_cost = COALESCE((SELECT purchase_price FROM products WHERE products.id = stock_movements.product_id), 0),
                   unit_sale = COALESCE((SELECT sale_price FROM products WHERE products.id = stock_movements.product_id), 0),
                   unit = COALESCE((SELECT unit FROM products WHERE products.id = stock_movements.product_id), 'Adet'),
                   vat_rate = COALESCE((SELECT vat_rate FROM products WHERE products.id = stock_movements.product_id), 20)
                   WHERE unit_cost = 0 AND unit_sale = 0"""
            )

        if conn.execute("SELECT COUNT(*) FROM warehouses").fetchone()[0] == 0:
            conn.executemany(
                "INSERT INTO warehouses (name, code, address, is_default, created_at) VALUES (?, ?, ?, ?, ?)",
                [("Ana Depo", "DEP-01", "Merkez Lojistik, İstanbul", 1, now_str), ("Şube Depo", "DEP-02", "Anadolu Dağıtım, Ankara", 0, now_str)],
            )
        def_wh = self._get_default_wh(conn)
        if def_wh:
            for p in conn.execute("SELECT id, quantity FROM products").fetchall():
                if not conn.execute("SELECT 1 FROM warehouse_stocks WHERE product_id = ? LIMIT 1", (p["id"],)).fetchone():
                    conn.execute("INSERT INTO warehouse_stocks (product_id, warehouse_id, shelf_location, quantity) VALUES (?, ?, ?, ?)",
                                 (p["id"], def_wh["id"], f"A-{p['id']:02d}", float(p["quantity"])))
            conn.execute("UPDATE stock_movements SET warehouse_id = ? WHERE warehouse_id IS NULL", (def_wh["id"],))

    def _seed_initial_data(self, conn: sqlite3.Connection) -> None:
        _, _, now_str = self._now_parts()
        for k, v in (("theme", "dark"), ("company_name", DEFAULT_COMPANY_NAME), ("default_critical_level", str(DEFAULT_CRITICAL_LEVEL))):
            conn.execute("INSERT OR IGNORE INTO app_meta (key, value) VALUES (?, ?)", (k, v))
        # Eski varsayılan marka adını yeni program adına taşı (kullanıcının elle girdiği işletme adına dokunmaz)
        placeholders = ",".join("?" for _ in LEGACY_COMPANY_NAMES)
        conn.execute(
            f"UPDATE app_meta SET value = ? WHERE key = 'company_name' AND (TRIM(value) = '' OR value IN ({placeholders}))",
            (DEFAULT_COMPANY_NAME, *LEGACY_COMPANY_NAMES),
        )
        # Eski güvensiz varsayılan hesapları (admin/1234 ve personel/1234) yeni güvenli hesaplara taşı
        for old_u, new_u, new_p, new_fn, new_role in (
            ("admin", DEFAULT_ADMIN_USER, DEFAULT_ADMIN_PASS, "Yusuf Efe Karagöz", ROLE_ADMIN),
            ("personel", DEFAULT_STAFF_USER, DEFAULT_STAFF_PASS, "Depo Personeli", ROLE_STAFF),
        ):
            old_row = conn.execute("SELECT id, password_hash FROM users WHERE LOWER(username) = ?", (old_u,)).fetchone()
            new_exists = conn.execute("SELECT 1 FROM users WHERE LOWER(username) = ?", (new_u.lower(),)).fetchone()
            if old_row and not new_exists and verify_password("1234", old_row["password_hash"]):
                conn.execute(
                    "UPDATE users SET username = ?, password_hash = ?, full_name = ?, role = ?, is_active = 1 WHERE id = ?",
                    (new_u, hash_password(new_p), new_fn, new_role, old_row["id"]),
                )
            elif not new_exists:
                conn.execute(
                    "INSERT INTO users (username, password_hash, full_name, role, is_active, created_at, last_login) VALUES (?, ?, ?, ?, 1, ?, '-')",
                    (new_u, hash_password(new_p), new_fn, new_role, now_str),
                )
        if conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] > 0:
            return

        sup_map: Dict[str, int] = {}
        for comp, contact, phone, email, notes in (
            ("TeknoTedarik A.Ş.", "Ahmet Yılmaz", "0212 555 01 10", "satis@teknotedarik.com", "Elektronik ana tedarikçi"),
            ("Anadolu Gıda Dağıtım", "Ayşe Demir", "0216 555 02 20", "siparis@anadolugida.com", "Gıda & SKT takipli ürünler"),
            ("OfisPlus Kırtasiye", "Mehmet Kaya", "0312 555 03 30", "info@ofisplus.com", "Koli bazlı toptan satış"),
            ("Atölye Kereste & Metal", "Zeynep Çelik", "0232 555 04 40", "uretim@atolyemetal.com", "Üretim ham maddeleri"),
        ):
            conn.execute("INSERT OR IGNORE INTO suppliers (company_name, contact_person, phone, email, notes, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (comp, contact, phone, email, notes, now_str, now_str))
            sup_map[comp] = conn.execute("SELECT id FROM suppliers WHERE company_name = ?", (comp,)).fetchone()["id"]

        whs = conn.execute("SELECT id FROM warehouses ORDER BY is_default DESC, id ASC").fetchall()
        ana_id, sube_id = whs[0]["id"], (whs[1]["id"] if len(whs) > 1 else whs[0]["id"])
        today = date.today()
        skt_soon = (today + timedelta(days=14)).strftime("%Y-%m-%d")
        skt_exp = (today - timedelta(days=3)).strftime("%Y-%m-%d")
        skt_ok = (today + timedelta(days=180)).strftime("%Y-%m-%d")

        samples = [
            ("8690001001001", "ELK-MSE-01", "Kablosuz Ergonomik Mouse", "LogiPro", "Siyah / Standart", "Elektronik", "TeknoTedarik A.Ş.", "Adet", "Koli", 10, 20, 320.0, 520.0, 28, 12, "E-01", 10, 45, "", "SN-LP-202601", ""),
            ("8690001001002", "ELK-KLV-02", "Mekanik RGB Klavye", "KeyMaster", "Siyah / TR-Q", "Elektronik", "TeknoTedarik A.Ş.", "Adet", "", 1, 20, 750.0, 1250.0, 5, 2, "E-02", 10, 25, "", "SN-KM-88412", ""),
            ("8690002002001", "GDA-KHV-01", "Filtre Kahve Çekirdek", "RoastLab", "250g / Orta Kavrum", "Gıda", "Anadolu Gıda Dağıtım", "Kg", "Koli", 6, 1, 240.0, 390.0, 14.5, 4.0, "G-04", 10, 30, "LOT-2026-K14", "", skt_soon),
            ("8690002002002", "GDA-SUT-02", "Organik Badem Sütü 1L", "BioFresh", "1 Litre / Şekersiz", "Gıda", "Anadolu Gıda Dağıtım", "Litre", "Koli", 12, 1, 48.0, 82.0, 9.0, 0.0, "G-05", 12, 36, "LOT-2026-S02", "", skt_exp),
            ("8690003003001", "KRT-KGT-01", "A4 Fotokopi Kağıdı 80gr", "CopyMax", "500 Yaprak / Beyaz", "Kırtasiye", "OfisPlus Kırtasiye", "Paket", "Koli", 5, 20, 95.0, 155.0, 60, 25, "K-01", 20, 100, "LOT-A4-99", "", ""),
            ("8690003003002", "KZM-KRM-01", "Nemlendirici El Kremi", "DermaCare", "75ml / Aloe Vera", "Kozmetik", "Anadolu Gıda Dağıtım", "Adet", "Koli", 24, 20, 65.0, 129.0, 18, 6, "C-03", 15, 40, "LOT-DC-408", "", skt_ok),
            ("8690004004001", "HMD-AHS-01", "MDF Masa Tablası 120x60", "AtölyeWood", "Ceviz / 18mm", "Ham Madde", "Atölye Kereste & Metal", "Adet", "", 1, 20, 420.0, 560.0, 24, 6, "U-01", 8, 35, "LOT-MDF-12", "", ""),
            ("8690004004002", "HMD-AYK-02", "Metal Masa Ayağı", "AtölyeMetal", "Mat Siyah / 72cm", "Ham Madde", "Atölye Kereste & Metal", "Adet", "", 1, 20, 110.0, 165.0, 80, 20, "U-02", 20, 100, "LOT-AYK-05", "", ""),
            ("8690004004003", "MML-MSA-01", "Endüstriyel Çalışma Masası", "YEK Design", "Ceviz-Siyah / 120x60", "Mamul", "Atölye Kereste & Metal", "Adet", "", 1, 20, 920.0, 1850.0, 6, 2, "M-01", 5, 18, "LOT-MSA-01", "SN-MSA-001", ""),
        ]
        pid_by_sku: Dict[str, int] = {}
        old_ts = (datetime.now() - timedelta(days=52)).strftime("%Y-%m-%d %H:%M:%S")
        for idx, it in enumerate(samples):
            bc, sku, nm, br, vr, cat, sup, u, cu, cf, vat, buy, sell, aq, sq, sh, cr, tg, lot, ser, exp = it
            pid = conn.execute(
                """INSERT INTO products (barcode, sku, name, brand, variant, category, supplier, supplier_id,
                   unit, conversion_unit, conversion_factor, vat_rate, purchase_price, sale_price, quantity,
                   critical_level, target_level, lot_number, serial_number, expiry_date, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (bc, sku, nm, br, vr, cat, sup, sup_map[sup], u, cu, cf, vat, buy, sell, round(aq + sq, 3),
                 cr, tg, lot, ser, exp, old_ts if sku == "KZM-KRM-01" else now_str, now_str),
            ).lastrowid
            pid_by_sku[sku] = pid
            conn.execute("INSERT INTO warehouse_stocks (product_id, warehouse_id, shelf_location, quantity) VALUES (?, ?, ?, ?)", (pid, ana_id, sh, aq))
            if sq > 0 and sube_id != ana_id:
                conn.execute("INSERT INTO warehouse_stocks (product_id, warehouse_id, shelf_location, quantity) VALUES (?, ?, ?, ?)", (pid, sube_id, f"S-{idx+1:02d}", sq))

        rec_id = conn.execute("INSERT INTO bom_recipes (finished_product_id, notes, created_at) VALUES (?, ?, ?)",
                              (pid_by_sku["MML-MSA-01"], "1 çalışma masası standart atölye reçetesi", now_str)).lastrowid
        conn.executemany("INSERT INTO bom_items (recipe_id, material_product_id, quantity_per_unit) VALUES (?, ?, ?)",
                         [(rec_id, pid_by_sku["HMD-AHS-01"], 1), (rec_id, pid_by_sku["HMD-AYK-02"], 4)])

        d_now = datetime.now()
        for sku, mtype, dr, q, pq, nq, note, days_ago in (
            ("ELK-MSE-01", MOV_PURCHASE, "IN", 50, 0, 50, "İlk tedarik", 48),
            ("ELK-MSE-01", MOV_SALE, "OUT", 10, 50, 40, "Kurumsal satış", 12),
            ("ELK-KLV-02", MOV_PURCHASE, "IN", 15, 0, 15, "Stok açılış", 35),
            ("ELK-KLV-02", MOV_SALE, "OUT", 9, 15, 6, "Perakende satış", 8),
            ("ELK-KLV-02", MOV_RETURN, "IN", 1, 6, 7, "Müşteri iadesi", 4),
            ("GDA-KHV-01", MOV_PURCHASE, "IN", 25, 0, 25, "Parti girişi", 28),
            ("GDA-KHV-01", MOV_SALE, "OUT", 5.5, 25, 19.5, "Kafe satışı", 6),
            ("GDA-KHV-01", MOV_WASTE, "OUT", 1.0, 19.5, 18.5, "Ambalaj fire", 3),
            ("KRT-KGT-01", MOV_PURCHASE, "IN", 110, 0, 110, "Koli girişi", 20),
            ("KRT-KGT-01", MOV_SALE, "OUT", 25, 110, 85, "Ofis toplu satış", 2),
            ("KZM-KRM-01", MOV_PURCHASE, "IN", 24, 0, 24, "Açılış (hareketsiz)", 52),
        ):
            p = conn.execute("SELECT * FROM products WHERE sku = ?", (sku,)).fetchone()
            ts = d_now - timedelta(days=days_ago)
            self._insert_movement_row(conn, p, mtype, dr, q, pq, nq, ana_id, "Ana Depo", note, "admin",
                                      ts_parts=(ts.strftime("%Y-%m-%d"), ts.strftime("%H:%M:%S"), ts.strftime("%Y-%m-%d %H:%M:%S")))

        self._seed_invoice(conn, "EFAT-2026-0001", "Satış", "Yıldız Teknoloji Ltd.", "3240981234", "Kredi Kartı", [(pid_by_sku["ELK-MSE-01"], 5), (pid_by_sku["KRT-KGT-01"], 10)], True)
        self._seed_invoice(conn, "ALIS-2026-0002", "Satın Alma", "TeknoTedarik A.Ş.", "8120456789", "Havale / EFT", [(pid_by_sku["ELK-KLV-02"], 10)], False)
        self._log_audit_conn(conn, "sistem", ROLE_ADMIN, "Ayar Güncelleme", "YEK Stok Takip", "Örnek veriler ve kurumsal şema oluşturuldu.")

    def _seed_invoice(self, conn: sqlite3.Connection, inv_no: str, dtype: str, party: str, tax: str, pay: str, specs: List[Tuple[int, float]], is_sale: bool) -> None:
        d, t, ts = self._now_parts()
        sub_t, vat_t, grand_t, lines = 0.0, 0.0, 0.0, []
        for pid, q in specs:
            p = conn.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
            up = float(p["sale_price"] if is_sale else p["purchase_price"])
            s, v, tot = calc_vat_amounts(up, q, p["vat_rate"])
            sub_t += s; vat_t += v; grand_t += tot
            lines.append((pid, p["sku"], p["barcode"], p["name"], p["unit"], q, up, p["vat_rate"], v, tot))
        inv_id = conn.execute(
            """INSERT OR IGNORE INTO invoices (invoice_no, doc_type, party_name, party_tax_no, payment_method, warehouse_name,
               subtotal_excl_vat, vat_total, grand_total, username, invoice_date, invoice_time, created_at)
               VALUES (?, ?, ?, ?, ?, 'Ana Depo', ?, ?, ?, 'admin', ?, ?, ?)""",
            (inv_no, dtype, party, tax, pay, round(sub_t, 2), round(vat_t, 2), round(grand_t, 2), d, t, ts),
        ).lastrowid
        if inv_id:
            conn.executemany(
                """INSERT INTO invoice_items (invoice_id, product_id, sku, barcode, product_name, unit, quantity,
                   unit_price_excl_vat, vat_rate, vat_amount, line_total) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [(inv_id, *ln) for ln in lines],
            )

    @staticmethod
    def _get_default_wh(conn: sqlite3.Connection) -> Optional[sqlite3.Row]:
        return conn.execute("SELECT * FROM warehouses ORDER BY is_default DESC, id ASC LIMIT 1").fetchone()

    @staticmethod
    def _sync_product_quantity(conn: sqlite3.Connection, product_id: int) -> float:
        total = round(float(conn.execute("SELECT COALESCE(SUM(quantity), 0) FROM warehouse_stocks WHERE product_id = ?", (product_id,)).fetchone()[0]), 3)
        conn.execute("UPDATE products SET quantity = ?, updated_at = ? WHERE id = ?", (total, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), product_id))
        return total

    # ------------------------------------------------------------------
    # Ayarlar, Tema ve Yedekleme
    # ------------------------------------------------------------------
    def get_setting(self, key: str, default: str = "") -> str:
        with self._connect() as conn:
            r = conn.execute("SELECT value FROM app_meta WHERE key = ?", (key,)).fetchone()
            return r["value"] if r else default

    def set_setting(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute("INSERT OR REPLACE INTO app_meta (key, value) VALUES (?, ?)", (key, str(value)))

    def set_live_fx_cache(self, usd_rate: float, eur_rate: float) -> None:
        self._live_fx_rates = {"TL": 1.0, "USD": round(max(0.01, float(usd_rate)), 4), "EUR": round(max(0.01, float(eur_rate)), 4)}

    def get_fx_rates(self) -> Dict[str, float]:
        if self._live_fx_rates is not None:
            return dict(self._live_fx_rates)
        try:
            usd = max(0.01, float(self.get_setting("usd_rate", "51.20")))
        except ValueError:
            usd = 51.20
        try:
            eur = max(0.01, float(self.get_setting("eur_rate", "55.25")))
        except ValueError:
            eur = 55.25
        return {"TL": 1.0, "USD": round(usd, 4), "EUR": round(eur, 4)}

    def to_tl(self, amount: float, currency: str = "TL", rates: Optional[Dict[str, float]] = None) -> float:
        r = rates or self.get_fx_rates()
        return round(float(amount) * r.get(currency or "TL", 1.0), 2)

    def get_theme(self) -> str:
        t = self.get_setting("theme", "dark").lower()
        return t if t in ("dark", "light") else "dark"

    def set_theme(self, mode: str) -> None:
        self.set_setting("theme", mode.lower())

    def get_company_name(self) -> str:
        return self.get_setting("company_name", DEFAULT_COMPANY_NAME) or DEFAULT_COMPANY_NAME

    def get_default_critical_level(self) -> int:
        try:
            return max(0, int(self.get_setting("default_critical_level", str(DEFAULT_CRITICAL_LEVEL))))
        except ValueError:
            return DEFAULT_CRITICAL_LEVEL

    def update_general_settings(self, company_name: str, default_critical: int, actor_user: str, actor_role: str) -> None:
        self._require_admin(actor_role, "Genel ayarları değiştirme")
        comp = company_name.strip()
        if not comp:
            raise ValueError("İşletme adı boş bırakılamaz.")
        if default_critical < 0:
            raise ValueError("Varsayılan kritik stok sınırı negatif olamaz.")
        with self._connect() as conn:
            conn.execute("INSERT OR REPLACE INTO app_meta (key, value) VALUES ('company_name', ?)", (comp,))
            conn.execute("INSERT OR REPLACE INTO app_meta (key, value) VALUES ('default_critical_level', ?)", (str(default_critical),))
            self._log_audit_conn(conn, actor_user, actor_role, "Ayar Güncelleme", "Genel Ayarlar", f"İşletme: {comp}, Kritik: {default_critical}")

    def backup_database(self, target_dir: str, actor_user: str, actor_role: str) -> str:
        self._require_admin(actor_role, "Veritabanı yedekleme")
        if not os.path.isdir(target_dir):
            raise ValueError("Geçerli bir yedekleme klasörü seçiniz.")
        path = os.path.join(target_dir, f"yek_stok_yedek_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db")
        src, dst = sqlite3.connect(self.db_path), sqlite3.connect(path)
        try:
            src.backup(dst)
        finally:
            dst.close(); src.close()
        self.log_audit(actor_user, actor_role, "Veritabanı Yedekleme", os.path.basename(path), f"Konum: {path}")
        return path

    def restore_database(self, backup_file: str, actor_user: str, actor_role: str) -> None:
        self._require_admin(actor_role, "Veritabanı geri yükleme")
        if not os.path.isfile(backup_file):
            raise ValueError("Seçilen yedek dosyası bulunamadı.")
        chk = sqlite3.connect(backup_file)
        try:
            tables = {r[0] for r in chk.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if not {"users", "products", "stock_movements"}.issubset(tables):
                raise ValueError("Seçilen dosya geçerli bir YEK Stok Takip veritabanı yedeği değil.")
        finally:
            chk.close()
        src, dst = sqlite3.connect(backup_file, timeout=15.0), sqlite3.connect(self.db_path, timeout=15.0)
        try:
            src.backup(dst)
            try:
                dst.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            except sqlite3.OperationalError:
                pass
        finally:
            dst.close(); src.close()
        self._initialize_database()
        self.log_audit(actor_user, actor_role, "Veritabanı Geri Yükleme", os.path.basename(backup_file), "Yedekten geri yüklendi.")

    # ------------------------------------------------------------------
    # Kimlik Doğrulama, Kullanıcılar ve Denetim Kayıtları
    # ------------------------------------------------------------------
    def authenticate(self, username: str, password: str) -> Tuple[Optional[Dict[str, Any]], str]:
        uname = username.strip()
        if not uname or not password:
            return None, "Kullanıcı adı ve şifre boş bırakılamaz."
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (uname,)).fetchone()
            if not row or not verify_password(password, row["password_hash"]):
                return None, "Kullanıcı adı veya şifre hatalı."
            if int(row["is_active"]) != 1:
                return None, "Bu kullanıcı hesabı pasif durumdadır."
            _, _, now_str = self._now_parts()
            conn.execute("UPDATE users SET last_login = ? WHERE id = ?", (now_str, row["id"]))
            if len(row["password_hash"].split("$")) != 4 or not row["password_hash"].startswith("pbkdf2_sha256$"):
                conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(password), row["id"]))
            user = dict(row); user["last_login"] = now_str
            self._log_audit_conn(conn, user["username"], user["role"], "Giriş Yapıldı", user["username"], f"{user['full_name']} oturum açtı.")
            return user, ""

    def authenticate_demo_role(self, demo_role: str) -> Tuple[Optional[Dict[str, Any]], str]:
        """Vitrin modu için şifreyi istemciye açmadan sunucu taraflı güvenli demo hesabı oturumu başlatır."""
        role_key = str(demo_role or "").strip().lower()
        if role_key in ("admin", "yönetici", "yonetici"):
            target_user, target_role = DEFAULT_ADMIN_USER, ROLE_ADMIN
        elif role_key in ("staff", "personel"):
            target_user, target_role = DEFAULT_STAFF_USER, ROLE_STAFF
        else:
            return None, "Geçersiz demo rolü seçildi."
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?) AND is_active = 1", (target_user,)).fetchone()
            if not row:
                row = conn.execute("SELECT * FROM users WHERE role = ? AND is_active = 1 ORDER BY id ASC LIMIT 1", (target_role,)).fetchone()
            if not row:
                return None, f"Aktif demo hesabı ({target_role}) bulunamadı."
            _, _, now_str = self._now_parts()
            conn.execute("UPDATE users SET last_login = ? WHERE id = ?", (now_str, row["id"]))
            user = dict(row); user["last_login"] = now_str
            self._log_audit_conn(conn, user["username"], user["role"], "Demo Girişi", user["username"], f"Vitrin modu tek tıkla {target_role} demosu açıldı.")
            return user, ""

    def get_users(self, actor_role: str) -> List[Dict[str, Any]]:
        self._require_admin(actor_role, "Kullanıcı listesi")
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(
                """SELECT id, username, full_name, role, is_active, created_at, last_login,
                   account_type, tc_no, email, phone, company_name, company_address, company_description
                   FROM users ORDER BY id ASC"""
            ).fetchall()]

    def register_user(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Yeni bireysel/kurumsal üye kaydı oluşturur (tüm kimlik/VKN ve şirket alanları zorunludur; rol daima Personel atanır)."""
        import re as _re

        uname = str(data.get("username", "")).strip()
        pwd = str(data.get("password", ""))
        pwd2 = str(data.get("password_confirm", pwd))
        fname = str(data.get("full_name", "")).strip()
        acct_raw = str(data.get("account_type", "")).strip()
        tc_raw = str(data.get("tc_no", "")).strip()
        email = str(data.get("email", "")).strip().lower()
        phone = str(data.get("phone", "")).strip()
        comp_name = str(data.get("company_name", "")).strip()
        comp_addr = str(data.get("company_address", "")).strip()
        comp_desc = str(data.get("company_description", "")).strip()

        if len(fname) < 3:
            raise ValueError("Yetkili Ad Soyad zorunludur (en az 3 karakter).")
        tax_or_tc, acct_type = validate_tckn_or_vkn(tc_raw, acct_raw)
        if not email or not _re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            raise ValueError("Geçerli bir e-posta adresi giriniz (zorunlu).")
        phone_digits = "".join(ch for ch in phone if ch.isdigit())
        if len(phone_digits) < 10:
            raise ValueError("Geçerli bir telefon numarası giriniz (en az 10 rakam, zorunlu).")
        if len(uname) < 3 or " " in uname:
            raise ValueError("Kullanıcı adı en az 3 karakter olmalı ve boşluk içermemelidir.")
        if len(pwd) < 6:
            raise ValueError("Şifre güvenliği için en az 6 karakter giriniz.")
        if pwd != pwd2:
            raise ValueError("Girilen şifreler birbiriyle eşleşmiyor.")
        if len(comp_name) < 2:
            raise ValueError("Şirket / İşletme adı zorunludur (en az 2 karakter).")
        if len(comp_addr) < 5:
            raise ValueError("Şirket adresi zorunludur (en az 5 karakter).")
        if len(comp_desc) < 5:
            raise ValueError("Şirket tarifi / faaliyet alanı zorunludur (en az 5 karakter).")

        _, _, now_str = self._now_parts()
        with self._connect() as conn:
            if conn.execute("SELECT 1 FROM users WHERE LOWER(username) = LOWER(?)", (uname,)).fetchone():
                raise ValueError(f"'{uname}' kullanıcı adı zaten kayıtlı.")
            if conn.execute("SELECT 1 FROM users WHERE LOWER(email) = LOWER(?)", (email,)).fetchone():
                raise ValueError(f"'{email}' e-posta adresi ile zaten kayıt mevcut.")
            if conn.execute("SELECT 1 FROM users WHERE tc_no = ?", (tax_or_tc,)).fetchone():
                raise ValueError("Bu TCKN / VKN numarası ile daha önce kayıt yapılmış.")

            uid = conn.execute(
                """INSERT INTO users (username, password_hash, full_name, role, is_active, created_at, last_login,
                   account_type, tc_no, email, phone, company_name, company_address, company_description)
                   VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (uname, hash_password(pwd), fname, ROLE_STAFF, now_str, now_str, acct_type, tax_or_tc, email, phone, comp_name, comp_addr, comp_desc),
            ).lastrowid
            id_kind = "VKN" if len(tax_or_tc) == 10 else "TCKN"
            self._log_audit_conn(
                conn, uname, ROLE_STAFF, "Yeni Kayıt", comp_name,
                f"Tür: {acct_type} | Yetkili: {fname} | {id_kind}: {tax_or_tc[:3]}*****{tax_or_tc[-2:]} | E-posta: {email}",
            )
            row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            return dict(row)

    def add_user(self, username: str, password: str, full_name: str, role: str, actor_user: str, actor_role: str) -> int:
        self._require_admin(actor_role, "Kullanıcı ekleme")
        uname, fname = username.strip(), full_name.strip()
        if len(uname) < 3 or len(password) < 4 or not fname or role not in ROLES:
            raise ValueError("Kullanıcı adı en az 3, şifre en az 4 karakter olmalı ve Ad Soyad/Rol geçerli olmalıdır.")
        _, _, now_str = self._now_parts()
        with self._connect() as conn:
            if conn.execute("SELECT 1 FROM users WHERE LOWER(username) = LOWER(?)", (uname,)).fetchone():
                raise ValueError(f"'{uname}' kullanıcı adı zaten kayıtlı.")
            uid = conn.execute(
                "INSERT INTO users (username, password_hash, full_name, role, is_active, created_at, last_login) VALUES (?, ?, ?, ?, 1, ?, '-')",
                (uname, hash_password(password), fname, role, now_str),
            ).lastrowid
            self._log_audit_conn(conn, actor_user, actor_role, "Kullanıcı Yönetimi", uname, f"Yeni kullanıcı ({role})")
            return uid

    def update_user(self, user_id: int, full_name: str, role: str, new_password: str, is_active: bool, actor_id: int, actor_user: str, actor_role: str) -> None:
        self._require_admin(actor_role, "Kullanıcı güncelleme")
        fname = full_name.strip()
        if not fname or role not in ROLES or (new_password and len(new_password) < 4):
            raise ValueError("Ad Soyad, rol veya yeni şifre (en az 4 karakter) geçersiz.")
        with self._connect() as conn:
            target = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if not target:
                raise ValueError("Kullanıcı bulunamadı.")
            if user_id == actor_id and not is_active:
                raise ValueError("Kendi açık hesabınızı pasif yapamazsınız.")
            if target["role"] == ROLE_ADMIN and (role != ROLE_ADMIN or not is_active):
                if conn.execute("SELECT COUNT(*) FROM users WHERE role = ? AND is_active = 1 AND id != ?", (ROLE_ADMIN, user_id)).fetchone()[0] == 0:
                    raise ValueError("Sistemdeki son aktif yönetici pasif yapılamaz veya rolü düşürülemez.")
            if new_password:
                conn.execute("UPDATE users SET full_name=?, role=?, is_active=?, password_hash=? WHERE id=?", (fname, role, int(is_active), hash_password(new_password), user_id))
            else:
                conn.execute("UPDATE users SET full_name=?, role=?, is_active=? WHERE id=?", (fname, role, int(is_active), user_id))
            self._log_audit_conn(conn, actor_user, actor_role, "Kullanıcı Yönetimi", target["username"], f"Rol: {role}, Durum: {'Aktif' if is_active else 'Pasif'}")

    def delete_user(self, user_id: int, actor_id: int, actor_user: str, actor_role: str) -> None:
        self._require_admin(actor_role, "Kullanıcı silme")
        if user_id == actor_id:
            raise ValueError("Kendi açık yönetici hesabınızı silemezsiniz.")
        with self._connect() as conn:
            target = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if not target:
                raise ValueError("Kullanıcı bulunamadı.")
            if target["role"] == ROLE_ADMIN and conn.execute("SELECT COUNT(*) FROM users WHERE role = ? AND is_active = 1 AND id != ?", (ROLE_ADMIN, user_id)).fetchone()[0] == 0:
                raise ValueError("Sistemdeki son aktif yönetici silinemez.")
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            self._log_audit_conn(conn, actor_user, actor_role, "Kullanıcı Yönetimi", target["username"], "Kullanıcı silindi.")

    def get_audit_logs(self, username: str = "Tümü", action_type: str = "Tümü", search: str = "", limit: int = 500) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = [dict(r) for r in conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]
        return self._filter_rows(rows, search, ("username", "action_type", "target", "details"), {"username": username, "action_type": action_type})

    # ------------------------------------------------------------------
    # Tedarikçiler ve Çoklu Depo / Transfer
    # ------------------------------------------------------------------
    def get_suppliers(self, search: str = "") -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = [dict(r) for r in conn.execute(
                "SELECT s.*, (SELECT COUNT(*) FROM products p WHERE p.supplier_id = s.id) AS product_count FROM suppliers s ORDER BY s.company_name COLLATE NOCASE ASC"
            ).fetchall()]
        return self._filter_rows(rows, search, ("company_name", "contact_person", "phone", "email", "notes"))

    def add_supplier(self, company_name: str, contact: str, phone: str, email: str, notes: str, actor_user: str, actor_role: str) -> int:
        comp = company_name.strip()
        if not comp:
            raise ValueError("Tedarikçi firma adı boş bırakılamaz.")
        _, _, now_str = self._now_parts()
        with self._connect() as conn:
            if conn.execute("SELECT 1 FROM suppliers WHERE LOWER(company_name) = LOWER(?)", (comp,)).fetchone():
                raise ValueError(f"'{comp}' tedarikçisi zaten kayıtlı.")
            sid = conn.execute(
                "INSERT INTO suppliers (company_name, contact_person, phone, email, notes, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (comp, contact.strip(), phone.strip(), email.strip(), notes.strip(), now_str, now_str),
            ).lastrowid
            self._log_audit_conn(conn, actor_user, actor_role, "Tedarikçi Yönetimi", comp, "Yeni tedarikçi eklendi.")
            return sid

    def update_supplier(self, supplier_id: int, company_name: str, contact: str, phone: str, email: str, notes: str, actor_user: str, actor_role: str) -> None:
        comp = company_name.strip()
        if not comp:
            raise ValueError("Tedarikçi firma adı boş bırakılamaz.")
        _, _, now_str = self._now_parts()
        with self._connect() as conn:
            if conn.execute("SELECT 1 FROM suppliers WHERE LOWER(company_name) = LOWER(?) AND id != ?", (comp, supplier_id)).fetchone():
                raise ValueError(f"'{comp}' adlı başka bir tedarikçi var.")
            conn.execute("UPDATE suppliers SET company_name=?, contact_person=?, phone=?, email=?, notes=?, updated_at=? WHERE id=?",
                         (comp, contact.strip(), phone.strip(), email.strip(), notes.strip(), now_str, supplier_id))
            conn.execute("UPDATE products SET supplier = ? WHERE supplier_id = ?", (comp, supplier_id))
            self._log_audit_conn(conn, actor_user, actor_role, "Tedarikçi Yönetimi", comp, "Tedarikçi güncellendi.")

    def delete_supplier(self, supplier_id: int, actor_user: str, actor_role: str) -> None:
        self._require_admin(actor_role, "Tedarikçi silme")
        with self._connect() as conn:
            old = conn.execute("SELECT company_name FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
            if not old:
                raise ValueError("Tedarikçi bulunamadı.")
            conn.execute("DELETE FROM suppliers WHERE id = ?", (supplier_id,))
            self._log_audit_conn(conn, actor_user, actor_role, "Tedarikçi Yönetimi", old["company_name"], "Tedarikçi silindi.")

    def get_warehouses(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(
                """SELECT w.*, COALESCE((SELECT COUNT(*) FROM warehouse_stocks ws WHERE ws.warehouse_id=w.id AND ws.quantity>0),0) AS product_count,
                          COALESCE((SELECT SUM(ws.quantity) FROM warehouse_stocks ws WHERE ws.warehouse_id=w.id),0) AS total_qty
                   FROM warehouses w ORDER BY w.is_default DESC, w.id ASC"""
            ).fetchall()]

    def add_warehouse(self, name: str, code: str, address: str, actor_user: str, actor_role: str) -> int:
        wname = name.strip()
        if not wname:
            raise ValueError("Depo adı boş bırakılamaz.")
        _, _, now_str = self._now_parts()
        with self._connect() as conn:
            if conn.execute("SELECT 1 FROM warehouses WHERE LOWER(name) = LOWER(?)", (wname,)).fetchone():
                raise ValueError(f"'{wname}' deposu zaten mevcut.")
            wid = conn.execute("INSERT INTO warehouses (name, code, address, is_default, created_at) VALUES (?, ?, ?, 0, ?)",
                               (wname, code.strip() or f"DEP-{datetime.now().strftime('%H%M')}", address.strip(), now_str)).lastrowid
            self._log_audit_conn(conn, actor_user, actor_role, "Depo Yönetimi", wname, "Yeni depo eklendi.")
            return wid

    def update_warehouse(self, warehouse_id: int, name: str, code: str, address: str, actor_user: str, actor_role: str) -> None:
        wname = name.strip()
        if not wname:
            raise ValueError("Depo adı boş bırakılamaz.")
        with self._connect() as conn:
            if conn.execute("SELECT 1 FROM warehouses WHERE LOWER(name) = LOWER(?) AND id != ?", (wname, warehouse_id)).fetchone():
                raise ValueError(f"'{wname}' adlı başka bir depo mevcut.")
            conn.execute("UPDATE warehouses SET name=?, code=?, address=? WHERE id=?", (wname, code.strip(), address.strip(), warehouse_id))
            self._log_audit_conn(conn, actor_user, actor_role, "Depo Yönetimi", wname, "Depo güncellendi.")

    def delete_warehouse(self, warehouse_id: int, actor_user: str, actor_role: str) -> None:
        self._require_admin(actor_role, "Depo silme")
        with self._connect() as conn:
            if conn.execute("SELECT COUNT(*) FROM warehouses").fetchone()[0] <= 1:
                raise ValueError("Sistemdeki son depo silinemez.")
            wh = conn.execute("SELECT * FROM warehouses WHERE id = ?", (warehouse_id,)).fetchone()
            if not wh:
                raise ValueError("Depo bulunamadı.")
            if float(conn.execute("SELECT COALESCE(SUM(quantity), 0) FROM warehouse_stocks WHERE warehouse_id = ?", (warehouse_id,)).fetchone()[0]) > 0:
                raise ValueError("İçinde stok bulunan depo silinemez. Önce stokları transfer ediniz.")
            conn.execute("DELETE FROM warehouses WHERE id = ?", (warehouse_id,))
            if wh["is_default"]:
                first = conn.execute("SELECT id FROM warehouses ORDER BY id ASC LIMIT 1").fetchone()
                if first:
                    conn.execute("UPDATE warehouses SET is_default = 1 WHERE id = ?", (first["id"],))
            self._log_audit_conn(conn, actor_user, actor_role, "Depo Yönetimi", wh["name"], "Depo silindi.")

    def get_warehouse_stocks(self, warehouse_id: Optional[int] = None, search: str = "") -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = [dict(r) for r in conn.execute(
                """SELECT ws.id, ws.product_id, ws.warehouse_id, ws.shelf_location, ws.quantity,
                          w.name AS warehouse_name, w.code AS warehouse_code,
                          p.sku, p.barcode, p.name AS product_name, p.brand, p.variant, p.unit, p.critical_level
                   FROM warehouse_stocks ws JOIN warehouses w ON w.id=ws.warehouse_id JOIN products p ON p.id=ws.product_id
                   ORDER BY w.is_default DESC, w.name ASC, ws.shelf_location ASC, p.name ASC"""
            ).fetchall()]
        if warehouse_id:
            rows = [r for r in rows if r["warehouse_id"] == warehouse_id]
        return self._filter_rows(rows, search, ("sku", "barcode", "product_name", "warehouse_name", "shelf_location", "brand"))

    def update_shelf_location(self, product_id: int, warehouse_id: int, shelf: str, actor_user: str, actor_role: str) -> None:
        sh = shelf.strip().upper() or "A-01"
        with self._connect() as conn:
            row = conn.execute("SELECT id FROM warehouse_stocks WHERE product_id=? AND warehouse_id=?", (product_id, warehouse_id)).fetchone()
            if row:
                conn.execute("UPDATE warehouse_stocks SET shelf_location=? WHERE id=?", (sh, row["id"]))
            else:
                conn.execute("INSERT INTO warehouse_stocks (product_id, warehouse_id, shelf_location, quantity) VALUES (?, ?, ?, 0)", (product_id, warehouse_id, sh))
            p = conn.execute("SELECT name FROM products WHERE id=?", (product_id,)).fetchone()
            w = conn.execute("SELECT name FROM warehouses WHERE id=?", (warehouse_id,)).fetchone()
            self._log_audit_conn(conn, actor_user, actor_role, "Depo Yönetimi", p["name"] if p else str(product_id), f"{w['name'] if w else warehouse_id} raf -> {sh}")

    def transfer_stock(self, product_id: int, from_wh_id: int, to_wh_id: int, amount: float, target_shelf: str, note: str, actor_user: str, actor_role: str) -> None:
        if from_wh_id == to_wh_id or amount <= 0:
            raise ValueError("Kaynak ve hedef depo farklı, miktar ise sıfırdan büyük olmalıdır.")
        with self._connect() as conn:
            prod = conn.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
            fwh = conn.execute("SELECT * FROM warehouses WHERE id=?", (from_wh_id,)).fetchone()
            twh = conn.execute("SELECT * FROM warehouses WHERE id=?", (to_wh_id,)).fetchone()
            if not prod or not fwh or not twh:
                raise ValueError("Ürün veya depo bulunamadı.")
            src = conn.execute("SELECT * FROM warehouse_stocks WHERE product_id=? AND warehouse_id=?", (product_id, from_wh_id)).fetchone()
            src_q = float(src["quantity"]) if src else 0.0
            if amount > src_q + 1e-9:
                raise ValueError(f"'{fwh['name']}' deposunda yeterli stok yok. Mevcut: {format_qty_with_unit(src_q, prod['unit'])}")
            conn.execute("UPDATE warehouse_stocks SET quantity=? WHERE id=?", (round(max(0.0, src_q - amount), 3), src["id"]))
            dst = conn.execute("SELECT * FROM warehouse_stocks WHERE product_id=? AND warehouse_id=?", (product_id, to_wh_id)).fetchone()
            sh = target_shelf.strip().upper() or (dst["shelf_location"] if dst else "A-01")
            if dst:
                conn.execute("UPDATE warehouse_stocks SET quantity=?, shelf_location=? WHERE id=?", (round(float(dst["quantity"]) + amount, 3), sh, dst["id"]))
            else:
                conn.execute("INSERT INTO warehouse_stocks (product_id, warehouse_id, shelf_location, quantity) VALUES (?, ?, ?, ?)", (product_id, to_wh_id, sh, round(amount, 3)))
            tot = self._sync_product_quantity(conn, product_id)
            full_note = f"{fwh['name']} -> {twh['name']} (Raf: {sh})" + (f" | {note.strip()}" if note.strip() else "")
            self._insert_movement_row(conn, prod, MOV_TRANSFER, "TRANSFER", amount, tot, tot, from_wh_id, fwh["name"], full_note, actor_user, target_wh=twh["name"])
            self._log_audit_conn(conn, actor_user, actor_role, "Depo Transferi", prod["name"], f"{format_qty_with_unit(amount, prod['unit'])} | {full_note}")

    # ------------------------------------------------------------------
    # Ürün Yönetimi (Kurumsal Kart + Kilitli Stok)
    # ------------------------------------------------------------------
    def get_categories(self) -> List[str]:
        with self._connect() as conn:
            return [r[0] for r in conn.execute("SELECT DISTINCT category FROM products WHERE TRIM(category) != '' ORDER BY category ASC").fetchall()]

    def get_products(self, search: str = "", category: str = "Tümü", supplier: str = "Tümü", critical_only: bool = False, warehouse_id: Optional[int] = None) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            if warehouse_id:
                rows = [dict(r) for r in conn.execute(
                    """SELECT p.*, COALESCE(ws.quantity, 0) AS warehouse_qty, COALESCE(ws.shelf_location, '-') AS shelf_location
                       FROM products p LEFT JOIN warehouse_stocks ws ON ws.product_id=p.id AND ws.warehouse_id=? ORDER BY p.name COLLATE NOCASE ASC""",
                    (warehouse_id,),
                ).fetchall()]
            else:
                rows = [dict(r) for r in conn.execute("SELECT * FROM products ORDER BY name COLLATE NOCASE ASC").fetchall()]
        rows = self._filter_rows(rows, search, ("barcode", "sku", "name", "brand", "variant", "category", "supplier", "lot_number", "serial_number"),
                                 {"category": category, "supplier": supplier})
        return [r for r in rows if not critical_only or is_critical_stock(r["quantity"], r["critical_level"])]

    def get_product_by_id(self, product_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            r = conn.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
            return dict(r) if r else None

    def get_product_by_code(self, code: str) -> Optional[Dict[str, Any]]:
        raw = str(code or "").strip()
        if not raw:
            return None
        cands = [raw]
        if "BARKOD:" in raw or "SKU:" in raw:
            for part in raw.split("|"):
                if part.startswith("BARKOD:"):
                    cands.insert(0, part.split(":", 1)[1].strip())
                elif part.startswith("SKU:"):
                    cands.append(part.split(":", 1)[1].strip())
        with self._connect() as conn:
            for c in cands:
                r = conn.execute("SELECT * FROM products WHERE LOWER(barcode)=LOWER(?) OR LOWER(sku)=LOWER(?) LIMIT 1", (c, c)).fetchone()
                if r:
                    return dict(r)
        return None

    @staticmethod
    def _resolve_supplier(conn: sqlite3.Connection, supplier_id: Optional[int], supplier_name: str) -> Tuple[Optional[int], str]:
        if supplier_id:
            r = conn.execute("SELECT id, company_name FROM suppliers WHERE id=?", (supplier_id,)).fetchone()
            if r:
                return r["id"], r["company_name"]
        s = str(supplier_name or "").strip()
        if s and s != "Seçiniz":
            r = conn.execute("SELECT id, company_name FROM suppliers WHERE LOWER(company_name)=LOWER(?)", (s,)).fetchone()
            if r:
                return r["id"], r["company_name"]
        return None, s

    def add_product(self, data: Dict[str, Any], actor_user: str, actor_role: str) -> int:
        bc, sku, nm, cat = str(data.get("barcode", "")).strip(), str(data.get("sku", "")).strip().upper(), str(data.get("name", "")).strip(), str(data.get("category", "")).strip()
        unit = str(data.get("unit", "Adet")).strip() or "Adet"
        qty, cf = float(data.get("quantity", 0)), float(data.get("conversion_factor", 1) or 1)
        if not bc or not nm or not cat or unit not in UNITS or qty < 0 or cf <= 0:
            raise ValueError("Barkod, Ürün Adı, Kategori zorunludur; birim, stok ve dönüşüm katsayısı geçerli olmalıdır.")
        _, _, now_str = self._now_parts()
        with self._connect() as conn:
            if conn.execute("SELECT 1 FROM products WHERE LOWER(barcode)=LOWER(?)", (bc,)).fetchone():
                raise ValueError(f"'{bc}' barkodu zaten kayıtlı.")
            if not sku:
                sku = f"SKU-{(conn.execute('SELECT COALESCE(MAX(id),0) FROM products').fetchone()[0] or 0) + 1:04d}"
            if conn.execute("SELECT 1 FROM products WHERE LOWER(sku)=LOWER(?)", (sku,)).fetchone():
                raise ValueError(f"'{sku}' SKU kodu zaten kayıtlı.")
            sup_id, sup_nm = self._resolve_supplier(conn, data.get("supplier_id"), data.get("supplier", ""))
            wh = conn.execute("SELECT * FROM warehouses WHERE id=?", (data.get("warehouse_id"),)).fetchone() if data.get("warehouse_id") else self._get_default_wh(conn)
            sh = str(data.get("shelf_location", "")).strip().upper() or "A-01"
            pid = conn.execute(
                """INSERT INTO products (barcode, sku, name, brand, variant, category, supplier, supplier_id,
                   unit, conversion_unit, conversion_factor, vat_rate, purchase_price, sale_price, quantity,
                   critical_level, target_level, lot_number, serial_number, expiry_date, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (bc, sku, nm, str(data.get("brand", "")).strip(), str(data.get("variant", "")).strip(), cat, sup_nm, sup_id,
                 unit, str(data.get("conversion_unit", "")).strip(), cf, float(data.get("vat_rate", 20)),
                 float(data.get("purchase_price", 0)), float(data.get("sale_price", 0)), qty,
                 float(data.get("critical_level", self.get_default_critical_level())), float(data.get("target_level", 25)),
                 str(data.get("lot_number", "")).strip(), str(data.get("serial_number", "")).strip(),
                 str(data.get("expiry_date", "")).strip(), now_str, now_str),
            ).lastrowid
            if wh:
                conn.execute("INSERT INTO warehouse_stocks (product_id, warehouse_id, shelf_location, quantity) VALUES (?, ?, ?, ?)", (pid, wh["id"], sh, qty))
            if qty > 0:
                prod = conn.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
                self._insert_movement_row(conn, prod, MOV_PURCHASE, "IN", qty, 0, qty, wh["id"] if wh else None, wh["name"] if wh else "Ana Depo", "Açılış stoğu", actor_user)
            self._log_audit_conn(conn, actor_user, actor_role, "Ürün Ekleme", nm, f"SKU: {sku}, İlk Stok: {format_qty_with_unit(qty, unit)}")
            return pid

    def update_product(self, product_id: int, data: Dict[str, Any], actor_user: str, actor_role: str) -> None:
        """Ürün kartını günceller; mevcut stok adedini veri tutarlılığı için ASLA değiştirmez."""
        bc, sku, nm, cat = str(data.get("barcode", "")).strip(), str(data.get("sku", "")).strip().upper(), str(data.get("name", "")).strip(), str(data.get("category", "")).strip()
        cf = float(data.get("conversion_factor", 1) or 1)
        if not bc or not sku or not nm or not cat or cf <= 0:
            raise ValueError("Barkod, SKU, Ürün Adı, Kategori zorunlu ve dönüşüm katsayısı pozitif olmalıdır.")
        _, _, now_str = self._now_parts()
        with self._connect() as conn:
            if not conn.execute("SELECT 1 FROM products WHERE id=?", (product_id,)).fetchone():
                raise ValueError("Ürün bulunamadı.")
            if conn.execute("SELECT 1 FROM products WHERE LOWER(barcode)=LOWER(?) AND id!=?", (bc, product_id)).fetchone():
                raise ValueError(f"'{bc}' barkodu başka bir üründe kayıtlı.")
            if conn.execute("SELECT 1 FROM products WHERE LOWER(sku)=LOWER(?) AND id!=?", (sku, product_id)).fetchone():
                raise ValueError(f"'{sku}' SKU kodu başka bir üründe kayıtlı.")
            sup_id, sup_nm = self._resolve_supplier(conn, data.get("supplier_id"), data.get("supplier", ""))
            conn.execute(
                """UPDATE products SET barcode=?, sku=?, name=?, brand=?, variant=?, category=?, supplier=?, supplier_id=?,
                   unit=?, conversion_unit=?, conversion_factor=?, vat_rate=?, purchase_price=?, sale_price=?,
                   critical_level=?, target_level=?, lot_number=?, serial_number=?, expiry_date=?, updated_at=? WHERE id=?""",
                (bc, sku, nm, str(data.get("brand", "")).strip(), str(data.get("variant", "")).strip(), cat, sup_nm, sup_id,
                 str(data.get("unit", "Adet")).strip() or "Adet", str(data.get("conversion_unit", "")).strip(), cf,
                 float(data.get("vat_rate", 20)), float(data.get("purchase_price", 0)), float(data.get("sale_price", 0)),
                 float(data.get("critical_level", 10)), float(data.get("target_level", 25)),
                 str(data.get("lot_number", "")).strip(), str(data.get("serial_number", "")).strip(),
                 str(data.get("expiry_date", "")).strip(), now_str, product_id),
            )
            self._log_audit_conn(conn, actor_user, actor_role, "Ürün Güncelleme", nm, f"SKU: {sku} (stok kilitli)")

    def delete_product(self, product_id: int, actor_user: str, actor_role: str) -> None:
        self._require_admin(actor_role, "Ürün silme")
        with self._connect() as conn:
            p = conn.execute("SELECT name, sku FROM products WHERE id=?", (product_id,)).fetchone()
            if not p:
                raise ValueError("Ürün bulunamadı.")
            conn.execute("DELETE FROM products WHERE id=?", (product_id,))
            self._log_audit_conn(conn, actor_user, actor_role, "Ürün Silme", p["name"], f"SKU: {p['sku']}")

    # ------------------------------------------------------------------
    # Stok Hareketleri, Sipariş Önerisi ve Sayım Düzeltme
    # ------------------------------------------------------------------
    def _apply_movement_conn(
        self, conn: sqlite3.Connection, product_id: int, movement_type: str, amount: float, note: str,
        actor_user: str, warehouse_id: Optional[int] = None, direction_override: Optional[str] = None, use_conversion: bool = False,
    ) -> Tuple[int, float]:
        if amount <= 0:
            raise ValueError("İşlem miktarı sıfırdan büyük olmalıdır.")
        prod = conn.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
        wh = conn.execute("SELECT * FROM warehouses WHERE id=?", (warehouse_id,)).fetchone() if warehouse_id else self._get_default_wh(conn)
        if not prod or not wh:
            raise ValueError("Ürün veya depo bulunamadı.")
        actual, cnote = float(amount), ""
        if use_conversion and prod["conversion_unit"] and float(prod["conversion_factor"]) > 1:
            actual = round(actual * float(prod["conversion_factor"]), 3)
            cnote = f"[Dönüşüm: {format_qty_with_unit(amount, prod['conversion_unit'])} -> {format_qty_with_unit(actual, prod['unit'])}] "
        direction = direction_override or MOVEMENT_DIRECTION_MAP.get(movement_type, "IN")
        ws = conn.execute("SELECT * FROM warehouse_stocks WHERE product_id=? AND warehouse_id=?", (product_id, wh["id"])).fetchone()
        wh_q = float(ws["quantity"]) if ws else 0.0
        prev_tot = float(prod["quantity"])
        if direction == "OUT":
            if actual > wh_q + 1e-9:
                raise ValueError(f"'{prod['name']}' için '{wh['name']}' deposunda yeterli stok yok! Mevcut: {format_qty_with_unit(wh_q, prod['unit'])}")
            new_wh_q = round(max(0.0, wh_q - actual), 3)
        else:
            new_wh_q = round(wh_q + actual, 3)
        if ws:
            conn.execute("UPDATE warehouse_stocks SET quantity=? WHERE id=?", (new_wh_q, ws["id"]))
        else:
            conn.execute("INSERT INTO warehouse_stocks (product_id, warehouse_id, shelf_location, quantity) VALUES (?, ?, 'A-01', ?)", (product_id, wh["id"], new_wh_q))
        new_tot = self._sync_product_quantity(conn, product_id)
        mid = self._insert_movement_row(conn, prod, movement_type, direction, actual, prev_tot, new_tot, wh["id"], wh["name"], (cnote + note.strip()).strip(), actor_user)
        return mid, new_tot

    def record_stock_movement(
        self, product_id: int, movement_type: str, amount: float, note: str, actor_user: str, actor_role: str,
        warehouse_id: Optional[int] = None, direction_override: Optional[str] = None, use_conversion: bool = False,
    ) -> Tuple[int, float]:
        with self._connect() as conn:
            p = conn.execute("SELECT name, unit FROM products WHERE id=?", (product_id,)).fetchone()
            mid, ntot = self._apply_movement_conn(conn, product_id, movement_type, amount, note, actor_user, warehouse_id, direction_override, use_conversion)
            self._log_audit_conn(conn, actor_user, actor_role, "Stok Hareketi", p["name"] if p else str(product_id), f"{movement_type} ({amount}) -> Toplam: {ntot}")
            return mid, ntot

    def get_movements(self, search: str = "", movement_type: str = "Tümü", warehouse_name: str = "Tümü", limit: int = 500) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = [dict(r) for r in conn.execute("SELECT * FROM stock_movements ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]
        return self._filter_rows(rows, search, ("barcode", "product_name", "movement_type", "note", "username", "warehouse_name"),
                                 {"movement_type": movement_type, "warehouse_name": warehouse_name})

    def get_order_suggestions(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = [dict(r) for r in conn.execute(
                """SELECT p.*, COALESCE(s.phone,'') AS supplier_phone, COALESCE(s.contact_person,'') AS supplier_contact
                   FROM products p LEFT JOIN suppliers s ON s.id=p.supplier_id
                   WHERE p.quantity<=p.critical_level OR p.quantity<p.target_level ORDER BY (p.quantity-p.critical_level) ASC, p.name ASC"""
            ).fetchall()]
        rates = self.get_fx_rates()
        out = []
        for r in rows:
            sug = round(max(0.0, max(float(r["target_level"]), float(r["critical_level"]) * 2.0, 1.0) - float(r["quantity"])), 3)
            if sug <= 0:
                continue
            unit_cost_tl = self.to_tl(r["purchase_price"], r.get("currency", "TL"), rates)
            sub, _, incl = calc_vat_amounts(unit_cost_tl, sug, r["vat_rate"])
            r.update({"suggested_qty": sug, "estimated_cost_excl": sub, "estimated_cost_incl": incl,
                      "urgency": "KRİTİK" if is_critical_stock(r["quantity"], r["critical_level"]) else "Hedef Altı"})
            out.append(r)
        return out

    def apply_stock_count_adjustments(self, counts: List[Tuple[int, float]], warehouse_id: int, note: str, actor_user: str, actor_role: str) -> int:
        adjusted = 0
        with self._connect() as conn:
            wh = conn.execute("SELECT * FROM warehouses WHERE id=?", (warehouse_id,)).fetchone()
            if not wh:
                raise ValueError("Sayım deposu bulunamadı.")
            for pid, real_q in counts:
                if real_q < 0:
                    raise ValueError("Sayım miktarı negatif olamaz.")
                ws = conn.execute("SELECT quantity FROM warehouse_stocks WHERE product_id=? AND warehouse_id=?", (pid, warehouse_id)).fetchone()
                sys_q = float(ws["quantity"]) if ws else 0.0
                diff = round(real_q - sys_q, 3)
                if abs(diff) < 1e-6:
                    continue
                self._apply_movement_conn(conn, pid, MOV_COUNT, abs(diff),
                                          f"Sayım ({wh['name']}): {sys_q} -> {real_q}" + (f" | {note.strip()}" if note.strip() else ""),
                                          actor_user, warehouse_id=warehouse_id, direction_override="IN" if diff > 0 else "OUT")
                adjusted += 1
            if adjusted:
                self._log_audit_conn(conn, actor_user, actor_role, "Stok Sayım Düzeltme", wh["name"], f"{adjusted} ürün düzeltildi.")
        return adjusted

    # ------------------------------------------------------------------
    # Hızlı Satış POS & Faturalar (e-Fatura / e-İrsaliye)
    # ------------------------------------------------------------------
    def _next_invoice_no(self, conn: sqlite3.Connection, doc_type: str) -> str:
        prefix, yr = ("EFAT" if doc_type == "Satış" else "ALIS"), datetime.now().strftime("%Y")
        cnt = conn.execute("SELECT COUNT(*) FROM invoices").fetchone()[0] + 1
        while conn.execute("SELECT 1 FROM invoices WHERE invoice_no=?", (f"{prefix}-{yr}-{cnt:04d}",)).fetchone():
            cnt += 1
        return f"{prefix}-{yr}-{cnt:04d}"

    def create_pos_sale(self, cart_items: List[Dict[str, Any]], warehouse_id: int, party_name: str, party_tax_no: str, payment_method: str, actor_user: str, actor_role: str) -> Tuple[int, str]:
        if not cart_items:
            raise ValueError("Satış sepeti boş.")
        d, t, ts = self._now_parts()
        with self._connect() as conn:
            wh = conn.execute("SELECT * FROM warehouses WHERE id=?", (warehouse_id,)).fetchone()
            if not wh:
                raise ValueError("Çıkış deposu bulunamadı.")
            resolved, sub_t, vat_t, grand_t = [], 0.0, 0.0, 0.0
            for item in cart_items:
                pid, q = int(item["product_id"]), float(item["quantity"])
                prod = conn.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
                if not prod or q <= 0:
                    raise ValueError("Geçersiz sepet satırı.")
                ws = conn.execute("SELECT quantity FROM warehouse_stocks WHERE product_id=? AND warehouse_id=?", (pid, warehouse_id)).fetchone()
                avail = float(ws["quantity"]) if ws else 0.0
                if q > avail + 1e-9:
                    raise ValueError(f"'{prod['name']}' için '{wh['name']}' deposunda yeterli stok yok (Mevcut: {format_qty_with_unit(avail, prod['unit'])}).")
                s, v, tot = calc_vat_amounts(prod["sale_price"], q, prod["vat_rate"])
                sub_t += s; vat_t += v; grand_t += tot
                resolved.append((prod, q, v, tot))
            inv_no = self._next_invoice_no(conn, "Satış")
            inv_id = conn.execute(
                """INSERT INTO invoices (invoice_no, doc_type, party_name, party_tax_no, payment_method, warehouse_name,
                   subtotal_excl_vat, vat_total, grand_total, username, invoice_date, invoice_time, created_at)
                   VALUES (?, 'Satış', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (inv_no, party_name.strip() or "Perakende Müşteri", party_tax_no.strip() or "11111111111", payment_method,
                 wh["name"], round(sub_t, 2), round(vat_t, 2), round(grand_t, 2), actor_user, d, t, ts),
            ).lastrowid
            for prod, q, v, tot in resolved:
                conn.execute(
                    """INSERT INTO invoice_items (invoice_id, product_id, sku, barcode, product_name, unit, quantity,
                       unit_price_excl_vat, vat_rate, vat_amount, line_total) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (inv_id, prod["id"], prod["sku"], prod["barcode"], prod["name"], prod["unit"], q, prod["sale_price"], prod["vat_rate"], v, tot),
                )
                self._apply_movement_conn(conn, prod["id"], MOV_SALE, q, f"POS Satış ({inv_no})", actor_user, warehouse_id=warehouse_id)
            self._log_audit_conn(conn, actor_user, actor_role, "POS Satış", inv_no, f"{len(resolved)} kalem, KDV Dahil: {round(grand_t, 2):.2f} ₺")
            return inv_id, inv_no

    def create_invoice_from_movement(self, movement_id: int, party_name: str, party_tax_no: str, actor_user: str, actor_role: str) -> Tuple[int, str]:
        d, t, ts = self._now_parts()
        with self._connect() as conn:
            mov = conn.execute("SELECT * FROM stock_movements WHERE id=?", (movement_id,)).fetchone()
            if not mov or mov["movement_type"] not in (MOV_SALE, MOV_PURCHASE):
                raise ValueError("e-Belge yalnızca 'Satış' veya 'Satın Alma' hareketlerinden oluşturulabilir.")
            dtype = "Satış" if mov["movement_type"] == MOV_SALE else "Satın Alma"
            prod = conn.execute("SELECT sku, supplier FROM products WHERE id=?", (mov["product_id"],)).fetchone()
            up = float(mov["unit_sale"] if dtype == "Satış" else mov["unit_cost"])
            s, v, tot = calc_vat_amounts(up, mov["quantity"], mov["vat_rate"])
            inv_no = self._next_invoice_no(conn, dtype)
            def_party = (prod["supplier"] if dtype == "Satın Alma" and prod and prod["supplier"] else "Perakende Müşteri")
            inv_id = conn.execute(
                """INSERT INTO invoices (invoice_no, doc_type, party_name, party_tax_no, payment_method, warehouse_name,
                   subtotal_excl_vat, vat_total, grand_total, username, invoice_date, invoice_time, created_at)
                   VALUES (?, ?, ?, ?, 'Havale / EFT', ?, ?, ?, ?, ?, ?, ?, ?)""",
                (inv_no, dtype, party_name.strip() or def_party, party_tax_no.strip() or "11111111111", mov["warehouse_name"], s, v, tot, actor_user, d, t, ts),
            ).lastrowid
            conn.execute(
                """INSERT INTO invoice_items (invoice_id, product_id, sku, barcode, product_name, unit, quantity,
                   unit_price_excl_vat, vat_rate, vat_amount, line_total) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (inv_id, mov["product_id"], prod["sku"] if prod else "-", mov["barcode"], mov["product_name"], mov["unit"], mov["quantity"], up, mov["vat_rate"], v, tot),
            )
            self._log_audit_conn(conn, actor_user, actor_role, "e-Belge Oluşturma", inv_no, f"{dtype} hareketinden oluşturuldu.")
            return inv_id, inv_no

    def get_invoices(self, doc_type: str = "Tümü", search: str = "") -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = [dict(r) for r in conn.execute("SELECT * FROM invoices ORDER BY id DESC").fetchall()]
        return self._filter_rows(rows, search, ("invoice_no", "party_name", "party_tax_no", "doc_type", "username"), {"doc_type": doc_type})

    def get_invoice_detail(self, invoice_id: int) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        with self._connect() as conn:
            inv = conn.execute("SELECT * FROM invoices WHERE id=?", (invoice_id,)).fetchone()
            if not inv:
                raise ValueError("Fatura bulunamadı.")
            items = [dict(r) for r in conn.execute("SELECT * FROM invoice_items WHERE invoice_id=? ORDER BY id ASC", (invoice_id,)).fetchall()]
            return dict(inv), items

    # ------------------------------------------------------------------
    # Üretim Reçetesi (BOM) ve Üretim Kaydı
    # ------------------------------------------------------------------
    def get_bom_recipes(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            recs = [dict(r) for r in conn.execute(
                "SELECT r.id, r.finished_product_id, r.notes, r.created_at, p.sku, p.name AS finished_name, p.unit AS finished_unit, p.quantity AS finished_qty "
                "FROM bom_recipes r JOIN products p ON p.id=r.finished_product_id ORDER BY p.name COLLATE NOCASE ASC"
            ).fetchall()]
            for rec in recs:
                items = [dict(i) for i in conn.execute(
                    "SELECT bi.id, bi.material_product_id, bi.quantity_per_unit, p.sku, p.name AS material_name, p.unit, p.quantity AS available_qty "
                    "FROM bom_items bi JOIN products p ON p.id=bi.material_product_id WHERE bi.recipe_id=? ORDER BY p.name ASC", (rec["id"],),
                ).fetchall()]
                rec["items"] = items
                rec["max_producible"] = int(min((i["available_qty"] // i["quantity_per_unit"]) for i in items)) if items else 0
            return recs

    def save_bom_recipe(self, finished_product_id: int, materials: List[Tuple[int, float]], notes: str, actor_user: str, actor_role: str) -> int:
        if not materials or any(mid == finished_product_id or q <= 0 for mid, q in materials):
            raise ValueError("Geçerli en az bir ham madde ekleyin (mamul kendi ham maddesi olamaz, miktar > 0 olmalıdır).")
        _, _, now_str = self._now_parts()
        with self._connect() as conn:
            fin = conn.execute("SELECT name FROM products WHERE id=?", (finished_product_id,)).fetchone()
            if not fin:
                raise ValueError("Mamul ürün bulunamadı.")
            ex = conn.execute("SELECT id FROM bom_recipes WHERE finished_product_id=?", (finished_product_id,)).fetchone()
            if ex:
                rec_id = ex["id"]
                conn.execute("UPDATE bom_recipes SET notes=? WHERE id=?", (notes.strip(), rec_id))
                conn.execute("DELETE FROM bom_items WHERE recipe_id=?", (rec_id,))
            else:
                rec_id = conn.execute("INSERT INTO bom_recipes (finished_product_id, notes, created_at) VALUES (?, ?, ?)", (finished_product_id, notes.strip(), now_str)).lastrowid
            merged: Dict[int, float] = {}
            for mid, q in materials:
                merged[mid] = round(merged.get(mid, 0.0) + float(q), 3)
            conn.executemany("INSERT INTO bom_items (recipe_id, material_product_id, quantity_per_unit) VALUES (?, ?, ?)", [(rec_id, m, q) for m, q in merged.items()])
            self._log_audit_conn(conn, actor_user, actor_role, "Üretim Reçetesi", fin["name"], f"{len(merged)} ham maddeli reçete kaydedildi.")
            return rec_id

    def delete_bom_recipe(self, recipe_id: int, actor_user: str, actor_role: str) -> None:
        self._require_admin(actor_role, "Üretim reçetesi silme")
        with self._connect() as conn:
            rec = conn.execute("SELECT p.name FROM bom_recipes r JOIN products p ON p.id=r.finished_product_id WHERE r.id=?", (recipe_id,)).fetchone()
            if not rec:
                raise ValueError("Reçete bulunamadı.")
            conn.execute("DELETE FROM bom_recipes WHERE id=?", (recipe_id,))
            self._log_audit_conn(conn, actor_user, actor_role, "Üretim Reçetesi", rec["name"], "Reçete silindi.")

    def execute_production(self, recipe_id: int, produce_qty: float, warehouse_id: int, note: str, actor_user: str, actor_role: str) -> int:
        if produce_qty <= 0:
            raise ValueError("Üretim miktarı sıfırdan büyük olmalıdır.")
        d, t, ts = self._now_parts()
        with self._connect() as conn:
            rec = conn.execute("SELECT r.*, p.name AS finished_name, p.unit AS finished_unit FROM bom_recipes r JOIN products p ON p.id=r.finished_product_id WHERE r.id=?", (recipe_id,)).fetchone()
            wh = conn.execute("SELECT * FROM warehouses WHERE id=?", (warehouse_id,)).fetchone()
            if not rec or not wh:
                raise ValueError("Reçete veya depo bulunamadı.")
            items = conn.execute("SELECT bi.material_product_id, bi.quantity_per_unit, p.name, p.unit FROM bom_items bi JOIN products p ON p.id=bi.material_product_id WHERE bi.recipe_id=?", (recipe_id,)).fetchall()
            shortages = []
            for it in items:
                need = round(float(it["quantity_per_unit"]) * produce_qty, 3)
                ws = conn.execute("SELECT quantity FROM warehouse_stocks WHERE product_id=? AND warehouse_id=?", (it["material_product_id"], warehouse_id)).fetchone()
                avail = float(ws["quantity"]) if ws else 0.0
                if need > avail + 1e-9:
                    shortages.append(f"- {it['name']}: Gereken {format_qty_with_unit(need, it['unit'])}, Mevcut {format_qty_with_unit(avail, it['unit'])}")
            if shortages:
                raise ValueError(f"'{wh['name']}' deposunda yetersiz ham madde:\n" + "\n".join(shortages))
            for it in items:
                self._apply_movement_conn(conn, it["material_product_id"], MOV_PROD_OUT, round(float(it["quantity_per_unit"]) * produce_qty, 3),
                                          f"Üretim: {rec['finished_name']} ({produce_qty})", actor_user, warehouse_id=warehouse_id)
            self._apply_movement_conn(conn, rec["finished_product_id"], MOV_PROD_IN, produce_qty,
                                      f"Reçete Üretimi" + (f" | {note.strip()}" if note.strip() else ""), actor_user, warehouse_id=warehouse_id)
            rid = conn.execute(
                "INSERT INTO production_runs (recipe_id, finished_product_id, finished_product_name, quantity_produced, warehouse_name, note, username, run_date, run_time, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (recipe_id, rec["finished_product_id"], rec["finished_name"], produce_qty, wh["name"], note.strip(), actor_user, d, t, ts),
            ).lastrowid
            self._log_audit_conn(conn, actor_user, actor_role, "Üretim Kaydı", rec["finished_name"], f"{format_qty_with_unit(produce_qty, rec['finished_unit'])} ({wh['name']})")
            return rid

    def get_production_runs(self, limit: int = 200) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            return [dict(r) for r in conn.execute("SELECT * FROM production_runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]

    # ------------------------------------------------------------------
    # Pazaryeri Eşitleme, SKT Uyarıları ve Gelişmiş Analitik
    # ------------------------------------------------------------------
    def get_marketplace_feed(self, platform: str) -> List[Dict[str, Any]]:
        rates = self.get_fx_rates()
        return [
            {"platform": platform, "sku": p["sku"], "barcode": p["barcode"], "title": p["name"], "brand": p["brand"] or "Genel",
             "variant": p["variant"] or "-", "category": p["category"], "stock": float(p["quantity"]),
             "price_incl_vat": round(self.to_tl(p["sale_price"], p.get("currency", "TL"), rates) * (1.0 + float(p["vat_rate"]) / 100.0), 2),
             "vat_rate": float(p["vat_rate"]), "status": "Satışta" if float(p["quantity"]) > 0 else "Tükendi"}
            for p in self.get_products()
        ]

    def apply_marketplace_sync(self, platform: str, incoming_rows: List[Dict[str, Any]], warehouse_id: int, update_prices: bool, actor_user: str, actor_role: str) -> Dict[str, Any]:
        matched = upd_s = upd_p = skipped = 0
        details: List[str] = []
        with self._connect() as conn:
            wh = conn.execute("SELECT * FROM warehouses WHERE id=?", (warehouse_id,)).fetchone() or self._get_default_wh(conn)
            for row in incoming_rows:
                prod = conn.execute(
                    "SELECT * FROM products WHERE (sku!='' AND LOWER(sku)=LOWER(?)) OR (barcode!='' AND LOWER(barcode)=LOWER(?)) LIMIT 1",
                    (str(row.get("sku", "")).strip(), str(row.get("barcode", "")).strip()),
                ).fetchone()
                if not prod:
                    skipped += 1
                    continue
                matched += 1
                if row.get("stock") is not None:
                    diff = round(max(0.0, float(row["stock"])) - float(prod["quantity"]), 3)
                    if diff < -1e-6:
                        ws = conn.execute("SELECT quantity FROM warehouse_stocks WHERE product_id=? AND warehouse_id=?", (prod["id"], wh["id"])).fetchone()
                        ded = min(abs(diff), float(ws["quantity"]) if ws else 0.0)
                        if ded > 0:
                            self._apply_movement_conn(conn, prod["id"], MOV_SALE, ded, f"{platform} pazaryeri satışı", actor_user, warehouse_id=wh["id"])
                            upd_s += 1; details.append(f"{prod['sku']}: -{ded}")
                    elif diff > 1e-6:
                        self._apply_movement_conn(conn, prod["id"], MOV_COUNT, diff, f"{platform} stok eşitleme", actor_user, warehouse_id=wh["id"], direction_override="IN")
                        upd_s += 1; details.append(f"{prod['sku']}: +{diff}")
                if update_prices and row.get("price_incl_vat") is not None and float(row["price_incl_vat"]) > 0:
                    new_ex = round(float(row["price_incl_vat"]) / (1.0 + float(prod["vat_rate"]) / 100.0), 2)
                    if abs(new_ex - float(prod["sale_price"])) > 0.01:
                        conn.execute("UPDATE products SET sale_price=? WHERE id=?", (new_ex, prod["id"]))
                        upd_p += 1; details.append(f"{prod['sku']}: {float(row['price_incl_vat']):.2f} ₺")
            self._log_audit_conn(conn, actor_user, actor_role, "Pazaryeri Eşitleme", platform, f"Eşleşen:{matched}, Stok:{upd_s}, Fiyat:{upd_p}, Atlanan:{skipped}")
        return {"matched": matched, "updated_stock": upd_s, "updated_price": upd_p, "skipped": skipped, "details": details}

    def get_expiring_products(self, within_days: int = 30) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = [dict(r) for r in conn.execute("SELECT * FROM products WHERE TRIM(expiry_date)!='' ORDER BY expiry_date ASC").fetchall()]
        out = []
        for r in rows:
            dl = days_until_date(r["expiry_date"])
            if dl is not None and dl <= within_days:
                r["days_left"] = dl
                r["expiry_status"] = "SÜRESİ GEÇTİ" if dl < 0 else ("BUGÜN DOLUYOR" if dl == 0 else f"{dl} gün kaldı")
                out.append(r)
        return out

    def get_dashboard_stats(self) -> Dict[str, Any]:
        with self._connect() as conn:
            prods = [dict(r) for r in conn.execute("SELECT * FROM products").fetchall()]
            movs = [dict(r) for r in conn.execute("SELECT * FROM stock_movements").fetchall()]
        total_cost = round(sum(float(p["quantity"]) * float(p["purchase_price"]) for p in prods), 2)
        total_sale = round(sum(float(p["quantity"]) * float(p["sale_price"]) for p in prods), 2)
        gross_p = ret_rev = waste_l = 0.0
        for m in movs:
            q, uc, us = float(m["quantity"]), float(m["unit_cost"]), float(m["unit_sale"])
            if m["movement_type"] == MOV_SALE:
                gross_p += q * (us - uc)
            elif m["movement_type"] == MOV_RETURN:
                ret_rev += q * (us - uc)
            elif m["movement_type"] == MOV_WASTE:
                waste_l += q * uc
        cat_map: Dict[str, float] = {}
        for p in prods:
            cat_map[p["category"]] = round(cat_map.get(p["category"], 0.0) + float(p["quantity"]), 2)
        today, mkeys = date.today(), []
        y, mo = today.year, today.month
        for _ in range(6):
            mkeys.append(f"{y:04d}-{mo:02d}")
            mo, y = (12, y - 1) if mo == 1 else (mo - 1, y)
        mkeys.reverse()
        m_in, m_out, act = {k: 0.0 for k in mkeys}, {k: 0.0 for k in mkeys}, {}
        for m in movs:
            ym = str(m["movement_date"])[:7]
            if ym in m_in:
                if m["direction"] == "IN":
                    m_in[ym] += float(m["quantity"])
                elif m["direction"] == "OUT":
                    m_out[ym] += float(m["quantity"])
            act[m["product_name"]] = act.get(m["product_name"], 0.0) + float(m["quantity"])
        expiring = self.get_expiring_products(30)
        return {
            "total_types": len(prods), "total_qty": round(sum(float(p["quantity"]) for p in prods), 2),
            "total_cost": total_cost, "total_sale": total_sale, "potential_profit": round(total_sale - total_cost, 2),
            "realized_net_profit": round(gross_p - ret_rev - waste_l, 2), "waste_loss": round(waste_l, 2),
            "critical_count": sum(1 for p in prods if is_critical_stock(p["quantity"], p["critical_level"])),
            "expiring_count": len(expiring), "expiring_items": expiring,
            "category_dist": sorted(cat_map.items(), key=lambda x: x[1], reverse=True),
            "monthly_labels": [f"{TR_MONTHS[int(k[5:7])]} {k[2:4]}" for k in mkeys],
            "monthly_in": [round(m_in[k], 2) for k in mkeys], "monthly_out": [round(m_out[k], 2) for k in mkeys],
            "top_moving": sorted(act.items(), key=lambda x: x[1], reverse=True)[:6],
        }

    def get_dead_stock_report(self, idle_days: int = 30) -> List[Dict[str, Any]]:
        if idle_days < 1:
            raise ValueError("Gün sayısı en az 1 olmalıdır.")
        today = date.today()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT p.*, (SELECT MAX(m.movement_date) FROM stock_movements m WHERE m.product_id=p.id) AS last_mov_date FROM products p WHERE p.quantity>0"
            ).fetchall()
        rates = self.get_fx_rates()
        dead = []
        for r in rows:
            it = dict(r)
            ref = (it["last_mov_date"] or str(it["created_at"]))[:10]
            try:
                days = max(0, (today - datetime.strptime(ref, "%Y-%m-%d").date()).days)
            except ValueError:
                days = 0
            if days >= idle_days:
                buy_tl = self.to_tl(it["purchase_price"], it.get("currency", "TL"), rates)
                sell_tl = self.to_tl(it["sale_price"], it.get("currency", "TL"), rates)
                it.update({"last_activity_date": ref, "days_idle": days,
                           "tied_cost_value": round(float(it["quantity"]) * buy_tl, 2),
                           "tied_sale_incl": round(float(it["quantity"]) * sell_tl * (1.0 + float(it["vat_rate"]) / 100.0), 2)})
                dead.append(it)
        dead.sort(key=lambda x: x["days_idle"], reverse=True)
        return dead

    def get_turnover_and_profitability_report(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            prods = [dict(r) for r in conn.execute("SELECT * FROM products ORDER BY name COLLATE NOCASE ASC").fetchall()]
            movs = [dict(r) for r in conn.execute("SELECT * FROM stock_movements").fetchall()]
        agg: Dict[int, Dict[str, float]] = {}
        for m in movs:
            pid = m["product_id"]
            if not pid:
                continue
            s = agg.setdefault(pid, {k: 0.0 for k in ("sold", "ret", "waste", "rev", "cogs", "r_rev", "r_cogs", "w_cost")})
            q, uc, us = float(m["quantity"]), float(m["unit_cost"]), float(m["unit_sale"])
            if m["movement_type"] == MOV_SALE:
                s["sold"] += q; s["rev"] += q * us; s["cogs"] += q * uc
            elif m["movement_type"] == MOV_RETURN:
                s["ret"] += q; s["r_rev"] += q * us; s["r_cogs"] += q * uc
            elif m["movement_type"] == MOV_WASTE:
                s["waste"] += q; s["w_cost"] += q * uc
        rep = []
        for p in prods:
            s = agg.get(p["id"], {k: 0.0 for k in ("sold", "ret", "waste", "rev", "cogs", "r_rev", "r_cogs", "w_cost")})
            nsold, cur = max(0.0, round(s["sold"] - s["ret"], 3)), float(p["quantity"])
            avg_st = (cur + cur + nsold) / 2.0
            vm = 1.0 + float(p["vat_rate"]) / 100.0
            rev_e = round(s["rev"] - s["r_rev"], 2)
            np_e = round(((s["rev"] - s["cogs"]) - (s["r_rev"] - s["r_cogs"])) - s["w_cost"], 2)
            rep.append({
                "sku": p["sku"], "name": p["name"], "category": p["category"], "unit": p["unit"],
                "current_qty": cur, "sold_qty": nsold, "waste_qty": round(s["waste"], 3),
                "turnover_rate": round(nsold / avg_st, 2) if avg_st > 0 else 0.0, "vat_rate": float(p["vat_rate"]),
                "purchase_excl": float(p["purchase_price"]), "sale_excl": float(p["sale_price"]),
                "sale_incl": round(float(p["sale_price"]) * vm, 2), "revenue_excl": rev_e,
                "revenue_incl": round(rev_e * vm, 2), "net_profit_excl": np_e, "net_profit_incl": round(np_e * vm, 2),
                "margin_pct": round((np_e / rev_e) * 100.0, 1) if rev_e > 0 else 0.0,
            })
        rep.sort(key=lambda x: (x["turnover_rate"], x["net_profit_excl"]), reverse=True)
        return rep
