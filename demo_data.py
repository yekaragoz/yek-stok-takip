# -*- coding: utf-8 -*-
"""StokPro Kurumsal v4.4 — Sunum İçin Zengin Demo Verisi Yükleme ve Veritabanı Sıfırlama Modülü."""

from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any, Dict

from commerce import CommerceService
from database import DatabaseManager
from finance import FinanceService
from models import DEFAULT_COMPANY_NAME, DEFAULT_CRITICAL_LEVEL, MOV_PURCHASE, MOV_RETURN, MOV_SALE, MOV_WASTE, ROLE_ADMIN

_CLEAR_TABLES = (
    "purchase_order_items", "purchase_orders", "supplier_payments", "invoice_items", "invoices",
    "collections", "customers", "price_history", "production_runs", "bom_items", "bom_recipes",
    "stock_movements", "warehouse_stocks", "products", "suppliers", "warehouses", "audit_logs",
)


def _require_admin(actor_role: str, label: str) -> None:
    if actor_role != ROLE_ADMIN:
        raise PermissionError(f"{label} işlemi için Yönetici (Admin) yetkisi gereklidir.")


def _wipe_business_data(conn) -> None:
    """Kullanıcı hesaplarını (users) koruyarak tüm stok, cari, hareket, sipariş ve analiz tablolarını temizler."""
    for tbl in _CLEAR_TABLES:
        try:
            conn.execute(f"DELETE FROM {tbl}")
        except Exception:
            pass


def reset_database(db: DatabaseManager, finance: FinanceService, commerce: CommerceService, actor_user: str, actor_role: str) -> Dict[str, Any]:
    """Veritabanını temiz başlangıç durumuna sıfırlar (mevcut kullanıcı hesapları ve güncel kurlar korunur)."""
    _require_admin(actor_role, "Veritabanını sıfırlama")
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    cur_rates = finance.get_exchange_rates()
    with db._connect() as conn:
        db._ensure_columns(conn, "products", [("image_path", "TEXT NOT NULL DEFAULT ''")])
        _wipe_business_data(conn)
        conn.execute("INSERT INTO warehouses (name, code, address, is_default, created_at) VALUES ('Ana Depo', 'ANA-01', 'Merkez Lojistik Deposu', 1, ?)", (ts,))
        for k, v in (("company_name", DEFAULT_COMPANY_NAME), ("default_critical_level", str(DEFAULT_CRITICAL_LEVEL)), ("usd_rate", f"{cur_rates['USD']:.4f}"), ("eur_rate", f"{cur_rates['EUR']:.4f}")):
            conn.execute("INSERT OR REPLACE INTO app_meta (key, value) VALUES (?, ?)", (k, v))
        db._log_audit_conn(conn, actor_user, actor_role, "Veritabanı Sıfırlama", "Tüm İş Verileri", "Stok, hareket, cari, sipariş ve fatura kayıtları temizlendi (kullanıcılar korundu).")
    return {"status": "reset_ok"}


def load_rich_demo_data(db: DatabaseManager, finance: FinanceService, commerce: CommerceService, actor_user: str, actor_role: str) -> Dict[str, int]:
    """Son 90 güne yayılmış satışlar, SKT/kritik/ölü stoklar, anomaliler, cari bakiyeler ve siparişlerle tam demo yükler."""
    _require_admin(actor_role, "Zengin demo verisi yükleme")
    rng, now = random.Random(2026), datetime.now()
    ts_now = now.strftime("%Y-%m-%d %H:%M:%S")
    old_ts = (now - timedelta(days=95)).strftime("%Y-%m-%d %H:%M:%S")
    iso = lambda days: (now + timedelta(days=days)).strftime("%Y-%m-%d")
    live_rates = finance.get_exchange_rates()

    with db._connect() as conn:
        db._ensure_columns(conn, "products", [("image_path", "TEXT NOT NULL DEFAULT ''")])
        _wipe_business_data(conn)
        for k, v in (("usd_rate", f"{live_rates['USD']:.4f}"), ("eur_rate", f"{live_rates['EUR']:.4f}"), ("work_start_hour", "8"), ("work_end_hour", "20")):
            conn.execute("INSERT OR REPLACE INTO app_meta (key, value) VALUES (?, ?)", (k, v))

        wh_ids: Dict[str, int] = {}
        for nm, cd, ad, df in (
            ("Ana Depo", "ANA-01", "İkitelli OSB Lojistik Merkezi, İstanbul", 1),
            ("Şube Depo", "SBE-02", "Kadıköy Merkez Mağaza Deposu, İstanbul", 0),
            ("Soğuk Hava Deposu", "SOG-03", "Gebze Soğuk Zincir Tesisi, Kocaeli", 0),
        ):
            wh_ids[nm] = conn.execute("INSERT INTO warehouses (name, code, address, is_default, created_at) VALUES (?, ?, ?, ?, ?)", (nm, cd, ad, df, ts_now)).lastrowid

        sup_ids: Dict[str, int] = {}
        for co, ct, ph, em, nt, bal in (
            ("TeknoMax Dağıtım A.Ş.", "Murat Kaya", "0212 555 10 10", "satis@teknomax.com.tr", "Elektronik ana distribütör", 24800.0),
            ("Anadolu Gıda Tedarik", "Ayşe Demir", "0312 444 20 20", "siparis@anadolugida.com", "Haftalık gıda sevkiyatı", 11450.0),
            ("Nordic Kozmetik Ltd.", "Selin Arslan", "0216 333 30 30", "info@nordickozmetik.com", "Cilt bakım ve parfümeri", 6900.0),
            ("Marmara Ofis & Kırtasiye", "Kemal Yılmaz", "0212 222 40 40", "bayi@marmaraofis.com", "Kırtasiye ve sarf malzeme", 0.0),
            ("Ege Ambalaj & Hammadde", "Hakan Şahin", "0232 411 50 50", "satis@egeambalaj.com", "Üretim hammaddesi ve kutu", 4200.0),
        ):
            sup_ids[co] = conn.execute(
                "INSERT INTO suppliers (company_name, contact_person, phone, email, notes, balance, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (co, ct, ph, em, nt, bal, old_ts, ts_now),
            ).lastrowid
        conn.execute(
            "INSERT INTO supplier_payments (supplier_id, supplier_name, amount, payment_method, previous_balance, new_balance, note, username, payment_date, payment_time, created_at) VALUES (?, 'TeknoMax Dağıtım A.Ş.', 15000.0, 'Havale / EFT', 39800.0, 24800.0, 'Kısmi fatura ödemesi', ?, ?, '14:20:00', ?)",
            (sup_ids["TeknoMax Dağıtım A.Ş."], actor_user, iso(-12), ts_now),
        )

        # (bc, sku, name, brand, variant, cat, sup, unit, cur, vat, buy, sell, qty, crit, tgt, wmin, wpr, lot, sn, skt, wh, sh, mode)
        prod_specs = [
            ("869100000101", "ELK-101", "Kablosuz Mekanik Klavye", "KeyPro", "RGB Siyah", "Elektronik", "TeknoMax Dağıtım A.Ş.", "Adet", "USD", 20, 42.0, 68.0, 4, 10, 30, 10, 59.0, "LOT-ELK26A", "SN-KB101", "", "Ana Depo", "A-01", "fast"),
            ("869100000102", "ELK-102", "USB-C 65W Hızlı Şarj Adaptörü", "VoltX", "Beyaz", "Elektronik", "TeknoMax Dağıtım A.Ş.", "Adet", "USD", 20, 14.0, 24.5, 48, 12, 60, 10, 20.5, "LOT-ELK26B", "SN-CH204", "", "Ana Depo", "A-02", "fast"),
            ("869100000103", "ELK-103", "27\" IPS Monitör", "ViewPro", "QHD 144Hz", "Elektronik", "TeknoMax Dağıtım A.Ş.", "Adet", "EUR", 20, 185.0, 275.0, 14, 5, 18, 5, 250.0, "LOT-MON26", "SN-MN99", "", "Ana Depo", "A-03", "medium"),
            ("869200000201", "GDA-201", "Organik Filtre Kahve 1 Kg", "RoastLab", "Orta Kavrum", "Gıda", "Anadolu Gıda Tedarik", "Paket", "TL", 1, 290.0, 460.0, 5, 15, 45, 10, 410.0, "LOT-KHV09", "", iso(18), "Soğuk Hava Deposu", "S-01", "fast"),
            ("869200000202", "GDA-202", "Soğuk Sıkım Zeytinyağı 5L", "EgeAltın", "Natürel Sızma", "Gıda", "Anadolu Gıda Tedarik", "Litre", "TL", 1, 210.0, 340.0, 36, 12, 50, 15, 305.0, "LOT-ZYT25", "", iso(7), "Soğuk Hava Deposu", "S-02", "fast"),
            ("869200000203", "GDA-203", "Laktozsuz Barista Süt 1L", "SütPınar", "Koli 12x1L", "Gıda", "Anadolu Gıda Tedarik", "Litre", "TL", 1, 32.0, 52.0, 18, 10, 40, 20, 45.0, "LOT-SUT03", "", iso(-4), "Soğuk Hava Deposu", "S-03", "waste_high"),
            ("869300000301", "KZM-301", "Hyaluronik Nemlendirici Serum", "NordicSkin", "50 ml", "Kozmetik", "Nordic Kozmetik Ltd.", "Adet", "EUR", 20, 11.5, 21.0, 3, 10, 25, 10, 18.0, "LOT-SRM26", "", iso(24), "Şube Depo", "K-01", "fast"),
            ("869300000302", "KZM-302", "Güneş Koruyucu Krem SPF50", "NordicSkin", "100 ml", "Kozmetik", "Nordic Kozmetik Ltd.", "Adet", "TL", 20, 195.0, 360.0, 42, 8, 30, 12, 315.0, "LOT-GNS25", "", iso(140), "Şube Depo", "K-02", "dead"),
            ("869400000401", "KRT-401", "A4 Fotokopi Kağıdı 80g (500'lü)", "PaperOne", "Beyaz", "Kırtasiye", "Marmara Ofis & Kırtasiye", "Paket", "TL", 20, 105.0, 165.0, 75, 20, 100, 10, 145.0, "LOT-KGT26", "", "", "Ana Depo", "B-01", "fast"),
            ("869400000402", "KRT-402", "Lazer Yazıcı Toneri (Siyah)", "PrintMax", "XL 3000 Sayfa", "Kırtasiye", "Marmara Ofis & Kırtasiye", "Adet", "TL", 20, 420.0, 690.0, 19, 6, 20, 5, 620.0, "LOT-TNR24", "", "", "Ana Depo", "B-02", "dead"),
            ("869500000501", "HMD-501", "Özel Hediyelik Kraft Kutu", "EgePack", "30x20 cm", "Hammadde", "Ege Ambalaj & Hammadde", "Adet", "TL", 20, 28.0, 48.0, 90, 25, 120, 50, 39.0, "LOT-KTU26", "", "", "Ana Depo", "D-01", "medium"),
            ("869500000502", "HMD-502", "Çekirdek Kahve 250g (Ham)", "RoastLab", "Etiyopya", "Hammadde", "Anadolu Gıda Tedarik", "Paket", "TL", 1, 95.0, 150.0, 65, 15, 80, 0, 0.0, "LOT-CKR26", "", iso(180), "Ana Depo", "D-02", "medium"),
            ("869500000503", "MML-503", "Barista Premium Hediye Seti", "StokPro", "Özel Seri", "Mamul", "Ege Ambalaj & Hammadde", "Adet", "TL", 10, 240.0, 420.0, 16, 6, 25, 5, 375.0, "LOT-SET26", "", iso(150), "Şube Depo", "V-01", "medium"),
            ("869100000104", "ELK-104", "Gürültü Önleyici Kulaklık", "SoundCore", "Lacivert", "Elektronik", "TeknoMax Dağıtım A.Ş.", "Adet", "USD", 20, 58.0, 95.0, 2, 8, 22, 6, 84.0, "LOT-KLK26", "SN-HD88", "", "Şube Depo", "A-04", "fast"),
        ]
        prod_ids, prod_rows = {}, {}
        for s in prod_specs:
            bc, sku, nm, br, vr, cat, sup, unit, cur, vat, buy, sell, qty, crit, tgt, wmin, wpr, lot, sn, skt, wh_nm, sh, _ = s
            pid = conn.execute(
                """INSERT INTO products (barcode, sku, name, brand, variant, category, supplier, supplier_id, unit, conversion_unit, conversion_factor,
                   vat_rate, currency, purchase_price, sale_price, wholesale_min_qty, wholesale_price, quantity, critical_level, target_level,
                   lot_number, serial_number, expiry_date, image_path, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?)""",
                (bc, sku, nm, br, vr, cat, sup, sup_ids.get(sup), unit, vat, cur, buy, sell, wmin, wpr, qty, crit, tgt, lot, sn, skt, old_ts, ts_now),
            ).lastrowid
            prod_ids[sku] = pid
            prod_rows[sku] = {"id": pid, "barcode": bc, "sku": sku, "name": nm, "unit": unit, "cur": cur, "vat": vat, "buy": buy, "sell": sell, "qty": qty, "wh_id": wh_ids[wh_nm], "wh_nm": wh_nm}
            if qty >= 14 and wh_nm == "Ana Depo":
                q_sub = max(2, int(qty * 0.3))
                conn.execute("INSERT INTO warehouse_stocks (product_id, warehouse_id, shelf_location, quantity) VALUES (?, ?, ?, ?)", (pid, wh_ids["Ana Depo"], sh, qty - q_sub))
                conn.execute("INSERT INTO warehouse_stocks (product_id, warehouse_id, shelf_location, quantity) VALUES (?, ?, ?, ?)", (pid, wh_ids["Şube Depo"], "S-04", q_sub))
            else:
                conn.execute("INSERT INTO warehouse_stocks (product_id, warehouse_id, shelf_location, quantity) VALUES (?, ?, ?, ?)", (pid, wh_ids[wh_nm], sh, qty))
            for idx_st, (d_ago, mb, ms) in enumerate(((85, 0.84, 0.85), (55, 0.90, 0.91), (25, 0.95, 0.96), (4, 1.0, 1.0))):
                dt_s = iso(-d_ago)
                pb_p = round(buy * (0.80 if idx_st == 0 else (0.84, 0.90, 0.95)[idx_st - 1]), 2)
                ps_p = round(sell * (0.81 if idx_st == 0 else (0.85, 0.91, 0.96)[idx_st - 1]), 2)
                conn.execute("INSERT INTO price_history (product_id, product_name, currency, old_purchase_price, new_purchase_price, old_sale_price, new_sale_price, username, change_date, change_time, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'admin', ?, '10:30:00', ?)",
                             (pid, nm, cur, pb_p, round(buy * mb, 2), ps_p, round(sell * ms, 2), dt_s, f"{dt_s} 10:30:00"))

        rates, mov_count = {"TL": 1.0, "USD": float(live_rates["USD"]), "EUR": float(live_rates["EUR"])}, 0

        def add_mov(sku: str, mtype: str, direction: str, qty: float, d_ago: int, hhmm: str, user: str, note: str) -> None:
            nonlocal mov_count
            p, dt_d = prod_rows[sku], iso(-d_ago)
            conn.execute(
                """INSERT INTO stock_movements (product_id, barcode, product_name, movement_type, direction, quantity, unit,
                   previous_qty, new_qty, unit_cost, unit_sale, vat_rate, warehouse_id, warehouse_name, target_warehouse_name,
                   lot_number, serial_number, note, username, movement_date, movement_time, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', '', ?, ?, ?, ?, ?)""",
                (p["id"], p["barcode"], p["name"], mtype, direction, qty, p["unit"], max(0.0, p["qty"] + (qty if direction == "OUT" else -qty)), p["qty"],
                 round(p["buy"] * rates[p["cur"]], 2), round(p["sell"] * rates[p["cur"]], 2), p["vat"], p["wh_id"], p["wh_nm"], note, user, dt_d, f"{hhmm}:00", f"{dt_d} {hhmm}:00"),
            )
            mov_count += 1

        for s in prod_specs:
            sku, mode = s[1], s[22]
            if mode == "dead":
                add_mov(sku, MOV_PURCHASE, "IN", float(s[12]), 78, "11:15", "admin", "İlk tedarik girişi")
                continue
            add_mov(sku, MOV_PURCHASE, "IN", max(10.0, float(s[12]) + 15), 88, "09:45", "admin", "Dönem başı tedarik")
            add_mov(sku, MOV_PURCHASE, "IN", 14.0, 38, "10:20", "admin", "Stok takviyesi")
            for d_ago in range(84, 1, -(5 if mode == "fast" else 11)):
                q_s = (rng.randint(2, 5) if mode == "fast" else rng.randint(1, 3)) + (1 if d_ago <= 28 and mode == "fast" else 0)
                add_mov(sku, MOV_SALE, "OUT", float(q_s), d_ago, f"{rng.randint(10, 18):02d}:{rng.randint(10, 55):02d}", "personel" if rng.random() < 0.65 else "admin", "Müşteri satışı")
            if mode == "fast":
                add_mov(sku, MOV_RETURN, "IN", 1.0, 14, "15:10", "personel", "Müşteri iadesi")
            if mode == "waste_high":
                add_mov(sku, MOV_WASTE, "OUT", 12.0, 6, "16:40", "personel", "Soğuk zincir bozulması / fire")

        # Şüpheli AI Anomali kayıtları (yüksek ani çıkış + mesai dışı gece işlemleri)
        add_mov("ELK-102", MOV_SALE, "OUT", 28.0, 3, "14:15", "personel", "Olağandışı yüksek tek seferlik çıkış")
        add_mov("ELK-101", MOV_WASTE, "OUT", 4.0, 2, "02:42", "personel", "Gece mesai dışı fire kaydı")
        add_mov("KZM-301", MOV_SALE, "OUT", 3.0, 1, "23:35", "personel", "Gece saatinde yetkisiz çıkış şüphesi")

        cust_ids: Dict[str, int] = {}
        for nm, ph, ad, tx, bal, nt in (
            ("Yıldız Teknoloji Ltd. Şti.", "0212 444 10 20", "Maslak Büyükdere Cad. No:42 İstanbul", "3240981234", 8450.0, "30 gün vadeli kurumsal müşteri"),
            ("Anadolu Kafe & Roastery", "0312 333 20 30", "Çankaya Tunalı Hilmi Cad. No:18 Ankara", "5120348971", 4120.0, "Haftalık toptan kahve alıcısı"),
            ("Boğaziçi Tasarım Stüdyosu", "0212 266 77 88", "Beşiktaş Barbaros Bulv. No:9 İstanbul", "6180452319", 2680.0, "Veresiye limit: 15.000 TL"),
            ("Ege Eczane & Dermokozmetik", "0232 421 15 15", "Alsancak Kıbrıs Şehitleri Cad. İzmir", "4098765432", 1950.0, "Kozmetik bayisi"),
            ("Marmara Ofis Kırtasiye", "0216 222 40 50", "Kadıköy Bağdat Cad. No:112 İstanbul", "7890123456", 0.0, "Peşin çalışan bayi"),
        ):
            cust_ids[nm] = conn.execute("INSERT INTO customers (name, phone, address, tax_no, balance, notes, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (nm, ph, ad, tx, bal, nt, old_ts, ts_now)).lastrowid

        inv_id = conn.execute(
            """INSERT INTO invoices (invoice_no, doc_type, customer_id, party_name, party_tax_no, payment_method, warehouse_name,
               gross_subtotal_excl_vat, discount_type, discount_value, discount_amount, wholesale_savings, subtotal_excl_vat, vat_total, grand_total, username, invoice_date, invoice_time, created_at)
               VALUES ('EFAT-2026-0001', 'Satış', ?, 'Anadolu Kafe & Roastery', '5120348971', 'Veresiye', 'Soğuk Hava Deposu',
               4100.0, 'Yüzde (%)', 5.0, 207.05, 500.0, 3895.0, 38.95, 3933.95, 'admin', ?, '11:45:00', ?)""",
            (cust_ids["Anadolu Kafe & Roastery"], iso(-5), ts_now),
        ).lastrowid
        conn.execute("INSERT INTO invoice_items (invoice_id, product_id, sku, barcode, product_name, unit, quantity, list_unit_price_excl_vat, wholesale_applied, unit_price_excl_vat, vat_rate, vat_amount, line_total) VALUES (?, ?, 'GDA-201', '869200000201', 'Organik Filtre Kahve 1 Kg', 'Paket', 10, 460.0, 1, 410.0, 1, 41.0, 4141.0)", (inv_id, prod_ids["GDA-201"]))
        conn.execute("INSERT INTO collections (customer_id, customer_name, amount, payment_method, previous_balance, new_balance, note, username, collection_date, collection_time, created_at) VALUES (?, 'Yıldız Teknoloji Ltd. Şti.', 3500.0, 'Havale / EFT', 11950.0, 8450.0, 'Kısmi cari tahsilat', 'admin', ?, '16:10:00', ?)", (cust_ids["Yıldız Teknoloji Ltd. Şti."], iso(-4), ts_now))

        po_data = [
            ("SAS-2026-0001", "TeknoMax Dağıtım A.Ş.", "Ana Depo", "Bekliyor", "ELK-101", 20.0, 1520.4, 20.0, "Kritik stok takviye siparişi", iso(-2), ""),
            ("SAS-2026-0002", "Nordic Kozmetik Ltd.", "Şube Depo", "Bekliyor", "KZM-301", 15.0, 453.1, 20.0, "Şube kozmetik yenileme siparişi", iso(-1), ""),
            ("SAS-2026-0003", "Anadolu Gıda Tedarik", "Soğuk Hava Deposu", "Teslim Alındı", "GDA-201", 25.0, 290.0, 1.0, "Aylık düzenli kahve tedariği", iso(-15), f"{iso(-13)} 13:25:00"),
        ]
        for po_no, s_nm, w_nm, st_t, sku, q_v, u_c, vr, nt, o_dt, rec_at in po_data:
            sub_v = round(q_v * u_c, 2); vat_v = round(sub_v * vr / 100.0, 2); tot_v = round(sub_v + vat_v, 2)
            oid = conn.execute(
                "INSERT INTO purchase_orders (order_no, supplier_id, supplier_name, warehouse_id, warehouse_name, status, subtotal_excl_vat, vat_total, total_amount, notes, created_by, order_date, order_time, received_at, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '10:00:00', ?, ?, ?)",
                (po_no, sup_ids[s_nm], s_nm, wh_ids[w_nm], w_nm, st_t, sub_v, vat_v, tot_v, nt, actor_user, o_dt, rec_at, ts_now, ts_now),
            ).lastrowid
            pr = prod_rows[sku]
            conn.execute("INSERT INTO purchase_order_items (order_id, product_id, sku, barcode, product_name, unit, quantity, unit_cost_excl_vat, vat_rate, vat_amount, line_total) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (oid, pr["id"], pr["sku"], pr["barcode"], pr["name"], pr["unit"], q_v, u_c, vr, vat_v, tot_v))

        rid = conn.execute("INSERT INTO bom_recipes (finished_product_id, notes, created_at) VALUES (?, 'Özel kurumsal hediye paketi reçetesi', ?)", (prod_ids["MML-503"], ts_now)).lastrowid
        conn.execute("INSERT INTO bom_items (recipe_id, material_product_id, quantity_per_unit) VALUES (?, ?, 1)", (rid, prod_ids["HMD-501"]))
        conn.execute("INSERT INTO bom_items (recipe_id, material_product_id, quantity_per_unit) VALUES (?, ?, 2)", (rid, prod_ids["HMD-502"]))
        conn.execute("INSERT INTO production_runs (recipe_id, finished_product_id, finished_product_name, quantity_produced, warehouse_name, note, username, run_date, run_time, created_at) VALUES (?, ?, 'Barista Premium Hediye Seti', 10, 'Ana Depo', 'Sunum demo üretimi', ?, ?, '15:00:00', ?)", (rid, prod_ids["MML-503"], actor_user, iso(-9), ts_now))
        db._log_audit_conn(conn, actor_user, actor_role, "Demo Veri Yükleme", "Zengin Demo Paketi", f"{len(prod_specs)} ürün, {mov_count} hareket (90 gün), {len(cust_ids)} müşteri, {len(sup_ids)} tedarikçi, {len(po_data)} sipariş yüklendi.")

    return {"products": len(prod_specs), "movements": mov_count, "customers": len(cust_ids), "suppliers": len(sup_ids), "purchase_orders": len(po_data)}
