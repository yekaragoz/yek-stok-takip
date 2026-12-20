# -*- coding: utf-8 -*-
"""YEK Stok Takip — 16 Modül + Gerçek ML Talep Tahmini + Hosting Performans Derinlik Testi."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, timedelta

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)


class Deep16ModulesAndAITest(unittest.TestCase):
    """Gerçek iş verisi girerek 16 modülün tamamını, ML tahmin derinliğini ve HTTP hız optimizasyonlarını doğrular."""

    def setUp(self) -> None:
        self.tmp_dir = tempfile.mkdtemp(prefix="yek_deep16_")
        self.db_path = os.path.join(self.tmp_dir, "deep_test.db")
        os.environ["YEK_DB_PATH"] = self.db_path
        import web_app.server as srv
        self.srv = srv
        if srv.svc is not None:
            try:
                srv.svc.fx_stream.stop()
            except Exception:
                pass
            srv.svc = None

        from fastapi.testclient import TestClient
        self.client_ctx = TestClient(srv.app, base_url="http://localhost", client=("127.0.0.1", 50123))
        self.client = self.client_ctx.__enter__()

        # Localhost yönetici olarak giriş yap
        r = self.client.post("/api/auth/login", json={"username": "yek_admin", "password": "YekAdmin!2026"})
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()
        self.assertTrue(data["can_admin"])
        self.hdr = {"Authorization": f"Bearer {data['token']}"}

    def tearDown(self) -> None:
        try:
            self.client_ctx.__exit__(None, None, None)
        except Exception:
            pass
        if self.srv.svc is not None:
            try:
                self.srv.svc.fx_stream.stop()
            except Exception:
                pass
            self.srv.svc = None
        os.environ.pop("YEK_DB_PATH", None)
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_hosting_performance_gzip_cache_and_health(self) -> None:
        # 1. GET & HEAD /api/health — hızlı yanıt + ML telemetrisi
        h_get = self.client.get("/api/health")
        self.assertEqual(h_get.status_code, 200)
        self.assertIn("x-response-time-ms", h_get.headers)
        self.assertIn("no-store", h_get.headers.get("cache-control", ""))
        hj = h_get.json()
        self.assertTrue(hj["ok"])
        self.assertEqual(hj["modules_count"], 16)
        self.assertTrue(hj["ml_active"], "scikit-learn ML motoru aktif olmalıdır")
        self.assertIn("Ridge", hj["ai_engine"])

        h_head = self.client.head("/api/health")
        self.assertEqual(h_head.status_code, 200)

        # 2. GZip sıkıştırma + Cache-Control doğrulaması
        js_resp = self.client.get("/static/pages_pro.js", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(js_resp.status_code, 200)
        self.assertEqual(js_resp.headers.get("content-encoding"), "gzip")
        self.assertIn("max-age=86400", js_resp.headers.get("cache-control", ""))

        # 3. Optimize edilmiş WebP Hero görseli (< 70 KB + uzun süreli önbellek)
        webp = self.client.get("/assets/hero_banner.webp")
        self.assertEqual(webp.status_code, 200)
        self.assertLess(len(webp.content), 75_000)
        self.assertIn("max-age=604800", webp.headers.get("cache-control", ""))

    def test_02_ai_ml_depth_rising_falling_steady_dead_and_anomalies(self) -> None:
        """Yapay zekanın basit ortalama değil, gerçek zaman serisi + backtest + anomali + NLP yaptığını kanıtlar."""
        s = self.srv.get_svc()
        wh_id = s.db.get_warehouses()[0]["id"]
        sup_id = s.db.add_supplier("Anadolu Tedarik A.Ş.", "Ali Bey", "05320001122", "ali@anadolu.com", "", "yek_admin", "Yönetici")

        def mk_prod(sku: str, name: str, qty: float, buy: float, sell: float, crit: int = 10) -> int:
            return s.db.add_product({
                "sku": sku, "barcode": f"86999{sku[-4:]}", "name": name, "category": "Elektronik",
                "brand": "YEKTest", "variant": "Standart", "supplier": "Anadolu Tedarik A.Ş.",
                "supplier_id": sup_id, "unit": "Adet", "purchase_price": buy, "sale_price": sell,
                "vat_rate": 20, "quantity": qty, "critical_level": crit, "target_level": 80,
                "warehouse_id": wh_id, "shelf_location": "A-01",
            }, "yek_admin", "Yönetici")

        p_rise = mk_prod("ML-1001", "Hızlı Büyüyen Akıllı Saat", 50, 400, 750, crit=15)
        p_fall = mk_prod("ML-1002", "Talep Azalan Eski Kablo", 120, 50, 95, crit=10)
        p_steady = mk_prod("ML-1003", "Düzenli Satan USB-C Adaptör", 60, 120, 240, crit=15)
        p_dead = mk_prod("ML-1004", "Hareketsiz Depo Ürünü", 40, 200, 350, crit=5)

        # Son 84 güne gerçek zaman serisi satış verisi ekle
        today = date.today()
        with s.db._connect() as conn:
            for d_ago in range(84, 0, -1):
                dt = (today - timedelta(days=d_ago)).strftime("%Y-%m-%d")
                week_num = (84 - d_ago) // 7  # 0..11
                dow = (today - timedelta(days=d_ago)).weekday()
                wk_boost = 1.4 if dow in (4, 5) else 1.0  # Cuma-Cumartesi yoğunluğu

                # 1) Artan talep: hafta 0'da ~1/gün -> hafta 11'de ~6/gün
                q_rise = round((1.0 + 0.45 * week_num) * wk_boost, 1)
                conn.execute(
                    """INSERT INTO stock_movements (product_id, barcode, product_name, movement_type, direction, quantity, unit,
                       previous_qty, new_qty, unit_cost, unit_sale, vat_rate, warehouse_id, warehouse_name, note, username,
                       movement_date, movement_time, created_at)
                       VALUES (?, '869991001', 'Hızlı Büyüyen Akıllı Saat', 'Satış', 'OUT', ?, 'Adet', 100, 95, 400, 750, 20, ?, 'Ana Depo', 'Gerçek satış', 'yek_personel', ?, '14:20:00', ?)""",
                    (p_rise, q_rise, wh_id, dt, f"{dt} 14:20:00"),
                )
                # 2) Azalan talep: hafta 0'da ~6/gün -> hafta 11'de ~1/gün
                q_fall = round(max(0.5, 6.2 - 0.48 * week_num), 1)
                conn.execute(
                    """INSERT INTO stock_movements (product_id, barcode, product_name, movement_type, direction, quantity, unit,
                       previous_qty, new_qty, unit_cost, unit_sale, vat_rate, warehouse_id, warehouse_name, note, username,
                       movement_date, movement_time, created_at)
                       VALUES (?, '869991002', 'Talep Azalan Eski Kablo', 'Satış', 'OUT', ?, 'Adet', 200, 195, 50, 95, 20, ?, 'Ana Depo', 'Gerçek satış', 'yek_personel', ?, '15:10:00', ?)""",
                    (p_fall, q_fall, wh_id, dt, f"{dt} 15:10:00"),
                )
                # 3) Düzenli sabit talep: her gün 3 adet
                conn.execute(
                    """INSERT INTO stock_movements (product_id, barcode, product_name, movement_type, direction, quantity, unit,
                       previous_qty, new_qty, unit_cost, unit_sale, vat_rate, warehouse_id, warehouse_name, note, username,
                       movement_date, movement_time, created_at)
                       VALUES (?, '869991003', 'Düzenli Satan USB-C Adaptör', 'Satış', 'OUT', 3, 'Adet', 100, 97, 120, 240, 20, ?, 'Ana Depo', 'Gerçek satış', 'yek_personel', ?, '11:30:00', ?)""",
                    (p_steady, wh_id, dt, f"{dt} 11:30:00"),
                )

            # Anomali enjeksiyonları: (a) Gece 03:15 ani çıkış, (b) %40 yüksek fire
            today_str = today.strftime("%Y-%m-%d")
            conn.execute(
                """INSERT INTO stock_movements (product_id, barcode, product_name, movement_type, direction, quantity, unit,
                   previous_qty, new_qty, unit_cost, unit_sale, vat_rate, warehouse_id, warehouse_name, note, username,
                   movement_date, movement_time, created_at)
                   VALUES (?, '869991003', 'Düzenli Satan USB-C Adaptör', 'Satış', 'OUT', 45, 'Adet', 60, 15, 120, 240, 20, ?, 'Ana Depo', 'Şüpheli gece çıkışı', 'yek_personel', ?, '03:15:00', ?)""",
                (p_steady, wh_id, today_str, f"{today_str} 03:15:00"),
            )
            conn.execute(
                """INSERT INTO stock_movements (product_id, barcode, product_name, movement_type, direction, quantity, unit,
                   previous_qty, new_qty, unit_cost, unit_sale, vat_rate, warehouse_id, warehouse_name, note, username,
                   movement_date, movement_time, created_at)
                   VALUES (?, '869991002', 'Talep Azalan Eski Kablo', 'Fire / Zayi', 'OUT', 40, 'Adet', 100, 60, 50, 95, 20, ?, 'Ana Depo', 'Hasarlı parti', 'yek_personel', ?, '16:00:00', ?)""",
                (p_fall, wh_id, today_str, f"{today_str} 16:00:00"),
            )

        # ML Tahmin API testi (Hibrit ML Ensemble)
        fc_resp = self.client.get("/api/forecast?mode=Hibrit%20(30%2B90g%20ML)&cover_days=30&safety_days=7", headers=self.hdr)
        self.assertEqual(fc_resp.status_code, 200, fc_resp.text)
        fc = fc_resp.json()
        by_sku = {r["sku"]: r for r in fc["rows"]}

        # Artan ürün: ML tahmini 90g basit ortalamanın belirgin şekilde ÜSTÜNDE olmalı!
        r_rise = by_sku["ML-1001"]
        self.assertEqual(r_rise["trend_label"], "↗ Artan")
        self.assertGreater(r_rise["predicted_daily_demand"], r_rise["daily_rate_90d"] * 1.15)
        self.assertGreaterEqual(r_rise["accuracy_pct"], 55.0)
        self.assertGreater(r_rise["safety_stock_qty"], 0)
        self.assertGreater(r_rise["reorder_point"], 0)
        self.assertEqual(len(r_rise["weekly_forecast"]), 4)
        self.assertTrue(all(v > 0 for v in r_rise["weekly_forecast"]))

        # Azalan ürün: ML tahmini 90g basit ortalamanın ALTINDA olmalı!
        r_fall = by_sku["ML-1002"]
        self.assertEqual(r_fall["trend_label"], "↘ Azalan")
        self.assertLess(r_fall["predicted_daily_demand"], r_fall["daily_rate_90d"])

        # Stabil ürün: XYZ sınıfı 'X', trend Stabil ve yüksek backtest doğruluğu (anomali Winsorization ile saptırmamalı!)
        r_steady = by_sku["ML-1003"]
        self.assertTrue(r_steady["abc_xyz"].endswith("X"))
        self.assertEqual(r_steady["trend_label"], "→ Stabil")
        self.assertGreater(r_steady["accuracy_pct"], 70.0)

        # Ölü ürün: Durağan & CZ
        r_dead = by_sku["ML-1004"]
        self.assertIsNone(r_dead["days_until_stockout"])
        self.assertEqual(r_dead["abc_xyz"], "CZ")

        # Export PDF & Excel doğrulaması
        self.assertTrue(self.client.get("/api/forecast/export/pdf", headers=self.hdr).content.startswith(b"%PDF"))
        self.assertEqual(self.client.get("/api/forecast/export/xlsx", headers=self.hdr).status_code, 200)

        # Anomali Tespiti: 3 tip anomalinin (Ani Çıkış + Yüksek Fire + Mesai Dışı) tamamı yakalanmalı!
        ano_resp = self.client.get("/api/anomalies?work_start=8&work_end=20&waste_pct=12", headers=self.hdr)
        self.assertEqual(ano_resp.status_code, 200)
        ano_types = {a["anomaly_type"] for a in ano_resp.json()["anomalies"]}
        self.assertIn("Ani Stok Çıkışı", ano_types)
        self.assertIn("Yüksek Fire Oranı", ano_types)
        self.assertIn("Mesai Dışı İşlem", ano_types)

        # Doğal Türkçe Akıllı Arama testleri
        s1 = self.client.get("/api/products?smart_q=en%20k%C3%A2rl%C4%B1%202%20%C3%BCr%C3%BCn", headers=self.hdr).json()
        self.assertEqual(s1["mode"], "smart")
        self.assertEqual(len(s1["products"]), 2)
        s2 = self.client.get("/api/products?smart_q=son%2030%20g%C3%BCnde%20en%20%C3%A7ok%20sat%C4%B1lan%202%20%C3%BCr%C3%BCn", headers=self.hdr).json()
        self.assertEqual(len(s2["products"]), 2)

    def test_03_all_16_modules_real_transaction_workflow(self) -> None:
        """Tüm 16 modülü gerçek veri girişi ve birbirine bağlı iş akışlarıyla uçtan uca doğrular."""
        # M9: Tedarikçi ekle
        r_sup = self.client.post("/api/suppliers", headers=self.hdr, json={"company_name": "Kuzey Toptan Ltd.", "contact_person": "Kemal", "phone": "02125554433", "email": "info@kuzey.com", "notes": "Hızlı teslimat"})
        self.assertEqual(r_sup.status_code, 200)
        sup_id = r_sup.json()["id"]

        # M6: Yeni Depo ekle
        r_wh = self.client.post("/api/warehouses", headers=self.hdr, json={"code": "SUBE-1", "name": "Kadıköy Şube Deposu", "address": "Kadıköy / İstanbul"})
        self.assertEqual(r_wh.status_code, 200)
        whs = self.client.get("/api/warehouses", headers=self.hdr).json()
        main_wh, branch_wh = whs[0]["id"], whs[-1]["id"]

        # M5: Ürünler (TL + USD, toptan kademe, ham madde + mamul)
        p_raw_a = self.client.post("/api/products", headers=self.hdr, json={
            "barcode": "8697000000011", "sku": "HAM-A", "name": "Ham Kumaş", "category": "Tekstil",
            "brand": "Kuzey", "supplier": "Kuzey Toptan Ltd.", "supplier_id": sup_id, "unit": "Adet",
            "purchase_price": 40, "sale_price": 80, "vat_rate": 20, "quantity": 50, "critical_level": 10,
            "target_level": 60, "warehouse_id": main_wh, "shelf_location": "R-01", "currency": "TL",
        }).json()["product"]

        p_fin = self.client.post("/api/products", headers=self.hdr, json={
            "barcode": "8697000000022", "sku": "MAM-1", "name": "Özel Tasarım Çanta", "category": "Tekstil",
            "brand": "YEK", "supplier": "Kuzey Toptan Ltd.", "supplier_id": sup_id, "unit": "Adet",
            "purchase_price": 10, "sale_price": 25, "vat_rate": 20, "quantity": 5, "critical_level": 10,
            "target_level": 30, "warehouse_id": main_wh, "shelf_location": "R-02", "currency": "USD",
            "wholesale_min_qty": 3, "wholesale_price": 20,
        }).json()["product"]

        # M5: Fiyat güncelle -> Fiyat değişim geçmişi oluşmalı
        upd = dict(p_fin)
        upd["sale_price"] = 28
        self.assertEqual(self.client.put(f"/api/products/{p_fin['id']}", headers=self.hdr, json=upd).status_code, 200)
        ph = self.client.get(f"/api/products/{p_fin['id']}/price-history", headers=self.hdr).json()
        self.assertGreaterEqual(len(ph), 1)

        # M4: Barkod & QR PNG + Etiket PDF + Hızlı barkod sorgu
        self.assertEqual(self.client.get(f"/api/products/by-code/{p_fin['barcode']}", headers=self.hdr).status_code, 200)
        self.assertTrue(self.client.get(f"/api/products/{p_fin['id']}/barcode-png", headers=self.hdr).content.startswith(b"\x89PNG"))
        self.assertTrue(self.client.get(f"/api/products/{p_fin['id']}/qr-png", headers=self.hdr).content.startswith(b"\x89PNG"))
        self.assertTrue(self.client.get(f"/api/products/{p_fin['id']}/label-pdf", headers=self.hdr).content.startswith(b"%PDF"))

        # M8: Üretim Reçetesi (BOM): 1 Çanta = 2 Ham Kumaş -> 4 adet üret -> Ham -8, Mamul +4 (5 -> 9)
        r_bom = self.client.post("/api/bom", headers=self.hdr, json={"finished_product_id": p_fin["id"], "materials": [[p_raw_a["id"], 2]], "notes": "Atölye reçetesi"})
        self.assertEqual(r_bom.status_code, 200)
        self.assertEqual(self.client.post("/api/bom/produce", headers=self.hdr, json={"recipe_id": r_bom.json()["recipe_id"], "quantity": 4, "warehouse_id": main_wh, "note": "Seri 1"}).status_code, 200)
        self.assertAlmostEqual(self.client.get(f"/api/products/by-code/{p_fin['barcode']}", headers=self.hdr).json()["quantity"], 9.0, places=2)
        self.assertAlmostEqual(self.client.get(f"/api/products/by-code/{p_raw_a['barcode']}", headers=self.hdr).json()["quantity"], 42.0, places=2)

        # M6: Depolar arası transfer (2 Çanta Ana Depo -> Şube Depo)
        self.assertEqual(self.client.post("/api/warehouses/transfer", headers=self.hdr, json={
            "product_id": p_fin["id"], "from_warehouse_id": main_wh, "to_warehouse_id": branch_wh, "quantity": 2, "target_shelf": "S-09", "note": "Şube sevki",
        }).status_code, 200)

        # M3: Müşteri ekle
        r_cust = self.client.post("/api/customers", headers=self.hdr, json={"name": "Yıldız Butik", "phone": "05351112233", "address": "Beşiktaş", "tax_no": "1234567890", "notes": "VIP"})
        self.assertEqual(r_cust.status_code, 200)
        cust_id = r_cust.json()["id"]

        # M2: POS Satışı (Veresiye + %5 İndirim + 3 adet -> Toptan fiyat kademesi tetiklenir!)
        r_pos = self.client.post("/api/pos/checkout", headers=self.hdr, json={
            "items": [{"product_id": p_fin["id"], "quantity": 3}],
            "warehouse_id": main_wh, "customer_id": cust_id, "payment_method": "Veresiye",
            "discount_type": "Yüzde (%)", "discount_value": 5, "note": "Toptan POS satışı",
        })
        self.assertEqual(r_pos.status_code, 200, r_pos.text)
        inv = r_pos.json()["invoice"]
        self.assertGreater(inv["grand_total"], 0)

        # M7: e-Fatura PDF + UBL-TR XML + Fiş PDF
        self.assertTrue(self.client.get(f"/api/invoices/{inv['id']}/efatura/pdf", headers=self.hdr).content.startswith(b"%PDF"))
        self.assertIn(b"<Invoice", self.client.get(f"/api/invoices/{inv['id']}/efatura/xml", headers=self.hdr).content)
        self.assertTrue(self.client.get(f"/api/invoices/{inv['id']}/receipt-pdf", headers=self.hdr).content.startswith(b"%PDF"))

        # M2: Kısmi İade (1 adet iade)
        inv_detail = self.client.get(f"/api/invoices/{inv['id']}", headers=self.hdr).json()
        line_id = inv_detail["items"][0]["id"]
        r_ret = self.client.post(f"/api/invoices/{inv['id']}/return", headers=self.hdr, json={"return_quantities": {str(line_id): 1}, "reason": "Renk değişimi"})
        self.assertEqual(r_ret.status_code, 200, r_ret.text)

        # M3: Tahsilat Al + PDF Ekstre
        cust_after = [c for c in self.client.get("/api/customers", headers=self.hdr).json() if c["id"] == cust_id][0]
        self.assertGreater(cust_after["balance"], 0)
        self.assertEqual(self.client.post(f"/api/customers/{cust_id}/collect", headers=self.hdr, json={"amount": 100, "payment_method": "Havale / EFT", "note": "İlk ödeme"}).status_code, 200)
        self.assertTrue(self.client.get(f"/api/customers/{cust_id}/statement-pdf", headers=self.hdr).content.startswith(b"%PDF"))

        # M10 & M11: Sipariş Önerisi -> Satın Alma Siparişi -> Teslim Al -> Tedarikçi Ödemesi
        sugs = self.client.get("/api/order-suggestions", headers=self.hdr).json()
        fin_sug = [x for x in sugs if x["sku"] == "MAM-1"]
        self.assertEqual(len(fin_sug), 1)
        r_po = self.client.post("/api/order-suggestions/create-po", headers=self.hdr, json={"suggestion": fin_sug[0], "warehouse_id": main_wh})
        self.assertEqual(r_po.status_code, 200, r_po.text)
        po_id = r_po.json()["order_id"]
        self.assertEqual(self.client.post(f"/api/purchase-orders/{po_id}/receive", headers=self.hdr).status_code, 200)
        sup_after = [x for x in self.client.get("/api/suppliers", headers=self.hdr).json() if x["id"] == sup_id][0]
        self.assertGreater(sup_after["balance"], 0)
        self.assertEqual(self.client.post(f"/api/suppliers/{sup_id}/pay", headers=self.hdr, json={"amount": 200, "payment_method": "Havale / EFT", "note": "Kısmi ödeme"}).status_code, 200)

        # M13: Stok Sayım & Düzeltme
        self.assertEqual(self.client.post("/api/count/apply", headers=self.hdr, json={"warehouse_id": main_wh, "counts": [[p_raw_a["id"], 40]], "note": "Depo gerçek sayımı"}).status_code, 200)

        # M14: Pazaryeri (Trendyol simülasyon + CSV/JSON)
        self.assertGreater(len(self.client.get("/api/marketplace?platform=Trendyol", headers=self.hdr).json()), 0)
        self.assertEqual(self.client.post("/api/marketplace/simulate", headers=self.hdr, json={"platform": "Trendyol", "warehouse_id": main_wh}).status_code, 200)
        self.assertEqual(self.client.get("/api/marketplace/export/json?platform=Trendyol", headers=self.hdr).status_code, 200)

        # M15: Gelişmiş Analitik (Ölü Stok + Devir Hızı & KDV Kârlılık)
        self.assertEqual(self.client.get("/api/analytics/dead-stock?days=30", headers=self.hdr).status_code, 200)
        turn = self.client.get("/api/analytics/turnover", headers=self.hdr).json()
        self.assertTrue(any(x["sku"] == "MAM-1" and x["sold_qty"] > 0 for x in turn))

        # M1: Ana Panel tüm KPI, grafikler, AI Akıllı Öngörü Kartı ve geliştirici alt bilgisini döndürmeli
        dash = self.client.get("/api/dashboard", headers=self.hdr).json()
        self.assertGreater(dash["stats"]["total_types"], 0)
        self.assertGreater(dash["stats"]["total_receivables"], 0)
        self.assertEqual(dash["developer_footer"], "Geliştirici: Yusuf Efe Karagöz")
        self.assertIn("ai_insights", dash)
        self.assertTrue(len(dash["ai_insights"]["headline"]) > 15)
        self.assertGreaterEqual(len(dash["ai_insights"]["top_actions"]), 1)

        # Vitrin Modu: Şifresiz tek tıkla Yönetici & Personel Demosu (istemci tarafında şifre sıfır!)
        for role_key, exp_role in (("staff", "Personel"), ("admin", "Yönetici")):
            rd = self.client.post("/api/auth/demo-login", json={"role": role_key})
            self.assertEqual(rd.status_code, 200, rd.text)
            dj = rd.json()
            self.assertTrue(dj["is_demo"])
            self.assertEqual(dj["user"]["role"], exp_role)
            self.assertIn("saat başı", dj["demo_reset_note"])
            self.assertEqual(self.client.get("/api/dashboard", headers={"Authorization": "Bearer " + dj["token"]}).status_code, 200)
        # Buluttan gelen Yönetici Demosu bile localhost Admin kuralını aşamamalı
        rd_rem = self.client.post("/api/auth/demo-login", json={"role": "admin"}, headers={"X-Forwarded-For": "88.240.10.5"})
        self.assertEqual(rd_rem.status_code, 200)
        self.assertFalse(rd_rem.json()["can_admin"])

        # Frontend statik dosyalarında hiçbir varsayılan şifre açık metin olarak bulunmamalı
        static_dir = os.path.join(PROJECT_DIR, "web_app", "static")
        for fn in ("index.html", "app.js", "pages_pro.js"):
            with open(os.path.join(static_dir, fn), encoding="utf-8") as fh:
                txt = fh.read()
            self.assertNotIn("YekAdmin!2026", txt)
            self.assertNotIn("YekPers!2026", txt)

        # M16: Admin Paneli localhost'ta açık, dış IP'de (Render) 403 engelli!
        self.assertEqual(self.client.get("/api/admin/settings", headers=self.hdr).status_code, 200)
        self.assertEqual(self.client.get("/api/admin/audit-logs", headers=self.hdr).status_code, 200)
        self.assertEqual(self.client.get("/api/admin/settings", headers={**self.hdr, "X-Forwarded-For": "88.240.10.5"}).status_code, 403)


if __name__ == "__main__":
    unittest.main()
