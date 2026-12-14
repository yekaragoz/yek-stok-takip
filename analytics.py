# -*- coding: utf-8 -*-
"""StokPro Kurumsal v4.1 — Yerel Yapay Zeka ve Akıllı Analiz Modülü (API'siz, scikit-learn + İstatistik)."""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from database import DatabaseManager
from models import (
    DECIMAL_UNITS,
    MOV_RETURN,
    MOV_SALE,
    MOV_WASTE,
    calc_vat_amounts,
    days_until_date,
    format_date_tr,
    format_qty_with_unit,
    is_critical_stock,
    turkish_lower,
)

# scikit-learn / numpy opsiyonel ama kuruluysa ML modelleri (LinearRegression, IsolationForest) aktif kullanılır
try:
    import numpy as np
    from sklearn.ensemble import IsolationForest
    from sklearn.linear_model import LinearRegression

    HAS_SKLEARN = True
except Exception:
    np = None  # type: ignore
    IsolationForest = None  # type: ignore
    LinearRegression = None  # type: ignore
    HAS_SKLEARN = False


class LocalAIAnalytics:
    """Tamamen yerel çalışan talep tahmini, anomali tespiti ve Türkçe doğal dil akıllı arama motoru."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @property
    def engine_label(self) -> str:
        return "scikit-learn (LinearRegression + IsolationForest)" if HAS_SKLEARN else "Yerel İstatistiksel Motor (OLS + Z-Score)"

    # ------------------------------------------------------------------
    # 1. STOK TÜKENME VE TALEP TAHMİNİ (30 & 90 GÜNLÜK SATIŞ ANALİZİ)
    # ------------------------------------------------------------------
    @staticmethod
    def _estimate_weekly_slope(weekly_sales: List[float]) -> float:
        """Son 90 günün haftalık satış serisinden (13 hafta) talep eğimini hesaplar."""
        n = len(weekly_sales)
        if n < 3 or sum(weekly_sales) <= 0:
            return 0.0
        if HAS_SKLEARN and np is not None and LinearRegression is not None:
            X = np.arange(n, dtype=float).reshape(-1, 1)
            y = np.array(weekly_sales, dtype=float)
            model = LinearRegression()
            model.fit(X, y)
            return float(model.coef_[0])
        # Saf Python OLS fallback
        x_mean = (n - 1) / 2.0
        y_mean = sum(weekly_sales) / n
        num = sum((i - x_mean) * (y - y_mean) for i, y in enumerate(weekly_sales))
        den = sum((i - x_mean) ** 2 for i in range(n))
        return (num / den) if den > 0 else 0.0

    def forecast_stock_depletion(
        self, mode: str = "Hibrit (30+90g ML)", cover_days: int = 30, safety_days: int = 7,
    ) -> List[Dict[str, Any]]:
        """Son 30 ve 90 günlük satış hareketlerinden tükenme günü ve sipariş miktarı tahminler."""
        cover_days = max(1, int(cover_days))
        safety_days = max(0, int(safety_days))
        today = date.today()
        d30 = today - timedelta(days=30)
        d90 = today - timedelta(days=90)

        products = self.db.get_products()
        movements = self.db.get_movements(limit=10_000)

        # Ürün bazlı 30 gün, 90 gün ve haftalık net satış (Satış - Müşteri İadesi) kovaları
        stats: Dict[int, Dict[str, Any]] = {}
        for m in movements:
            pid = m.get("product_id")
            if not pid or m["movement_type"] not in (MOV_SALE, MOV_RETURN):
                continue
            try:
                mdt = datetime.strptime(str(m["movement_date"])[:10], "%Y-%m-%d").date()
            except ValueError:
                continue
            if mdt < d90 or mdt > today:
                continue
            delta = float(m["quantity"]) if m["movement_type"] == MOV_SALE else -float(m["quantity"])
            slot = stats.setdefault(pid, {"s30": 0.0, "s90": 0.0, "weeks": [0.0] * 13})
            slot["s90"] += delta
            if mdt >= d30:
                slot["s30"] += delta
            days_ago = (today - mdt).days
            week_idx = max(0, min(12, 12 - (days_ago // 7)))
            slot["weeks"][week_idx] += delta

        results: List[Dict[str, Any]] = []
        for p in products:
            pid = int(p["id"])
            slot = stats.get(pid, {"s30": 0.0, "s90": 0.0, "weeks": [0.0] * 13})
            sold_30 = max(0.0, round(slot["s30"], 3))
            sold_90 = max(0.0, round(slot["s90"], 3))
            rate_30 = sold_30 / 30.0
            rate_90 = sold_90 / 90.0

            weekly = [max(0.0, w) for w in slot["weeks"]]
            slope_per_week = self._estimate_weekly_slope(weekly)
            daily_trend_adj = slope_per_week / 7.0

            if mode == "Son 30 Gün":
                pred_daily = rate_30
            elif mode == "Son 90 Gün":
                pred_daily = rate_90
            else:
                # Hibrit ML: yakın 30 gün (%65) + 90 gün (%35) + sınırlandırılmış doğrusal trend
                base_rate = (0.65 * rate_30) + (0.35 * rate_90)
                if base_rate > 0:
                    bounded_adj = max(-0.25 * base_rate, min(0.35 * base_rate, daily_trend_adj))
                    pred_daily = max(0.0, base_rate + bounded_adj)
                else:
                    pred_daily = 0.0

            pred_daily = round(pred_daily, 3)
            cur_qty = float(p["quantity"])

            # Trend etiketi
            if sold_90 <= 0:
                trend_label = "Durağan"
            elif rate_30 > rate_90 * 1.15 or slope_per_week > 0.2:
                trend_label = "↗ Artan"
            elif rate_30 < rate_90 * 0.85 or slope_per_week < -0.2:
                trend_label = "↘ Azalan"
            else:
                trend_label = "→ Stabil"

            # Tükenme günü hesabı
            if cur_qty <= 0:
                days_left: Optional[float] = 0.0
                risk = "TÜKENDİ"
            elif pred_daily > 0:
                days_left = round(cur_qty / pred_daily, 1)
                if days_left <= 7:
                    risk = "ACİL (≤7 Gün)"
                elif days_left <= 15:
                    risk = "YAKIN (≤15 Gün)"
                elif days_left <= 30:
                    risk = "PLANLA (≤30 Gün)"
                else:
                    risk = "GÜVENLİ"
            else:
                days_left = None
                risk = "KRİTİK" if is_critical_stock(cur_qty, p["critical_level"]) else "DURAĞAN"

            # Önerilen sipariş adedi (hedef kapsama + emniyet günü ve kritik/hedef stok dengesi)
            demand_target = pred_daily * (cover_days + safety_days)
            if is_critical_stock(cur_qty, p["critical_level"]):
                demand_target = max(demand_target, float(p["target_level"]), float(p["critical_level"]) * 2.0)
            raw_order = max(0.0, demand_target - cur_qty)
            if p["unit"] in DECIMAL_UNITS:
                rec_order = round(raw_order, 2)
            else:
                rec_order = float(math.ceil(raw_order)) if raw_order > 1e-6 else 0.0

            rates = self.db.get_fx_rates() if hasattr(self.db, "get_fx_rates") else {"TL": 1.0, "USD": 1.0, "EUR": 1.0}
            unit_cost_tl = self.db.to_tl(p["purchase_price"], p.get("currency", "TL"), rates) if hasattr(self.db, "to_tl") else float(p["purchase_price"])
            _, _, est_cost_incl = calc_vat_amounts(unit_cost_tl, rec_order, p["vat_rate"])

            results.append({
                "product_id": pid,
                "sku": p["sku"],
                "barcode": p["barcode"],
                "name": p["name"],
                "category": p["category"],
                "supplier": p["supplier"] or "-",
                "unit": p["unit"],
                "current_qty": cur_qty,
                "sold_30d": sold_30,
                "sold_90d": sold_90,
                "daily_rate_30d": round(rate_30, 2),
                "daily_rate_90d": round(rate_90, 2),
                "predicted_daily_demand": pred_daily,
                "trend_label": trend_label,
                "days_until_stockout": days_left,
                "recommended_order_qty": rec_order,
                "estimated_cost_incl": est_cost_incl,
                "risk": risk,
            })

        # En acil tükenme riski en üstte sıralansın
        results.sort(key=lambda r: (
            0 if r["risk"] == "TÜKENDİ" else (1 if r["days_until_stockout"] is not None else 2),
            r["days_until_stockout"] if r["days_until_stockout"] is not None else 999999.0,
            -r["recommended_order_qty"],
        ))
        return results

    # ------------------------------------------------------------------
    # 2. ANOMALİ TESPİTİ (ANİ ÇIKIŞ, YÜKSEK FİRE, MESAİ DIŞI ŞÜPHELİ İŞLEM)
    # ------------------------------------------------------------------
    @staticmethod
    def _parse_hour(time_str: str) -> Optional[int]:
        try:
            return int(str(time_str).strip().split(":")[0])
        except Exception:
            return None

    def detect_anomalies(
        self, work_start_hour: int = 8, work_end_hour: int = 20,
        z_threshold: float = 2.0, waste_ratio_threshold: float = 0.12,
    ) -> List[Dict[str, Any]]:
        """Ani yüksek stok çıkışı, yüksek fire oranı ve çalışma saati dışı şüpheli işlemleri tespit eder."""
        movements = self.db.get_movements(limit=2000)
        products = {int(p["id"]): p for p in self.db.get_products()}
        audit_logs = self.db.get_audit_logs(limit=1000)

        anomalies: List[Dict[str, Any]] = []
        seen_keys = set()

        def push_anomaly(
            key: str, severity: str, atype: str, dt_str: str, user: str,
            target: str, warehouse: str, qty_txt: str, metric: str, reason: str,
        ) -> None:
            if key in seen_keys:
                return
            seen_keys.add(key)
            anomalies.append({
                "severity": severity,
                "anomaly_type": atype,
                "date_time": dt_str,
                "username": user or "-",
                "target": target,
                "warehouse": warehouse or "-",
                "qty_text": qty_txt,
                "metric": metric,
                "reason": reason,
            })

        # --- A) Ani Yüksek Stok Çıkışı (Ürün Ortalaması + Z-Skoru + IsolationForest) ---
        out_movs = [m for m in movements if m.get("direction") == "OUT" and float(m.get("quantity", 0)) > 0]
        by_prod_out: Dict[int, List[float]] = {}
        for m in out_movs:
            if m.get("product_id"):
                by_prod_out.setdefault(int(m["product_id"]), []).append(float(m["quantity"]))

        all_out_qtys = [float(m["quantity"]) for m in out_movs]
        g_mean = (sum(all_out_qtys) / len(all_out_qtys)) if all_out_qtys else 0.0
        g_std = math.sqrt(sum((x - g_mean) ** 2 for x in all_out_qtys) / len(all_out_qtys)) if len(all_out_qtys) > 1 else 0.0

        iso_flagged_ids = set()
        if HAS_SKLEARN and np is not None and IsolationForest is not None and len(out_movs) >= 8:
            feats = []
            for m in out_movs:
                q = float(m["quantity"])
                prev = max(float(m.get("previous_qty", 0)), 1.0)
                val = q * max(float(m.get("unit_sale", 0)), float(m.get("unit_cost", 0)), 1.0)
                hr = self._parse_hour(m.get("movement_time", "12:00:00"))
                off_hr = 1.0 if (hr is not None and (hr < work_start_hour or hr >= work_end_hour)) else 0.0
                feats.append([q, q / prev, math.log1p(val), off_hr])
            X = np.array(feats, dtype=float)
            iso = IsolationForest(contamination=min(0.15, max(0.05, 2.0 / len(out_movs))), random_state=42)
            preds = iso.fit_predict(X)
            for m, pred in zip(out_movs, preds):
                if pred == -1 and float(m["quantity"]) > g_mean:
                    iso_flagged_ids.add(int(m["id"]))

        for m in out_movs:
            mid = int(m["id"])
            q = float(m["quantity"])
            prev = max(float(m.get("previous_qty", 0)), 0.0)
            dt_str = f"{format_date_tr(m['movement_date'])} {str(m['movement_time'])[:5]}"
            q_txt = format_qty_with_unit(q, m.get("unit", "Adet"))

            p_list = by_prod_out.get(int(m["product_id"]), []) if m.get("product_id") else []
            p_mean = (sum(p_list) / len(p_list)) if p_list else g_mean
            p_std = math.sqrt(sum((x - p_mean) ** 2 for x in p_list) / len(p_list)) if len(p_list) > 1 else 0.0

            z_prod = ((q - p_mean) / p_std) if p_std > 1e-6 else 0.0
            z_glob = ((q - g_mean) / g_std) if g_std > 1e-6 else 0.0
            ratio_prev = (q / prev) if prev > 0 else 0.0

            is_spike = (
                (len(p_list) >= 3 and z_prod >= z_threshold and q >= p_mean * 1.8)
                or (len(p_list) >= 2 and p_mean > 0 and q >= p_mean * 2.5)
                or (len(all_out_qtys) >= 5 and z_glob >= z_threshold + 0.5)
                or (mid in iso_flagged_ids and (q >= p_mean * 1.5 or ratio_prev >= 0.6))
                or (prev >= 10 and ratio_prev >= 0.75)
            )
            if is_spike:
                sev = "Yüksek" if (z_prod >= 2.5 or ratio_prev >= 0.75 or q >= max(p_mean, 1) * 3.0) else "Orta"
                reason = f"Çıkış miktarı ortalamanın üzerinde (Ürün ort: {p_mean:.1f}, Z: {max(z_prod, z_glob):.2f}, Stok oranı: %{ratio_prev*100:.0f})."
                push_anomaly(f"spike:{mid}", sev, "Ani Stok Çıkışı", dt_str, m["username"], m["product_name"], m.get("warehouse_name", "-"), q_txt, f"Ort: {p_mean:.1f}", reason)

        # --- B) Yüksek Fire / Zayi Oranı (Hem tekil hareket hem ürün toplamı) ---
        waste_by_prod: Dict[int, float] = {}
        in_by_prod: Dict[int, float] = {}
        for m in movements:
            pid = m.get("product_id")
            if not pid:
                continue
            pid = int(pid)
            q = float(m["quantity"])
            if m["movement_type"] == MOV_WASTE:
                waste_by_prod[pid] = waste_by_prod.get(pid, 0.0) + q
                prev = max(float(m.get("previous_qty", 0)), 1.0)
                ratio = q / prev
                if ratio >= waste_ratio_threshold:
                    dt_str = f"{format_date_tr(m['movement_date'])} {str(m['movement_time'])[:5]}"
                    push_anomaly(
                        f"waste_mov:{m['id']}", "Yüksek" if ratio >= 0.25 else "Orta", "Yüksek Fire Oranı", dt_str,
                        m["username"], m["product_name"], m.get("warehouse_name", "-"),
                        format_qty_with_unit(q, m.get("unit", "Adet")), f"Tekil Fire: %{ratio*100:.1f}",
                        f"Tek işlemde mevcut stoğun %{ratio*100:.1f} kadarı fire/zayi olarak düşüldü.",
                    )
            elif m.get("direction") == "IN":
                in_by_prod[pid] = in_by_prod.get(pid, 0.0) + q

        for pid, w_qty in waste_by_prod.items():
            prod = products.get(pid)
            if not prod:
                continue
            denom = max(in_by_prod.get(pid, 0.0), float(prod["quantity"]) + w_qty, 1.0)
            ratio = w_qty / denom
            if ratio >= waste_ratio_threshold:
                push_anomaly(
                    f"waste_tot:{pid}", "Yüksek" if ratio >= 0.2 else "Orta", "Yüksek Fire Oranı", format_date_tr(str(date.today())),
                    "-", prod["name"], "Tüm Depolar", format_qty_with_unit(w_qty, prod["unit"]),
                    f"Toplam Fire: %{ratio*100:.1f}",
                    f"Ürün genelinde toplam giriş/stoğa göre %{ratio*100:.1f} oranında fire tespit edildi (Eşik: %{waste_ratio_threshold*100:.0f}).",
                )

        # --- C) Çalışma Saatleri Dışı Şüpheli İşlemler (Hareketler + Kritik Denetim Kayıtları) ---
        for m in movements:
            hr = self._parse_hour(m.get("movement_time", ""))
            if hr is not None and (hr < work_start_hour or hr >= work_end_hour):
                dt_str = f"{format_date_tr(m['movement_date'])} {str(m['movement_time'])[:5]}"
                push_anomaly(
                    f"off_mov:{m['id']}", "Yüksek" if m.get("direction") == "OUT" else "Orta", "Mesai Dışı İşlem", dt_str,
                    m["username"], m["product_name"], m.get("warehouse_name", "-"),
                    format_qty_with_unit(m["quantity"], m.get("unit", "Adet")), f"Saat: {str(m['movement_time'])[:5]}",
                    f"Belirlenen çalışma saatleri ({work_start_hour:02d}:00-{work_end_hour:02d}:00) dışında '{m['movement_type']}' işlemi yapıldı.",
                )

        sensitive_actions = {"Ürün Silme", "Veritabanı Geri Yükleme", "Kullanıcı Yönetimi", "Ayar Güncelleme"}
        for log in audit_logs:
            if log.get("action_type") not in sensitive_actions:
                continue
            hr = self._parse_hour(log.get("log_time", ""))
            if hr is not None and (hr < work_start_hour or hr >= work_end_hour):
                dt_str = f"{format_date_tr(log['log_date'])} {str(log['log_time'])[:5]}"
                push_anomaly(
                    f"off_aud:{log['id']}", "Yüksek", "Mesai Dışı İşlem", dt_str,
                    log["username"], f"{log['action_type']} ({log['target']})", "Sistem",
                    "-", f"Saat: {str(log['log_time'])[:5]}",
                    f"Çalışma saatleri dışında kritik yönetim işlemi: {log['details']}",
                )

        anomalies.sort(key=lambda a: (0 if a["severity"] == "Yüksek" else 1, a["date_time"]), reverse=False)
        return anomalies

    # ------------------------------------------------------------------
    # 3. DOĞAL TÜRKÇE AKILLI ARAMA (LOCAL NLP + FİLTRE MOTORU)
    # ------------------------------------------------------------------
    @staticmethod
    def _fold_tr(text: str) -> str:
        """Türkçe karakterleri (ç,ğ,ı,ö,ş,ü,â,î,û) doğal dil eşleştirmesi için normalize eder."""
        base = turkish_lower(text)
        return base.translate(str.maketrans({
            "ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u", "â": "a", "î": "i", "û": "u",
        }))

    @classmethod
    def _clean_tokens(cls, text: str) -> List[str]:
        return re.findall(r"[a-z0-9]+", cls._fold_tr(text))

    def smart_search_products(self, query: str) -> Tuple[List[Dict[str, Any]], str]:
        """Doğal Türkçe sorguları anlayıp ürünleri anında filtreler ve sıralar."""
        raw = str(query or "").strip()
        all_products = self.db.get_products()
        if not raw:
            return all_products, ""

        q = self._fold_tr(raw)
        tokens = self._clean_tokens(raw)
        applied_tags: List[str] = []
        filtered = list(all_products)
        used_words = {
            "urun", "urunler", "urunleri", "urunlerin", "stok", "stoklar", "stoklari",
            "seviyedeki", "seviyesindeki", "seviyede", "olan", "olanlar", "goster", "listele",
            "bul", "getir", "ve", "ile", "icin", "de", "da", "deki", "daki", "tane", "adet", "ilk", "en",
        }

        # 1) Kategori / Marka / Tedarikçi tespiti
        categories = self.db.get_categories()
        matched_cat = None
        for cat in categories:
            c_low = self._fold_tr(cat)
            if c_low in q or any(tok.startswith(c_low[:4]) and len(c_low) >= 4 for tok in tokens):
                matched_cat = cat
                used_words.update(self._clean_tokens(cat))
                break
        if matched_cat:
            filtered = [p for p in filtered if p["category"] == matched_cat]
            applied_tags.append(f"Kategori='{matched_cat}'")

        brands = sorted({p["brand"] for p in all_products if p.get("brand")}, key=len, reverse=True)
        for br in brands:
            b_low = self._fold_tr(br)
            if len(b_low) >= 3 and b_low in q:
                filtered = [p for p in filtered if self._fold_tr(p.get("brand", "")) == b_low]
                applied_tags.append(f"Marka='{br}'")
                used_words.update(self._clean_tokens(br))
                break

        suppliers = [s["company_name"] for s in self.db.get_suppliers()]
        generic_sup_words = {"gida", "dagitim", "sanayi", "ticaret", "limited", "anonim", "sirketi", "kirtasiye", "metal", "kereste"}
        for sup in suppliers:
            s_toks = [t for t in self._clean_tokens(sup) if len(t) >= 4 and t not in used_words and t not in generic_sup_words]
            if s_toks and any(st in q for st in s_toks):
                filtered = [p for p in filtered if p.get("supplier") == sup]
                applied_tags.append(f"Tedarikçi='{sup}'")
                used_words.update(s_toks)
                break

        # 2) Kritik / Düşük / Tükenen Stok filtresi
        if any(k in q for k in ("kritik", "dusuk stok", "azalan", "bitmek uzere", "tukenen", "tukenmis", "stokta yok")):
            if any(k in q for k in ("tukenmis", "stokta yok", "biten")):
                filtered = [p for p in filtered if float(p["quantity"]) <= 0]
                applied_tags.append("Tükenmiş Stok")
            else:
                filtered = [p for p in filtered if is_critical_stock(p["quantity"], p["critical_level"])]
                applied_tags.append("Kritik Seviye")
            used_words.update({"kritik", "dusuk", "azalan", "bitmek", "uzere", "tukenen", "tukenmis", "stokta", "yok"})

        # 3) SKT (Son Kullanma Tarihi) filtresi
        if any(k in q for k in ("skt", "son kullanma", "suresi gec", "bozul", "miad")):
            days_win = 30
            m_days = re.search(r"(\d+)\s*gun", q)
            if m_days:
                days_win = int(m_days.group(1))
            if "suresi gec" in q or "gecmis" in q:
                filtered = [p for p in filtered if (days_until_date(p.get("expiry_date", "")) is not None and days_until_date(p["expiry_date"]) < 0)]
                applied_tags.append("SKT Süresi Geçmiş")
            else:
                filtered = [p for p in filtered if (days_until_date(p.get("expiry_date", "")) is not None and days_until_date(p["expiry_date"]) <= days_win)]
                applied_tags.append(f"SKT ≤ {days_win} Gün")
            used_words.update({"skt", "son", "kullanma", "tarihi", "yaklasan", "suresi", "gecen", "gecmis", "bozulacak", "miad"})

        # 4) Hareketsiz / Ölü Stok filtresi
        if any(k in q for k in ("hareketsiz", "olu stok", "satilmayan", "hareket gormeyen")):
            idle_days = 30
            m_idle = re.search(r"(\d+)\s*gun", q)
            if m_idle:
                idle_days = max(1, int(m_idle.group(1)))
            dead_ids = {int(d["id"]): d["days_idle"] for d in self.db.get_dead_stock_report(idle_days)}
            filtered = [p for p in filtered if int(p["id"]) in dead_ids]
            filtered.sort(key=lambda p: dead_ids.get(int(p["id"]), 0), reverse=True)
            applied_tags.append(f"Hareketsiz Stok ({idle_days}+ Gün)")
            used_words.update({"hareketsiz", "olu", "satilmayan", "hareket", "gormeyen", "gun", "gundur"})

        # 5) Fiyat / KDV / Stok sayısal koşulları
        m_lt = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:tl|₺)?\s*(?:alti|altinda|dan az|den az|kucuk)", q)
        if m_lt:
            lim = float(m_lt.group(1).replace(",", "."))
            if "stok" in q or "adet" in q:
                filtered = [p for p in filtered if float(p["quantity"]) < lim]
                applied_tags.append(f"Stok < {lim:g}")
            else:
                filtered = [p for p in filtered if float(p["sale_price"]) * (1 + float(p["vat_rate"]) / 100.0) < lim]
                applied_tags.append(f"Satış Fiyatı < {lim:g} ₺")
            used_words.update({"tl", "alti", "altinda", "dan", "den", "az", "kucuk", m_lt.group(1)})

        m_gt = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:tl|₺)?\s*(?:ustu|ustunde|uzeri|uzerinde|dan fazla|den fazla|buyuk)", q)
        if m_gt:
            lim = float(m_gt.group(1).replace(",", "."))
            if "stok" in q or "adet" in q:
                filtered = [p for p in filtered if float(p["quantity"]) > lim]
                applied_tags.append(f"Stok > {lim:g}")
            else:
                filtered = [p for p in filtered if float(p["sale_price"]) * (1 + float(p["vat_rate"]) / 100.0) > lim]
                applied_tags.append(f"Satış Fiyatı > {lim:g} ₺")
            used_words.update({"tl", "ustu", "ustunde", "uzeri", "uzerinde", "dan", "den", "fazla", "buyuk", m_gt.group(1)})

        m_vat = re.search(r"kdv\s*%?\s*(\d+)|%\s*(\d+)\s*kdv", q)
        if m_vat:
            v_val = int(m_vat.group(1) or m_vat.group(2))
            filtered = [p for p in filtered if int(round(float(p["vat_rate"]))) == v_val]
            applied_tags.append(f"KDV %{v_val}")
            used_words.update({"kdv", str(v_val)})

        # 6) Top-K ve Zaman Penceresi tespiti (örn. "son 7 günde en çok satılan 5 ürün")
        days_window: Optional[int] = None
        m_win = re.search(r"son\s+(\d+)\s*gun", q)
        if m_win:
            days_window = max(1, int(m_win.group(1)))
        elif "bu hafta" in q or "son hafta" in q or "haftalik" in q:
            days_window = 7
        elif "bu ay" in q or "son ay" in q or "aylik" in q:
            days_window = 30
        elif "bugun" in q:
            days_window = 1

        q_no_days = re.sub(r"son\s+\d+\s*gun\w*", "", q)
        top_k: Optional[int] = None
        m_topk = re.search(r"(?:en\s+(?:cok|az|karli|pahali|ucuz)[^0-9]{0,20}|ilk\s+)(\d+)\b", q_no_days)
        if not m_topk:
            m_topk = re.search(r"\b(\d+)\s*(?:urun|adet|tane)\b", q_no_days)
        if m_topk:
            top_k = max(1, int(m_topk.group(1)))

        # 7) Sıralama Niyetleri (En çok satılan / En kârlı / En pahalı / En ucuz)
        if any(k in q for k in ("en cok sat", "cok satilan", "cok satan", "populer", "en az sat")):
            asc = "en az sat" in q
            cutoff = (date.today() - timedelta(days=days_window)) if days_window else None
            sold_map: Dict[int, float] = {}
            for m in self.db.get_movements(limit=10_000):
                pid = m.get("product_id")
                if not pid or m["movement_type"] not in (MOV_SALE, MOV_RETURN):
                    continue
                if cutoff:
                    try:
                        mdt = datetime.strptime(str(m["movement_date"])[:10], "%Y-%m-%d").date()
                        if mdt < cutoff:
                            continue
                    except ValueError:
                        continue
                delta = float(m["quantity"]) if m["movement_type"] == MOV_SALE else -float(m["quantity"])
                sold_map[int(pid)] = sold_map.get(int(pid), 0.0) + delta
            if not asc:
                sold_filtered = [p for p in filtered if sold_map.get(int(p["id"]), 0.0) > 0]
                if sold_filtered:
                    filtered = sold_filtered
            filtered.sort(key=lambda p: sold_map.get(int(p["id"]), 0.0), reverse=not asc)
            win_txt = f"Son {days_window} Günde " if days_window else ""
            applied_tags.append(f"{win_txt}{'En Az Satılan' if asc else 'En Çok Satılan'}")
            used_words.update({"son", "gun", "gunde", "hafta", "ay", "bugun", "cok", "az", "satilan", "satan", "populer"})

        elif any(k in q for k in ("en karli", "karli", "kar getiren", "yuksek kar", "marj")):
            prof_map = {r["sku"]: r["net_profit_excl"] for r in self.db.get_turnover_and_profitability_report()}
            filtered.sort(
                key=lambda p: (prof_map.get(p["sku"], 0.0), float(p["sale_price"]) - float(p["purchase_price"])),
                reverse=True,
            )
            applied_tags.append("En Kârlı Ürünler (Net Kâr & Birim Kâr)")
            used_words.update({"karli", "kar", "getiren", "yuksek", "marj", "marjli"})

        elif any(k in q for k in ("en pahali", "pahali")):
            filtered.sort(key=lambda p: float(p["sale_price"]) * (1 + float(p["vat_rate"]) / 100.0), reverse=True)
            applied_tags.append("En Pahalıdan Ucuza")
            used_words.update({"pahali"})

        elif any(k in q for k in ("en ucuz", "ucuz")):
            filtered.sort(key=lambda p: float(p["sale_price"]) * (1 + float(p["vat_rate"]) / 100.0))
            applied_tags.append("En Ucuzdan Pahalıya")
            used_words.update({"ucuz"})

        # 8) Eğer hiçbir yapısal niyet yakalanmadıysa serbest metin eşleştirme yap
        if not applied_tags:
            meaningful = [t for t in tokens if t not in used_words and len(t) >= 2]
            if meaningful:
                filtered = [
                    p for p in filtered
                    if all(
                        any(tok in self._fold_tr(p.get(f, "")) for f in ("name", "sku", "barcode", "brand", "variant", "category", "supplier", "lot_number", "serial_number"))
                        for tok in meaningful
                    )
                ]
            applied_tags.append(f"Metin Eşleştirme: '{raw}'")

        if top_k is not None:
            filtered = filtered[:top_k]
            applied_tags.append(f"İlk {top_k} Kayıt")

        summary = f"✨ Akıllı Arama Algılandı: {' + '.join(applied_tags)}  ({len(filtered)} ürün)"
        return filtered, summary
