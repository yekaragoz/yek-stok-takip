# -*- coding: utf-8 -*-
"""StokPro Kurumsal v4.4 — Bildirim Merkezi, Satın Alma Siparişleri, Tedarikçi Carisi, Toptan Kademe ve İndirimli POS/e-Fatura."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from database import DatabaseManager
from finance import FinanceService, format_money
from models import (
    MOV_PURCHASE, MOV_RETURN, MOV_SALE, calc_vat_amounts, format_currency,
    format_date_tr, format_qty, format_qty_with_unit, turkish_lower,
)

PO_STATUSES = ("Bekliyor", "Teslim Alındı", "İptal")
INVOICE_STATUSES = ("Tamamlandı", "Kısmi İade", "İptal Edildi")
DISCOUNT_TYPES = ("Yok", "Yüzde (%)", "Sabit Tutar (₺)")
COMMERCE_AUDIT_ACTIONS = (
    "Satın Alma Siparişi", "Tedarikçi Ödemesi", "Toptan Fiyat Kademesi",
    "Satış İptal / İade", "Canlı Entegrasyon", "Termal Yazıcı / Donanım",
    "Demo Veri Yükleme", "Veritabanı Sıfırlama",
)

COMMERCE_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS purchase_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT, order_no TEXT UNIQUE NOT NULL,
    supplier_id INTEGER, supplier_name TEXT NOT NULL,
    warehouse_id INTEGER, warehouse_name TEXT NOT NULL DEFAULT 'Ana Depo',
    status TEXT NOT NULL DEFAULT 'Bekliyor', subtotal_excl_vat REAL NOT NULL DEFAULT 0,
    vat_total REAL NOT NULL DEFAULT 0, total_amount REAL NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '', created_by TEXT NOT NULL DEFAULT 'admin',
    order_date TEXT NOT NULL, order_time TEXT NOT NULL, received_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    FOREIGN KEY (supplier_id) REFERENCES suppliers(id) ON DELETE SET NULL,
    FOREIGN KEY (warehouse_id) REFERENCES warehouses(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS purchase_order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL,
    product_id INTEGER, sku TEXT NOT NULL DEFAULT '', barcode TEXT NOT NULL DEFAULT '',
    product_name TEXT NOT NULL, unit TEXT NOT NULL DEFAULT 'Adet',
    quantity REAL NOT NULL DEFAULT 0, unit_cost_excl_vat REAL NOT NULL DEFAULT 0,
    vat_rate REAL NOT NULL DEFAULT 20, vat_amount REAL NOT NULL DEFAULT 0,
    line_total REAL NOT NULL DEFAULT 0,
    FOREIGN KEY (order_id) REFERENCES purchase_orders(id) ON DELETE CASCADE,
    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS supplier_payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT, supplier_id INTEGER NOT NULL,
    supplier_name TEXT NOT NULL, amount REAL NOT NULL,
    payment_method TEXT NOT NULL DEFAULT 'Havale / EFT',
    previous_balance REAL NOT NULL DEFAULT 0, new_balance REAL NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '', username TEXT NOT NULL DEFAULT 'admin',
    payment_date TEXT NOT NULL, payment_time TEXT NOT NULL, created_at TEXT NOT NULL,
    FOREIGN KEY (supplier_id) REFERENCES suppliers(id) ON DELETE CASCADE
);
"""


class CommerceService:
    """Satın alma siparişleri, tedarikçi carisi, toptan fiyat kademesi, indirimli POS ve bildirim merkezi servisi."""

    def __init__(self, db: DatabaseManager, finance: FinanceService) -> None:
        self.db, self.finance = db, finance
        self._initialize_commerce_schema()

    @staticmethod
    def _now_parts() -> Tuple[str, str, str]:
        now = datetime.now()
        return now.strftime("%Y-%m-%d"), now.strftime("%H:%M:%S"), now.strftime("%Y-%m-%d %H:%M:%S")

    def _initialize_commerce_schema(self) -> None:
        with self.db._connect() as conn:
            conn.executescript(COMMERCE_SCHEMA_SQL)
            self.db._ensure_columns(conn, "suppliers", [("balance", "REAL NOT NULL DEFAULT 0")])
            self.db._ensure_columns(conn, "products", [("wholesale_min_qty", "REAL NOT NULL DEFAULT 0"), ("wholesale_price", "REAL NOT NULL DEFAULT 0")])
            self.db._ensure_columns(conn, "invoices", [
                ("gross_subtotal_excl_vat", "REAL NOT NULL DEFAULT 0"), ("discount_type", "TEXT NOT NULL DEFAULT ''"),
                ("discount_value", "REAL NOT NULL DEFAULT 0"), ("discount_amount", "REAL NOT NULL DEFAULT 0"),
                ("wholesale_savings", "REAL NOT NULL DEFAULT 0"),
                ("status", "TEXT NOT NULL DEFAULT 'Tamamlandı'"),
                ("refunded_amount", "REAL NOT NULL DEFAULT 0"),
                ("cancel_reason", "TEXT NOT NULL DEFAULT ''"),
                ("cancelled_at", "TEXT NOT NULL DEFAULT ''"),
            ])
            self.db._ensure_columns(conn, "invoice_items", [
                ("list_unit_price_excl_vat", "REAL NOT NULL DEFAULT 0"),
                ("wholesale_applied", "INTEGER NOT NULL DEFAULT 0"),
                ("returned_qty", "REAL NOT NULL DEFAULT 0"),
            ])
            conn.execute("UPDATE invoices SET status = 'Tamamlandı' WHERE status IS NULL OR TRIM(status) = ''")
            conn.execute("UPDATE invoices SET gross_subtotal_excl_vat = subtotal_excl_vat WHERE gross_subtotal_excl_vat = 0 AND subtotal_excl_vat > 0")
            conn.execute("UPDATE invoice_items SET list_unit_price_excl_vat = unit_price_excl_vat WHERE list_unit_price_excl_vat = 0 AND unit_price_excl_vat > 0")

    # 1. Toptan Fiyat Kademesi & İndirimli POS
    def set_product_wholesale_tier(self, product_id: int, min_qty: float, wholesale_price: float, actor_user: str, actor_role: str) -> None:
        if min_qty < 0 or wholesale_price < 0:
            raise ValueError("Toptan asgari adet ve toptan birim fiyat negatif olamaz.")
        if (min_qty > 0) != (wholesale_price > 0):
            raise ValueError("Toptan fiyat kademesi için hem asgari adet hem de toptan birim fiyat girilmelidir (kaldırmak için ikisini de 0 yapın).")
        with self.db._connect() as conn:
            p = conn.execute("SELECT name, wholesale_min_qty, wholesale_price, currency FROM products WHERE id = ?", (product_id,)).fetchone()
            if not p:
                raise ValueError("Ürün bulunamadı.")
            changed = abs(float(p["wholesale_min_qty"]) - min_qty) > 1e-6 or abs(float(p["wholesale_price"]) - wholesale_price) > 1e-6
            conn.execute("UPDATE products SET wholesale_min_qty = ?, wholesale_price = ? WHERE id = ?", (round(min_qty, 3), round(wholesale_price, 2), product_id))
            if changed:
                detail = f"{format_qty(min_qty)}+ adet -> {format_money(wholesale_price, p['currency'])}" if min_qty > 0 else "Toptan fiyat kademesi kaldırıldı."
                self.db._log_audit_conn(conn, actor_user, actor_role, "Toptan Fiyat Kademesi", p["name"], detail)

    def calculate_pos_totals(self, cart_entries: List[Dict[str, Any]], discount_type: str = "Yok", discount_value: float = 0.0, rates: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
        """Toptan fiyat kademesi ve kasa indirimi (% veya sabit ₺) dahil POS toplamlarını hesaplar."""
        r = rates or self.finance.get_exchange_rates()
        lines, gross_sub_excl, gross_vat, gross_grand, wh_sav = [], 0.0, 0.0, 0.0, 0.0
        for entry in cart_entries:
            p, qty = entry["product"], float(entry["quantity"])
            cur = p.get("currency") or "TL"
            list_tl = self.finance.to_tl(p["sale_price"], cur, r)
            w_min, w_raw = float(p.get("wholesale_min_qty") or 0), float(p.get("wholesale_price") or 0)
            w_app = w_min > 0 and w_raw > 0 and qty >= w_min
            eff_tl = self.finance.to_tl(w_raw, cur, r) if w_app else list_tl
            if w_app and eff_tl < list_tl:
                wh_sav += round((list_tl - eff_tl) * qty, 2)
            sub, vat, tot = calc_vat_amounts(eff_tl, qty, p["vat_rate"])
            gross_sub_excl += sub; gross_vat += vat; gross_grand += tot
            lines.append({"product": p, "quantity": qty, "currency": cur, "list_unit_tl": list_tl, "unit_tl": eff_tl,
                          "wholesale_applied": w_app, "vat_rate": float(p["vat_rate"]), "subtotal_excl": sub, "vat_amount": vat, "line_total": tot})
        gross_sub_excl, gross_grand, wh_sav = round(gross_sub_excl, 2), round(gross_grand, 2), round(wh_sav, 2)
        disc_amt = 0.0
        if gross_grand > 0 and discount_type != "Yok" and discount_value > 0:
            if discount_type == "Yüzde (%)":
                if discount_value > 100:
                    raise ValueError("Yüzde indirim %100'den büyük olamaz.")
                disc_amt = round(gross_grand * (discount_value / 100.0), 2)
            elif discount_type == "Sabit Tutar (₺)":
                if discount_value > gross_grand + 0.01:
                    raise ValueError(f"Sabit indirim ({format_currency(discount_value)}) sepet toplamını ({format_currency(gross_grand)}) aşamaz.")
                disc_amt = round(min(discount_value, gross_grand), 2)
        ratio = ((gross_grand - disc_amt) / gross_grand) if gross_grand > 0 else 1.0
        net_sub_excl = round(gross_sub_excl * ratio, 2)
        net_grand = round(max(0.0, gross_grand - disc_amt), 2)
        return {
            "lines": lines, "gross_subtotal_excl": gross_sub_excl, "gross_grand": gross_grand, "wholesale_savings": wh_sav,
            "discount_type": discount_type if disc_amt > 0 else "Yok", "discount_value": round(discount_value, 2) if disc_amt > 0 else 0.0,
            "discount_amount": disc_amt, "net_subtotal_excl": net_sub_excl, "vat_total": round(max(0.0, net_grand - net_sub_excl), 2), "grand_total": net_grand,
        }

    def create_pos_sale_advanced(
        self, cart_items: List[Dict[str, Any]], warehouse_id: int, customer_id: Optional[int],
        party_name: str, party_tax_no: str, payment_method: str, discount_type: str, discount_value: float,
        actor_user: str, actor_role: str,
    ) -> Tuple[int, str]:
        """Toptan fiyat kademesi, kasa indirimi (% / ₺), çoklu kur ve Veresiye cari destekli POS satışı kaydeder."""
        if not cart_items:
            raise ValueError("Satış sepeti boş.")
        if payment_method == "Veresiye" and not customer_id:
            raise ValueError("Veresiye satış için mutlaka kayıtlı bir müşteri seçmelisiniz.")
        rates = self.finance.get_exchange_rates()
        d, t, ts = self._now_parts()
        with self.db._connect() as conn:
            wh = conn.execute("SELECT * FROM warehouses WHERE id = ?", (warehouse_id,)).fetchone()
            if not wh:
                raise ValueError("Çıkış deposu bulunamadı.")
            cust = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone() if customer_id else None
            if customer_id and not cust:
                raise ValueError("Seçilen müşteri bulunamadı.")
            entries = []
            for item in cart_items:
                pid, q = int(item["product_id"]), float(item["quantity"])
                prod = conn.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
                if not prod or q <= 0:
                    raise ValueError("Geçersiz sepet satırı.")
                ws = conn.execute("SELECT quantity FROM warehouse_stocks WHERE product_id = ? AND warehouse_id = ?", (pid, warehouse_id)).fetchone()
                avail = float(ws["quantity"]) if ws else 0.0
                if q > avail + 1e-9:
                    raise ValueError(f"'{prod['name']}' için '{wh['name']}' deposunda yeterli stok yok (Mevcut: {format_qty_with_unit(avail, prod['unit'])}).")
                entries.append({"product": dict(prod), "quantity": q})

            calc = self.calculate_pos_totals(entries, discount_type, discount_value, rates)
            ratio = ((calc["gross_grand"] - calc["discount_amount"]) / calc["gross_grand"]) if calc["gross_grand"] > 0 else 1.0
            final_party = (cust["name"] if cust else party_name.strip()) or "Perakende Müşteri"
            final_tax = (cust["tax_no"] if (cust and cust["tax_no"]) else party_tax_no.strip()) or "11111111111"
            inv_no = self.db._next_invoice_no(conn, "Satış")
            inv_id = conn.execute(
                """INSERT INTO invoices (invoice_no, doc_type, customer_id, party_name, party_tax_no, payment_method, warehouse_name,
                   gross_subtotal_excl_vat, discount_type, discount_value, discount_amount, wholesale_savings,
                   subtotal_excl_vat, vat_total, grand_total, username, invoice_date, invoice_time, created_at)
                   VALUES (?, 'Satış', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (inv_no, customer_id, final_party, final_tax, payment_method, wh["name"], calc["gross_subtotal_excl"],
                 calc["discount_type"], calc["discount_value"], calc["discount_amount"], calc["wholesale_savings"],
                 calc["net_subtotal_excl"], calc["vat_total"], calc["grand_total"], actor_user, d, t, ts),
            ).lastrowid

            for ln in calc["lines"]:
                prod = ln["product"]
                ucost_tl, eff_sale_net = self.finance.to_tl(prod["purchase_price"], ln["currency"], rates), round(ln["unit_tl"] * ratio, 2)
                conn.execute(
                    """INSERT INTO invoice_items (invoice_id, product_id, sku, barcode, product_name, unit, quantity,
                       list_unit_price_excl_vat, wholesale_applied, unit_price_excl_vat, vat_rate, vat_amount, line_total)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (inv_id, prod["id"], prod["sku"], prod["barcode"], prod["name"], prod["unit"], ln["quantity"],
                     ln["list_unit_tl"], int(ln["wholesale_applied"]), ln["unit_tl"], ln["vat_rate"], ln["vat_amount"], ln["line_total"]),
                )
                mid, _ = self.db._apply_movement_conn(
                    conn, prod["id"], MOV_SALE, ln["quantity"],
                    f"POS Satış ({inv_no}) - {final_party} [{payment_method}]" + (" [Toptan]" if ln["wholesale_applied"] else ""),
                    actor_user, warehouse_id=warehouse_id,
                )
                conn.execute("UPDATE stock_movements SET unit_cost = ?, unit_sale = ? WHERE id = ?", (ucost_tl, eff_sale_net, mid))

            if payment_method == "Veresiye" and cust:
                prev_bal, new_bal = round(float(cust["balance"]), 2), round(float(cust["balance"]) + calc["grand_total"], 2)
                conn.execute("UPDATE customers SET balance = ?, updated_at = ? WHERE id = ?", (new_bal, ts, cust["id"]))
                self.db._log_audit_conn(conn, actor_user, actor_role, "Müşteri / Cari Yönetimi", cust["name"], f"Veresiye satış ({inv_no}): +{format_currency(calc['grand_total'])} | Bakiye: {format_currency(prev_bal)} -> {format_currency(new_bal)}")
            disc_info = f" | İndirim: -{format_currency(calc['discount_amount'])}" if calc["discount_amount"] > 0 else ""
            wh_info = f" | Toptan: {format_currency(calc['wholesale_savings'])}" if calc["wholesale_savings"] > 0 else ""
            self.db._log_audit_conn(conn, actor_user, actor_role, "POS Satış", inv_no, f"{final_party} | {len(calc['lines'])} kalem | Net: {format_currency(calc['grand_total'])} ({payment_method}){disc_info}{wh_info}")
            return inv_id, inv_no

    def cancel_or_return_invoice(
        self, invoice_id: int, return_quantities: Optional[Dict[int, float]],
        reason: str, actor_user: str, actor_role: str,
    ) -> Dict[str, Any]:
        """Tamamlanmış satış faturasını tam iptal eder veya seçilen satır miktarlarını kısmi iade alır.

        - İade edilen ürünler faturanın çıkış deposuna Müşteri İadesi hareketi olarak geri eklenir.
        - Satış Veresiye ise iade tutarı müşterinin cari borç bakiyesinden otomatik düşülür.
        - Fatura durumu 'Kısmi İade' veya 'İptal Edildi' olarak güncellenir ve denetim kaydı yazılır.
        """
        reason_clean = reason.strip() or "Müşteri talebi / kasa iadesi"
        _, _, ts = self._now_parts()
        rates = self.finance.get_exchange_rates()
        with self.db._connect() as conn:
            inv = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
            if not inv:
                raise ValueError("Satış faturası bulunamadı.")
            if inv["doc_type"] != "Satış":
                raise ValueError("Yalnızca Satış türündeki POS/satış belgeleri iptal veya iade edilebilir.")
            cur_status = inv["status"] if "status" in inv.keys() and inv["status"] else "Tamamlandı"
            if cur_status == "İptal Edildi":
                raise ValueError(f"{inv['invoice_no']} numaralı belge zaten tamamen iptal edilmiş.")

            items = [dict(r) for r in conn.execute("SELECT * FROM invoice_items WHERE invoice_id = ? ORDER BY id ASC", (invoice_id,)).fetchall()]
            if not items:
                raise ValueError("Faturada iade edilecek ürün kalemi bulunamadı.")

            # Çıkış deposunu bul (silindiyse varsayılan depoya dön)
            wh = conn.execute("SELECT id, name FROM warehouses WHERE LOWER(name) = LOWER(?)", (inv["warehouse_name"],)).fetchone()
            if not wh:
                wh = self.db._get_default_wh(conn)
            wh_id = wh["id"] if wh else None
            wh_name = wh["name"] if wh else inv["warehouse_name"]

            # Kasa indirimi varsa satır toplamlarına oransal dağıt
            gross_lines_total = sum(float(it["line_total"]) for it in items)
            grand_total = float(inv["grand_total"])
            prev_refunded = float(inv["refunded_amount"] or 0.0)
            ratio = (grand_total / gross_lines_total) if gross_lines_total > 0 else 1.0

            plan: List[Tuple[Dict[str, Any], float, float]] = []
            for it in items:
                qty = float(it["quantity"])
                already = float(it.get("returned_qty") or 0.0)
                remaining = round(max(0.0, qty - already), 3)
                if return_quantities is None:
                    req = remaining
                else:
                    req = round(float(return_quantities.get(int(it["id"]), 0.0)), 3)
                if req < 0:
                    raise ValueError(f"'{it['product_name']}' için iade miktarı negatif olamaz.")
                if req > remaining + 1e-6:
                    raise ValueError(
                        f"'{it['product_name']}' için iade miktarı kalan miktardan fazla olamaz "
                        f"(Kalan: {format_qty_with_unit(remaining, it['unit'])})."
                    )
                if req > 1e-9:
                    frac = (req / qty) if qty > 0 else 0.0
                    line_ref = round(float(it["line_total"]) * frac * ratio, 2)
                    plan.append((it, req, line_ref))

            if not plan:
                raise ValueError("İade veya iptal edilecek en az bir ürün miktarı seçmelisiniz.")

            remaining_refundable = round(max(0.0, grand_total - prev_refunded), 2)
            # Tüm kalan satırlar dönüyorsa kuruş yuvarlama farkını tam kapat
            all_remaining_selected = all(
                abs(
                    (float(it.get("returned_qty") or 0.0) + next((r for x, r, _ in plan if x["id"] == it["id"]), 0.0))
                    - float(it["quantity"])
                ) <= 1e-4
                for it in items
            )
            refund_total = remaining_refundable if all_remaining_selected else round(min(remaining_refundable, sum(lr for _, _, lr in plan)), 2)

            returned_lines: List[Dict[str, Any]] = []
            for it, rqty, line_ref in plan:
                new_ret = round(float(it.get("returned_qty") or 0.0) + rqty, 3)
                conn.execute("UPDATE invoice_items SET returned_qty = ? WHERE id = ?", (new_ret, it["id"]))
                pid = it.get("product_id")
                if pid:
                    prod = conn.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
                    if prod:
                        cur_code = prod["currency"] if "currency" in prod.keys() and prod["currency"] else "TL"
                        ucost_tl = self.finance.to_tl(prod["purchase_price"], cur_code, rates)
                        eff_sale_net = round(float(it["unit_price_excl_vat"]) * ratio, 2)
                        mid, _ = self.db._apply_movement_conn(
                            conn, pid, MOV_RETURN, rqty,
                            f"Satış İptal/İade ({inv['invoice_no']}) - {reason_clean}",
                            actor_user, warehouse_id=wh_id,
                        )
                        conn.execute("UPDATE stock_movements SET unit_cost = ?, unit_sale = ? WHERE id = ?", (ucost_tl, eff_sale_net, mid))
                returned_lines.append({
                    "sku": it["sku"], "barcode": it["barcode"], "product_name": it["product_name"],
                    "unit": it["unit"], "returned_qty": rqty, "refund_amount": line_ref,
                    "unit_price_excl_vat": it["unit_price_excl_vat"], "vat_rate": it["vat_rate"],
                })

            new_total_refunded = round(min(grand_total, prev_refunded + refund_total), 2)
            new_status = "İptal Edildi" if all_remaining_selected else "Kısmi İade"
            merged_reason = f"{inv['cancel_reason']} | {reason_clean}".strip(" |") if inv["cancel_reason"] else reason_clean
            conn.execute(
                "UPDATE invoices SET status = ?, refunded_amount = ?, cancel_reason = ?, cancelled_at = ? WHERE id = ?",
                (new_status, new_total_refunded, merged_reason[:300], ts, invoice_id),
            )

            cust_credited = 0.0
            new_cust_bal: Optional[float] = None
            cust_id = inv["customer_id"] if "customer_id" in inv.keys() else None
            if inv["payment_method"] == "Veresiye" and cust_id and refund_total > 0:
                cust = conn.execute("SELECT id, name, balance FROM customers WHERE id = ?", (cust_id,)).fetchone()
                if cust:
                    prev_bal = round(float(cust["balance"]), 2)
                    cust_credited = round(min(prev_bal, refund_total), 2)
                    new_cust_bal = round(max(0.0, prev_bal - refund_total), 2)
                    conn.execute("UPDATE customers SET balance = ?, updated_at = ? WHERE id = ?", (new_cust_bal, ts, cust["id"]))
                    self.db._log_audit_conn(
                        conn, actor_user, actor_role, "Müşteri / Cari Yönetimi", cust["name"],
                        f"Satış İade Mahsubu ({inv['invoice_no']}): -{format_currency(refund_total)} | Bakiye: {format_currency(prev_bal)} -> {format_currency(new_cust_bal)}",
                    )

            self.db._log_audit_conn(
                conn, actor_user, actor_role, "Satış İptal / İade", inv["invoice_no"],
                f"Durum: {new_status} | Depo: {wh_name} | {len(returned_lines)} kalem | İade Tutarı: {format_currency(refund_total)} | Neden: {reason_clean}",
            )
            return {
                "invoice_id": invoice_id, "invoice_no": inv["invoice_no"], "status": new_status,
                "warehouse_name": wh_name, "refund_amount": refund_total, "total_refunded": new_total_refunded,
                "returned_lines": returned_lines, "customer_credited": cust_credited,
                "new_customer_balance": new_cust_bal, "reason": reason_clean, "returned_at": ts,
            }

    # 2. Satın Alma Siparişleri & Tedarikçi Carisi
    @staticmethod
    def _next_po_no(conn) -> str:
        yr = datetime.now().strftime("%Y")
        seq = conn.execute("SELECT COUNT(*) FROM purchase_orders WHERE order_no LIKE ?", (f"SAS-{yr}-%",)).fetchone()[0] + 1
        while conn.execute("SELECT 1 FROM purchase_orders WHERE order_no = ?", (f"SAS-{yr}-{seq:04d}",)).fetchone():
            seq += 1
        return f"SAS-{yr}-{seq:04d}"

    def create_purchase_order(self, supplier_id: Optional[int], supplier_name: str, warehouse_id: int, items: List[Dict[str, Any]], notes: str, actor_user: str, actor_role: str) -> Tuple[int, str]:
        if not items:
            raise ValueError("Sipariş kalemi boş bırakılamaz.")
        rates = self.finance.get_exchange_rates()
        d, t, ts = self._now_parts()
        with self.db._connect() as conn:
            wh = conn.execute("SELECT * FROM warehouses WHERE id = ?", (warehouse_id,)).fetchone()
            if not wh:
                raise ValueError("Hedef depo bulunamadı.")
            sup = conn.execute("SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone() if supplier_id else None
            if not sup and supplier_name.strip():
                sup = conn.execute("SELECT * FROM suppliers WHERE LOWER(company_name) = LOWER(?)", (supplier_name.strip(),)).fetchone()
            if not sup:
                raise ValueError("Sipariş oluşturmak için ürünün kayıtlı bir tedarikçisi seçilmelidir.")
            resolved, sub_t, vat_t, grand_t = [], 0.0, 0.0, 0.0
            for it in items:
                pid, qty = int(it["product_id"]), float(it["quantity"])
                prod = conn.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone()
                if not prod or qty <= 0:
                    raise ValueError("Geçersiz sipariş kalemi.")
                cur = prod["currency"] if "currency" in prod.keys() and prod["currency"] else "TL"
                ucost = float(it["unit_cost"]) if it.get("unit_cost") is not None else self.finance.to_tl(prod["purchase_price"], cur, rates)
                s, v, tot = calc_vat_amounts(ucost, qty, prod["vat_rate"])
                sub_t += s; vat_t += v; grand_t += tot
                resolved.append((prod, qty, ucost, v, tot))
            po_no = self._next_po_no(conn)
            oid = conn.execute(
                """INSERT INTO purchase_orders (order_no, supplier_id, supplier_name, warehouse_id, warehouse_name, status,
                   subtotal_excl_vat, vat_total, total_amount, notes, created_by, order_date, order_time, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, 'Bekliyor', ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (po_no, sup["id"], sup["company_name"], wh["id"], wh["name"], round(sub_t, 2), round(vat_t, 2), round(grand_t, 2), notes.strip(), actor_user, d, t, ts, ts),
            ).lastrowid
            for prod, qty, ucost, v, tot in resolved:
                conn.execute(
                    """INSERT INTO purchase_order_items (order_id, product_id, sku, barcode, product_name, unit, quantity,
                       unit_cost_excl_vat, vat_rate, vat_amount, line_total) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (oid, prod["id"], prod["sku"], prod["barcode"], prod["name"], prod["unit"], qty, ucost, prod["vat_rate"], v, tot),
                )
            self.db._log_audit_conn(conn, actor_user, actor_role, "Satın Alma Siparişi", po_no, f"Yeni sipariş ({sup['company_name']} -> {wh['name']}) | {len(resolved)} kalem | Tutar: {format_currency(grand_t)}")
            return oid, po_no

    def create_po_from_suggestion(self, suggestion: Dict[str, Any], warehouse_id: int, actor_user: str, actor_role: str) -> Tuple[int, str]:
        sup_name = (suggestion.get("supplier") or "").strip()
        if not sup_name:
            raise ValueError(f"'{suggestion['name']}' ürününün tanımlı tedarikçisi yok. Önce ürün kartından tedarikçi atayınız.")
        return self.create_purchase_order(
            suggestion.get("supplier_id"), sup_name, warehouse_id,
            [{"product_id": suggestion["id"], "quantity": suggestion["suggested_qty"]}],
            f"Otomatik sipariş önerisinden oluşturuldu ({suggestion.get('urgency', 'PLANLA')})", actor_user, actor_role,
        )

    def get_purchase_orders(self, status_filter: str = "Tümü", search: str = "") -> List[Dict[str, Any]]:
        with self.db._connect() as conn:
            rows = [dict(r) for r in conn.execute("SELECT o.*, (SELECT COUNT(*) FROM purchase_order_items i WHERE i.order_id = o.id) AS item_count FROM purchase_orders o ORDER BY o.id DESC").fetchall()]
        q = turkish_lower(search.strip())
        return [r for r in rows if (status_filter in ("", "Tümü") or r["status"] == status_filter) and (not q or any(q in turkish_lower(r.get(k, "")) for k in ("order_no", "supplier_name", "warehouse_name", "notes", "created_by")))]

    def get_purchase_order_detail(self, order_id: int) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        with self.db._connect() as conn:
            o = conn.execute("SELECT * FROM purchase_orders WHERE id = ?", (order_id,)).fetchone()
            if not o:
                raise ValueError("Satın alma siparişi bulunamadı.")
            return dict(o), [dict(r) for r in conn.execute("SELECT * FROM purchase_order_items WHERE order_id = ? ORDER BY id ASC", (order_id,)).fetchall()]

    def mark_purchase_order_received(self, order_id: int, actor_user: str, actor_role: str) -> None:
        _, _, ts = self._now_parts()
        with self.db._connect() as conn:
            o = conn.execute("SELECT * FROM purchase_orders WHERE id = ?", (order_id,)).fetchone()
            if not o or o["status"] != "Bekliyor":
                raise ValueError("Yalnızca 'Bekliyor' durumundaki mevcut siparişler teslim alınabilir.")
            items = conn.execute("SELECT * FROM purchase_order_items WHERE order_id = ?", (order_id,)).fetchall()
            if not items:
                raise ValueError("Sipariş kalemi bulunamadı.")
            wh_id = o["warehouse_id"] or (self.db._get_default_wh(conn)["id"] if self.db._get_default_wh(conn) else None)
            for it in items:
                if it["product_id"] and conn.execute("SELECT 1 FROM products WHERE id = ?", (it["product_id"],)).fetchone():
                    mid, _ = self.db._apply_movement_conn(conn, it["product_id"], MOV_PURCHASE, float(it["quantity"]), f"Sipariş Teslim Alındı ({o['order_no']}) - {o['supplier_name']}", actor_user, warehouse_id=wh_id)
                    conn.execute("UPDATE stock_movements SET unit_cost = ? WHERE id = ?", (float(it["unit_cost_excl_vat"]), mid))
            conn.execute("UPDATE purchase_orders SET status = 'Teslim Alındı', received_at = ?, updated_at = ? WHERE id = ?", (ts, ts, order_id))
            sup = conn.execute("SELECT * FROM suppliers WHERE id = ?", (o["supplier_id"],)).fetchone() if o["supplier_id"] else None
            if sup:
                conn.execute("UPDATE suppliers SET balance = ?, updated_at = ? WHERE id = ?", (round(float(sup["balance"]) + float(o["total_amount"]), 2), ts, sup["id"]))
            self.db._log_audit_conn(conn, actor_user, actor_role, "Satın Alma Siparişi", o["order_no"], f"Teslim Alındı -> {o['warehouse_name']} stoğu + Tedarikçi Carisi ({o['supplier_name']}): +{format_currency(o['total_amount'])}")

    def cancel_purchase_order(self, order_id: int, actor_user: str, actor_role: str) -> None:
        _, _, ts = self._now_parts()
        with self.db._connect() as conn:
            o = conn.execute("SELECT * FROM purchase_orders WHERE id = ?", (order_id,)).fetchone()
            if not o or o["status"] != "Bekliyor":
                raise ValueError("Yalnızca 'Bekliyor' durumundaki mevcut siparişler iptal edilebilir.")
            conn.execute("UPDATE purchase_orders SET status = 'İptal', updated_at = ? WHERE id = ?", (ts, order_id))
            self.db._log_audit_conn(conn, actor_user, actor_role, "Satın Alma Siparişi", o["order_no"], f"Sipariş iptal edildi ({o['supplier_name']}).")

    def get_supplier_by_id(self, supplier_id: int) -> Optional[Dict[str, Any]]:
        with self.db._connect() as conn:
            r = conn.execute("SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
            return dict(r) if r else None

    def record_supplier_payment(self, supplier_id: int, amount: float, payment_method: str, note: str, actor_user: str, actor_role: str) -> Tuple[int, float]:
        if amount <= 0:
            raise ValueError("Ödeme tutarı sıfırdan büyük olmalıdır.")
        d, t, ts = self._now_parts()
        with self.db._connect() as conn:
            s = conn.execute("SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
            if not s:
                raise ValueError("Tedarikçi bulunamadı.")
            prev_bal = round(float(s["balance"]), 2)
            if amount > prev_bal + 0.01:
                raise ValueError(f"Ödeme tutarı ({format_currency(amount)}) tedarikçiye olan borç bakiyesini ({format_currency(prev_bal)}) aşamaz.")
            new_bal = round(max(0.0, prev_bal - amount), 2)
            conn.execute("UPDATE suppliers SET balance = ?, updated_at = ? WHERE id = ?", (new_bal, ts, supplier_id))
            pid = conn.execute(
                "INSERT INTO supplier_payments (supplier_id, supplier_name, amount, payment_method, previous_balance, new_balance, note, username, payment_date, payment_time, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (supplier_id, s["company_name"], round(amount, 2), payment_method, prev_bal, new_bal, note.strip(), actor_user, d, t, ts),
            ).lastrowid
            self.db._log_audit_conn(conn, actor_user, actor_role, "Tedarikçi Ödemesi", s["company_name"], f"{format_currency(amount)} ({payment_method}) | Bakiye: {format_currency(prev_bal)} -> {format_currency(new_bal)}")
            return pid, new_bal

    def get_supplier_ledger(self, supplier_id: int) -> List[Dict[str, Any]]:
        with self.db._connect() as conn:
            s = conn.execute("SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
            if not s:
                return []
            pos = conn.execute("SELECT order_no, total_amount, order_date, order_time, warehouse_name FROM purchase_orders WHERE supplier_id = ? AND status = 'Teslim Alındı' ORDER BY order_date ASC, order_time ASC, id ASC", (supplier_id,)).fetchall()
            pays = conn.execute("SELECT id, amount, payment_method, note, payment_date, payment_time FROM supplier_payments WHERE supplier_id = ? ORDER BY payment_date ASC, payment_time ASC, id ASC", (supplier_id,)).fetchall()
        events = [
            {"sort": f"{po['order_date']} {po['order_time']}", "date": po["order_date"], "doc_no": po["order_no"], "kind": f"Sipariş Teslim ({po['warehouse_name']})", "debit": round(float(po["total_amount"]), 2), "credit": 0.0}
            for po in pos
        ] + [
            {"sort": f"{py['payment_date']} {py['payment_time']}", "date": py["payment_date"], "doc_no": f"ODM-{int(py['id']):05d}", "kind": f"Ödeme ({py['payment_method']})" + (f" - {py['note']}" if py["note"] else ""), "debit": 0.0, "credit": round(float(py["amount"]), 2)}
            for py in pays
        ]
        events.sort(key=lambda e: e["sort"])
        opening = round(float(s["balance"]) - sum(e["debit"] - e["credit"] for e in events), 2)
        ledger, running = [], 0.0
        if abs(opening) >= 0.01:
            running = opening
            ledger.append({"date": str(s["created_at"])[:10] or datetime.now().strftime("%Y-%m-%d"), "doc_no": "DEVIR", "kind": "Açılış Tedarikçi Bakiyesi", "debit": max(0.0, opening), "credit": abs(min(0.0, opening)), "balance": running})
        for ev in events:
            running = round(running + ev["debit"] - ev["credit"], 2)
            ev["balance"] = running
            ledger.append(ev)
        return ledger

    # 3. Tek Merkezli Bildirim Toplayıcı
    def collect_notifications(self, ai_engine: Any, is_admin: bool) -> List[Dict[str, Any]]:
        alerts: List[Dict[str, Any]] = []
        for p in self.db.get_products(critical_only=True):
            alerts.append({"category": "Kritik Stok", "severity": "critical", "icon": "📉", "title": f"Kritik Stok: {p['name']} ({p['sku']})",
                           "detail": f"Mevcut: {format_qty_with_unit(p['quantity'], p['unit'])} / Sınır: {format_qty(p['critical_level'], p['unit'])}", "target_page": "orders", "target_meta": {"product_id": p["id"]}})
        for ex in self.db.get_expiring_products(30):
            alerts.append({"category": "SKT Uyarısı", "severity": "critical" if ex["days_left"] <= 0 else "warning", "icon": "⏰",
                           "title": f"SKT: {ex['name']} (Lot: {ex['lot_number'] or '-'})",
                           "detail": f"SKT: {format_date_tr(ex['expiry_date'])} — {ex['expiry_status']} | Stok: {format_qty_with_unit(ex['quantity'], ex['unit'])}", "target_page": "dashboard", "target_meta": {"product_id": ex["id"]}})
        for c in self.finance.get_customers():
            if float(c["balance"]) > 0.01:
                alerts.append({"category": "Müşteri Borcu", "severity": "warning", "icon": "💳", "title": f"Veresiye Borç: {c['name']}",
                               "detail": f"Ödenmemiş Bakiye: {format_currency(c['balance'])} | Tel: {c.get('phone') or '-'}", "target_page": "customers", "target_meta": {"customer_id": c["id"]}})
        if is_admin and ai_engine is not None:
            try:
                ws, we = int(self.db.get_setting("work_start_hour", "8")), int(self.db.get_setting("work_end_hour", "20"))
                for an in ai_engine.detect_anomalies(work_start_hour=ws, work_end_hour=we)[:25]:
                    alerts.append({"category": "AI Anomali", "severity": "critical" if an["severity"] == "Yüksek" else "warning", "icon": "🚨",
                                   "title": f"Anomali ({an['anomaly_type']}): {an['target']}", "detail": f"{an['date_time']} | {an['username']} — {an['reason'][:95]}",
                                   "target_page": "admin", "target_meta": {"admin_tab": "🚨 Anomali Uyarıları"}})
            except Exception:
                pass
        alerts.sort(key=lambda a: 0 if a["severity"] == "critical" else 1)
        return alerts


# 4. İndirim ve Toptan Kademe Dökümlü Satış Fişi + e-Fatura (PDF & UBL-TR XML)
def _discount_label(invoice: Dict[str, Any]) -> str:
    dtype, dval = invoice.get("discount_type") or "", float(invoice.get("discount_value") or 0)
    if dtype == "Yüzde (%)" and dval > 0:
        return f"Kasa İndirimi (%{dval:g}):"
    return "Kasa İndirimi (Sabit):" if (dtype == "Sabit Tutar (₺)" and dval > 0) else "Kasa İndirimi:"


def _item_display_name(it: Dict[str, Any]) -> str:
    nm = str(it["product_name"])
    if it.get("wholesale_applied"):
        nm += f"<br/><font size='7' color='#0D9488'>Toptan Kademe (Liste: {format_currency(it.get('list_unit_price_excl_vat', it['unit_price_excl_vat']))})</font>"
    return nm


def _build_discount_summary_rows(invoice: Dict[str, Any], st_v, st_b, Paragraph, final_label: str) -> List[List[Any]]:
    wh_sav, disc_amt = float(invoice.get("wholesale_savings") or 0), float(invoice.get("discount_amount") or 0)
    gross_excl = float(invoice.get("gross_subtotal_excl_vat") or invoice["subtotal_excl_vat"])
    rows: List[List[Any]] = []
    if wh_sav > 0.005:
        rows.append([Paragraph("Toptan Kademe Avantajı:", st_v), Paragraph(f"-{format_currency(wh_sav)}", st_v)])
    if disc_amt > 0.005:
        rows.append([Paragraph("Brüt Ara Toplam (Hariç):", st_v), Paragraph(format_currency(gross_excl), st_v)])
        rows.append([Paragraph(_discount_label(invoice), st_b), Paragraph(f"<b>-{format_currency(disc_amt)}</b>", st_b)])
    rows.extend([
        [Paragraph("Net Ara Toplam (KDV Hariç):", st_b), Paragraph(format_currency(invoice["subtotal_excl_vat"]), st_v)],
        [Paragraph("Toplam KDV:", st_b), Paragraph(format_currency(invoice["vat_total"]), st_v)],
        [Paragraph(final_label, st_b), Paragraph(f"<b>{format_currency(invoice['grand_total'])}</b>", st_b)],
    ])
    return rows


def _pdf_ctx(filepath: str, pagesize, margin_mm: float):
    from reportlab.lib import colors as rl_colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    import reports

    reg, bold = reports._get_pdf_fonts()
    doc = SimpleDocTemplate(filepath, pagesize=pagesize, leftMargin=margin_mm * mm, rightMargin=margin_mm * mm, topMargin=margin_mm * mm, bottomMargin=margin_mm * mm)
    st = {
        "h": ParagraphStyle("cm_h", fontName=bold, fontSize=13, textColor=rl_colors.HexColor("#1E3A8A"), spaceAfter=2),
        "hc": ParagraphStyle("cm_hc", fontName=bold, fontSize=12.5, textColor=rl_colors.HexColor("#1E3A8A"), alignment=1, spaceAfter=2),
        "sc": ParagraphStyle("cm_sc", fontName=reg, fontSize=8.2, textColor=rl_colors.HexColor("#475569"), alignment=1, spaceAfter=6),
        "sr": ParagraphStyle("cm_sr", fontName=bold, fontSize=10, textColor=rl_colors.HexColor("#DC2626"), spaceAfter=8),
        "v": ParagraphStyle("cm_v", fontName=reg, fontSize=8.1, textColor=rl_colors.HexColor("#0F172A"), leading=10),
        "b": ParagraphStyle("cm_b", fontName=bold, fontSize=8.2, textColor=rl_colors.HexColor("#0F172A")),
        "th": ParagraphStyle("cm_th", fontName=bold, fontSize=7.9, textColor=rl_colors.white),
    }
    return doc, st, rl_colors, mm, Paragraph, Spacer, Table, TableStyle, reports


def export_sales_receipt_pdf(filepath: str, company_name: str, invoice: Dict[str, Any], items: List[Dict[str, Any]]) -> None:
    """Toptan fiyat avantajı ve kasa indirimini net gösteren kompakt POS Satış Fişi PDF'i oluşturur."""
    from reportlab.lib.pagesizes import A5

    doc, st, rl, mm, Paragraph, Spacer, Table, TableStyle, _ = _pdf_ctx(filepath, A5, 10)
    rows = [[Paragraph(h, st["th"]) for h in ("Ürün", "Miktar", "Birim (Hariç)", "Tutar (Dahil)")]] + [
        [Paragraph(_item_display_name(it), st["v"]), Paragraph(format_qty_with_unit(it["quantity"], it["unit"]), st["v"]),
         Paragraph(format_currency(it["unit_price_excl_vat"]), st["v"]), Paragraph(format_currency(it["line_total"]), st["v"])]
        for it in items
    ]
    tbl = Table(rows, colWidths=[56 * mm, 22 * mm, 24 * mm, 26 * mm], repeatRows=1)
    tbl.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), rl.HexColor("#1E3A8A")), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [rl.white, rl.HexColor("#F8FAFC")]), ("GRID", (0, 0), (-1, -1), 0.35, rl.HexColor("#CBD5E1")), ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5)]))
    stbl = Table(_build_discount_summary_rows(invoice, st["v"], st["b"], Paragraph, "ÖDENECEK GENEL TOPLAM:"), colWidths=[82 * mm, 46 * mm])
    stbl.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, rl.HexColor("#94A3B8")), ("BACKGROUND", (0, -1), (-1, -1), rl.HexColor("#DBEAFE")), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    doc.build([
        Paragraph(company_name, st["hc"]),
        Paragraph(f"SATIŞ FİŞİ  |  Belge No: {invoice['invoice_no']}  |  {format_date_tr(invoice['invoice_date'])} {invoice['invoice_time']}", st["sc"]),
        Paragraph(f"<b>Müşteri:</b> {invoice['party_name']}  |  <b>Ödeme:</b> {invoice['payment_method']}  |  <b>Kasiyer:</b> {invoice['username']}", st["v"]),
        Spacer(1, 6), tbl, Spacer(1, 8), stbl, Spacer(1, 8), Paragraph("Bizi tercih ettiğiniz için teşekkür ederiz.", st["sc"]),
    ])


def export_efatura_with_discount_pdf(filepath: str, company_name: str, invoice: Dict[str, Any], items: List[Dict[str, Any]], doc_kind: str = "e-Fatura") -> None:
    """KDV dökümü, toptan fiyat kademesi ve kasa indirimini net gösteren e-Fatura / e-İrsaliye PDF taslağı üretir."""
    from reportlab.lib.pagesizes import A4

    doc, st, rl, mm, Paragraph, Spacer, Table, TableStyle, reports = _pdf_ctx(filepath, A4, 14)
    belge_no = invoice["invoice_no"].replace("EFAT", "EIRS") if doc_kind == "e-İrsaliye" else invoice["invoice_no"]
    party_lbl = "Alıcı / Müşteri" if invoice["doc_type"] == "Satış" else "Tedarikçi / Satıcı"
    meta_tbl = Table([
        [Paragraph(f"<b>Düzenleyen Firma:</b><br/>{company_name}<br/>Depo: {invoice.get('warehouse_name', 'Ana Depo')}", st["v"]),
         Paragraph(f"<b>Belge Türü:</b> {doc_kind} Taslağı ({invoice['doc_type']})<br/><b>Belge No:</b> {belge_no}<br/><b>Tarih / Saat:</b> {format_date_tr(invoice['invoice_date'])} {invoice['invoice_time']}", st["v"])],
        [Paragraph(f"<b>{party_lbl}:</b><br/>{invoice['party_name']}<br/><b>VKN / TCKN:</b> {invoice['party_tax_no']}", st["v"]),
         Paragraph(f"<b>Ödeme Yöntemi:</b> {invoice['payment_method']}<br/><b>Düzenleyen Kullanıcı:</b> {invoice['username']}", st["v"])],
    ], colWidths=[91 * mm, 91 * mm])
    meta_tbl.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.7, rl.HexColor("#94A3B8")), ("INNERGRID", (0, 0), (-1, -1), 0.4, rl.HexColor("#CBD5E1")), ("BACKGROUND", (0, 0), (-1, -1), rl.HexColor("#F8FAFC")), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5), ("LEFTPADDING", (0, 0), (-1, -1), 6)]))

    item_rows = [[Paragraph(h, st["th"]) for h in ("#", "SKU / Barkod", "Mal / Hizmet Adı", "Miktar", "Birim (Hariç)", "KDV %", "KDV Tutarı", "Toplam (Dahil)")]] + [
        [Paragraph(str(i), st["v"]), Paragraph(f"{it['sku']}<br/>{it['barcode']}", st["v"]), Paragraph(_item_display_name(it), st["v"]),
         Paragraph(format_qty_with_unit(it["quantity"], it["unit"]), st["v"]), Paragraph(format_currency(it["unit_price_excl_vat"]), st["v"]),
         Paragraph(f"%{int(it['vat_rate'])}", st["v"]), Paragraph(format_currency(it["vat_amount"]), st["v"]), Paragraph(format_currency(it["line_total"]), st["v"])]
        for i, it in enumerate(items, 1)
    ]
    items_tbl = Table(item_rows, colWidths=[8 * mm, 30 * mm, 48 * mm, 20 * mm, 24 * mm, 13 * mm, 19 * mm, 20 * mm], repeatRows=1)
    items_tbl.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), rl.HexColor("#1E3A8A")), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [rl.white, rl.HexColor("#F8FAFC")]), ("GRID", (0, 0), (-1, -1), 0.4, rl.HexColor("#CBD5E1")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))

    vat_rows = [[Paragraph(h, st["b"]) for h in ("KDV Oranı", "Matrah (KDV Hariç)", "Hesaplanan KDV")]] + [
        [Paragraph(f"%{int(r)}", st["v"]), Paragraph(format_currency(m), st["v"]), Paragraph(format_currency(v), st["v"])]
        for r, m, v in reports._group_vat_summary(items)
    ]
    vat_tbl = Table(vat_rows, colWidths=[24 * mm, 34 * mm, 32 * mm])
    vat_tbl.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, rl.HexColor("#CBD5E1")), ("BACKGROUND", (0, 0), (-1, 0), rl.HexColor("#E2E8F0")), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    tot_tbl = Table(_build_discount_summary_rows(invoice, st["v"], st["b"], Paragraph, "GENEL TOPLAM (KDV Dahil):"), colWidths=[50 * mm, 34 * mm])
    tot_tbl.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, rl.HexColor("#94A3B8")), ("BACKGROUND", (0, -1), (-1, -1), rl.HexColor("#DBEAFE")), ("TOPPADDING", (0, 0), (-1, -1), 4.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5)]))

    bottom = Table([[vat_tbl, tot_tbl]], colWidths=[96 * mm, 86 * mm]); bottom.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story = [Paragraph(company_name, st["h"]), Paragraph(f"{doc_kind.upper()} TASLAĞI (MALİ DEĞERİ YOKTUR — ÖN İZLEME)", st["sr"]), meta_tbl, Spacer(1, 8), items_tbl, Spacer(1, 10), bottom, Spacer(1, 12)]
    if doc_kind == "e-İrsaliye":
        story.append(Paragraph(f"<b>Sevk Tarihi:</b> {format_date_tr(invoice['invoice_date'])} &nbsp;|&nbsp; <b>Teslim Eden:</b> ______________ &nbsp;|&nbsp; <b>Teslim Alan:</b> ______________", st["v"]))
    doc.build(story)


def export_ubl_with_discount_xml(filepath: str, company_name: str, invoice: Dict[str, Any], items: List[Dict[str, Any]], doc_kind: str = "e-Fatura") -> None:
    """UBL-TR uyumlu e-Fatura/e-İrsaliye XML taslağı üretir; uygulanan kasa indirimini AllowanceCharge olarak ekler."""
    import reports

    reports.export_ubl_xml(filepath, company_name, invoice, items, doc_kind)
    disc_amt, wh_sav = float(invoice.get("discount_amount") or 0), float(invoice.get("wholesale_savings") or 0)
    if doc_kind == "e-İrsaliye" or (disc_amt <= 0.005 and wh_sav <= 0.005):
        return
    ns_cbc = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
    ns_cac = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
    ET.register_namespace("cbc", ns_cbc); ET.register_namespace("cac", ns_cac)
    tree = ET.parse(filepath); root = tree.getroot()
    if disc_amt > 0.005:
        ac = ET.Element(f"{{{ns_cac}}}AllowanceCharge")
        ET.SubElement(ac, f"{{{ns_cbc}}}ChargeIndicator").text = "false"
        ET.SubElement(ac, f"{{{ns_cbc}}}AllowanceChargeReason").text = _discount_label(invoice).rstrip(":")
        ET.SubElement(ac, f"{{{ns_cbc}}}Amount", {"currencyID": "TRY"}).text = f"{disc_amt:.2f}"
        root.insert(8, ac)
        mon = root.find(f"{{{ns_cac}}}LegalMonetaryTotal")
        if mon is not None:
            ET.SubElement(mon, f"{{{ns_cbc}}}AllowanceTotalAmount", {"currencyID": "TRY"}).text = f"{disc_amt:.2f}"
    if wh_sav > 0.005:
        note_el = root.find(f"{{{ns_cbc}}}Note")
        if note_el is not None:
            note_el.text = (note_el.text or "") + f" | Toptan Kademe Avantajı: {wh_sav:.2f} TRY"
    try:
        ET.indent(tree, space="  ")
    except AttributeError:
        pass
    tree.write(filepath, encoding="utf-8", xml_declaration=True)


def export_return_receipt_pdf(
    filepath: str, company_name: str, invoice: Dict[str, Any],
    returned_lines: List[Dict[str, Any]], refund_amount: float, reason: str,
) -> None:
    """Satış iptali veya kısmi müşteri iadesi için kurumsal İade Fişi PDF çıktısı üretir."""
    from reportlab.lib.units import mm

    doc, st, rl, mm, Paragraph, Spacer, Table, TableStyle, _ = _pdf_ctx(filepath, (148 * mm, 210 * mm), 10)
    rows = [[Paragraph(h, st["th"]) for h in ("İade Edilen Ürün", "İade Miktar", "KDV %", "İade Tutarı")]] + [
        [Paragraph(f"{ln['product_name']} ({ln['sku']})", st["v"]),
         Paragraph(format_qty_with_unit(ln["returned_qty"], ln["unit"]), st["v"]),
         Paragraph(f"%{int(ln['vat_rate'])}", st["v"]),
         Paragraph(format_currency(ln["refund_amount"]), st["v"])]
        for ln in returned_lines
    ]
    tbl = Table(rows, colWidths=[60 * mm, 26 * mm, 16 * mm, 26 * mm], repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), rl.HexColor("#991B1B")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [rl.white, rl.HexColor("#FEF2F2")]),
        ("GRID", (0, 0), (-1, -1), 0.35, rl.HexColor("#FECACA")),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
    ]))
    stbl = Table([
        [Paragraph("Orijinal Fatura Tutarı:", st["v"]), Paragraph(format_currency(invoice["grand_total"]), st["v"])],
        [Paragraph("Bu İşlemde İade Edilen:", st["b"]), Paragraph(format_currency(refund_amount), st["b"])],
        [Paragraph("Toplam Kümülatif İade:", st["v"]), Paragraph(format_currency(invoice.get("refunded_amount", refund_amount)), st["v"])],
    ], colWidths=[82 * mm, 46 * mm])
    stbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, rl.HexColor("#94A3B8")),
        ("BACKGROUND", (0, 1), (-1, 1), rl.HexColor("#FEE2E2")),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    doc.build([
        Paragraph(company_name, st["hc"]),
        Paragraph(f"SATIŞ İPTAL / İADE FİŞİ  |  Belge No: {invoice['invoice_no']}", st["sr"]),
        Paragraph(f"<b>Müşteri:</b> {invoice['party_name']}  |  <b>Ödeme:</b> {invoice['payment_method']}  |  <b>Durum:</b> {invoice.get('status', 'İade')}", st["v"]),
        Paragraph(f"<b>İade Nedeni:</b> {reason or '-'}  |  <b>Tarih:</b> {datetime.now().strftime('%d.%m.%Y %H:%M')}", st["v"]),
        Spacer(1, 6), tbl, Spacer(1, 8), stbl, Spacer(1, 8),
        Paragraph("İade edilen ürünler depo stoğuna geri işlenmiştir.", st["sc"]),
    ])

