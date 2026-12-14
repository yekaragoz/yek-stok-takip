# -*- coding: utf-8 -*-
"""StokPro Kurumsal v4.2 — Müşteri/Cari Hesap, Tahsilat, Çoklu Para Birimi (TL/USD/EUR) ve Fiyat Geçmişi."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from database import DatabaseManager
from models import (
    MOV_SALE,
    ROLE_ADMIN,
    calc_vat_amounts,
    format_currency,
    format_date_tr,
    format_qty_with_unit,
    turkish_lower,
)

CURRENCIES = ("TL", "USD", "EUR")
CURRENCY_SYMBOLS = {"TL": "₺", "USD": "$", "EUR": "€"}
DEFAULT_USD_RATE = 51.20
DEFAULT_EUR_RATE = 55.25
POS_PAYMENT_METHODS = ("Nakit", "Kredi Kartı", "Veresiye", "Havale / EFT")
COLLECTION_METHODS = ("Nakit", "Kredi Kartı", "Havale / EFT")
EXTRA_AUDIT_ACTIONS = ("Müşteri / Cari Yönetimi", "Tahsilat İşlemi", "Fiyat Güncelleme", "Kur Güncelleme")

FINANCE_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    phone TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',
    tax_no TEXT NOT NULL DEFAULT '',
    balance REAL NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS collections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL,
    customer_name TEXT NOT NULL,
    amount REAL NOT NULL,
    payment_method TEXT NOT NULL DEFAULT 'Nakit',
    previous_balance REAL NOT NULL DEFAULT 0,
    new_balance REAL NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL DEFAULT 'admin',
    collection_date TEXT NOT NULL,
    collection_time TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS price_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL,
    product_name TEXT NOT NULL,
    currency TEXT NOT NULL DEFAULT 'TL',
    old_purchase_price REAL NOT NULL DEFAULT 0,
    new_purchase_price REAL NOT NULL DEFAULT 0,
    old_sale_price REAL NOT NULL DEFAULT 0,
    new_sale_price REAL NOT NULL DEFAULT 0,
    username TEXT NOT NULL DEFAULT 'admin',
    change_date TEXT NOT NULL,
    change_time TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE
);
"""


def format_money(value: float, currency: str = "TL") -> str:
    """Tutarı para birimi sembolüyle (₺, $, €) Türkçe sayı biçiminde gösterir."""
    sym = CURRENCY_SYMBOLS.get(currency or "TL", "₺")
    formatted = f"{float(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{formatted} {sym}"


class FinanceService:
    """Cari hesap, tahsilat, döviz kuru dönüşümü ve fiyat değişim geçmişi servisi."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db
        self._initialize_finance_schema()

    @staticmethod
    def _now_parts() -> Tuple[str, str, str]:
        now = datetime.now()
        return now.strftime("%Y-%m-%d"), now.strftime("%H:%M:%S"), now.strftime("%Y-%m-%d %H:%M:%S")

    @staticmethod
    def _require_admin(user_role: str, label: str) -> None:
        if user_role != ROLE_ADMIN:
            raise PermissionError(f"{label} için Yönetici (Admin) yetkisi gereklidir.")

    def _initialize_finance_schema(self) -> None:
        d_now, t_now, ts_now = self._now_parts()
        with self.db._connect() as conn:
            conn.executescript(FINANCE_SCHEMA_SQL)
            # Mevcut tablolara çakışmasız sütun göçü
            self.db._ensure_columns(conn, "products", [("currency", "TEXT NOT NULL DEFAULT 'TL'")])
            self.db._ensure_columns(conn, "invoices", [("customer_id", "INTEGER")])
            conn.execute("UPDATE products SET currency = 'TL' WHERE currency IS NULL OR TRIM(currency) = ''")
            conn.execute("INSERT OR IGNORE INTO app_meta (key, value) VALUES ('usd_rate', ?)", (f"{DEFAULT_USD_RATE:.2f}",))
            conn.execute("INSERT OR IGNORE INTO app_meta (key, value) VALUES ('eur_rate', ?)", (f"{DEFAULT_EUR_RATE:.2f}",))

            # Örnek müşteriler (yalnızca customers tablosu boşsa eklenir)
            if conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 0:
                samples = [
                    ("Yıldız Teknoloji Ltd. Şti.", "0212 444 10 20", "Maslak Mah. Büyükdere Cad. No:42 İstanbul", "3240981234", 4250.0, "Kurumsal müşteri (30 gün vade)"),
                    ("Anadolu Kafe & Gıda", "0312 333 20 30", "Çankaya Tunalı Hilmi Cad. No:18 Ankara", "5120348971", 1800.0, "Haftalık düzenli kahve alımı"),
                    ("Marmara Ofis Kırtasiye", "0216 222 40 50", "Kadıköy Bağdat Cad. No:112 İstanbul", "7890123456", 0.0, "Peşin çalışan bayi"),
                ]
                for nm, ph, ad, tx, bal, nt in samples:
                    conn.execute(
                        "INSERT INTO customers (name, phone, address, tax_no, balance, notes, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (nm, ph, ad, tx, bal, nt, ts_now, ts_now),
                    )
                # İlk örnek müşteri için 1 adet örnek tahsilat ve borç eşlemesi
                c1 = conn.execute("SELECT id, name FROM customers WHERE name LIKE 'Yıldız%' LIMIT 1").fetchone()
                if c1:
                    conn.execute("UPDATE invoices SET customer_id = ?, payment_method = 'Veresiye' WHERE invoice_no = 'EFAT-2026-0001' AND customer_id IS NULL", (c1["id"],))
                    conn.execute(
                        """INSERT INTO collections (customer_id, customer_name, amount, payment_method, previous_balance, new_balance, note, username, collection_date, collection_time, created_at)
                           VALUES (?, ?, 1500.0, 'Havale / EFT', 5750.0, 4250.0, 'İlk kısmi tahsilat', 'admin', ?, ?, ?)""",
                        (c1["id"], c1["name"], d_now, t_now, ts_now),
                    )

            # Fiyat geçmişi boşsa mevcut ürünler için başlangıç + örnek tarihsel trend kayıtları oluştur
            if conn.execute("SELECT COUNT(*) FROM price_history").fetchone()[0] == 0:
                prods = conn.execute("SELECT id, name, currency, purchase_price, sale_price FROM products").fetchall()
                now_dt = datetime.now()
                for idx, p in enumerate(prods):
                    bp, sp, cur = float(p["purchase_price"]), float(p["sale_price"]), p["currency"] or "TL"
                    if idx < 3 and bp > 0 and sp > 0:
                        # Grafikte artış eğrisinin hemen görülebilmesi için 3 kademeli geçmiş fiyat örneği
                        steps = [
                            (60, round(bp * 0.85, 2), round(bp * 0.92, 2), round(sp * 0.86, 2), round(sp * 0.93, 2)),
                            (30, round(bp * 0.92, 2), round(bp * 0.96, 2), round(sp * 0.93, 2), round(sp * 0.97, 2)),
                            (5, round(bp * 0.96, 2), bp, round(sp * 0.97, 2), sp),
                        ]
                        for d_ago, ob, nb, os_, ns in steps:
                            dt = now_dt - timedelta(days=d_ago)
                            conn.execute(
                                """INSERT INTO price_history (product_id, product_name, currency, old_purchase_price, new_purchase_price,
                                   old_sale_price, new_sale_price, username, change_date, change_time, created_at)
                                   VALUES (?, ?, ?, ?, ?, ?, ?, 'admin', ?, ?, ?)""",
                                (p["id"], p["name"], cur, ob, nb, os_, ns, dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M:%S"), dt.strftime("%Y-%m-%d %H:%M:%S")),
                            )
                    else:
                        conn.execute(
                            """INSERT INTO price_history (product_id, product_name, currency, old_purchase_price, new_purchase_price,
                               old_sale_price, new_sale_price, username, change_date, change_time, created_at)
                               VALUES (?, ?, ?, ?, ?, ?, ?, 'admin', ?, ?, ?)""",
                            (p["id"], p["name"], cur, bp, bp, sp, sp, d_now, t_now, ts_now),
                        )

    # ------------------------------------------------------------------
    # Döviz Kurları ve Çoklu Para Birimi (TL / USD / EUR) Hesapları
    # ------------------------------------------------------------------
    def get_exchange_rates(self) -> Dict[str, float]:
        if getattr(self.db, "_live_fx_rates", None) is not None:
            return dict(self.db._live_fx_rates)
        try:
            usd = max(0.01, float(self.db.get_setting("usd_rate", str(DEFAULT_USD_RATE))))
        except ValueError:
            usd = DEFAULT_USD_RATE
        try:
            eur = max(0.01, float(self.db.get_setting("eur_rate", str(DEFAULT_EUR_RATE))))
        except ValueError:
            eur = DEFAULT_EUR_RATE
        return {"TL": 1.0, "USD": round(usd, 4), "EUR": round(eur, 4)}

    def set_live_rates(self, usd_rate: float, eur_rate: float, persist: bool = True) -> Dict[str, float]:
        """Canlı kur akışından gelen anlık USD/EUR değerlerini bellekte günceller; isteğe bağlı sessizce SQLite'a yazar."""
        if usd_rate <= 0 or eur_rate <= 0:
            raise ValueError("USD ve EUR kurları sıfırdan büyük olmalıdır.")
        usd, eur = round(float(usd_rate), 4), round(float(eur_rate), 4)
        self.db.set_live_fx_cache(usd, eur)
        if persist:
            with self.db._connect() as conn:
                conn.execute("INSERT OR REPLACE INTO app_meta (key, value) VALUES ('usd_rate', ?)", (f"{usd:.4f}",))
                conn.execute("INSERT OR REPLACE INTO app_meta (key, value) VALUES ('eur_rate', ?)", (f"{eur:.4f}",))
        return {"TL": 1.0, "USD": usd, "EUR": eur}

    def update_exchange_rates(self, usd_rate: float, eur_rate: float, actor_user: str, actor_role: str) -> None:
        self._require_admin(actor_role, "Döviz kurlarını güncelleme")
        if usd_rate <= 0 or eur_rate <= 0:
            raise ValueError("USD ve EUR kurları sıfırdan büyük olmalıdır.")
        self.db.set_live_fx_cache(usd_rate, eur_rate)
        with self.db._connect() as conn:
            conn.execute("INSERT OR REPLACE INTO app_meta (key, value) VALUES ('usd_rate', ?)", (f"{usd_rate:.4f}",))
            conn.execute("INSERT OR REPLACE INTO app_meta (key, value) VALUES ('eur_rate', ?)", (f"{eur_rate:.4f}",))
            self.db._log_audit_conn(
                conn, actor_user, actor_role, "Kur Güncelleme", "Döviz Kurları",
                f"USD: {usd_rate:.4f} ₺ | EUR: {eur_rate:.4f} ₺",
            )

    def to_tl(self, amount: float, currency: str = "TL", rates: Optional[Dict[str, float]] = None) -> float:
        r = rates or self.get_exchange_rates()
        return round(float(amount) * r.get(currency or "TL", 1.0), 2)

    def enrich_product(self, prod: Dict[str, Any], rates: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
        """Ürün sözlüğüne güncel TL maliyet, TL satış (KDV dahil/hariç) ve kâr marjı ekler."""
        r = rates or self.get_exchange_rates()
        cur = prod.get("currency") or "TL"
        rate = r.get(cur, 1.0)
        buy_tl = round(float(prod["purchase_price"]) * rate, 2)
        sell_tl = round(float(prod["sale_price"]) * rate, 2)
        sell_tl_incl = round(sell_tl * (1.0 + float(prod.get("vat_rate", 20)) / 100.0), 2)
        margin = round(((sell_tl - buy_tl) / sell_tl) * 100.0, 1) if sell_tl > 0 else 0.0
        out = dict(prod)
        out.update({
            "currency": cur,
            "exchange_rate": rate,
            "purchase_price_tl": buy_tl,
            "sale_price_tl": sell_tl,
            "sale_price_tl_incl": sell_tl_incl,
            "profit_margin_pct": margin,
        })
        return out

    def get_dashboard_stats_tl(self) -> Dict[str, Any]:
        """Ana panel KPI değerlerini çoklu para birimi TL karşılığı ve toplam cari alacakla zenginleştirir."""
        st = self.db.get_dashboard_stats()
        rates = self.get_exchange_rates()
        prods = self.db.get_products()
        st["total_cost"] = round(sum(float(p["quantity"]) * self.to_tl(p["purchase_price"], p.get("currency", "TL"), rates) for p in prods), 2)
        st["total_sale"] = round(sum(float(p["quantity"]) * self.to_tl(p["sale_price"], p.get("currency", "TL"), rates) for p in prods), 2)
        st["potential_profit"] = round(st["total_sale"] - st["total_cost"], 2)
        with self.db._connect() as conn:
            st["total_receivables"] = round(float(conn.execute("SELECT COALESCE(SUM(balance), 0) FROM customers").fetchone()[0]), 2)
        return st

    def sync_movement_tl_prices(self, movement_id: int, product_id: int) -> None:
        """Dövizli bir ürünün stok hareketindeki birim alış/satış değerini işlem anındaki TL karşılığına çevirir."""
        prod = self.db.get_product_by_id(product_id)
        if not prod or (prod.get("currency") or "TL") == "TL":
            return
        rates = self.get_exchange_rates()
        buy_tl = self.to_tl(prod["purchase_price"], prod["currency"], rates)
        sell_tl = self.to_tl(prod["sale_price"], prod["currency"], rates)
        with self.db._connect() as conn:
            conn.execute("UPDATE stock_movements SET unit_cost = ?, unit_sale = ? WHERE id = ?", (buy_tl, sell_tl, movement_id))

    # ------------------------------------------------------------------
    # Fiyat Değişim Geçmişi (price_history)
    # ------------------------------------------------------------------
    def set_product_currency_and_log_price(
        self, product_id: int, currency: str, old_prod: Optional[Dict[str, Any]],
        actor_user: str, actor_role: str,
    ) -> bool:
        """Ürünün para birimini günceller; alış/satış fiyatı değiştiyse price_history + denetim kaydı oluşturur."""
        cur_code = currency if currency in CURRENCIES else "TL"
        d, t, ts = self._now_parts()
        with self.db._connect() as conn:
            conn.execute("UPDATE products SET currency = ? WHERE id = ?", (cur_code, product_id))
            new_p = conn.execute("SELECT id, name, currency, purchase_price, sale_price FROM products WHERE id = ?", (product_id,)).fetchone()
            if not new_p:
                return False
            nb, ns = float(new_p["purchase_price"]), float(new_p["sale_price"])
            if old_prod is None:
                # Yeni ürün açılış fiyat kaydı
                conn.execute(
                    """INSERT INTO price_history (product_id, product_name, currency, old_purchase_price, new_purchase_price,
                       old_sale_price, new_sale_price, username, change_date, change_time, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (product_id, new_p["name"], cur_code, nb, nb, ns, ns, actor_user, d, t, ts),
                )
                return True
            ob, os_ = float(old_prod["purchase_price"]), float(old_prod["sale_price"])
            old_cur = old_prod.get("currency") or "TL"
            if abs(ob - nb) > 1e-6 or abs(os_ - ns) > 1e-6 or old_cur != cur_code:
                conn.execute(
                    """INSERT INTO price_history (product_id, product_name, currency, old_purchase_price, new_purchase_price,
                       old_sale_price, new_sale_price, username, change_date, change_time, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (product_id, new_p["name"], cur_code, ob, nb, os_, ns, actor_user, d, t, ts),
                )
                self.db._log_audit_conn(
                    conn, actor_user, actor_role, "Fiyat Güncelleme", new_p["name"],
                    f"({old_cur}->{cur_code}) Alış: {ob:.2f}->{nb:.2f} | Satış: {os_:.2f}->{ns:.2f}",
                )
                return True
            return False

    def get_price_history(self, product_id: int) -> List[Dict[str, Any]]:
        with self.db._connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM price_history WHERE product_id = ? ORDER BY change_date ASC, change_time ASC, id ASC",
                (product_id,),
            ).fetchall()]

    # ------------------------------------------------------------------
    # Müşteriler, Cari Hesap ve Tahsilat Yönetimi
    # ------------------------------------------------------------------
    def get_customers(self, search: str = "") -> List[Dict[str, Any]]:
        with self.db._connect() as conn:
            rows = [dict(r) for r in conn.execute("SELECT * FROM customers ORDER BY balance DESC, name COLLATE NOCASE ASC").fetchall()]
        q = turkish_lower(search.strip())
        if not q:
            return rows
        return [r for r in rows if any(q in turkish_lower(r.get(k, "")) for k in ("name", "phone", "address", "tax_no", "notes"))]

    def get_customer_by_id(self, customer_id: int) -> Optional[Dict[str, Any]]:
        with self.db._connect() as conn:
            r = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
            return dict(r) if r else None

    def add_customer(self, name: str, phone: str, address: str, tax_no: str, notes: str, actor_user: str, actor_role: str) -> int:
        nm = name.strip()
        if not nm:
            raise ValueError("Müşteri / firma adı boş bırakılamaz.")
        _, _, ts = self._now_parts()
        with self.db._connect() as conn:
            if conn.execute("SELECT 1 FROM customers WHERE LOWER(name) = LOWER(?)", (nm,)).fetchone():
                raise ValueError(f"'{nm}' adlı müşteri zaten kayıtlı.")
            cid = conn.execute(
                "INSERT INTO customers (name, phone, address, tax_no, balance, notes, created_at, updated_at) VALUES (?, ?, ?, ?, 0, ?, ?, ?)",
                (nm, phone.strip(), address.strip(), tax_no.strip(), notes.strip(), ts, ts),
            ).lastrowid
            self.db._log_audit_conn(conn, actor_user, actor_role, "Müşteri / Cari Yönetimi", nm, "Yeni müşteri kartı açıldı.")
            return cid

    def update_customer(self, customer_id: int, name: str, phone: str, address: str, tax_no: str, notes: str, actor_user: str, actor_role: str) -> None:
        nm = name.strip()
        if not nm:
            raise ValueError("Müşteri / firma adı boş bırakılamaz.")
        _, _, ts = self._now_parts()
        with self.db._connect() as conn:
            if not conn.execute("SELECT 1 FROM customers WHERE id = ?", (customer_id,)).fetchone():
                raise ValueError("Müşteri bulunamadı.")
            if conn.execute("SELECT 1 FROM customers WHERE LOWER(name) = LOWER(?) AND id != ?", (nm, customer_id)).fetchone():
                raise ValueError(f"'{nm}' adlı başka bir müşteri mevcut.")
            conn.execute(
                "UPDATE customers SET name=?, phone=?, address=?, tax_no=?, notes=?, updated_at=? WHERE id=?",
                (nm, phone.strip(), address.strip(), tax_no.strip(), notes.strip(), ts, customer_id),
            )
            self.db._log_audit_conn(conn, actor_user, actor_role, "Müşteri / Cari Yönetimi", nm, "Müşteri bilgileri güncellendi.")

    def delete_customer(self, customer_id: int, actor_user: str, actor_role: str) -> None:
        self._require_admin(actor_role, "Müşteri silme")
        with self.db._connect() as conn:
            c = conn.execute("SELECT name, balance FROM customers WHERE id = ?", (customer_id,)).fetchone()
            if not c:
                raise ValueError("Müşteri bulunamadı.")
            if float(c["balance"]) > 0.01:
                raise ValueError(f"'{c['name']}' müşterisinin {format_currency(c['balance'])} ödenmemiş borç bakiyesi var. Borç kapatılmadan silinemez.")
            conn.execute("DELETE FROM customers WHERE id = ?", (customer_id,))
            self.db._log_audit_conn(conn, actor_user, actor_role, "Müşteri / Cari Yönetimi", c["name"], "Müşteri kartı silindi.")

    def record_collection(
        self, customer_id: int, amount: float, payment_method: str, note: str, actor_user: str, actor_role: str,
    ) -> Tuple[int, float]:
        """Müşteriden tahsilat alır, borç bakiyesini düşer ve denetim kaydı işler."""
        if amount <= 0:
            raise ValueError("Tahsilat tutarı sıfırdan büyük olmalıdır.")
        d, t, ts = self._now_parts()
        with self.db._connect() as conn:
            c = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
            if not c:
                raise ValueError("Müşteri bulunamadı.")
            prev_bal = round(float(c["balance"]), 2)
            if amount > prev_bal + 0.01:
                raise ValueError(f"Tahsilat tutarı ({format_currency(amount)}) güncel borç bakiyesini ({format_currency(prev_bal)}) aşamaz.")
            new_bal = round(max(0.0, prev_bal - amount), 2)
            conn.execute("UPDATE customers SET balance = ?, updated_at = ? WHERE id = ?", (new_bal, ts, customer_id))
            col_id = conn.execute(
                """INSERT INTO collections (customer_id, customer_name, amount, payment_method, previous_balance, new_balance,
                   note, username, collection_date, collection_time, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (customer_id, c["name"], round(amount, 2), payment_method, prev_bal, new_bal, note.strip(), actor_user, d, t, ts),
            ).lastrowid
            self.db._log_audit_conn(
                conn, actor_user, actor_role, "Tahsilat İşlemi", c["name"],
                f"{format_currency(amount)} ({payment_method}) | Bakiye: {format_currency(prev_bal)} -> {format_currency(new_bal)}",
            )
            return col_id, new_bal

    def get_collections(self, customer_id: Optional[int] = None, limit: int = 300) -> List[Dict[str, Any]]:
        with self.db._connect() as conn:
            if customer_id:
                return [dict(r) for r in conn.execute("SELECT * FROM collections WHERE customer_id = ? ORDER BY id DESC LIMIT ?", (customer_id, limit)).fetchall()]
            return [dict(r) for r in conn.execute("SELECT * FROM collections ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]

    def get_customer_ledger(self, customer_id: int) -> List[Dict[str, Any]]:
        """Müşterinin veresiye faturaları (+Borç) ve tahsilatlarını (-Alacak) kronolojik ekstre olarak birleştirir."""
        with self.db._connect() as conn:
            c = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
            if not c:
                raise ValueError("Müşteri bulunamadı.")
            invs = conn.execute(
                "SELECT invoice_no, payment_method, grand_total, invoice_date, invoice_time, username FROM invoices WHERE customer_id = ? ORDER BY invoice_date ASC, invoice_time ASC, id ASC",
                (customer_id,),
            ).fetchall()
            cols = conn.execute(
                "SELECT id, amount, payment_method, note, collection_date, collection_time, username FROM collections WHERE customer_id = ? ORDER BY collection_date ASC, collection_time ASC, id ASC",
                (customer_id,),
            ).fetchall()

        events: List[Dict[str, Any]] = []
        for inv in invs:
            is_veresiye = inv["payment_method"] == "Veresiye"
            amt = round(float(inv["grand_total"]), 2)
            events.append({
                "sort_key": f"{inv['invoice_date']} {inv['invoice_time']}",
                "date": inv["invoice_date"],
                "time": inv["invoice_time"],
                "doc_no": inv["invoice_no"],
                "kind": "Veresiye Satış" if is_veresiye else f"Peşin Satış ({inv['payment_method']})",
                "debit": amt if is_veresiye else 0.0,
                "credit": 0.0,
                "username": inv["username"],
                "note": "Cari hesaba borç kaydedildi" if is_veresiye else "Peşin ödendi",
            })
        for col in cols:
            events.append({
                "sort_key": f"{col['collection_date']} {col['collection_time']}",
                "date": col["collection_date"],
                "time": col["collection_time"],
                "doc_no": f"TAH-{int(col['id']):05d}",
                "kind": f"Tahsilat ({col['payment_method']})",
                "debit": 0.0,
                "credit": round(float(col["amount"]), 2),
                "username": col["username"],
                "note": col["note"] or "Borç tahsilatı",
            })
        events.sort(key=lambda e: e["sort_key"])

        # Eğer başlangıç/açılış bakiyesi varsa (mevcut bakiye ile ekstre farkı), açılış satırı ekle
        net_delta = round(sum(e["debit"] - e["credit"] for e in events), 2)
        opening = round(float(c["balance"]) - net_delta, 2)
        ledger: List[Dict[str, Any]] = []
        running = 0.0
        if abs(opening) >= 0.01:
            running = opening
            ledger.append({
                "date": str(c["created_at"])[:10] or datetime.now().strftime("%Y-%m-%d"),
                "time": "00:00:00",
                "doc_no": "ACILIS",
                "kind": "Devir / Açılış Bakiyesi",
                "debit": opening if opening > 0 else 0.0,
                "credit": abs(opening) if opening < 0 else 0.0,
                "balance": running,
                "username": "sistem",
                "note": "Açılış cari bakiyesi",
            })
        for ev in events:
            running = round(running + ev["debit"] - ev["credit"], 2)
            ev["balance"] = running
            ledger.append(ev)
        return ledger

    # ------------------------------------------------------------------
    # POS Satışı (Çoklu Para Birimi TL Dönüşümü + Veresiye Cari Entegrasyonu)
    # ------------------------------------------------------------------
    def create_pos_sale_with_cari(
        self, cart_items: List[Dict[str, Any]], warehouse_id: int, customer_id: Optional[int],
        party_name: str, party_tax_no: str, payment_method: str, actor_user: str, actor_role: str,
    ) -> Tuple[int, str]:
        """Sepeti güncel kurdan TL'ye çevirerek stoktan düşer; Veresiye ise müşteri bakiyesine ekler."""
        if not cart_items:
            raise ValueError("Satış sepeti boş.")
        if payment_method == "Veresiye" and not customer_id:
            raise ValueError("Veresiye satış için mutlaka kayıtlı bir müşteri seçmelisiniz.")

        rates = self.get_exchange_rates()
        d, t, ts = self._now_parts()
        with self.db._connect() as conn:
            wh = conn.execute("SELECT * FROM warehouses WHERE id = ?", (warehouse_id,)).fetchone()
            if not wh:
                raise ValueError("Çıkış deposu bulunamadı.")
            cust = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone() if customer_id else None
            if customer_id and not cust:
                raise ValueError("Seçilen müşteri bulunamadı.")

            resolved, sub_t, vat_t, grand_t = [], 0.0, 0.0, 0.0
            for item in cart_items:
                pid, q = int(item["product_id"]), float(item["quantity"])
                prod = conn.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
                if not prod or q <= 0:
                    raise ValueError("Geçersiz sepet satırı.")
                ws = conn.execute("SELECT quantity FROM warehouse_stocks WHERE product_id = ? AND warehouse_id = ?", (pid, warehouse_id)).fetchone()
                avail = float(ws["quantity"]) if ws else 0.0
                if q > avail + 1e-9:
                    raise ValueError(f"'{prod['name']}' için '{wh['name']}' deposunda yeterli stok yok (Mevcut: {format_qty_with_unit(avail, prod['unit'])}).")
                cur = prod["currency"] or "TL"
                unit_sale_tl = self.to_tl(prod["sale_price"], cur, rates)
                unit_cost_tl = self.to_tl(prod["purchase_price"], cur, rates)
                s, v, tot = calc_vat_amounts(unit_sale_tl, q, prod["vat_rate"])
                sub_t += s; vat_t += v; grand_t += tot
                resolved.append((prod, q, unit_cost_tl, unit_sale_tl, v, tot))

            final_party = (cust["name"] if cust else party_name.strip()) or "Perakende Müşteri"
            final_tax = (cust["tax_no"] if (cust and cust["tax_no"]) else party_tax_no.strip()) or "11111111111"
            inv_no = self.db._next_invoice_no(conn, "Satış")
            grand_round = round(grand_t, 2)

            inv_id = conn.execute(
                """INSERT INTO invoices (invoice_no, doc_type, customer_id, party_name, party_tax_no, payment_method, warehouse_name,
                   subtotal_excl_vat, vat_total, grand_total, username, invoice_date, invoice_time, created_at)
                   VALUES (?, 'Satış', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (inv_no, customer_id, final_party, final_tax, payment_method, wh["name"],
                 round(sub_t, 2), round(vat_t, 2), grand_round, actor_user, d, t, ts),
            ).lastrowid

            for prod, q, ucost_tl, usale_tl, v, tot in resolved:
                conn.execute(
                    """INSERT INTO invoice_items (invoice_id, product_id, sku, barcode, product_name, unit, quantity,
                       unit_price_excl_vat, vat_rate, vat_amount, line_total) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (inv_id, prod["id"], prod["sku"], prod["barcode"], prod["name"], prod["unit"], q, usale_tl, prod["vat_rate"], v, tot),
                )
                mid, _ = self.db._apply_movement_conn(
                    conn, prod["id"], MOV_SALE, q, f"POS Satış ({inv_no}) - {final_party} [{payment_method}]",
                    actor_user, warehouse_id=warehouse_id,
                )
                conn.execute("UPDATE stock_movements SET unit_cost = ?, unit_sale = ? WHERE id = ?", (ucost_tl, usale_tl, mid))

            if payment_method == "Veresiye" and cust:
                prev_bal = round(float(cust["balance"]), 2)
                new_bal = round(prev_bal + grand_round, 2)
                conn.execute("UPDATE customers SET balance = ?, updated_at = ? WHERE id = ?", (new_bal, ts, cust["id"]))
                self.db._log_audit_conn(
                    conn, actor_user, actor_role, "Müşteri / Cari Yönetimi", cust["name"],
                    f"Veresiye satış ({inv_no}): +{format_currency(grand_round)} | Bakiye: {format_currency(prev_bal)} -> {format_currency(new_bal)}",
                )

            self.db._log_audit_conn(
                conn, actor_user, actor_role, "POS Satış", inv_no,
                f"{final_party} | {len(resolved)} kalem | KDV Dahil: {format_currency(grand_round)} ({payment_method})",
            )
            return inv_id, inv_no


# ------------------------------------------------------------------
# Müşteriye Özel PDF Cari Hesap Ekstresi
# ------------------------------------------------------------------
def export_customer_statement_pdf(filepath: str, company_name: str, customer: Dict[str, Any], ledger: List[Dict[str, Any]]) -> None:
    """Müşteriye özel Türkçe TTF destekli PDF Cari Hesap Ekstresi oluşturur."""
    from reportlab.lib import colors as rl_colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    import reports

    reg, bold = reports._get_pdf_fonts()
    doc = SimpleDocTemplate(filepath, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm)
    st_h = ParagraphStyle("cs_h", fontName=bold, fontSize=14, textColor=rl_colors.HexColor("#1E3A8A"), spaceAfter=3)
    st_sub = ParagraphStyle("cs_s", fontName=reg, fontSize=9, textColor=rl_colors.HexColor("#475569"), spaceAfter=8)
    st_v = ParagraphStyle("cs_v", fontName=reg, fontSize=8.2, textColor=rl_colors.HexColor("#0F172A"), leading=10.5)
    st_b = ParagraphStyle("cs_b", fontName=bold, fontSize=8.5, textColor=rl_colors.HexColor("#0F172A"))
    st_th = ParagraphStyle("cs_th", fontName=bold, fontSize=8, textColor=rl_colors.white)

    info_tbl = Table([
        [Paragraph(f"<b>Müşteri / Firma:</b> {customer['name']}<br/><b>VKN / TCKN:</b> {customer.get('tax_no') or '-'}<br/><b>Telefon:</b> {customer.get('phone') or '-'}", st_v),
         Paragraph(f"<b>Adres:</b> {customer.get('address') or '-'}<br/><b>Ekstre Tarihi:</b> {datetime.now().strftime('%d.%m.%Y %H:%M')}<br/><b>Güncel Borç Bakiyesi:</b> <b>{format_currency(customer['balance'])}</b>", st_v)],
    ], colWidths=[91 * mm, 91 * mm])
    info_tbl.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.7, rl_colors.HexColor("#94A3B8")),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, rl_colors.HexColor("#CBD5E1")),
        ("BACKGROUND", (0, 0), (-1, -1), rl_colors.HexColor("#F8FAFC")),
        ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5), ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))

    headers = ["Tarih", "Belge No", "İşlem Türü", "Açıklama", "Borç (+)", "Alacak (-)", "Bakiye"]
    rows = [[Paragraph(h, st_th) for h in headers]]
    tot_debit = tot_credit = 0.0
    for ev in ledger:
        tot_debit += float(ev["debit"])
        tot_credit += float(ev["credit"])
        rows.append([
            Paragraph(format_date_tr(ev["date"]), st_v),
            Paragraph(str(ev["doc_no"]), st_v),
            Paragraph(str(ev["kind"]), st_v),
            Paragraph(str(ev.get("note", "-")), st_v),
            Paragraph(format_currency(ev["debit"]) if ev["debit"] > 0 else "-", st_v),
            Paragraph(format_currency(ev["credit"]) if ev["credit"] > 0 else "-", st_v),
            Paragraph(format_currency(ev["balance"]), st_b),
        ])
    if len(rows) == 1:
        rows.append([Paragraph("Bu müşteriye ait cari hareket kaydı bulunmamaktadır.", st_v)] + [""] * 6)

    tbl = Table(rows, colWidths=[21 * mm, 26 * mm, 32 * mm, 41 * mm, 20 * mm, 20 * mm, 22 * mm], repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), rl_colors.HexColor("#1E3A8A")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [rl_colors.white, rl_colors.HexColor("#F8FAFC")]),
        ("GRID", (0, 0), (-1, -1), 0.35, rl_colors.HexColor("#CBD5E1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))

    sum_tbl = Table([
        [Paragraph("Toplam Borç (+):", st_b), Paragraph(format_currency(tot_debit), st_v),
         Paragraph("Toplam Tahsilat (-):", st_b), Paragraph(format_currency(tot_credit), st_v),
         Paragraph("KALAN NET BORÇ:", st_b), Paragraph(f"<b>{format_currency(customer['balance'])}</b>", st_b)],
    ], colWidths=[28 * mm, 30 * mm, 32 * mm, 30 * mm, 32 * mm, 30 * mm])
    sum_tbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, rl_colors.HexColor("#94A3B8")),
        ("BACKGROUND", (0, 0), (-1, -1), rl_colors.HexColor("#DBEAFE")),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))

    doc.build([
        Paragraph(f"{company_name} — MÜŞTERİ CARİ HESAP EKSTRESİ", st_h),
        Paragraph("Veresiye satışlar, tahsilatlar ve güncel borç bakiyesi dökümü", st_sub),
        info_tbl, Spacer(1, 8), tbl, Spacer(1, 10), sum_tbl,
    ])
