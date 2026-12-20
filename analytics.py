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

# scikit-learn / numpy opsiyonel ama kuruluysa ML modelleri (Ridge, LinearRegression, IsolationForest) aktif kullanılır
try:
    import numpy as np
    from sklearn.ensemble import IsolationForest
    from sklearn.linear_model import LinearRegression, Ridge

    HAS_SKLEARN = True
except Exception:
    np = None  # type: ignore
    IsolationForest = None  # type: ignore
    LinearRegression = None  # type: ignore
    Ridge = None  # type: ignore
    HAS_SKLEARN = False


class LocalAIAnalytics:
    """Tamamen yerel çalışan çoklu-model ML talep tahmini, anomali tespiti ve Türkçe doğal dil akıllı arama motoru."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @property
    def ml_active(self) -> bool:
        return HAS_SKLEARN

    @property
    def engine_label(self) -> str:
        return (
            "scikit-learn ML (Ridge Mevsimsellik + Holt + IsolationForest)"
            if HAS_SKLEARN
            else "Yerel İstatistiksel Motor (Holt + OLS + Z-Score)"
        )

    # ------------------------------------------------------------------
    # 1. STOK TÜKENME VE ÇOKLU-MODEL ML TALEP TAHMİNİ (90G ZAMAN SERİSİ)
    # ------------------------------------------------------------------
    @staticmethod
    def _winsorize_daily(daily: List[float]) -> List[float]:
        """Dayanıklı Medyan + IQR (Q3 + 2.5*IQR) kuralıyla tek günlük aşırı anomali/hata çıkışlarının ML tahminini saptırmasını önler."""
        nz = sorted(v for v in daily if v > 0)
        n = len(nz)
        if n < 7:
            return list(daily)
        q1 = nz[n // 4]
        med = nz[n // 2]
        q3 = nz[(3 * n) // 4]
        iqr = q3 - q1
        cap = max(q3 + 2.5 * iqr, med * 2.5) if iqr > 1e-6 else (med * 2.2)
        return [min(v, cap) for v in daily]

    @staticmethod
    def _estimate_weekly_slope_and_r2(weekly_sales: List[float]) -> Tuple[float, float]:
        """Aktif haftalık satış serisinden (ilk satış haftasından itibaren) talep eğimi ve R² uyum skorunu hesaplar."""
        nz_idx = [i for i, v in enumerate(weekly_sales) if v > 0]
        if not nz_idx:
            return 0.0, 0.0
        active = weekly_sales[nz_idx[0] :]
        # Tamamlanmamış uç haftanın yapay düşüş/artış etkisini önlemek için tam haftaları kullan
        if len(active) >= 4 and active[0] < (sum(active[1:]) / max(1, len(active) - 1)) * 0.45:
            active = active[1:]
        n = len(active)
        if n < 3 or sum(active) <= 0:
            return 0.0, 0.0
        if HAS_SKLEARN and np is not None and LinearRegression is not None:
            X = np.arange(n, dtype=float).reshape(-1, 1)
            y = np.array(active, dtype=float)
            model = LinearRegression()
            model.fit(X, y)
            slope = float(model.coef_[0])
            ss_tot = float(np.sum((y - np.mean(y)) ** 2))
            r2 = float(model.score(X, y)) if ss_tot > 1e-9 else 0.0
            return slope, round(max(0.0, min(1.0, r2)), 3)
        x_mean = (n - 1) / 2.0
        y_mean = sum(active) / n
        num = sum((i - x_mean) * (y - y_mean) for i, y in enumerate(active))
        den = sum((i - x_mean) ** 2 for i in range(n))
        slope = (num / den) if den > 0 else 0.0
        intercept = y_mean - slope * x_mean
        ss_tot = sum((y - y_mean) ** 2 for y in active)
        ss_res = sum((y - (intercept + slope * i)) ** 2 for i, y in enumerate(active))
        r2 = (1.0 - ss_res / ss_tot) if ss_tot > 1e-9 else 0.0
        return slope, round(max(0.0, min(1.0, r2)), 3)

    @staticmethod
    def _estimate_weekly_slope(weekly_sales: List[float]) -> float:
        return LocalAIAnalytics._estimate_weekly_slope_and_r2(weekly_sales)[0]

    @staticmethod
    def _fit_holt_damped(weekly: List[float], horizon_weeks: int = 4, alpha: float = 0.32, beta: float = 0.14, phi: float = 0.88) -> List[float]:
        """Sönümlü Holt Çift Üstel Düzeltme (Level + Damped Trend) ile haftalık ileri tahmin."""
        if not weekly or sum(weekly) <= 0:
            return [0.0] * horizon_weeks
        nz = [i for i, v in enumerate(weekly) if v > 0]
        start = nz[0]
        ser = weekly[start:]
        if len(ser) == 1:
            return [max(0.0, round(ser[0], 3))] * horizon_weeks
        level = ser[0]
        trend = (ser[1] - ser[0]) * 0.5
        for val in ser[1:]:
            prev_level = level
            level = alpha * val + (1.0 - alpha) * (level + phi * trend)
            trend = beta * (level - prev_level) + (1.0 - beta) * phi * trend
        preds: List[float] = []
        phi_sum = 0.0
        for h in range(1, horizon_weeks + 1):
            phi_sum += phi ** h
            preds.append(max(0.0, round(level + phi_sum * trend, 3)))
        return preds

    @staticmethod
    def _fit_ridge_seasonal(daily: List[float], start_weekday: int, horizon_days: int = 28) -> List[float]:
        """scikit-learn Ridge Regresyon + Fourier haftanın günü mevsimselliği + hareketli ortalama gecikme özellikleri."""
        n = len(daily)
        if n < 14 or sum(daily) <= 0:
            avg = (sum(daily) / max(1, n)) if daily else 0.0
            return [max(0.0, avg)] * horizon_days

        if not (HAS_SKLEARN and np is not None and Ridge is not None):
            # Saf Python haftanın günü indeksli hareketli ortalama yedeği
            dow_sums = [0.0] * 7
            dow_cnts = [0] * 7
            for i, v in enumerate(daily):
                d = (start_weekday + i) % 7
                dow_sums[d] += v
                dow_cnts[d] += 1
            base = sum(daily[-30:]) / max(1, min(30, n))
            g_avg = sum(daily) / n
            preds = []
            for h in range(horizon_days):
                d = (start_weekday + n + h) % 7
                idx = ((dow_sums[d] / max(1, dow_cnts[d])) / g_avg) if g_avg > 1e-6 else 1.0
                idx = max(0.5, min(1.6, idx))
                preds.append(max(0.0, base * idx))
            return preds

        # Özellik matrisi: zaman trendi + Fourier(dow) + rolling-7 + rolling-14
        X_rows, y_rows = [], []
        for t in range(14, n):
            dow = (start_weekday + t) % 7
            r7 = sum(daily[t - 7 : t]) / 7.0
            r14 = sum(daily[t - 14 : t]) / 14.0
            ang = 2.0 * math.pi * dow / 7.0
            X_rows.append([t / 90.0, math.sin(ang), math.cos(ang), math.sin(2.0 * ang), math.cos(2.0 * ang), r7, r14])
            y_rows.append(daily[t])

        X = np.array(X_rows, dtype=float)
        y = np.array(y_rows, dtype=float)
        # Yakın gözlemlere daha yüksek örnek ağırlığı ver (üstel sönümleme)
        weights = np.exp(np.linspace(-0.7, 0.0, len(y_rows)))
        model = Ridge(alpha=3.0)
        model.fit(X, y, sample_weight=weights)

        hist = list(daily)
        preds: List[float] = []
        cap = max(max(daily) * 1.6, (sum(daily[-30:]) / 30.0) * 2.5, 1.0)
        for h in range(horizon_days):
            t = n + h
            dow = (start_weekday + t) % 7
            r7 = sum(hist[-7:]) / 7.0
            r14 = sum(hist[-14:]) / 14.0
            ang = 2.0 * math.pi * dow / 7.0
            x_next = np.array([[t / 90.0, math.sin(ang), math.cos(ang), math.sin(2.0 * ang), math.cos(2.0 * ang), r7, r14]], dtype=float)
            p = float(model.predict(x_next)[0])
            p = max(0.0, min(cap, p))
            preds.append(p)
            hist.append(p)
        return preds

    def _backtest_and_forecast(
        self, daily: List[float], weekly: List[float], start_weekday: int, mode: str,
    ) -> Dict[str, Any]:
        """Son 14 günlük geriye dönük doğrulama (Walk-Forward Backtest) ile en başarılı ML modelini seçer ve 4 haftalık tahmin üretir."""
        sold_30 = sum(daily[-30:])
        sold_90 = sum(daily)
        rate_30 = sold_30 / 30.0
        rate_90 = sold_90 / 90.0
        active_days = sum(1 for v in daily if v > 0)

        # Gelecek 4 hafta (28 gün) tam tahminleri
        ridge_28d = self._fit_ridge_seasonal(daily, start_weekday, 28)
        ridge_4w = [round(sum(ridge_28d[w * 7 : (w + 1) * 7]), 2) for w in range(4)]
        ridge_daily = sum(ridge_28d) / 28.0

        holt_4w = [round(v, 2) for v in self._fit_holt_damped(weekly, 4)]
        holt_daily = sum(holt_4w) / 28.0

        # Walk-forward Holdout Backtest (son 14 gün / 2 hafta görünmeyen veri)
        mae_ridge, mae_holt, acc_pct = 0.0, 0.0, 0.0
        has_backtest = active_days >= 4 and sum(daily[:-14]) > 0 and sum(daily[-14:]) > 0
        if has_backtest:
            tr_daily = daily[:-14]
            te_daily = daily[-14:]
            te_w1, te_w2 = sum(te_daily[:7]), sum(te_daily[7:])

            pr_r = self._fit_ridge_seasonal(tr_daily, start_weekday, 14)
            r_w1, r_w2 = sum(pr_r[:7]), sum(pr_r[7:])
            mae_ridge = (abs(r_w1 - te_w1) + abs(r_w2 - te_w2)) / 2.0

            tr_weekly = [sum(tr_daily[max(0, len(tr_daily) - (11 - i) * 7) : len(tr_daily) - (10 - i) * 7]) for i in range(11)]
            pr_h = self._fit_holt_damped(tr_weekly, 2)
            mae_holt = (abs(pr_h[0] - te_w1) + abs(pr_h[1] - te_w2)) / 2.0

            actual_2w = max(te_w1 + te_w2, 1e-6)
            w_r = 1.0 / (mae_ridge + 0.25)
            w_h = 1.0 / (mae_holt + 0.25)
            ens_err = abs(((w_r * r_w1 + w_h * pr_h[0]) / (w_r + w_h)) - te_w1) + abs(((w_r * r_w2 + w_h * pr_h[1]) / (w_r + w_h)) - te_w2)
            wape_ens = ens_err / actual_2w
            wape_r = (mae_ridge * 2.0) / actual_2w
            wape_h = (mae_holt * 2.0) / actual_2w
        else:
            w_r, w_h = 0.55, 0.45
            wape_ens = wape_r = wape_h = 0.35

        if sold_90 <= 0:
            return {
                "pred_daily": 0.0, "weekly_forecast": [0.0, 0.0, 0.0, 0.0],
                "model_used": "Durağan (Satış Yok)", "mae": 0.0, "accuracy_pct": 0.0,
            }

        if mode == "Son 30 Gün":
            pred_daily = rate_30
            wk_fc = [round(rate_30 * 7.0, 2)] * 4
            model_used = "30g Hareketli Ort."
            chosen_mae = round(mae_holt, 2) if has_backtest else 0.0
            acc_pct = round(max(30.0, min(96.0, (1.0 - wape_h) * 100.0)), 1) if has_backtest else 60.0
        elif mode == "Son 90 Gün":
            pred_daily = rate_90
            wk_fc = [round(rate_90 * 7.0, 2)] * 4
            model_used = "90g Hareketli Ort."
            chosen_mae = round(mae_holt, 2) if has_backtest else 0.0
            acc_pct = round(max(30.0, min(95.0, (1.0 - wape_h) * 100.0)), 1) if has_backtest else 58.0
        elif mode == "Ridge ML + Mevsimsellik":
            pred_daily = ridge_daily
            wk_fc = ridge_4w
            model_used = "Ridge ML + Mevsimsellik" if HAS_SKLEARN else "Mevsimsel Regresyon"
            chosen_mae = round(mae_ridge, 2)
            acc_pct = round(max(35.0, min(98.5, (1.0 - wape_r) * 100.0)), 1) if has_backtest else 65.0
        elif mode == "Holt Çift Üstel Trend":
            pred_daily = holt_daily
            wk_fc = holt_4w
            model_used = "Holt Çift Üstel Trend"
            chosen_mae = round(mae_holt, 2)
            acc_pct = round(max(35.0, min(98.5, (1.0 - wape_h) * 100.0)), 1) if has_backtest else 64.0
        else:
            # Hibrit ML Ensemble: Ters-MAE ağırlıklı Ridge + Holt + yakın 30g çıpası
            if active_days < 3:
                pred_daily = (0.65 * rate_30) + (0.35 * rate_90)
                wk_fc = [round(pred_daily * 7.0, 2)] * 4
                model_used = "Soğuk Başlangıç (Az Veri)"
                chosen_mae = 0.0
                acc_pct = 55.0
            else:
                tot_w = w_r + w_h
                ens_daily = (w_r * ridge_daily + w_h * holt_daily) / tot_w
                # Aşırı sapmayı önlemek için yakın gerçek hızla yumuşak düzenlileştirme (%85 ML + %15 30g çıpa)
                pred_daily = max(0.0, 0.85 * ens_daily + 0.15 * rate_30)
                wk_fc = [round((w_r * r + w_h * h) / tot_w, 2) for r, h in zip(ridge_4w, holt_4w)]
                if has_backtest:
                    if mae_ridge <= mae_holt * 0.82:
                        model_used = "Ridge ML (Backtest Kazanan)" if HAS_SKLEARN else "Mevsimsel Regresyon"
                        chosen_mae = round(mae_ridge, 2)
                        acc_pct = round(max(40.0, min(98.5, (1.0 - min(wape_r, wape_ens)) * 100.0)), 1)
                    elif mae_holt <= mae_ridge * 0.82:
                        model_used = "Holt Üstel (Backtest Kazanan)"
                        chosen_mae = round(mae_holt, 2)
                        acc_pct = round(max(40.0, min(98.5, (1.0 - min(wape_h, wape_ens)) * 100.0)), 1)
                    else:
                        model_used = "Ensemble (Ridge+Holt ML)" if HAS_SKLEARN else "Ensemble (Mevsimsel+Holt)"
                        chosen_mae = round((mae_ridge + mae_holt) / 2.0, 2)
                        acc_pct = round(max(40.0, min(98.5, (1.0 - wape_ens) * 100.0)), 1)
                else:
                    model_used = "Ensemble (Ridge+Holt ML)" if HAS_SKLEARN else "Ensemble (Mevsimsel+Holt)"
                    chosen_mae = 0.0
                    acc_pct = 68.0

        return {
            "pred_daily": round(max(0.0, pred_daily), 3),
            "weekly_forecast": wk_fc,
            "model_used": model_used,
            "mae": chosen_mae,
            "accuracy_pct": acc_pct,
        }

    def forecast_stock_depletion(
        self, mode: str = "Hibrit (30+90g ML)", cover_days: int = 30, safety_days: int = 7,
    ) -> List[Dict[str, Any]]:
        """Son 90 günlük günlük/haftalık zaman serisi üzerinde çoklu-model ML (Ridge + Holt + Backtest) ile talep tahmini, ABC-XYZ, ROP ve emniyet stoğu hesaplar."""
        cover_days = max(1, int(cover_days))
        safety_days = max(0, int(safety_days))
        today = date.today()
        d90 = today - timedelta(days=89)  # 90 günlük pencere: [d90 .. today]
        start_weekday = d90.weekday()

        products = self.db.get_products()
        movements = self.db.get_movements(limit=15_000)

        # Ürün bazlı 90 günlük günlük net satış (Satış - Müşteri İadesi) zaman serisi + ciro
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
            day_idx = (mdt - d90).days  # 0..89
            slot = stats.setdefault(int(pid), {"daily": [0.0] * 90, "rev90": 0.0})
            slot["daily"][day_idx] += delta
            slot["rev90"] += delta * float(m.get("unit_sale") or 0.0)

        # ABC (90 günlük ciro Pareto sınıflandırması)
        rev_pairs = sorted(
            [(int(p["id"]), max(0.0, stats.get(int(p["id"]), {}).get("rev90", 0.0))) for p in products],
            key=lambda x: x[1],
            reverse=True,
        )
        total_rev90 = sum(v for _, v in rev_pairs)
        abc_map: Dict[int, str] = {}
        cum = 0.0
        for pid, rv in rev_pairs:
            if total_rev90 <= 0 or rv <= 0:
                abc_map[pid] = "C"
            else:
                share_before = cum / total_rev90
                cum += rv
                abc_map[pid] = "A" if share_before < 0.80 else ("B" if share_before < 0.95 else "C")

        rates = self.db.get_fx_rates() if hasattr(self.db, "get_fx_rates") else {"TL": 1.0, "USD": 1.0, "EUR": 1.0}
        results: List[Dict[str, Any]] = []

        for p in products:
            pid = int(p["id"])
            slot = stats.get(pid, {"daily": [0.0] * 90, "rev90": 0.0})
            daily_raw = [max(0.0, round(v, 3)) for v in slot["daily"]]
            daily = self._winsorize_daily(daily_raw)
            sold_30 = round(sum(daily_raw[-30:]), 3)
            sold_90 = round(sum(daily_raw), 3)
            rate_30 = sold_30 / 30.0
            rate_90 = sold_90 / 90.0
            nz_days = [i for i, v in enumerate(daily) if v > 0]
            active_span = max(30, 90 - nz_days[0]) if nz_days else 90
            rate_active = sum(daily) / active_span

            # 13 haftalık seri (son 90 gün — anomali kırpılmış seri üzerinde ML eğitimi)
            weekly = [0.0] * 13
            for d_i, val in enumerate(daily):
                days_ago = 89 - d_i
                w_idx = max(0, min(12, 12 - (days_ago // 7)))
                weekly[w_idx] += val
            weekly = [round(max(0.0, w), 2) for w in weekly]

            slope_per_week, r2_score = self._estimate_weekly_slope_and_r2(weekly)
            fc = self._backtest_and_forecast(daily, weekly, start_weekday, mode)
            pred_daily = fc["pred_daily"]
            cur_qty = float(p["quantity"])

            # Günlük talep standart sapması (σ_d) & haftalık CV (XYZ sınıflandırması)
            d_mean = sum(daily) / 90.0
            demand_std = math.sqrt(sum((v - d_mean) ** 2 for v in daily) / 90.0) if sold_90 > 0 else 0.0
            active_wk = [w for w in weekly if w > 0]
            w_mean = (sum(active_wk) / len(active_wk)) if active_wk else 0.0
            w_std = math.sqrt(sum((w - w_mean) ** 2 for w in active_wk) / len(active_wk)) if len(active_wk) > 1 else 0.0
            cv = (w_std / w_mean) if w_mean > 1e-6 else 9.9
            xyz = "Z" if sold_90 <= 0 else ("X" if cv <= 0.45 else ("Y" if cv <= 0.90 else "Z"))
            abc_xyz = f"{abc_map.get(pid, 'C')}{xyz}"

            # İstatistiksel Emniyet Stoğu (95% hizmet seviyesi: Z=1.65 * σ_d * √L) & ROP
            stat_ss = 1.65 * demand_std * math.sqrt(max(1, safety_days)) if safety_days > 0 else 0.0
            safety_stock_qty = round(max(stat_ss, pred_daily * safety_days * 0.5), 2) if pred_daily > 0 else 0.0
            reorder_point = round(pred_daily * safety_days + safety_stock_qty, 2) if pred_daily > 0 else float(p["critical_level"])

            # Trend etiketi (aktif satış penceresine göre)
            clean_rate_30 = sum(daily[-30:]) / 30.0
            if sold_90 <= 0:
                trend_label = "Durağan"
            elif clean_rate_30 > rate_active * 1.15 or slope_per_week > 0.35:
                trend_label = "↗ Artan"
            elif clean_rate_30 < rate_active * 0.85 or slope_per_week < -0.35:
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

            # Önerilen sipariş adedi: Hedef kapsama talebi + istatistiksel emniyet stoğu - mevcut stok
            demand_target = (pred_daily * cover_days) + safety_stock_qty
            if is_critical_stock(cur_qty, p["critical_level"]):
                demand_target = max(demand_target, float(p["target_level"]), float(p["critical_level"]) * 2.0)
            raw_order = max(0.0, demand_target - cur_qty)
            if p["unit"] in DECIMAL_UNITS:
                rec_order = round(raw_order, 2)
            else:
                rec_order = float(math.ceil(raw_order)) if raw_order > 1e-6 else 0.0

            unit_cost_tl = self.db.to_tl(p["purchase_price"], p.get("currency", "TL"), rates) if hasattr(self.db, "to_tl") else float(p["purchase_price"])
            _, _, est_cost_incl = calc_vat_amounts(unit_cost_tl, rec_order, p["vat_rate"])

            ai_expl = (
                f"Model: {fc['model_used']} | ABC-XYZ: {abc_xyz} | Trend: {trend_label} (R²={r2_score:.2f}) | "
                f"14g Backtest MAE: {fc['mae']:.2f}/hf (Doğruluk %{fc['accuracy_pct']:.0f}) | "
                f"Günlük σ={demand_std:.2f}, Emniyet Stoğu (Z=1.65): {safety_stock_qty:.1f}, ROP: {reorder_point:.1f}."
                if sold_90 > 0
                else f"Son 90 günde satış kaydı yok (Sınıf: {abc_xyz}). Kritik stok sınırı ({p['critical_level']}) esas alındı."
            )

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
                # Gelişmiş ML & Envanter Bilimi alanları
                "model_used": fc["model_used"],
                "mae": fc["mae"],
                "accuracy_pct": fc["accuracy_pct"],
                "r2_score": r2_score,
                "demand_std": round(demand_std, 3),
                "safety_stock_qty": safety_stock_qty,
                "reorder_point": reorder_point,
                "abc_xyz": abc_xyz,
                "weekly_history": weekly[-8:],
                "weekly_forecast": fc["weekly_forecast"],
                "ai_explanation": ai_expl,
            })

        # En acil tükenme riski en üstte sıralansın
        results.sort(key=lambda r: (
            0 if r["risk"] == "TÜKENDİ" else (1 if r["days_until_stockout"] is not None else 2),
            r["days_until_stockout"] if r["days_until_stockout"] is not None else 999999.0,
            -r["recommended_order_qty"],
        ))
        return results

    def build_dashboard_ai_insights(self, limit: int = 3) -> Dict[str, Any]:
        """Ana Panel (Dashboard) için somut, aksiyon alınabilir AI Öngörü Kartı verisi üretir."""
        rows = self.forecast_stock_depletion(mode="Hibrit (30+90g ML)", cover_days=30, safety_days=7)
        active_accs = [float(r["accuracy_pct"]) for r in rows if float(r.get("sold_90d", 0)) > 0 and float(r.get("accuracy_pct", 0)) > 0]
        avg_acc = round(sum(active_accs) / len(active_accs), 1) if active_accs else 0.0
        urgent_count = sum(1 for r in rows if r["risk"] in ("TÜKENDİ", "ACİL (≤7 Gün)", "YAKIN (≤15 Gün)"))
        total_budget = round(sum(float(r.get("estimated_cost_incl", 0)) for r in rows), 2)

        actionable = [r for r in rows if float(r.get("recommended_order_qty", 0)) > 0]
        if not actionable:
            actionable = [r for r in rows if r.get("days_until_stockout") is not None] or rows[:limit]

        top_cards: List[Dict[str, Any]] = []
        for r in actionable[:limit]:
            d_left = r.get("days_until_stockout")
            qty_txt = format_qty_with_unit(r["recommended_order_qty"], r["unit"]) if float(r["recommended_order_qty"]) > 0 else "Takip"
            if d_left == 0:
                text = f"'{r['name']}' stoğu tükendi! Günlük {r['predicted_daily_demand']:.1f} {r['unit']} ML talebine göre önerilen sipariş: {qty_txt}."
            elif d_left is not None:
                text = f"Geçmiş satış verilerine göre '{r['name']}' ürününün stoğu {d_left:.1f} gün içinde tükenecek, önerilen sipariş: {qty_txt}."
            else:
                text = f"'{r['name']}' kritik stok sınırının altında ({format_qty_with_unit(r['current_qty'], r['unit'])}) — önerilen sipariş: {qty_txt}."
            top_cards.append({
                "product_id": r["product_id"],
                "sku": r["sku"],
                "name": r["name"],
                "supplier": r["supplier"],
                "unit": r["unit"],
                "current_qty": r["current_qty"],
                "days_until_stockout": d_left,
                "recommended_order_qty": r["recommended_order_qty"],
                "estimated_cost_incl": r["estimated_cost_incl"],
                "model_used": r.get("model_used", "-"),
                "accuracy_pct": r.get("accuracy_pct", 0.0),
                "abc_xyz": r.get("abc_xyz", "-"),
                "trend_label": r.get("trend_label", "-"),
                "risk": r["risk"],
                "action_text": text,
            })

        if top_cards:
            headline = top_cards[0]["action_text"]
        else:
            headline = f"Yerel ML motoru ({self.engine_label}) hazır — satış hareketleri oluştukça tükenme günü ve otomatik sipariş öngörüleri burada canlı görünür."

        return {
            "engine": self.engine_label,
            "ml_active": self.ml_active,
            "avg_accuracy_pct": avg_acc,
            "urgent_count": urgent_count,
            "total_recommended_budget": total_budget,
            "headline": headline,
            "top_actions": top_cards,
        }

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
