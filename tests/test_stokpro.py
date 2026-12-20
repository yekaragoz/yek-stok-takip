# -*- coding: utf-8 -*-
"""StokPro Kurumsal — Kalıcı Otomatik Test Paketi (unittest & pytest uyumlu).

Çalıştırma:
    python -m unittest discover tests -v
    veya:
    pytest -v
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
import urllib.error
import urllib.request

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

from analytics import LocalAIAnalytics
from app_logger import get_logger, read_recent_logs, setup_logging
from commerce import CommerceService, export_return_receipt_pdf
from database import DatabaseManager
from demo_data import load_rich_demo_data, reset_database
from desktop_extras import ensure_image_column
from finance import FinanceService
from integrations import IntegrationManager
from lan_sync import LanSyncServer, test_remote_lan_server
from models import (
    DEFAULT_ADMIN_PASS,
    DEFAULT_ADMIN_USER,
    DEFAULT_STAFF_PASS,
    DEFAULT_STAFF_USER,
    ROLE_ADMIN,
    ROLE_STAFF,
    hash_password,
    verify_password,
)
from thermal_printer import (
    ESC_CASH_DRAWER_PIN2,
    ESC_CUT_PARTIAL,
    ESC_INIT,
    PAPER_WIDTHS,
    ThermalPrinterService,
    build_escpos_receipt,
    render_receipt_text,
)


class StokProTestSuite(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="stokpro_unit_")
        self.db_path = os.path.join(self.tmp, "test.db")
        self.db = DatabaseManager(self.db_path)
        ensure_image_column(self.db)
        self.finance = FinanceService(self.db)
        self.commerce = CommerceService(self.db, self.finance)
        self.ai = LocalAIAnalytics(self.db)
        self.printer = ThermalPrinterService(self.db)
        self.integrations = IntegrationManager(self.db)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_01_sqlite_wal_mode_and_auth_pbkdf2_upgrade(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            mode = conn.execute("PRAGMA journal_mode;").fetchone()[0].lower()
            self.assertEqual(mode, "wal")

        # Varsayılan admin & personel girişi + PBKDF2 formatı
        admin, err = self.db.authenticate(DEFAULT_ADMIN_USER, DEFAULT_ADMIN_PASS)
        self.assertEqual(err, "")
        self.assertIsNotNone(admin)
        self.assertEqual(admin["role"], ROLE_ADMIN)

        # Eski düz SHA-256 kaydı girişte otomatik tuzlanmış PBKDF2'ye yükseltilmeli
        legacy_sha = hashlib.sha256(b"eskiSifre99").hexdigest()
        self.assertTrue(verify_password("eskiSifre99", legacy_sha))
        with self.db._connect() as conn:
            conn.execute("UPDATE users SET password_hash = ? WHERE username = ?", (legacy_sha, DEFAULT_STAFF_USER))
        staff, err2 = self.db.authenticate(DEFAULT_STAFF_USER, "eskiSifre99")
        self.assertEqual(err2, "")
        self.assertEqual(staff["role"], ROLE_STAFF)
        with self.db._connect() as conn:
            upgraded = conn.execute("SELECT password_hash FROM users WHERE username = ?", (DEFAULT_STAFF_USER,)).fetchone()["password_hash"]
        self.assertTrue(upgraded.startswith("pbkdf2_sha256$"))
        self.assertEqual(len(upgraded.split("$")), 4)

        # Personel kritik yönetici işlemini yapamamalı (RBAC)
        prods = self.db.get_products()
        with self.assertRaises(PermissionError):
            self.db.delete_product(prods[0]["id"], DEFAULT_STAFF_USER, ROLE_STAFF)

    def test_02_pos_sale_partial_return_and_full_cancel_with_veresiye(self) -> None:
        prods = self.db.get_products()
        p = next(x for x in prods if float(x["quantity"]) >= 5)
        wh = self.db.get_warehouses()[0]
        cid = self.finance.add_customer("Test Cari A.Ş.", "05551112233", "İstanbul", "1234567890", "", "admin", ROLE_ADMIN)
        qty_before = float(p["quantity"])

        # Veresiye + %10 kasa indirimli POS satışı
        inv_id, inv_no = self.commerce.create_pos_sale_advanced(
            [{"product_id": p["id"], "quantity": 4}],
            wh["id"], cid, "", "", "Veresiye", "Yüzde (%)", 10.0, "admin", ROLE_ADMIN,
        )
        inv, items = self.db.get_invoice_detail(inv_id)
        self.assertEqual(inv["status"], "Tamamlandı")
        self.assertAlmostEqual(float(self.db.get_product_by_id(p["id"])["quantity"]), qty_before - 4, places=2)
        bal_after_sale = float(self.finance.get_customer_by_id(cid)["balance"])
        self.assertAlmostEqual(bal_after_sale, float(inv["grand_total"]), places=2)

        # 1) Kısmi İade (1 adet)
        res_part = self.commerce.cancel_or_return_invoice(inv_id, {items[0]["id"]: 1}, "1 adet arızalı", "admin", ROLE_ADMIN)
        self.assertEqual(res_part["status"], "Kısmi İade")
        self.assertAlmostEqual(float(self.db.get_product_by_id(p["id"])["quantity"]), qty_before - 3, places=2)
        self.assertLess(float(self.finance.get_customer_by_id(cid)["balance"]), bal_after_sale)

        # Kalan miktardan fazla iade engellenmeli
        with self.assertRaises(ValueError):
            self.commerce.cancel_or_return_invoice(inv_id, {items[0]["id"]: 5}, "Fazla iade", "admin", ROLE_ADMIN)

        # 2) Kalanların Tam İptali
        res_full = self.commerce.cancel_or_return_invoice(inv_id, None, "Kalan iptal", "admin", ROLE_ADMIN)
        self.assertEqual(res_full["status"], "İptal Edildi")
        self.assertAlmostEqual(float(self.db.get_product_by_id(p["id"])["quantity"]), qty_before, places=2)
        self.assertAlmostEqual(float(self.finance.get_customer_by_id(cid)["balance"]), 0.0, places=2)

        # Zaten iptal edilmiş belge tekrar iptal edilememeli
        with self.assertRaises(ValueError):
            self.commerce.cancel_or_return_invoice(inv_id, None, "Tekrar iptal", "admin", ROLE_ADMIN)

        # İade Fişi PDF (reportlab kuruluysa doğrula)
        try:
            import reportlab  # noqa: F401
            pdf_path = os.path.join(self.tmp, f"iade_{inv_no}.pdf")
            inv_latest, _ = self.db.get_invoice_detail(inv_id)
            export_return_receipt_pdf(pdf_path, "Test A.Ş.", inv_latest, res_full["returned_lines"], res_full["refund_amount"], res_full["reason"])
            self.assertTrue(os.path.isfile(pdf_path) and os.path.getsize(pdf_path) > 500)
        except ImportError:
            pass

    def test_03_thermal_printer_escpos_and_preview(self) -> None:
        invs = self.db.get_invoices("Satış")
        inv, items = self.db.get_invoice_detail(invs[0]["id"])
        txt80 = render_receipt_text("StokPro Test A.Ş.", inv, items, PAPER_WIDTHS[0])
        txt58 = render_receipt_text("StokPro Test A.Ş.", inv, items, PAPER_WIDTHS[1])
        self.assertIn(inv["invoice_no"], txt80)
        self.assertTrue(all(len(ln) <= 32 for ln in txt58.splitlines()))

        raw = build_escpos_receipt("StokPro Test A.Ş.", inv, items, PAPER_WIDTHS[0], auto_cut=True, open_drawer=True)
        self.assertTrue(raw.startswith(ESC_INIT))
        self.assertIn(ESC_CASH_DRAWER_PIN2, raw)
        self.assertTrue(raw.endswith(ESC_CUT_PARTIAL))

        # Önizleme modunda çökmeden uyarı dönmeli
        ok, msg = self.printer.print_test_page("admin", ROLE_ADMIN)
        self.assertFalse(ok)
        self.assertIn("Önizleme", msg)

    def test_04_live_integrations_dry_run_and_payloads(self) -> None:
        feed = self.db.get_marketplace_feed("Trendyol")
        ty_res = self.integrations.push_marketplace_inventory("Trendyol", feed, "admin", ROLE_ADMIN)
        self.assertTrue(ty_res["ok"] and not ty_res["live"] and ty_res["count"] == len(feed))
        hb_res = self.integrations.push_marketplace_inventory("Hepsiburada", feed, "admin", ROLE_ADMIN)
        self.assertTrue(hb_res["ok"] and not hb_res["live"])

        inv, items = self.db.get_invoice_detail(self.db.get_invoices("Satış")[0]["id"])
        ef_res = self.integrations.send_invoice_to_integrator(inv, items, "e-Fatura", "admin", ROLE_ADMIN)
        self.assertTrue(ef_res["ok"] and ef_res["xml_bytes"] > 200)

    def test_05_lan_sync_server_auth_and_endpoints(self) -> None:
        srv = LanSyncServer(self.db, self.finance)
        srv.start(port=18765, host="127.0.0.1")
        try:
            # Yetkisiz istek 401 dönmeli
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen("http://127.0.0.1:18765/api/health", timeout=3)
            self.assertEqual(ctx.exception.code, 401)
            ctx.exception.close()

            # Yetkili sağlık & ürünler uç noktaları
            ok, msg = test_remote_lan_server("http://127.0.0.1:18765", srv.token)
            self.assertTrue(ok, msg)
            req = urllib.request.Request("http://127.0.0.1:18765/api/products", headers={"X-API-Token": srv.token})
            with urllib.request.urlopen(req, timeout=3) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            self.assertGreater(data["count"], 0)
        finally:
            srv.stop()

    def test_06_live_fx_demo_data_and_logger(self) -> None:
        setup_logging()
        get_logger("unit_test").info("Test log satırı")
        self.assertIn("Test log satırı", read_recent_logs(20))

        self.finance.set_live_rates(51.25, 55.40, persist=True)
        load_rich_demo_data(self.db, self.finance, self.commerce, "admin", ROLE_ADMIN)
        rates = self.finance.get_exchange_rates()
        self.assertAlmostEqual(rates["USD"], 51.25, places=2)
        self.assertAlmostEqual(rates["EUR"], 55.40, places=2)
        reset_database(self.db, self.finance, self.commerce, "admin", ROLE_ADMIN)
        self.assertAlmostEqual(self.finance.get_exchange_rates()["USD"], 51.25, places=2)

    def test_07_yek_branding_assets_and_legacy_name_migration(self) -> None:
        from branding import ensure_brand_assets
        from models import APP_DEVELOPER_FOOTER, APP_NAME, APP_SHORT_NAME

        self.assertEqual(APP_NAME, "YEK ERP | Akıllı Stok, POS ve Cari Yönetim Sistemi")
        self.assertEqual(APP_SHORT_NAME, "YEK ERP")
        self.assertEqual(APP_DEVELOPER_FOOTER, "Geliştirici: Yusuf Efe Karagöz")
        assets = ensure_brand_assets()
        self.assertTrue(os.path.isfile(assets["png"]))
        self.assertTrue(os.path.isfile(assets["ico"]))

        # Eski varsayılan adlar açılışta otomatik yeni SaaS adına taşınmalı
        for old_name in ("StokPro Kurumsal", "Yusuf Efe Karagöz'ün Stok Takip Programı"):
            self.db.set_setting("company_name", old_name)
            db2 = DatabaseManager(self.db_path)
            self.assertEqual(db2.get_company_name(), APP_NAME)

    def test_08_user_registration_and_tc_validation(self) -> None:
        from models import ROLE_STAFF, validate_tc_kimlik

        # Geçersiz TC Kimlik numaraları reddedilmeli
        for bad_tc in ("", "12345", "01234567890", "12345678901", "10000000145", "1000000014a"):
            with self.assertRaises(ValueError):
                validate_tc_kimlik(bad_tc)
        self.assertEqual(validate_tc_kimlik("10000000146"), "10000000146")

        base_payload = {
            "full_name": "Mehmet Kaya",
            "tc_no": "10000000146",
            "email": "mehmet@kayaticaret.com",
            "phone": "0532 111 22 33",
            "username": "mkaya_demo",
            "password": "StrongPass!26",
            "password_confirm": "StrongPass!26",
            "company_name": "Kaya Lojistik ve Ticaret A.Ş.",
            "company_address": "Organize Sanayi Bölgesi 4. Cadde No:18 İstanbul",
            "company_description": "Toptan gıda ve temizlik ürünleri dağıtım ve depolama",
        }

        # Zorunlu herhangi bir alan eksikse hata vermeli
        for req_key in ("full_name", "tc_no", "email", "phone", "username", "password", "company_name", "company_address", "company_description"):
            broken = dict(base_payload)
            broken[req_key] = ""
            with self.assertRaises(ValueError, msg=f"{req_key} boşken reddedilmeliydi"):
                self.db.register_user(broken)

        # Şifre uyuşmazlığı & geçersiz e-posta reddedilmeli
        bad_pwd = dict(base_payload, password_confirm="FarkliSifre!26")
        with self.assertRaises(ValueError):
            self.db.register_user(bad_pwd)
        bad_mail = dict(base_payload, email="gecersiz-mail")
        with self.assertRaises(ValueError):
            self.db.register_user(bad_mail)

        # Eksiksiz geçerli kayıt -> Personel rolüyle oluşmalı ve giriş yapabilmeli
        created = self.db.register_user(base_payload)
        self.assertEqual(created["role"], ROLE_STAFF)
        self.assertEqual(created["tc_no"], "10000000146")
        self.assertEqual(created["company_name"], base_payload["company_name"])

        authed, err = self.db.authenticate("mkaya_demo", "StrongPass!26")
        self.assertEqual(err, "")
        self.assertIsNotNone(authed)
        self.assertEqual(authed["role"], ROLE_STAFF)

        # Aynı kullanıcı adı, e-posta veya TC ile mükerrer kayıt engellenmeli
        with self.assertRaises(ValueError):
            self.db.register_user(dict(base_payload, email="baska@firma.com", tc_no="11111111110"))
        with self.assertRaises(ValueError):
            self.db.register_user(dict(base_payload, username="baska_user", tc_no="11111111110"))
        with self.assertRaises(ValueError):
            self.db.register_user(dict(base_payload, username="baska_user2", email="baska2@firma.com"))

        # Yönetici kullanıcı listesinde şirket detayları görünmeli
        users = self.db.get_users(ROLE_ADMIN)
        found = [u for u in users if u["username"] == "mkaya_demo"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["account_type"], "Bireysel / Şahıs")
        self.assertEqual(found[0]["company_address"], base_payload["company_address"])
        self.assertEqual(found[0]["company_description"], base_payload["company_description"])

        # Kurumsal (Ltd. / A.Ş.) 10 haneli resmi GİB VKN doğrulaması
        from models import ACCOUNT_TYPES, validate_vkn

        self.assertEqual(validate_vkn("1234567890"), "1234567890")
        for bad_vkn in ("", "12345", "1234567891", "10000000146"):
            with self.assertRaises(ValueError):
                validate_vkn(bad_vkn)

        corp_payload = dict(
            base_payload,
            account_type=ACCOUNT_TYPES[1],
            full_name="Selin Aydın",
            tc_no="1234567890",
            email="selin@aydinteknoloji.com.tr",
            username="selin_as",
            company_name="Aydın Teknoloji A.Ş.",
        )
        # Kurumsal seçiliyken 11 haneli TCKN reddedilmeli
        with self.assertRaises(ValueError):
            self.db.register_user(dict(corp_payload, tc_no="11111111110"))
        # Bireysel seçiliyken 10 haneli VKN reddedilmeli
        with self.assertRaises(ValueError):
            self.db.register_user(dict(corp_payload, account_type=ACCOUNT_TYPES[0], tc_no="1234567890"))
        # Geçerli 10 haneli VKN ile Kurumsal kayıt başarılı olmalı
        corp_u = self.db.register_user(corp_payload)
        self.assertEqual(corp_u["account_type"], ACCOUNT_TYPES[1])
        self.assertEqual(corp_u["tc_no"], "1234567890")
        self.assertEqual(corp_u["role"], ROLE_STAFF)
        # Mükerrer VKN engellenmeli
        with self.assertRaises(ValueError):
            self.db.register_user(dict(corp_payload, username="selin_as2", email="selin2@aydinteknoloji.com.tr"))


if __name__ == "__main__":
    unittest.main()
