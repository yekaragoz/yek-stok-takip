# -*- coding: utf-8 -*-
"""StokPro Kurumsal v4.4 — Modern CustomTkinter Masaüstü Arayüzü (Bildirim Çanı, Satın Alma, Toptan/İndirimli POS, Demo Veri)."""

from __future__ import annotations

import os
import threading
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import customtkinter as ctk

from app_logger import get_logger
from branding import apply_window_icon, get_logo_ctk_image, install_toplevel_icon_patch, set_windows_app_id
from commerce import (
    COMMERCE_AUDIT_ACTIONS, CommerceService, DISCOUNT_TYPES, PO_STATUSES,
    export_efatura_with_discount_pdf, export_sales_receipt_pdf, export_ubl_with_discount_xml,
)
from database import DatabaseManager
from demo_data import load_rich_demo_data, reset_database
from desktop_extras import (
    AutoBackupManager, DESKTOP_AUDIT_ACTIONS, ProductImageManager, bulk_import_products,
    ensure_image_column, generate_import_template_excel, set_product_image_path,
)
from finance import (
    COLLECTION_METHODS, CURRENCIES, EXTRA_AUDIT_ACTIONS, FinanceService,
    POS_PAYMENT_METHODS, export_customer_statement_pdf, format_money,
)
from fx_live import FX_INTERVAL_LABELS, FX_SOURCES, LiveFXStream
from integrations import IntegrationManager
from lan_sync import LanSyncServer
from models import (
    APP_DEVELOPER_FOOTER, APP_NAME, APP_SHORT_NAME, APP_VERSION, AUDIT_ACTIONS, CHART_PALETTE, COLORS,
    DEFAULT_ADMIN_PASS, DEFAULT_ADMIN_USER, DEFAULT_STAFF_PASS, DEFAULT_STAFF_USER,
    MANUAL_MOVEMENT_TYPES, MARKETPLACE_PLATFORMS, MOV_COUNT, MOV_PURCHASE, MOV_RETURN,
    MOV_SALE, MOV_WASTE, MOVEMENT_TYPES, ROLE_ADMIN, ROLES, UNITS, VAT_RATES,
    format_currency, format_date_tr, format_filesize, format_qty, format_qty_with_unit,
    is_critical_stock, parse_date_iso, parse_decimal, parse_integer, parse_quantity, ui_font,
)
from scanner import open_camera_scanner
from thermal_printer import ThermalPrinterService
from ui_dialogs_pro import InvoiceReturnDialog, RegisterDialog, ThermalReceiptPreviewDialog, UserDetailDialog, build_pro_admin_tab

_UI_LOG = get_logger("ui")


class _LazyReports:
    """Açılış hızını korumak için reports modülünü yalnızca ilk ihtiyaç anında yükler."""
    _mod = None

    def __getattr__(self, name: str):
        if self._mod is None:
            import reports as _r
            self._mod = _r
        return getattr(self._mod, name)


reports = _LazyReports()


class _Modal(ctk.CTkToplevel):
    """Tüm yardımcı modallar için ortak tema, konumlandırma ve Esc kapatma taban sınıfı."""

    def __init__(self, app: "StokTakipApp", title: str, geom: str, resizable: bool = True) -> None:
        super().__init__(app)
        self.app = app
        self.title(title)
        self.geometry(geom)
        if not resizable:
            self.resizable(False, False)
        self.transient(app)
        self.grab_set()
        self.configure(fg_color=COLORS["bg"])
        self.bind("<Escape>", lambda _e: self.destroy())


class StockMovementDialog(_Modal):
    """Ürünler ekranından tek tıkla stok hareketi (depo ve birim dönüşümü destekli) modalı."""

    def __init__(self, app: "StokTakipApp", product: Dict[str, Any], on_success: Callable[[], None]) -> None:
        super().__init__(app, f"Stok Hareketi — {product['name']}", "460x450", False)
        self.product, self.on_success = product, on_success
        self.wh_map = {w["name"]: w["id"] for w in app.db.get_warehouses()}
        wh_names = list(self.wh_map.keys()) or ["Ana Depo"]
        box = app._card(self, 12); box.pack(fill="both", expand=True, padx=16, pady=16)

        app._lbl(box, product["name"], 15, True).pack(anchor="w", padx=14, pady=(12, 2))
        app._lbl(box, f"SKU: {product['sku']} | Mevcut: {format_qty_with_unit(product['quantity'], product['unit'])}", 12, False, "text_muted").pack(anchor="w", padx=14, pady=(0, 8))

        self.wh_var = ctk.StringVar(value=wh_names[0])
        app._lbl(box, "Depo", 12, True).pack(anchor="w", padx=14)
        ctk.CTkOptionMenu(box, values=wh_names, variable=self.wh_var).pack(fill="x", padx=14, pady=(2, 6))

        self.type_var = ctk.StringVar(value=MOV_PURCHASE)
        app._lbl(box, "İşlem Türü", 12, True).pack(anchor="w", padx=14)
        ctk.CTkOptionMenu(box, values=list(MANUAL_MOVEMENT_TYPES), variable=self.type_var, command=self._on_type_change).pack(fill="x", padx=14, pady=(2, 6))

        self.dir_frame, self.dir_var = app._row(box), ctk.StringVar(value="IN")
        ctk.CTkRadioButton(self.dir_frame, text="Artır (+)", variable=self.dir_var, value="IN").pack(side="left", padx=(0, 12))
        ctk.CTkRadioButton(self.dir_frame, text="Azalt (-)", variable=self.dir_var, value="OUT").pack(side="left")

        app._lbl(box, f"Miktar ({product['unit']})", 12, True).pack(anchor="w", padx=14)
        self.qty_entry = ctk.CTkEntry(box, placeholder_text="Örn: 5"); self.qty_entry.pack(fill="x", padx=14, pady=(2, 6))

        self.conv_var = ctk.BooleanVar(value=False)
        if product.get("conversion_unit") and float(product.get("conversion_factor", 1)) > 1:
            ctk.CTkCheckBox(box, text=f"Dönüşüm uygula (1 {product['conversion_unit']} = {format_qty(product['conversion_factor'])} {product['unit']})", variable=self.conv_var, font=ui_font(11)).pack(anchor="w", padx=14, pady=4)

        app._lbl(box, "Açıklama", 12, True).pack(anchor="w", padx=14)
        self.note_entry = ctk.CTkEntry(box, placeholder_text="İşlem notu (isteğe bağlı)"); self.note_entry.pack(fill="x", padx=14, pady=(2, 12))

        brow = app._row(box); brow.pack(fill="x", padx=14, pady=(0, 12))
        app._btn(brow, "Kaydet", self._save, "success").pack(side="left", expand=True, fill="x", padx=(0, 5))
        app._btn(brow, "İptal", self.destroy, "muted").pack(side="left", expand=True, fill="x", padx=(5, 0))

    def _on_type_change(self, val: str) -> None:
        if val == MOV_COUNT:
            self.dir_frame.pack(anchor="w", padx=14, pady=(0, 6), before=self.qty_entry)
        else:
            self.dir_frame.pack_forget()

    def _save(self) -> None:
        try:
            mtype = self.type_var.get()
            unit = self.product["conversion_unit"] if self.conv_var.get() and self.product.get("conversion_unit") else self.product["unit"]
            amount = parse_quantity(self.qty_entry.get(), unit, "Miktar", allow_zero=False)
            mov_id, _ = self.app.db.record_stock_movement(
                self.product["id"], mtype, amount, self.note_entry.get(), *self.app._actor,
                warehouse_id=self.wh_map.get(self.wh_var.get()),
                direction_override=self.dir_var.get() if mtype == MOV_COUNT else None,
                use_conversion=self.conv_var.get(),
            )
            self.app.finance.sync_movement_tl_prices(mov_id, self.product["id"])
            self.on_success(); self.destroy(); messagebox.showinfo("Başarılı", "Stok hareketi kaydedildi.")
        except Exception as exc:
            messagebox.showerror("Hata", str(exc), parent=self)


class BarcodeQrPreviewDialog(_Modal):
    """Canlı Code128 Barkod + QR Kod önizleme ve PDF etiket yazdırma penceresi."""

    def __init__(self, app: "StokTakipApp", product: Dict[str, Any]) -> None:
        super().__init__(app, f"Barkod, QR & Etiket — {product['name']}", "740x450", False)
        from PIL import ImageTk

        bc_img = reports.generate_barcode_image(product); bc_img.thumbnail((350, 210))
        qr_img = reports.generate_qr_image(product); qr_img.thumbnail((240, 240))
        self._bc_photo, self._qr_photo = ImageTk.PhotoImage(bc_img), ImageTk.PhotoImage(qr_img)

        app._lbl(self, f"{product['name']} | SKU: {product['sku']} | Barkod: {product['barcode']}", 14, True).pack(pady=(12, 6))
        grid = app._row(self); grid.pack(fill="both", expand=True, padx=14); grid.grid_columnconfigure((0, 1), weight=1)
        for col, ttl, photo in ((0, "Code128 Barkod", self._bc_photo), (1, "Kurumsal QR Kod", self._qr_photo)):
            c = app._card(grid, 12); c.grid(row=0, column=col, sticky="nsew", padx=5, pady=4)
            app._lbl(c, ttl, 13, True).pack(pady=(8, 4))
            tk.Label(c, image=photo, bg="white").pack(pady=8)

        bar = app._row(self); bar.pack(fill="x", padx=14, pady=12)
        app._btn(bar, "Barkod PNG Kaydet", lambda: self._save(".png", f"barkod_{product['barcode']}.png", lambda p: reports.generate_barcode_image(product, p)), "primary").pack(side="left", expand=True, fill="x", padx=3)
        app._btn(bar, "QR PNG Kaydet", lambda: self._save(".png", f"qr_{product['sku']}.png", lambda p: reports.generate_qr_image(product, p)), "teal").pack(side="left", expand=True, fill="x", padx=3)
        app._btn(bar, "Etiket PDF Kaydet", lambda: self._save(".pdf", f"etiket_{product['sku']}.pdf", lambda p: reports.export_product_label_pdf(p, app.db.get_company_name(), product, 4)), "purple").pack(side="left", expand=True, fill="x", padx=3)
        app._btn(bar, "Kapat", self.destroy, "muted", width=80).pack(side="left", padx=3)

    def _save(self, ext: str, initial: str, fn: Callable[[str], None]) -> None:
        path = filedialog.asksaveasfilename(parent=self, defaultextension=ext, initialfile=initial, filetypes=[(ext.upper()[1:], f"*{ext}")])
        if path:
            fn(path); messagebox.showinfo("Kaydedildi", f"Dosya kaydedildi:\n{path}", parent=self)


class _PaymentDialog(_Modal):
    """Müşteri tahsilatı ve tedarikçi ödemesi için ortak cari ödeme penceresi."""

    def __init__(self, app: "StokTakipApp", title: str, party_name: str, balance_lbl: str, balance: float,
                 amt_lbl: str, default_method: str, note_ph: str, btn_text: str, on_save: Callable[[float, str, str], Tuple[Any, float]],
                 ok_title: str, ok_prefix: str, err_title: str, on_success: Callable[[], None]) -> None:
        super().__init__(app, title, "430x355", False)
        self._amt_lbl, self._on_save, self._ok_title, self._ok_prefix, self._err_title, self._on_success = amt_lbl, on_save, ok_title, ok_prefix, err_title, on_success
        box = app._card(self, 12); box.pack(fill="both", expand=True, padx=16, pady=16)
        app._lbl(box, party_name, 15, True).pack(anchor="w", padx=14, pady=(12, 2))
        app._lbl(box, f"{balance_lbl}: {format_currency(balance)}", 13, True, "danger").pack(anchor="w", padx=14, pady=(0, 10))

        app._lbl(box, f"{amt_lbl} (₺)", 12, True).pack(anchor="w", padx=14)
        self.amt_e = ctk.CTkEntry(box, placeholder_text="Örn: 1500"); self.amt_e.pack(fill="x", padx=14, pady=(2, 8))
        if float(balance) > 0:
            self.amt_e.insert(0, f"{float(balance):.2f}")

        app._lbl(box, "Ödeme Türü", 12, True).pack(anchor="w", padx=14)
        self.pay_var = ctk.StringVar(value=default_method)
        ctk.CTkOptionMenu(box, values=list(COLLECTION_METHODS), variable=self.pay_var).pack(fill="x", padx=14, pady=(2, 8))

        app._lbl(box, "Açıklama", 12, True).pack(anchor="w", padx=14)
        self.note_e = ctk.CTkEntry(box, placeholder_text=note_ph); self.note_e.pack(fill="x", padx=14, pady=(2, 14))

        brow = app._row(box); brow.pack(fill="x", padx=14)
        app._btn(brow, btn_text, self._save, "success").pack(side="left", expand=True, fill="x", padx=(0, 5))
        app._btn(brow, "İptal", self.destroy, "muted").pack(side="left", expand=True, fill="x", padx=(5, 0))

    def _save(self) -> None:
        try:
            amt = parse_decimal(self.amt_e.get(), self._amt_lbl, allow_zero=False)
            _, new_bal = self._on_save(amt, self.pay_var.get(), self.note_e.get())
            self._on_success(); self.destroy()
            messagebox.showinfo(self._ok_title, f"{self._ok_prefix}\nKalan Borç Bakiyesi: {format_currency(new_bal)}")
        except Exception as exc:
            messagebox.showerror(self._err_title, str(exc), parent=self)


class CollectionDialog(_PaymentDialog):
    """Müşteri cari hesabından tahsilat alma penceresi."""

    def __init__(self, app: "StokTakipApp", customer: Dict[str, Any], on_success: Callable[[], None]) -> None:
        super().__init__(
            app, f"Tahsilat Al — {customer['name']}", customer["name"], "Güncel Borç Bakiyesi", float(customer["balance"]),
            "Tahsilat Tutarı", COLLECTION_METHODS[0], "Tahsilat açıklaması (isteğe bağlı)", "💰 Tahsilatı Kaydet",
            lambda a, m, n: app.finance.record_collection(customer["id"], a, m, n, *app._actor),
            "Tahsilat Alındı", "Tahsilat işlendi.", "Tahsilat Hatası", on_success,
        )


class SupplierPaymentDialog(_PaymentDialog):
    """Tedarikçi cari hesabına yapılan ödemeyi kaydetme penceresi."""

    def __init__(self, app: "StokTakipApp", supplier: Dict[str, Any], on_success: Callable[[], None]) -> None:
        super().__init__(
            app, f"Tedarikçi Ödemesi — {supplier['company_name']}", supplier["company_name"], "Güncel Tedarikçi Borcumuz",
            float(supplier.get("balance", 0)), "Ödeme Tutarı", COLLECTION_METHODS[2], "Fatura / dekont notu", "💸 Ödemeyi Kaydet",
            lambda a, m, n: app.commerce.record_supplier_payment(supplier["id"], a, m, n, *app._actor),
            "Ödeme Kaydedildi", "Tedarikçi ödemesi işlendi.", "Ödeme Hatası", on_success,
        )


class PriceHistoryDialog(_Modal):
    """Ürüne ait tüm fiyat değişim geçmişini tablo halinde gösteren pencere."""

    def __init__(self, app: "StokTakipApp", product: Dict[str, Any]) -> None:
        super().__init__(app, f"Fiyat Değişim Geçmişi — {product['name']}", "760x420")
        app._lbl(self, f"{product['name']} (SKU: {product['sku']})", 15, True).pack(anchor="w", padx=16, pady=(12, 4))
        tv = app._make_table(self, [
            ("dt", "Tarih / Saat", 130), ("cur", "Para Birimi", 75), ("ob", "Eski Alış", 95),
            ("nb", "Yeni Alış", 95), ("os", "Eski Satış", 95), ("ns", "Yeni Satış", 95), ("u", "Değiştiren", 105),
        ], height=12)
        app._style_treeviews()
        hist = list(reversed(app.finance.get_price_history(product["id"])))
        app._fill_tree(tv, [
            (str(h["id"]), (f"{format_date_tr(h['change_date'])} {str(h['change_time'])[:5]}", h["currency"],
                            format_money(h["old_purchase_price"], h["currency"]), format_money(h["new_purchase_price"], h["currency"]),
                            format_money(h["old_sale_price"], h["currency"]), format_money(h["new_sale_price"], h["currency"]), h["username"]), "")
            for h in hist
        ])
        app._btn(self, "Kapat", self.destroy, "muted", width=110).pack(pady=(6, 12))


class BulkImportResultDialog(_Modal):
    """Toplu Excel/CSV ürün içe aktarma özet ve hatalı satır rapor penceresi."""

    def __init__(self, app: "StokTakipApp", result: Dict[str, Any]) -> None:
        super().__init__(app, "Toplu Ürün İçeri Aktarma Raporu", "660x430")
        box = app._card(self, 12); box.pack(fill="both", expand=True, padx=16, pady=16)
        app._lbl(box, "📤 Toplu İçeri Aktarma Tamamlandı", 16, True, "primary").pack(anchor="w", padx=14, pady=(12, 6))
        krow = app._row(box); krow.pack(fill="x", padx=14, pady=(0, 8)); krow.grid_columnconfigure((0, 1, 2), weight=1)
        for idx, (ttl, val, col) in enumerate((
            ("İncelenen Satır", str(result["total_rows"]), "primary"),
            ("Başarıyla Aktarılan", str(result["imported"]), "success"),
            ("Atlanan (Hatalı)", str(result["skipped"]), "danger" if result["skipped"] > 0 else "text_muted"),
        )):
            c = ctk.CTkFrame(krow, fg_color=COLORS["surface_alt"], corner_radius=8); c.grid(row=0, column=idx, sticky="nsew", padx=4)
            app._lbl(c, ttl, 11, False, "text_muted").pack(anchor="w", padx=10, pady=(6, 0))
            app._lbl(c, val, 17, True, col).pack(anchor="w", padx=10, pady=(2, 6))
        app._lbl(box, "Atlanan Satır Detayları:", 12, True).pack(anchor="w", padx=14, pady=(4, 2))
        txt = ctk.CTkTextbox(box, fg_color=COLORS["surface_alt"], border_width=1, border_color=COLORS["border"], font=ui_font(11.5))
        txt.pack(fill="both", expand=True, padx=14, pady=(0, 10))
        txt.insert("1.0", "\n".join(f"• {err}" for err in result["errors"]) if result["errors"] else "✅ Tüm satırlar hatasız olarak doğrulandı ve veritabanına aktarıldı.")
        txt.configure(state="disabled")
        app._btn(box, "Tamam", self.destroy, "primary", width=120).pack(pady=(0, 12))


class ShortcutsDialog(_Modal):
    """F1 Klavye Kısayol Rehberi penceresi."""

    SHORTCUTS = (
        ("F1", "Klavye kısayol rehberini açar"),
        ("F2", "Ürün Yönetimi ekranına geçer, yeni ürün için formu temizleyip Barkod alanına odaklanır"),
        ("F3", "Hızlı Barkod Terminali ekranını açar ve barkod kutusuna odaklanır"),
        ("F4", "Müşteriler & Cari Hesap ekranını açar"),
        ("F5", "Hızlı Satış POS ekranını açar ve barkod/QR okuma alanına odaklanır"),
        ("Ctrl + F", "Aktif ekrandaki anlık arama kutusuna odaklanır (diğer ekranlarda Ürün Aramaya geçer)"),
        ("Ctrl + T", "Koyu ve Açık tema arasında anında geçiş yapar"),
        ("F11", "Tam ekran modunu açar / kapatır"),
        ("Alt + Enter", "Pencereyi ekranı kaplayacak şekilde büyütür / normal boyuta döndürür"),
        ("Enter", "Barkod/QR girişi, Akıllı Arama veya oturum açma işlemini onaylar"),
        ("Esc", "Tam ekrandan çıkar veya açık yardımcı pencereyi kapatır"),
    )

    def __init__(self, app: "StokTakipApp") -> None:
        super().__init__(app, "⌨️ Klavye Kısayol Rehberi (F1)", "620x500", False)
        card = app._card(self, 12); card.pack(fill="both", expand=True, padx=16, pady=16)
        app._lbl(card, "⌨️ Hızlı Klavye Kısayolları", 17, True, "primary").pack(anchor="w", padx=16, pady=(14, 2))
        app._lbl(card, "Günlük depo, satış ve arama işlemlerini klavyeden hızlandırın.", 11.5, False, "text_muted").pack(anchor="w", padx=16, pady=(0, 10))
        body = app._row(card); body.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        for key, desc in self.SHORTCUTS:
            row = ctk.CTkFrame(body, fg_color=COLORS["surface_alt"], corner_radius=8); row.pack(fill="x", pady=3)
            app._lbl(row, key, 12, True, "primary", width=96).pack(side="left", padx=(10, 8), pady=6)
            app._lbl(row, desc, 11.5, False, "text", anchor="w", justify="left", wraplength=445).pack(side="left", fill="x", expand=True, padx=(0, 10), pady=6)
        app._btn(card, "Kapat (Esc)", self.destroy, "primary", width=130).pack(pady=(4, 12))


class NotificationCenterDialog(_Modal):
    """Üst menüdeki Bildirim Çanından açılan tek merkezli uyarı ve hızlı yönlendirme penceresi."""

    def __init__(self, app: "StokTakipApp") -> None:
        super().__init__(app, "🔔 Bildirim Merkezi — Aktif Uyarılar", "660x520")
        hdr = app._row(self); hdr.pack(fill="x", padx=16, pady=(12, 6))
        app._lbl(hdr, "🔔 Tek Merkezli Bildirim & Uyarı Listesi", 16, True).pack(side="left")
        app._btn(hdr, "🔄 Yenile", self._reload, "muted", width=88, height=28).pack(side="right")

        fbar = app._row(self); fbar.pack(fill="x", padx=16, pady=(0, 6))
        cats = ["Tümü", "Kritik Stok", "SKT Uyarısı", "Müşteri Borcu"] + (["AI Anomali"] if app.is_admin else [])
        self.cat_var = ctk.StringVar(value="Tümü")
        for c in cats:
            app._btn(fbar, c, lambda v=c: self._set_filter(v), "muted", height=26, font=ui_font(11)).pack(side="left", padx=2)
        self.count_lbl = app._lbl(fbar, "", 11, True, "danger"); self.count_lbl.pack(side="right", padx=4)

        self.scroll = ctk.CTkScrollableFrame(self, fg_color=COLORS["surface"], corner_radius=12, border_width=1, border_color=COLORS["border"])
        self.scroll.pack(fill="both", expand=True, padx=16, pady=(0, 10))
        app._btn(self, "Kapat (Esc)", self.destroy, "muted", width=120).pack(pady=(0, 12))
        self._reload()

    def _set_filter(self, cat: str) -> None:
        self.cat_var.set(cat); self._render()

    def _reload(self) -> None:
        self._alerts = self.app._refresh_notifications_badge(); self._render()

    def _render(self) -> None:
        for w in self.scroll.winfo_children():
            w.destroy()
        cat = self.cat_var.get()
        items = [a for a in self._alerts if cat == "Tümü" or a["category"] == cat]
        self.count_lbl.configure(text=f"{len(items)} uyarı")
        if not items:
            self.app._lbl(self.scroll, "✅ Bu kategoride aktif uyarı bulunmuyor.", 13, True, "success").pack(pady=36)
            return
        for alert in items:
            acc = "danger" if alert["severity"] == "critical" else "warning"
            card = ctk.CTkFrame(self.scroll, fg_color=COLORS["surface_alt"], corner_radius=10, border_width=1, border_color=COLORS[acc])
            card.pack(fill="x", padx=6, pady=4)
            left = self.app._row(card); left.pack(side="left", fill="both", expand=True, padx=10, pady=7)
            self.app._lbl(left, f"{alert['icon']}  {alert['title']}", 12, True, acc, anchor="w").pack(anchor="w")
            self.app._lbl(left, alert["detail"], 11, False, "text_muted", anchor="w", justify="left", wraplength=470).pack(anchor="w")
            self.app._btn(card, "Git ➡", lambda a=alert: self._go(a), "primary", width=72, height=28, font=ui_font(11, "bold")).pack(side="right", padx=8)

    def _go(self, alert: Dict[str, Any]) -> None:
        self.destroy(); self.app._navigate_from_notification(alert)


class StokTakipApp(ctk.CTk):
    """StokPro Kurumsal v4.4 Masaüstü Envanter, Satın Alma, Cari/Finans, ERP, Kamera Okuyucu ve Yerel AI Uygulaması."""

    def __init__(self, db_path: Optional[str] = None) -> None:
        super().__init__()
        self.db = DatabaseManager(db_path=db_path)
        self.finance = FinanceService(self.db)
        self.commerce = CommerceService(self.db, self.finance)
        self.printer = ThermalPrinterService(self.db)
        self.integrations = IntegrationManager(self.db)
        self.lan_server = LanSyncServer(self.db, self.finance)
        ensure_image_column(self.db)
        self.project_dir = os.path.dirname(os.path.abspath(self.db.db_path))
        self.img_mgr = ProductImageManager(self.project_dir)
        self.auto_backup = AutoBackupManager(self.db.db_path, os.path.join(self.project_dir, "backups"), keep_days=5)
        self.theme_mode = self.db.get_theme()
        ctk.set_appearance_mode(self.theme_mode)
        ctk.set_default_color_theme("blue")

        self.current_user: Optional[Dict[str, Any]] = None
        self.active_page = "dashboard"
        self.nav_buttons: Dict[str, ctk.CTkButton] = {}
        self.pages: Dict[str, ctk.CTkFrame] = {}
        self._page_builders: Dict[str, Callable[[ctk.CTkFrame], None]] = {}
        self.trees: List[ttk.Treeview] = []
        self._chart_canvases: List[Any] = []
        self._price_chart_canvas = self._chart_after_id = self._notif_after_id = self._fx_ui_after_id = self._ai_engine = None
        self._smart_search_active = self._closing = False
        self._fx_lock = threading.Lock()
        self._pending_fx_snap: Optional[Dict[str, Any]] = None
        self._fx_pending_changed: bool = False
        self._selected_product_id = self._selected_supplier_id = self._selected_warehouse_id = self._selected_user_id = self._selected_customer_id = self._selected_po_id = None
        self._pending_image_path, self._last_pos_invoice_id = "", None
        self._shortcuts_win = self._notif_win = self._quick_product = None
        self._cached_notifications: List[Dict[str, Any]] = []
        self._pos_cart: Dict[int, Dict[str, Any]] = {}
        self._po_draft_items: List[Dict[str, Any]] = []
        self._bom_draft_items: List[Tuple[int, str, str, float]] = []
        self._count_entries: Dict[int, float] = {}

        fx_en = self.db.get_setting("fx_live_enabled", "1") == "1"
        fx_src = self.db.get_setting("fx_live_source", FX_SOURCES[0])
        fx_iv = self.db.get_setting("fx_live_interval", FX_INTERVAL_LABELS[0])
        self.fx_stream = LiveFXStream(self.finance, on_update=self._enqueue_fx_tick, enabled=fx_en, source=fx_src, interval_label=fx_iv)
        self.fx_stream.start()
        self._fx_ui_after_id = self.after(120, self._poll_fx_tick_ui)

        self._is_fullscreen = False
        self._pre_fs_geom = "1140x670"
        self._pre_fs_state = "normal"

        set_windows_app_id()
        install_toplevel_icon_patch()
        self.title(self._make_window_title())
        apply_window_icon(self)
        self.after(260, lambda: apply_window_icon(self))
        self.resizable(True, True)
        try:
            scale = max(1.0, float(self._get_window_scaling()))
        except Exception:
            scale = 1.0
        lsw = max(800, int(self.winfo_screenwidth() / scale))
        lsh = max(560, int(self.winfo_screenheight() / scale))
        init_w = min(1120, max(880, lsw - 60))
        init_h = min(650, max(540, lsh - 75))
        pos_x, pos_y = max(0, (lsw - init_w) // 2), max(0, (lsh - init_h) // 2 - 14)
        self.geometry(f"{init_w}x{init_h}+{pos_x}+{pos_y}")
        self.minsize(min(840, lsw - 40), min(520, lsh - 60))
        self.update_idletasks()
        self._pre_fs_geom = tk.Tk.wm_geometry(self)
        self.configure(fg_color=COLORS["bg"])
        self.protocol("WM_DELETE_WINDOW", self._on_app_close)
        self._bind_global_shortcuts()
        self.root_container = ctk.CTkFrame(self, fg_color=COLORS["bg"], corner_radius=0)
        self.root_container.pack(fill="both", expand=True)
        self._show_login_view()
        threading.Thread(target=self._prewarm_charts_bg, daemon=True).start()

    def report_callback_exception(self, exc, val, tb) -> None:
        """Beklenmeyen Tk arayüz hatalarını logs/app.log dosyasına kaydeder."""
        _UI_LOG.exception("Tkinter arayüz hatası", exc_info=(exc, val, tb))
        super().report_callback_exception(exc, val, tb)

    # === Kısayollar, Tam Ekran, Kapanış Yedeği & Özellikler ===
    def _bind_global_shortcuts(self) -> None:
        for seq, fn in (
            ("<F1>", self._show_shortcuts_dialog), ("<F2>", self._shortcut_new_product),
            ("<F3>", lambda: self._shortcut_focus_page("quick", "quick_code")),
            ("<F4>", lambda: self._shortcut_focus_page("customers", "cust_search")),
            ("<F5>", lambda: self._shortcut_focus_page("pos", "pos_scan_entry")),
            ("<F11>", self._toggle_fullscreen),
            ("<Alt-Return>", self._toggle_maximize),
            ("<Escape>", self._on_global_escape),
            ("<Control-f>", self._shortcut_focus_search), ("<Control-F>", self._shortcut_focus_search),
            ("<Control-t>", self._toggle_theme), ("<Control-T>", self._toggle_theme),
        ):
            self.bind_all(seq, lambda _e, f=fn: f())

    def _sync_fullscreen_buttons(self) -> None:
        lbl = "🗗 Çık (F11)" if self._is_fullscreen else "⛶ Tam Ekran"
        for attr in ("fs_btn", "login_fs_btn"):
            btn = getattr(self, attr, None)
            if btn is not None and btn.winfo_exists():
                btn.configure(text=lbl)

    def _make_window_title(self) -> str:
        comp = self.db.get_company_name()
        if not comp or comp.strip().lower() == APP_NAME.strip().lower():
            return f"{APP_NAME} ({APP_SHORT_NAME}) v{APP_VERSION}"
        return f"{comp} — {APP_NAME} v{APP_VERSION}"

    def _get_monitor_rect(self) -> Tuple[int, int, int, int]:
        """Pencerenin bulunduğu monitörün gerçek fiziksel (DPI'sız) piksel koordinatlarını döndürür."""
        if os.name == "nt":
            try:
                import ctypes
                import ctypes.wintypes as wt

                class _MONITORINFO(ctypes.Structure):
                    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]

                user32 = ctypes.windll.user32
                hwnd = user32.GetParent(self.winfo_id()) or self.winfo_id()
                hmon = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
                mi = _MONITORINFO()
                mi.cbSize = ctypes.sizeof(_MONITORINFO)
                if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                    r = mi.rcMonitor
                    return int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top)
                return 0, 0, int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))
            except Exception:
                pass
        return 0, 0, int(self.winfo_screenwidth()), int(self.winfo_screenheight())

    def _toggle_fullscreen(self) -> None:
        """Gerçek tam ekran modunu Windows DPI ölçeklemesinde tüm fiziksel ekranı (örn. 1920x1080) kaplayacak şekilde açar/kapatır."""
        try:
            if not self._is_fullscreen:
                self._pre_fs_state = self.state()
                if self._pre_fs_state == "normal":
                    self._pre_fs_geom = tk.Tk.wm_geometry(self)
                ml, mt, mw, mh = self._get_monitor_rect()
                if os.name == "nt":
                    # Windows + CustomTkinter DPI ölçeklemesinde önce zoomed yapıp fiziksel monitör boyutunu uygulamak
                    # pencerenin 1536x864'te kalıp köşeye sıkışmasını kesin olarak engeller.
                    self.state("zoomed")
                    self.update_idletasks()
                self.attributes("-fullscreen", True)
                if os.name == "nt":
                    fs_geom = f"{mw}x{mh}+{ml}+{mt}"
                    tk.Tk.wm_geometry(self, fs_geom)
                    self.after(60, lambda g=fs_geom: tk.Tk.wm_geometry(self, g) if self._is_fullscreen else None)
                self._is_fullscreen = True
            else:
                self.attributes("-fullscreen", False)
                self._is_fullscreen = False
                if os.name == "nt":
                    self.state("normal")
                self.update_idletasks()
                if self._pre_fs_state == "zoomed":
                    try:
                        self.state("zoomed")
                    except Exception:
                        if self._pre_fs_geom:
                            tk.Tk.wm_geometry(self, self._pre_fs_geom)
                elif self._pre_fs_geom:
                    tk.Tk.wm_geometry(self, self._pre_fs_geom)
            self._sync_fullscreen_buttons()
        except Exception as exc:
            _UI_LOG.warning("Tam ekran geçiş hatası: %s", exc)

    def _toggle_maximize(self) -> None:
        """Pencereyi ekranı kaplayacak şekilde büyütür (zoomed) veya normal boyuta döndürür."""
        try:
            if self._is_fullscreen:
                self._toggle_fullscreen()
                return
            if self.state() == "zoomed":
                self.state("normal")
            else:
                self.state("zoomed")
        except Exception as exc:
            _UI_LOG.warning("Pencere büyütme hatası: %s", exc)

    def _on_global_escape(self) -> None:
        if self._is_fullscreen and self.grab_current() is None:
            self._toggle_fullscreen()

    def _show_shortcuts_dialog(self) -> None:
        if self._shortcuts_win is not None and self._shortcuts_win.winfo_exists():
            self._shortcuts_win.focus_force(); return
        self._shortcuts_win = ShortcutsDialog(self)

    def _shortcut_new_product(self) -> None:
        if not self.current_user:
            return
        self.show_page("products"); self._clear_product_form()
        if hasattr(self, "pf") and "barcode" in self.pf:
            self.pf["barcode"].focus_set()

    def _shortcut_focus_page(self, page_key: str, attr: str) -> None:
        if not self.current_user:
            return
        self.show_page(page_key)
        w = getattr(self, attr, None)
        if w is not None and w.winfo_exists():
            w.focus_set()

    def _shortcut_focus_search(self) -> None:
        if not self.current_user:
            return
        mapping = {"products": "prod_search", "customers": "cust_search", "movements": "mov_search", "suppliers": "sup_search",
                   "warehouses": "ws_search", "purchase_orders": "po_search", "pos": "pos_scan_entry", "quick": "quick_code", "admin": "aud_search"}
        attr = mapping.get(self.active_page)
        if not attr:
            self.show_page("products"); attr = "prod_search"
        w = getattr(self, attr, None)
        if w is not None and w.winfo_exists():
            w.focus_set()
            try:
                w.select_range(0, "end")
            except Exception:
                pass

    def _cancel_after(self, attr: str) -> None:
        aid = getattr(self, attr, None)
        if aid:
            try:
                self.after_cancel(aid)
            except Exception:
                pass
            setattr(self, attr, None)

    def _on_app_close(self) -> None:
        """Program kapatılırken canlı kur akışını durdurur ve backups/ klasörüne son 5 günün SQLite yedeğini otomatik alır."""
        if self._closing:
            return
        self._closing = True
        self._cancel_after("_chart_after_id"); self._cancel_after("_notif_after_id"); self._cancel_after("_fx_ui_after_id")
        try:
            self.fx_stream.stop()
        except Exception:
            pass
        try:
            self.lan_server.stop()
        except Exception:
            pass
        try:
            backup_path, deleted = self.auto_backup.run_exit_backup()
            if backup_path and self.current_user:
                extra = f" | {len(deleted)} eski yedek temizlendi" if deleted else ""
                self.db.log_audit(*self._actor, "Otomatik Yedekleme", os.path.basename(backup_path), f"Kapanış otomatik yedeği (son 5 gün korumalı){extra}")
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass

    @staticmethod
    def _prewarm_charts_bg() -> None:
        try:
            import matplotlib.backends.backend_tkagg  # noqa: F401
            import matplotlib.figure  # noqa: F401
        except Exception:
            pass

    @property
    def ai(self):
        if self._ai_engine is None:
            from analytics import LocalAIAnalytics
            self._ai_engine = LocalAIAnalytics(self.db)
        return self._ai_engine

    @property
    def is_admin(self) -> bool:
        return bool(self.current_user and self.current_user.get("role") == ROLE_ADMIN)

    @property
    def _actor(self) -> Tuple[str, str]:
        return self.current_user["username"], self.current_user["role"]

    # === Yeniden Kullanılabilir UI Bileşenleri & Tema Yönetimi ===
    @staticmethod
    def _card(parent: tk.Widget, corner_radius: int = 10, border_color=None, **kw) -> ctk.CTkFrame:
        return ctk.CTkFrame(parent, fg_color=COLORS["surface"], corner_radius=corner_radius, border_width=1, border_color=border_color or COLORS["border"], **kw)

    @staticmethod
    def _row(parent: tk.Widget, **kw) -> ctk.CTkFrame:
        return ctk.CTkFrame(parent, fg_color="transparent", **kw)

    @staticmethod
    def _lbl(parent: tk.Widget, text: str, size: float = 12, bold: bool = False, color: str = "text", **kw) -> ctk.CTkLabel:
        return ctk.CTkLabel(parent, text=text, font=ui_font(size, "bold" if bold else "normal"), text_color=COLORS[color], **kw)

    @staticmethod
    def _btn(parent: tk.Widget, text: str, cmd: Callable, style: str = "primary", **kw) -> ctk.CTkButton:
        if style == "muted":
            return ctk.CTkButton(parent, text=text, command=cmd, fg_color=COLORS["surface_alt"], text_color=COLORS["text"], hover_color=COLORS["nav_hover"], **kw)
        return ctk.CTkButton(parent, text=text, command=cmd, fg_color=COLORS[style], hover_color=COLORS.get(f"{style}_hover", COLORS[style]), **kw)

    @staticmethod
    def _set_e(entry: ctk.CTkEntry, val: Any = "") -> None:
        entry.delete(0, "end")
        if val != "" and val is not None:
            entry.insert(0, str(val))

    @staticmethod
    def _set_menu(menu: ctk.CTkOptionMenu, var: ctk.StringVar, values: List[str]) -> None:
        menu.configure(values=values)
        if var.get() not in values:
            var.set(values[0])

    def _pbtn(self, parent: tk.Widget, text: str, cmd: Callable, style: str = "primary", w: Optional[int] = None, side: str = "left", padx: Any = 2, **kw) -> ctk.CTkButton:
        if w is not None:
            kw["width"] = w
        b = self._btn(parent, text, cmd, style, **kw)
        b.pack(side=side, padx=padx)
        return b

    def _safe(self, fn: Callable, err_title: str = "Hata") -> None:
        try:
            fn()
        except Exception as exc:
            messagebox.showerror(err_title, str(exc))

    def _sel(self, tv: ttk.Treeview, warn: str = "") -> Optional[str]:
        sel = tv.selection()
        if not sel:
            if warn:
                messagebox.showwarning("Seçim Yok", warn)
            return None
        return sel[0]

    def _fill_ledger(self, tree: ttk.Treeview, lbl: ctk.CTkLabel, title: str, name: str, bal: float, ledger: List[Dict[str, Any]]) -> None:
        lbl.configure(text=f"{title} — {name} | Güncel Borç: {format_currency(bal)}")
        self._fill_tree(tree, [
            (str(i), (format_date_tr(ev["date"]), ev["doc_no"], ev["kind"], format_currency(ev["debit"]) if ev["debit"] > 0 else "-",
                      format_currency(ev["credit"]) if ev["credit"] > 0 else "-", format_currency(ev["balance"])), "critical" if ev["debit"] > 0 else "")
            for i, ev in enumerate(ledger, 1)
        ])

    def _kpi_row(self, parent: tk.Widget, specs: Sequence[Tuple[str, str, str]], pady: Tuple[int, int] = (0, 6)) -> Dict[str, ctk.CTkLabel]:
        bar = self._row(parent); bar.pack(fill="x", pady=pady)
        bar.grid_columnconfigure(tuple(range(len(specs))), weight=1)
        out: Dict[str, ctk.CTkLabel] = {}
        for idx, (k, ttl, col) in enumerate(specs):
            c = self._card(bar); c.grid(row=0, column=idx, sticky="nsew", padx=4)
            self._lbl(c, ttl, 11, False, "text_muted").pack(anchor="w", padx=11, pady=(7, 0))
            lbl = self._lbl(c, "-", 15.5, True, col); lbl.pack(anchor="w", padx=11, pady=(2, 7))
            out[k] = lbl
        return out

    def _clear_root(self) -> None:
        self._cancel_after("_chart_after_id"); self._cancel_after("_notif_after_id")
        for w in self.root_container.winfo_children():
            w.destroy()
        self.trees.clear(); self.pages.clear(); self._page_builders.clear(); self.nav_buttons.clear(); self._chart_canvases.clear()

    def _toggle_theme(self) -> None:
        self.theme_mode = "light" if self.theme_mode == "dark" else "dark"
        ctk.set_appearance_mode(self.theme_mode)
        self.db.set_theme(self.theme_mode)
        self._style_treeviews()
        if self.current_user:
            if self.active_page == "dashboard":
                self._refresh_dashboard()
            elif self.active_page == "products":
                self._refresh_products()
                p = self.db.get_product_by_id(self._selected_product_id) if self._selected_product_id else None
                if p:
                    self._draw_price_history_chart(p); self._update_product_photo_preview(p.get("image_path", ""))
                else:
                    self._update_product_photo_preview(self._pending_image_path)
            elif self.active_page == "pos":
                self._render_pos_cart()
            elif self.active_page == "quick":
                self._update_quick_photo_preview(self._quick_product.get("image_path", "") if self._quick_product else "")
        if hasattr(self, "theme_btn") and self.theme_btn.winfo_exists():
            self.theme_btn.configure(text="☀️ Açık Tema" if self.theme_mode == "dark" else "🌙 Koyu Tema")

    def _style_treeviews(self) -> None:
        dark = self.theme_mode == "dark"
        bg = COLORS["normal_row_even_dark"] if dark else COLORS["normal_row_even_light"]
        fg = "#F8FAFC" if dark else "#0F172A"
        style = ttk.Style(self); style.theme_use("clam")
        for sname, rh in (("Stok.Treeview", 26), ("StokImg.Treeview", 36)):
            style.configure(sname, background=bg, foreground=fg, fieldbackground=bg, rowheight=rh, font=("Segoe UI", 9), borderwidth=0)
            style.map(sname, background=[("selected", "#2563EB" if dark else "#BFDBFE")], foreground=[("selected", "#FFFFFF" if dark else "#0F172A")])
            style.configure(f"{sname}.Heading", background="#1E3A8A" if dark else "#2563EB", foreground="#FFFFFF", font=("Segoe UI", 9, "bold"), relief="flat", padding=(6, 5))
            style.map(f"{sname}.Heading", background=[("active", "#1D4ED8")])
        even, odd = (COLORS["normal_row_even_dark"], COLORS["normal_row_odd_dark"]) if dark else (COLORS["normal_row_even_light"], COLORS["normal_row_odd_light"])
        crit, warn = (COLORS["critical_row_dark"], COLORS["warn_row_dark"]) if dark else (COLORS["critical_row_light"], COLORS["warn_row_light"])
        for tv in list(self.trees):
            if tv.winfo_exists():
                tv.tag_configure("even", background=even, foreground=fg); tv.tag_configure("odd", background=odd, foreground=fg)
                tv.tag_configure("critical", background=crit, foreground="#FCA5A5" if dark else "#991B1B")
                tv.tag_configure("warning", background=warn, foreground="#FCD34D" if dark else "#92400E")

    def _make_table(self, parent: tk.Widget, columns: Sequence[Tuple[str, str, int]], height: int = 12, with_icon_col: bool = False, icon_width: int = 46) -> ttk.Treeview:
        wrap = self._card(parent); wrap.pack(fill="both", expand=True, pady=4)
        tv = ttk.Treeview(wrap, columns=[c[0] for c in columns], show="tree headings" if with_icon_col else "headings",
                          style="StokImg.Treeview" if with_icon_col else "Stok.Treeview", height=height)
        vsb, hsb = ttk.Scrollbar(wrap, orient="vertical", command=tv.yview), ttk.Scrollbar(wrap, orient="horizontal", command=tv.xview)
        tv.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        if with_icon_col:
            tv.heading("#0", text="Görsel"); tv.column("#0", width=icon_width, minwidth=icon_width, stretch=False, anchor="center")
        for cid, label, width in columns:
            tv.heading(cid, text=label); tv.column(cid, width=width, minwidth=max(48, int(width * 0.6)), anchor="w")
        tv.grid(row=0, column=0, sticky="nsew", padx=(4, 0), pady=(4, 0))
        vsb.grid(row=0, column=1, sticky="ns", pady=(4, 0)); hsb.grid(row=1, column=0, sticky="ew", padx=(4, 0))
        wrap.grid_rowconfigure(0, weight=1); wrap.grid_columnconfigure(0, weight=1)
        self.trees.append(tv)
        return tv

    def _page_header(self, parent: tk.Widget, title: str, subtitle: str) -> ctk.CTkFrame:
        hdr = self._row(parent); hdr.pack(fill="x", pady=(0, 6))
        left = self._row(hdr); left.pack(side="left", fill="x", expand=True)
        self._lbl(left, title, 19, True).pack(anchor="w")
        self._lbl(left, subtitle, 11.5, False, "text_muted").pack(anchor="w")
        right = self._row(hdr); right.pack(side="right")
        return right

    @staticmethod
    def _fill_tree(tv: ttk.Treeview, rows: Sequence[Tuple[Any, ...]]) -> None:
        tv.delete(*tv.get_children())
        for idx, row in enumerate(rows):
            iid, vals, tag = row[0], row[1], row[2]
            kw: Dict[str, Any] = {"values": vals, "tags": (tag or ("even" if idx % 2 == 0 else "odd"),)}
            if len(row) > 3 and row[3] is not None:
                kw["image"] = row[3]
            tv.insert("", "end", iid=str(iid), **kw)

    def _export_file(self, default_name: str, ext: str, writer: Callable[[str], None]) -> None:
        ftypes = {".pdf": [("PDF", "*.pdf")], ".xlsx": [("Excel", "*.xlsx")], ".csv": [("CSV", "*.csv")], ".xml": [("XML", "*.xml")], ".json": [("JSON", "*.json")]}
        path = filedialog.asksaveasfilename(defaultextension=ext, initialfile=default_name, filetypes=ftypes.get(ext, [("Tümü", "*.*")]))
        if path:
            try:
                writer(path); messagebox.showinfo("Dışa Aktarıldı", f"Dosya kaydedildi:\n{path}")
            except Exception as exc:
                messagebox.showerror("Dışa Aktarma Hatası", str(exc))

    def _export_tabular(self, base_name: str, title: str, headers: Sequence[str], rows: Sequence[Sequence[Any]], fmt: str, subtitle: str = "") -> None:
        if fmt == "xlsx":
            self._export_file(f"{base_name}.xlsx", ".xlsx", lambda p: reports.export_to_excel(p, f"{self.db.get_company_name()} — {title}", headers, rows, base_name[:28]))
        elif fmt == "csv":
            self._export_file(f"{base_name}.csv", ".csv", lambda p: reports.export_to_csv(p, headers, rows))
        elif fmt == "pdf":
            self._export_file(f"{base_name}.pdf", ".pdf", lambda p: reports.export_table_report_pdf(p, self.db.get_company_name(), title, subtitle or f"Toplam Kayıt: {len(rows)}", headers, rows))

    # === Giriş Ekranı ve Ana Kabuk ===
    def _show_login_view(self) -> None:
        self._clear_root()
        top = self._row(self.root_container); top.pack(fill="x", padx=20, pady=12)
        self.theme_btn = self._btn(top, "☀️ Açık Tema" if self.theme_mode == "dark" else "🌙 Koyu Tema", self._toggle_theme, "muted", width=124)
        self.theme_btn.pack(side="right", padx=(6, 0))
        self.login_fs_btn = self._btn(top, "🗗 Çık (F11)" if self._is_fullscreen else "⛶ Tam Ekran", self._toggle_fullscreen, "muted", width=116)
        self.login_fs_btn.pack(side="right")

        card = self._card(self.root_container, 16, width=445); card.place(relx=0.5, rely=0.5, anchor="center")
        logo_big = get_logo_ctk_image(76)
        if logo_big is not None:
            ctk.CTkLabel(card, text="", image=logo_big).pack(pady=(18, 6))
        self._lbl(card, self.db.get_company_name(), 17, True, "primary", wraplength=390, justify="center").pack(pady=(4 if logo_big else 22, 2), padx=24)
        self._lbl(card, f"{APP_SHORT_NAME} v{APP_VERSION} — Kurumsal Stok, POS & ERP", 11.5, False, "text_muted").pack(pady=(0, 12), padx=24)

        self._lbl(card, "Kullanıcı Adı", 12, True).pack(anchor="w", padx=32)
        self.login_user = ctk.CTkEntry(card, width=366, height=36, placeholder_text="Kullanıcı adınızı girin"); self.login_user.pack(padx=32, pady=(4, 10))
        self._lbl(card, "Şifre", 12, True).pack(anchor="w", padx=32)
        self.login_pass = ctk.CTkEntry(card, width=366, height=36, show="•", placeholder_text="Şifrenizi girin"); self.login_pass.pack(padx=32, pady=(4, 10))
        self.login_pass.bind("<Return>", lambda _e: self._handle_login())

        self.login_err = self._lbl(card, "", 12, False, "danger"); self.login_err.pack(padx=32)
        self._btn(card, "Giriş Yap", self._handle_login, "primary", width=366, height=36, font=ui_font(13.5, "bold")).pack(padx=32, pady=(4, 6))
        self._btn(card, "📝 Kayıt Ol (Yeni Hesap & Şirket)", self._open_register_dialog, "teal", width=366, height=34, font=ui_font(12, "bold")).pack(padx=32, pady=(0, 8))

        demo_box = ctk.CTkFrame(card, fg_color=COLORS["surface_alt"], corner_radius=10, border_width=1, border_color=COLORS["purple"])
        demo_box.pack(fill="x", padx=32, pady=(0, 8))
        self._lbl(demo_box, "✨ Vitrin Modu — Şifresiz Tek Tıkla İncele", 11, True, "purple").pack(pady=(6, 4))
        drow = self._row(demo_box); drow.pack(fill="x", padx=8, pady=(0, 6))
        self._btn(drow, "🛡️ Yönetici Demosu", lambda: self._handle_demo_login("admin"), "purple", height=30, font=ui_font(11, "bold")).pack(side="left", expand=True, fill="x", padx=(0, 4))
        self._btn(drow, "👤 Personel Demosu", lambda: self._handle_demo_login("staff"), "muted", height=30, font=ui_font(11, "bold")).pack(side="left", expand=True, fill="x", padx=(4, 0))
        self._lbl(card, f"{APP_SHORT_NAME} v{APP_VERSION} • {APP_DEVELOPER_FOOTER}", 10.5, False, "text_muted").pack(pady=(2, 12))
        self.login_user.focus_set()

    def _handle_demo_login(self, role: str) -> None:
        user, err = self.db.authenticate_demo_role(role)
        if err or not user:
            self.login_err.configure(text=err); return
        self.current_user = user; self._build_main_shell()

    def _open_register_dialog(self) -> None:
        RegisterDialog(self, on_success=self._on_registered)

    def _on_registered(self, user: Dict[str, Any]) -> None:
        self.current_user = user
        self._build_main_shell()

    def _handle_login(self) -> None:
        user, err = self.db.authenticate(self.login_user.get(), self.login_pass.get())
        if err or not user:
            self.login_err.configure(text=err); return
        self.current_user = user; self._build_main_shell()

    def _logout(self) -> None:
        if self.current_user:
            self.db.log_audit(*self._actor, "Çıkış Yapıldı", self.current_user["username"], "Oturum kapatıldı.")
        self.current_user = None; self._pos_cart.clear(); self._show_login_view()

    def _build_main_shell(self) -> None:
        self._clear_root()
        self.title(self._make_window_title())
        shell = ctk.CTkFrame(self.root_container, fg_color=COLORS["bg"], corner_radius=0)
        shell.pack(fill="both", expand=True); shell.grid_columnconfigure(1, weight=1); shell.grid_rowconfigure(0, weight=1)

        sidebar = ctk.CTkFrame(shell, width=212, fg_color=COLORS["sidebar"], corner_radius=0, border_width=1, border_color=COLORS["border"])
        sidebar.grid(row=0, column=0, sticky="nsew"); sidebar.grid_propagate(False)
        brand_row = self._row(sidebar); brand_row.pack(fill="x", padx=10, pady=(10, 4))
        logo_sb = get_logo_ctk_image(38)
        if logo_sb is not None:
            ctk.CTkLabel(brand_row, text="", image=logo_sb).pack(side="left", padx=(0, 8))
        brand_txt = self._row(brand_row); brand_txt.pack(side="left", fill="x", expand=True)
        self.sidebar_company_lbl = self._lbl(brand_txt, self.db.get_company_name(), 12, True, "primary", wraplength=142, justify="left", anchor="w")
        self.sidebar_company_lbl.pack(anchor="w")
        self._lbl(sidebar, f"{self.current_user['full_name']} ({self.current_user['role']})", 10.5, False, "text_muted").pack(anchor="w", padx=12, pady=(0, 6))

        nav_box = ctk.CTkScrollableFrame(sidebar, fg_color="transparent", corner_radius=0); nav_box.pack(fill="both", expand=True, padx=4, pady=2)
        nav_items = [
            ("dashboard", "📊  Ana Panel"), ("pos", "💳  Hızlı Satış POS"), ("customers", "👥  Müşteriler & Cari"),
            ("quick", "⚡  Hızlı Barkod"), ("products", "📦  Ürün Yönetimi"), ("warehouses", "🏭  Depolar & Transfer"),
            ("movements", "🔄  Hareketler & e-Belge"), ("bom", "⚙️  Üretim Reçetesi"), ("suppliers", "🏢  Tedarikçiler"),
            ("orders", "🛒  Sipariş Önerisi"), ("purchase_orders", "🛍️  Satın Alma Siparişleri"),
            ("forecast", "🤖  Talep Tahmini (AI)"), ("count", "📋  Stok Sayım"),
            ("marketplace", "🌐  Pazaryeri"), ("analytics", "📈  Gelişmiş Raporlar"),
        ] + ([("admin", "🛡️  Admin Paneli")] if self.is_admin else [])
        for key, lbl in nav_items:
            b = ctk.CTkButton(nav_box, text=lbl, anchor="w", height=26, corner_radius=8, font=ui_font(11.5, "bold"),
                              fg_color="transparent", text_color=COLORS["text"], hover_color=COLORS["nav_hover"], command=lambda k=key: self.show_page(k))
            b.pack(fill="x", padx=2, pady=1); self.nav_buttons[key] = b

        foot = self._row(sidebar); foot.pack(fill="x", padx=8, pady=6)
        self._btn(foot, "⌨️ Kısayollar (F1)", self._show_shortcuts_dialog, "muted", height=25).pack(fill="x", pady=(0, 3))
        self.theme_btn = self._btn(foot, "☀️ Açık Tema" if self.theme_mode == "dark" else "🌙 Koyu Tema", self._toggle_theme, "muted", height=26)
        self.theme_btn.pack(fill="x", pady=(0, 3))
        self._btn(foot, "🚪  Çıkış Yap", self._logout, "danger", height=26).pack(fill="x")
        self._lbl(foot, APP_DEVELOPER_FOOTER, 9.5, False, "text_muted").pack(pady=(4, 0))

        main_col = ctk.CTkFrame(shell, fg_color=COLORS["bg"], corner_radius=0)
        main_col.grid(row=0, column=1, sticky="nsew", padx=10, pady=(6, 10))
        main_col.grid_rowconfigure(1, weight=1); main_col.grid_columnconfigure(0, weight=1)

        topbar = self._card(main_col, 10, height=38); topbar.grid(row=0, column=0, sticky="ew", pady=(0, 6)); topbar.pack_propagate(False)
        logo_tb = get_logo_ctk_image(22)
        if logo_tb is not None:
            ctk.CTkLabel(topbar, text="", image=logo_tb).pack(side="left", padx=(8, 4))
        self.topbar_info_lbl = self._lbl(topbar, f"{self.db.get_company_name()} • {self.current_user['full_name']}", 11, True)
        self.topbar_info_lbl.pack(side="left", padx=(2 if logo_tb else 10, 6))

        bell_wrap = self._row(topbar); bell_wrap.pack(side="right", padx=6)
        self.topbar_fx_lbl = self._lbl(bell_wrap, "", 10.5, True, "teal"); self.topbar_fx_lbl.pack(side="left", padx=(0, 5))
        self.topbar_fx_toggle_btn = self._btn(bell_wrap, "⏸" if self.fx_stream.enabled else "▶", self._toggle_live_fx, "muted", height=24, width=26, corner_radius=6, font=ui_font(10.5, "bold"))
        self.topbar_fx_toggle_btn.pack(side="left", padx=(0, 2))
        self.topbar_fx_now_btn = self._btn(bell_wrap, "🔄", self._force_fx_refresh, "muted", height=24, width=26, corner_radius=6, font=ui_font(10.5, "bold"))
        self.topbar_fx_now_btn.pack(side="left", padx=(0, 6))
        self.fs_btn = self._btn(bell_wrap, "🗗 Çık (F11)" if self._is_fullscreen else "⛶ Tam Ekran", self._toggle_fullscreen, "muted", height=26, width=96, corner_radius=7, font=ui_font(10.5, "bold"))
        self.fs_btn.pack(side="left", padx=(0, 3))
        self.max_btn = self._btn(bell_wrap, "🗖", self._toggle_maximize, "muted", height=26, width=28, corner_radius=7, font=ui_font(11, "bold"))
        self.max_btn.pack(side="left", padx=(0, 6))
        self.notif_bell_btn = self._btn(bell_wrap, "🔔 Bildirim", self._open_notification_center, "muted", height=26, width=88, corner_radius=7, font=ui_font(11, "bold"))
        self.notif_bell_btn.pack(side="left", padx=(0, 4))
        self.notif_badge_btn = ctk.CTkButton(bell_wrap, text="0", command=self._open_notification_center, fg_color=COLORS["danger"], hover_color=COLORS["danger_hover"],
                                             text_color="#FFFFFF", height=23, width=30, corner_radius=11, font=ui_font(10.5, "bold"))
        self.notif_badge_btn.pack(side="left")

        self.content_area = ctk.CTkFrame(main_col, fg_color=COLORS["bg"], corner_radius=0)
        self.content_area.grid(row=1, column=0, sticky="nsew")
        self.content_area.grid_rowconfigure(0, weight=1); self.content_area.grid_columnconfigure(0, weight=1)

        self._page_builders = {
            "dashboard": self._build_dashboard_page, "pos": self._build_pos_page, "customers": self._build_customers_page,
            "quick": self._build_quick_page, "products": self._build_products_page, "warehouses": self._build_warehouses_page,
            "movements": self._build_movements_page, "bom": self._build_bom_page, "suppliers": self._build_suppliers_page,
            "orders": self._build_orders_page, "purchase_orders": self._build_purchase_orders_page,
            "forecast": self._build_forecast_page, "count": self._build_count_page,
            "marketplace": self._build_marketplace_page, "analytics": self._build_analytics_page,
        }
        if self.is_admin:
            self._page_builders["admin"] = self._build_admin_page

        self.show_page("dashboard")
        self._notif_after_id = self.after(35, self._refresh_notifications_badge)

    def _refresh_notifications_badge(self) -> List[Dict[str, Any]]:
        self._notif_after_id = None
        if not self.current_user:
            return []
        self._paint_fx_topbar(self.fx_stream.get_snapshot())
        alerts = self.commerce.collect_notifications(self.ai if self.is_admin else None, self.is_admin)
        self._cached_notifications = alerts
        cnt = len(alerts)
        if hasattr(self, "notif_badge_btn") and self.notif_badge_btn.winfo_exists():
            self.notif_badge_btn.configure(text=str(cnt), fg_color=COLORS["danger" if cnt > 0 else "success"], hover_color=COLORS["danger_hover" if cnt > 0 else "success_hover"])
        return alerts

    # === Gerçek Zamanlı Canlı Döviz Kuru Akışı & Ekran İçi Anlık Güncelleme ===
    def _enqueue_fx_tick(self, snap: Dict[str, Any]) -> None:
        """Arka plan WebSocket/REST iş parçacığından gelen kur tikini Tk'ye dokunmadan kilitli tampona yazar."""
        if self._closing:
            return
        with self._fx_lock:
            self._pending_fx_snap = snap
            if snap.get("changed"):
                self._fx_pending_changed = True

    def _poll_fx_tick_ui(self) -> None:
        """Ana Tk döngüsünde 120 ms aralıkla tamponu okuyup üst barı ve aktif sayfayı sıfır donmayla günceller."""
        if self._closing:
            self._fx_ui_after_id = None
            return
        with self._fx_lock:
            snap = self._pending_fx_snap
            changed = self._fx_pending_changed
            self._pending_fx_snap = None
            self._fx_pending_changed = False
        if snap and self.current_user:
            self._paint_fx_topbar(snap)
            if changed:
                self._apply_live_fx_to_active_page()
        if not self._closing:
            self._fx_ui_after_id = self.after(120, self._poll_fx_tick_ui)

    def _paint_fx_topbar(self, snap: Dict[str, Any]) -> None:
        if not hasattr(self, "topbar_fx_lbl") or not self.topbar_fx_lbl.winfo_exists():
            return
        usd, eur = float(snap.get("USD", 0)), float(snap.get("EUR", 0))
        u_arr = "▲" if snap.get("usd_dir") == "up" else ("▼" if snap.get("usd_dir") == "down" else "•")
        e_arr = "▲" if snap.get("eur_dir") == "up" else ("▼" if snap.get("eur_dir") == "down" else "•")
        if not snap.get("enabled"):
            badge, col = "⚪ MANUEL", COLORS["text_muted"]
            txt = f"{badge} | USD: {usd:.4f}₺ | EUR: {eur:.4f}₺"
        elif snap.get("connected"):
            badge, col = "🟢 CANLI", COLORS["success"]
            txt = f"{badge} | USD: {usd:.4f}₺{u_arr} | EUR: {eur:.4f}₺{e_arr} • {snap.get('fetched_at', '')}"
        else:
            badge, col = "🟡 BAĞLANIYOR", COLORS["warning"]
            txt = f"{badge} | USD: {usd:.4f}₺ | EUR: {eur:.4f}₺"
        self.topbar_fx_lbl.configure(text=txt, text_color=col)
        if hasattr(self, "topbar_fx_toggle_btn") and self.topbar_fx_toggle_btn.winfo_exists():
            self.topbar_fx_toggle_btn.configure(text="⏸" if snap.get("enabled") else "▶")
        if hasattr(self, "fx_live_status_lbl") and self.fx_live_status_lbl.winfo_exists():
            err_s = f" | Uyarı: {snap['error']}" if snap.get("error") else ""
            chg_s = f" | Günlük: USD {snap['usd_change_pct']:+.2f}%, EUR {snap['eur_change_pct']:+.2f}%" if snap.get("usd_change_pct") is not None and snap.get("eur_change_pct") is not None else ""
            st_txt = f"{badge} • Kaynak: {snap.get('source', '-')} • Güncelleme: {snap.get('fetched_at', '-')} • Tik: #{snap.get('tick_count', 0)}{chg_s}{err_s}"
            self.fx_live_status_lbl.configure(text=st_txt, text_color=col)
            # Admin kur kutuları odak dışındaysa canlı değerle tazele
            try:
                focused = self.focus_get()
            except Exception:
                focused = None
            if hasattr(self, "set_usd_e") and self.set_usd_e.winfo_exists() and focused not in (self.set_usd_e, getattr(self.set_usd_e, "_entry", None)):
                self._set_e(self.set_usd_e, f"{usd:.4f}")
            if hasattr(self, "set_eur_e") and self.set_eur_e.winfo_exists() and focused not in (self.set_eur_e, getattr(self.set_eur_e, "_entry", None)):
                self._set_e(self.set_eur_e, f"{eur:.4f}")

    def _apply_live_fx_to_active_page(self) -> None:
        """Kur değiştiğinde aktif sayfadaki tüm TL değerlerini seçimi veya grafikleri bozmadan yerinde günceller."""
        rates = self.finance.get_exchange_rates()
        pg = self.active_page
        try:
            if pg == "dashboard" and hasattr(self, "_kpi_labels"):
                st = self.finance.get_dashboard_stats_tl()
                self._kpi_labels["cost"].configure(text=format_currency(st["total_cost"]))
            elif pg == "products" and hasattr(self, "prod_tree") and self.prod_tree.winfo_exists():
                for p in getattr(self, "_last_products", []):
                    if (p.get("currency") or "TL") == "TL":
                        continue
                    iid = str(p["id"])
                    if self.prod_tree.exists(iid):
                        ep = self.finance.enrich_product(p, rates)
                        p.update(ep)
                        vals = list(self.prod_tree.item(iid, "values"))
                        if len(vals) >= 9:
                            vals[6] = format_currency(ep["purchase_price_tl"])
                            vals[7] = format_currency(ep["sale_price_tl_incl"])
                            vals[8] = f"%{ep['profit_margin_pct']:.1f}"
                            self.prod_tree.item(iid, values=vals)
                if self._selected_product_id and hasattr(self, "price_meta_lbl"):
                    sp = self.db.get_product_by_id(self._selected_product_id)
                    if sp and (sp.get("currency") or "TL") != "TL":
                        ep = self.finance.enrich_product(sp, rates)
                        hist = self.finance.get_price_history(sp["id"])
                        self.price_meta_lbl.configure(text=f"TL Maliyet: {format_currency(ep['purchase_price_tl'])} | Marj: %{ep['profit_margin_pct']:.1f} | Son: {hist[-1]['username'] if hist else '-'}")
            elif pg == "pos" and hasattr(self, "pos_tree") and self.pos_tree.winfo_exists():
                self._render_pos_cart()
                sel = self.pos_tree.selection()
                if sel and int(sel[0]) in self._pos_cart:
                    self._update_pos_preview(self._pos_cart[int(sel[0])]["product"])
            elif pg == "orders" and hasattr(self, "order_tree") and self.order_tree.winfo_exists():
                sugs = self.db.get_order_suggestions(); self._last_suggestions = {str(s["id"]): s for s in sugs}
                self.order_summary_lbl.configure(text=f"Öneri Kalemi: {len(sugs)} | Toplam Tahmini Maliyet (KDV Dahil): {format_currency(sum(float(s['estimated_cost_incl']) for s in sugs))}")
                for s in sugs:
                    iid = str(s["id"])
                    if self.order_tree.exists(iid):
                        vals = list(self.order_tree.item(iid, "values"))
                        if len(vals) >= 8:
                            vals[7] = format_currency(s["estimated_cost_incl"]); self.order_tree.item(iid, values=vals)
            elif pg == "marketplace" and hasattr(self, "mp_tree") and self.mp_tree.winfo_exists():
                self._last_mp_feed = self.db.get_marketplace_feed(self.mp_plat_var.get())
                for r in self._last_mp_feed:
                    if self.mp_tree.exists(r["sku"]):
                        vals = list(self.mp_tree.item(r["sku"], "values"))
                        if len(vals) >= 7:
                            vals[6] = format_currency(r["price_incl_vat"]); self.mp_tree.item(r["sku"], values=vals)
            elif pg == "analytics" and hasattr(self, "dead_tree") and self.dead_tree.winfo_exists():
                days = getattr(self, "_last_dead", (30, []))[0]
                dead = self.db.get_dead_stock_report(days); self._last_dead = (days, dead)
                self.dead_summary_lbl.configure(text=f"{days}+ gün hareketsiz ürün: {len(dead)} | Bağlı Sermaye: {format_currency(sum(x['tied_cost_value'] for x in dead))}")
                for x in dead:
                    iid = str(x["id"])
                    if self.dead_tree.exists(iid):
                        vals = list(self.dead_tree.item(iid, "values"))
                        if len(vals) >= 8:
                            vals[6] = format_currency(x["tied_cost_value"]); vals[7] = format_currency(x["tied_sale_incl"])
                            self.dead_tree.item(iid, values=vals)
            elif pg == "forecast" and hasattr(self, "fc_tree") and self.fc_tree.winfo_exists():
                rows = list(getattr(self, "_last_forecast", {}).values())
                if rows:
                    total_b = 0.0
                    for r in rows:
                        p = self.db.get_product_by_id(r["product_id"])
                        if p:
                            uc_tl = self.finance.to_tl(p["purchase_price"], p.get("currency", "TL"), rates)
                            r["estimated_cost_incl"] = round(uc_tl * float(r["recommended_order_qty"]) * (1.0 + float(p["vat_rate"]) / 100.0), 2)
                        total_b += float(r["estimated_cost_incl"])
                        iid = str(r["product_id"])
                        if self.fc_tree.exists(iid):
                            vals = list(self.fc_tree.item(iid, "values"))
                            if len(vals) >= 11:
                                vals[10] = format_currency(r["estimated_cost_incl"]); self.fc_tree.item(iid, values=vals)
                    self._fc_kpis["budget"].configure(text=format_currency(total_b))
        except Exception:
            pass

    def _toggle_live_fx(self) -> None:
        new_en = not self.fx_stream.enabled
        self.db.set_setting("fx_live_enabled", "1" if new_en else "0")
        self.fx_stream.configure(new_en, self.fx_stream.source, self.fx_stream.interval_label)
        if hasattr(self, "fx_live_var"):
            self.fx_live_var.set(new_en)
        self._paint_fx_topbar(self.fx_stream.get_snapshot())

    def _force_fx_refresh(self) -> None:
        def _worker() -> None:
            try:
                self.fx_stream.force_refresh()
            except Exception as exc:
                self.after(0, lambda e=str(exc): messagebox.showwarning("Canlı Kur Uyarısı", e))
        threading.Thread(target=_worker, daemon=True).start()

    def _on_fx_live_config_change(self, _val=None) -> None:
        en = bool(self.fx_live_var.get())
        src = self.fx_src_var.get()
        iv = self.fx_iv_var.get()
        self.db.set_setting("fx_live_enabled", "1" if en else "0")
        self.db.set_setting("fx_live_source", src)
        self.db.set_setting("fx_live_interval", iv)
        self.fx_stream.configure(en, src, iv)
        self._paint_fx_topbar(self.fx_stream.get_snapshot())

    def _open_notification_center(self) -> None:
        if not self.current_user:
            return
        if self._notif_win is not None and self._notif_win.winfo_exists():
            self._notif_win.focus_force(); return
        self._notif_win = NotificationCenterDialog(self)

    def _navigate_from_notification(self, alert: Dict[str, Any]) -> None:
        target = alert.get("target_page", "dashboard")
        meta = alert.get("target_meta") or {}
        if target not in self._page_builders:
            target = "dashboard"
        self.show_page(target)
        if target == "admin" and meta.get("admin_tab") and hasattr(self, "admin_tabs"):
            try:
                self.admin_tabs.set(meta["admin_tab"])
            except Exception:
                pass
        elif target == "customers" and meta.get("customer_id") and hasattr(self, "cust_tree") and self.cust_tree.exists(str(meta["customer_id"])):
            cid = str(meta["customer_id"]); self.cust_tree.selection_set(cid); self.cust_tree.see(cid); self._on_customer_select()
        elif target == "orders" and meta.get("product_id") and hasattr(self, "order_tree") and self.order_tree.exists(str(meta["product_id"])):
            pid = str(meta["product_id"]); self.order_tree.selection_set(pid); self.order_tree.see(pid)

    def show_page(self, page_key: str) -> None:
        if page_key not in self._page_builders:
            return
        if page_key not in self.pages:
            f = self._row(self.content_area); f.grid(row=0, column=0, sticky="nsew")
            self._page_builders[page_key](f); self.pages[page_key] = f; self._style_treeviews()
        self.active_page = page_key
        for k, b in self.nav_buttons.items():
            b.configure(fg_color=COLORS["primary"] if k == page_key else "transparent", text_color="#FFFFFF" if k == page_key else COLORS["text"])
        self.pages[page_key].tkraise()
        fn = getattr(self, f"_refresh_{page_key}", None)
        if fn:
            fn()

    # === 1. ANA PANEL ===
    def _build_dashboard_page(self, parent: ctk.CTkFrame) -> None:
        right = self._page_header(parent, "Ana Panel", "Gerçek zamanlı envanter, kâr-zarar, kritik stok ve SKT uyarı özeti")
        self._btn(right, "🔄 Yenile", self._refresh_dashboard, "primary", width=95).pack(side="right")
        self._kpi_labels = self._kpi_row(parent, [
            ("types", "Ürün Çeşidi", "primary"), ("qty", "Toplam Stok", "teal"),
            ("cost", "Stok Maliyet Değeri", "purple"), ("profit", "Net Kâr (Fire/İade Düş.)", "success"),
            ("alerts", "Kritik / SKT Uyarısı", "danger"),
        ], (0, 6))
        ai_card = self._card(parent, 10, COLORS["purple"]); ai_card.pack(fill="x", pady=(0, 6))
        ai_row = self._row(ai_card); ai_row.pack(fill="x", padx=12, pady=7)
        ai_txt_col = self._row(ai_row); ai_txt_col.pack(side="left", fill="x", expand=True)
        self.dash_ai_title = self._lbl(ai_txt_col, "🤖 Yapay Zeka Akıllı Öngörü Kartı", 12, True, "purple")
        self.dash_ai_title.pack(anchor="w")
        self.dash_ai_lbl = self._lbl(ai_txt_col, "Yerel ML talep tahmini hesaplanıyor...", 11.5, False, "text", wraplength=820, justify="left")
        self.dash_ai_lbl.pack(anchor="w")
        self._btn(ai_row, "🤖 AI Tahminleri →", lambda: self.show_page("forecast"), "purple", width=140, height=28).pack(side="right", padx=(8, 0))
        skt_card = self._card(parent, border_color=COLORS["warning"]); skt_card.pack(fill="x", pady=(0, 6))
        self._lbl(skt_card, "⏰ SKT (Son Kullanma Tarihi) Uyarıları (30 Gün İçinde Dolacak veya Geçmiş Ürünler)", 12, True, "warning").pack(anchor="w", padx=12, pady=(6, 2))
        self.skt_tree = self._make_table(skt_card, [("sku", "SKU", 100), ("name", "Ürün Adı", 240), ("lot", "Parti / Lot No", 130), ("skt", "SKT", 120), ("qty", "Stok", 110), ("status", "SKT Durumu", 150)], height=3)
        charts = self._row(parent); charts.pack(fill="both", expand=True)
        charts.grid_columnconfigure((0, 1), weight=1); charts.grid_rowconfigure(0, weight=1)
        self.chart_left_frame = self._card(charts); self.chart_left_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        self.chart_right_frame = self._card(charts); self.chart_right_frame.grid(row=0, column=1, sticky="nsew", padx=(5, 0))

    def _refresh_dashboard(self) -> None:
        st = self.finance.get_dashboard_stats_tl()
        for k, v in (("types", str(st["total_types"])), ("qty", format_qty(st["total_qty"])), ("cost", format_currency(st["total_cost"])),
                     ("profit", format_currency(st["realized_net_profit"])), ("alerts", f"{st['critical_count']} Kritik | {st['expiring_count']} SKT")):
            self._kpi_labels[k].configure(text=v)
        if hasattr(self, "dash_ai_lbl"):
            try:
                ins = self.ai.build_dashboard_ai_insights(limit=1)
                acc_s = f" • Backtest Doğruluk: %{ins['avg_accuracy_pct']:.1f}" if ins.get("avg_accuracy_pct") else ""
                self.dash_ai_title.configure(text=f"🤖 Yapay Zeka Akıllı Öngörü Kartı ({ins['engine']}{acc_s})")
                self.dash_ai_lbl.configure(text=ins["headline"])
            except Exception:
                pass
        exp_rows = [
            (str(i["id"]), (i["sku"], i["name"], i["lot_number"] or "-", format_date_tr(i["expiry_date"]), format_qty_with_unit(i["quantity"], i["unit"]), i["expiry_status"]),
             "critical" if i["days_left"] <= 0 else "warning")
            for i in st["expiring_items"]
        ] or [("none", ("-", "30 gün içinde SKT uyarısı bulunan ürün yok.", "-", "-", "-", "Güvenli"), "even")]
        self._fill_tree(self.skt_tree, exp_rows)
        self._cancel_after("_chart_after_id")
        self._chart_after_id = self.after(15, lambda data=st: self._draw_dashboard_charts(data))

    def _draw_dashboard_charts(self, st: Dict[str, Any]) -> None:
        self._chart_after_id = None
        if not hasattr(self, "chart_left_frame") or not self.chart_left_frame.winfo_exists():
            return
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        from matplotlib.figure import Figure

        for fr in (self.chart_left_frame, self.chart_right_frame):
            for w in fr.winfo_children():
                w.destroy()
        self._chart_canvases.clear()
        bg, fg, gr = ("#1E293B", "#F8FAFC", "#334155") if self.theme_mode == "dark" else ("#FFFFFF", "#0F172A", "#CBD5E1")

        def style_ax(ax, title: str, grid_axis: str = "y") -> None:
            ax.set_title(title, color=fg, fontsize=9.5, fontweight="bold"); ax.tick_params(colors=fg, labelsize=7.5)
            ax.grid(axis=grid_axis, linestyle="--", alpha=0.35, color=gr)
            for sp in ("top", "right"):
                ax.spines[sp].set_visible(False)
            for sp in ("left", "bottom"):
                ax.spines[sp].set_color(gr)

        fig1 = Figure(figsize=(5.3, 3.5), dpi=95, facecolor=bg); ax1 = fig1.add_subplot(111, facecolor=bg)
        cats, vals = ([c[0] for c in st["category_dist"]] or ["Veri Yok"]), ([c[1] for c in st["category_dist"]] or [0])
        ax1.bar(cats, vals, color=CHART_PALETTE[:len(cats)]); style_ax(ax1, "Kategori Bazlı Stok Dağılımı")
        fig1.autofmt_xdate(rotation=18); fig1.tight_layout()
        c1 = FigureCanvasTkAgg(fig1, master=self.chart_left_frame); c1.draw(); c1.get_tk_widget().pack(fill="both", expand=True, padx=6, pady=6)

        fig2 = Figure(figsize=(5.3, 3.5), dpi=95, facecolor=bg)
        ax_t, ax_b = fig2.add_subplot(211, facecolor=bg), fig2.add_subplot(212, facecolor=bg)
        x = list(range(len(st["monthly_labels"])))
        ax_t.plot(x, st["monthly_in"], marker="o", color="#22C55E", lw=2, label="Giriş")
        ax_t.plot(x, st["monthly_out"], marker="s", color="#EF4444", lw=2, label="Çıkış")
        ax_t.set_xticks(x); ax_t.set_xticklabels(st["monthly_labels"], fontsize=7.5); ax_t.legend(fontsize=7.5, facecolor=bg, edgecolor=gr, labelcolor=fg)
        style_ax(ax_t, "Aylık Giriş-Çıkış Trendi")
        ax_b.barh([t[0][:18] for t in st["top_moving"]][::-1] or ["Yok"], [t[1] for t in st["top_moving"]][::-1] or [0], color="#3B82F6")
        style_ax(ax_b, "En Çok Hareket Gören Ürünler", "x"); fig2.tight_layout()
        c2 = FigureCanvasTkAgg(fig2, master=self.chart_right_frame); c2.draw(); c2.get_tk_widget().pack(fill="both", expand=True, padx=6, pady=6)
        self._chart_canvases.extend([c1, c2])

    # === 2. HIZLI SATIŞ POS ===
    def _build_pos_page(self, parent: ctk.CTkFrame) -> None:
        self._page_header(parent, "Hızlı Satış POS", "Barkod/QR (klavye veya kamera), toptan kademe, kasa indirimi ve tek tıkla stok çıkışı")
        top = self._card(parent); top.pack(fill="x", pady=(0, 8))
        self._lbl(top, "Barkod / SKU / QR:", 12, True).pack(side="left", padx=(10, 6), pady=8)
        self.pos_scan_entry = ctk.CTkEntry(top, width=205, placeholder_text="Okutun ve Enter'a basın..."); self.pos_scan_entry.pack(side="left", padx=4, pady=8)
        self.pos_scan_entry.bind("<Return>", lambda _e: self._pos_add_by_code())
        self._btn(top, "📷 Kamerayla Okut", self._pos_scan_camera, "purple", width=136).pack(side="left", padx=4)
        self.pos_prod_var = ctk.StringVar(value="-")
        self.pos_prod_menu = ctk.CTkOptionMenu(top, width=205, values=["-"], variable=self.pos_prod_var, command=self._on_pos_picker_change); self.pos_prod_menu.pack(side="left", padx=6)
        self.pos_qty_entry = ctk.CTkEntry(top, width=58); self.pos_qty_entry.insert(0, "1"); self.pos_qty_entry.pack(side="left", padx=4)
        self._btn(top, "+ Sepete Ekle", self._pos_add_from_picker, "primary", width=110).pack(side="left", padx=6)

        body = self._row(parent); body.pack(fill="both", expand=True)
        body.grid_columnconfigure(0, weight=3); body.grid_columnconfigure(1, weight=1); body.grid_rowconfigure(0, weight=1)

        left = self._row(body); left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.pos_tree = self._make_table(left, [("sku", "SKU", 86), ("name", "Ürün Adı", 205), ("qty", "Miktar", 82), ("pr", "Birim (Hariç)", 108), ("vr", "KDV %", 54), ("va", "KDV Tutarı", 92), ("tot", "Tutar (Dahil)", 115)], height=12, with_icon_col=True, icon_width=46)
        self.pos_tree.bind("<<TreeviewSelect>>", self._on_pos_tree_select)
        cbar = self._row(left); cbar.pack(fill="x", pady=4)
        self._btn(cbar, "+1 Artır", lambda: self._pos_adjust_selected(1), "success", width=85).pack(side="left", padx=3)
        self._btn(cbar, "-1 Azalt", lambda: self._pos_adjust_selected(-1), "warning", width=85).pack(side="left", padx=3)
        self._btn(cbar, "Satırı Sil", self._pos_remove_selected, "danger", width=95).pack(side="left", padx=3)
        self._btn(cbar, "Sepeti Temizle", self._pos_clear_cart, "muted", width=115).pack(side="right", padx=3)

        right = ctk.CTkScrollableFrame(body, fg_color=COLORS["surface"], corner_radius=12, border_width=1, border_color=COLORS["border"])
        right.grid(row=0, column=1, sticky="nsew")
        pbox = ctk.CTkFrame(right, fg_color=COLORS["surface_alt"], corner_radius=10); pbox.pack(fill="x", padx=8, pady=(8, 4))
        self.pos_preview_img_lbl = ctk.CTkLabel(pbox, text="", width=52, height=52); self.pos_preview_img_lbl.pack(side="left", padx=8, pady=6)
        self.pos_preview_txt_lbl = self._lbl(pbox, "Ürün Önizleme\nBarkod okutun veya ürün seçin", 11, False, "text_muted", justify="left", anchor="w")
        self.pos_preview_txt_lbl.pack(side="left", fill="x", expand=True, padx=(2, 8), pady=6)
        self._update_pos_preview(None)

        self._lbl(right, "Ödeme, Cari & e-Belge", 13.5, True).pack(anchor="w", padx=8, pady=(4, 2))
        self.pos_wh_var, self.pos_cust_var = ctk.StringVar(value="Ana Depo"), ctk.StringVar(value="Perakende (Kayıtsız)")
        self.pos_wh_menu = ctk.CTkOptionMenu(right, values=["Ana Depo"], variable=self.pos_wh_var); self.pos_wh_menu.pack(fill="x", padx=8, pady=2)
        self.pos_cust_menu = ctk.CTkOptionMenu(right, values=["Perakende (Kayıtsız)"], variable=self.pos_cust_var, command=self._on_pos_customer_change); self.pos_cust_menu.pack(fill="x", padx=8, pady=2)
        self.pos_cust_bal_lbl = self._lbl(right, "Cari Borç: -", 11, True, "warning"); self.pos_cust_bal_lbl.pack(anchor="w", padx=8)
        self.pos_customer = ctk.CTkEntry(right, placeholder_text="Müşteri / Firma Adı", height=28); self.pos_customer.pack(fill="x", padx=8, pady=2)
        self.pos_tax = ctk.CTkEntry(right, placeholder_text="VKN / TCKN", height=28); self.pos_tax.pack(fill="x", padx=8, pady=2)
        self.pos_pay_var = ctk.StringVar(value=POS_PAYMENT_METHODS[0])
        ctk.CTkOptionMenu(right, values=list(POS_PAYMENT_METHODS), variable=self.pos_pay_var).pack(fill="x", padx=8, pady=(2, 4))

        drow = self._row(right); drow.pack(fill="x", padx=8, pady=(0, 4))
        self.pos_disc_type_var = ctk.StringVar(value=DISCOUNT_TYPES[0])
        ctk.CTkOptionMenu(drow, width=116, height=27, values=list(DISCOUNT_TYPES), variable=self.pos_disc_type_var, command=lambda _v: self._render_pos_cart()).pack(side="left", padx=(0, 4))
        self.pos_disc_val = ctk.CTkEntry(drow, height=27, placeholder_text="İndirim (0)"); self.pos_disc_val.pack(side="left", fill="x", expand=True)
        self.pos_disc_val.bind("<KeyRelease>", lambda _e: self._render_pos_cart())

        tbox = ctk.CTkFrame(right, fg_color=COLORS["surface_alt"], corner_radius=10); tbox.pack(fill="x", padx=8, pady=(0, 5))
        self.pos_sub_lbl = self._lbl(tbox, "Ara Toplam: 0,00 ₺", 11); self.pos_sub_lbl.pack(anchor="w", padx=10, pady=(4, 0))
        self.pos_disc_lbl = self._lbl(tbox, "Toptan / İndirim: 0,00 ₺", 11, False, "warning"); self.pos_disc_lbl.pack(anchor="w", padx=10)
        self.pos_vat_lbl = self._lbl(tbox, "Toplam KDV: 0,00 ₺", 11); self.pos_vat_lbl.pack(anchor="w", padx=10)
        self.pos_grand_lbl = self._lbl(tbox, "GENEL TOPLAM: 0,00 ₺", 13.5, True, "success"); self.pos_grand_lbl.pack(anchor="w", padx=10, pady=(2, 5))

        self._btn(right, "✅ Satışı Tamamla & Stoktan Düş", self._pos_checkout, "success", height=32, font=ui_font(12, "bold")).pack(fill="x", padx=8, pady=(0, 3))
        prow = self._row(right); prow.pack(fill="x", padx=8, pady=(0, 3))
        self._btn(prow, "🖨️ Termal", self._pos_thermal_preview, "teal", height=24, font=ui_font(10.5, "bold")).pack(side="left", expand=True, fill="x", padx=(0, 2))
        self._btn(prow, "💵 Çekmece", self._pos_open_drawer, "warning", height=24, font=ui_font(10.5, "bold")).pack(side="left", expand=True, fill="x", padx=2)
        self._btn(prow, "↩️ İptal/İade", lambda: self._open_invoice_return_dialog(self._last_pos_invoice_id), "danger", height=24, font=ui_font(10.5, "bold")).pack(side="left", expand=True, fill="x", padx=(2, 0))
        self.pos_last_lbl = self._lbl(right, "Son Belge: Yok", 10.5, False, "text_muted"); self.pos_last_lbl.pack(anchor="w", padx=8, pady=1)
        self._btn(right, "🧾 Satış Fişi PDF", self._export_last_pos_receipt, "success", height=23).pack(fill="x", padx=8, pady=1)
        for lbl, dk, ext, col in (("e-Fatura PDF", "e-Fatura", ".pdf", "primary"), ("e-Fatura XML", "e-Fatura", ".xml", "purple"), ("e-İrsaliye PDF", "e-İrsaliye", ".pdf", "teal"), ("e-İrsaliye XML", "e-İrsaliye", ".xml", "warning")):
            self._btn(right, lbl, lambda d=dk, e=ext: self._export_last_pos(d, e), col, height=22).pack(fill="x", padx=8, pady=1)

    def _refresh_pos(self) -> None:
        self._pos_wh_map = {w["name"]: w["id"] for w in self.db.get_warehouses()}
        self._set_menu(self.pos_wh_menu, self.pos_wh_var, list(self._pos_wh_map.keys()) or ["Ana Depo"])
        custs = self.finance.get_customers()
        self._pos_cust_map = {c["name"]: c for c in custs}
        self._set_menu(self.pos_cust_menu, self.pos_cust_var, ["Perakende (Kayıtsız)"] + [c["name"] for c in custs])
        self._on_pos_customer_change(self.pos_cust_var.get())
        self._pos_prod_map = {f"{p['sku']} — {p['name']}": p for p in self.db.get_products()}
        self._set_menu(self.pos_prod_menu, self.pos_prod_var, list(self._pos_prod_map.keys()) or ["-"])
        self._render_pos_cart()

    def _on_pos_customer_change(self, choice: str) -> None:
        c = getattr(self, "_pos_cust_map", {}).get(choice)
        if c:
            self._set_e(self.pos_customer, c["name"]); self._set_e(self.pos_tax, c.get("tax_no", ""))
            self.pos_cust_bal_lbl.configure(text=f"Cari Borç: {format_currency(c['balance'])}", text_color=COLORS["danger" if float(c["balance"]) > 0 else "success"])
        else:
            self.pos_cust_bal_lbl.configure(text="Cari Borç: Kayıtsız perakende", text_color=COLORS["text_muted"])

    def _update_pos_preview(self, prod: Optional[Dict[str, Any]]) -> None:
        if not hasattr(self, "pos_preview_img_lbl") or not self.pos_preview_img_lbl.winfo_exists():
            return
        self.pos_preview_img_lbl.configure(image=self.img_mgr.get_ctk_preview(prod.get("image_path", "") if prod else "", size=(52, 52), dark=(self.theme_mode == "dark")))
        if prod:
            ep = self.finance.enrich_product(prod)
            self.pos_preview_txt_lbl.configure(text=f"{prod['name'][:26]}\nSKU: {prod['sku']} | Stok: {format_qty_with_unit(prod['quantity'], prod['unit'])}\nKDV Dahil: {format_currency(ep['sale_price_tl_incl'])}", text_color=COLORS["text"])
        else:
            self.pos_preview_txt_lbl.configure(text="Ürün Önizleme\nBarkod okutun veya ürün seçin", text_color=COLORS["text_muted"])

    def _on_pos_picker_change(self, choice: str) -> None:
        self._update_pos_preview(getattr(self, "_pos_prod_map", {}).get(choice))

    def _on_pos_tree_select(self, _e=None) -> None:
        sel = self.pos_tree.selection()
        if sel and int(sel[0]) in self._pos_cart:
            self._update_pos_preview(self._pos_cart[int(sel[0])]["product"])

    def _pos_scan_camera(self) -> None:
        open_camera_scanner(self, self._on_pos_camera_code, title="📷 POS Canlı Barkod / QR Okuyucu")

    def _on_pos_camera_code(self, code: str, _code_type: str) -> None:
        self._set_e(self.pos_scan_entry, code); self._pos_add_by_code()

    def _pos_add_product(self, prod: Dict[str, Any], qty: float) -> None:
        pid = int(prod["id"])
        if pid in self._pos_cart:
            self._pos_cart[pid]["quantity"] = round(self._pos_cart[pid]["quantity"] + qty, 3); self._pos_cart[pid]["product"] = prod
        else:
            self._pos_cart[pid] = {"product": prod, "quantity": qty}
        self._update_pos_preview(prod); self._render_pos_cart()

    def _pos_add_by_code(self) -> None:
        code = self.pos_scan_entry.get().strip()
        if not code:
            return
        prod = self.db.get_product_by_code(code)
        if not prod:
            messagebox.showwarning("Bulunamadı", f"'{code}' barkod/SKU/QR kodu bulunamadı."); return
        try:
            self._pos_add_product(prod, parse_quantity(self.pos_qty_entry.get() or "1", prod["unit"], "Miktar", False))
            self._set_e(self.pos_scan_entry)
        except ValueError as exc:
            messagebox.showwarning("Hata", str(exc))

    def _pos_add_from_picker(self) -> None:
        prod = self._pos_prod_map.get(self.pos_prod_var.get())
        if prod:
            try:
                self._pos_add_product(prod, parse_quantity(self.pos_qty_entry.get() or "1", prod["unit"], "Miktar", False))
            except ValueError as exc:
                messagebox.showwarning("Hata", str(exc))

    def _pos_adjust_selected(self, delta: float) -> None:
        sel = self.pos_tree.selection()
        if sel and int(sel[0]) in self._pos_cart:
            pid = int(sel[0]); nq = round(self._pos_cart[pid]["quantity"] + delta, 3)
            if nq <= 0:
                del self._pos_cart[pid]
            else:
                self._pos_cart[pid]["quantity"] = nq
            self._render_pos_cart()

    def _pos_remove_selected(self) -> None:
        for sid in self.pos_tree.selection():
            self._pos_cart.pop(int(sid), None)
        self._render_pos_cart()

    def _pos_clear_cart(self) -> None:
        self._pos_cart.clear(); self._render_pos_cart()

    def _read_pos_discount(self) -> Tuple[str, float]:
        dtype = self.pos_disc_type_var.get() if hasattr(self, "pos_disc_type_var") else "Yok"
        raw = self.pos_disc_val.get().strip() if hasattr(self, "pos_disc_val") else ""
        return ("Yok", 0.0) if (dtype == "Yok" or not raw) else (dtype, parse_decimal(raw, "İndirim Değeri", allow_zero=True))

    def _render_pos_cart(self) -> None:
        rates, dark, entries = self.finance.get_exchange_rates(), self.theme_mode == "dark", list(self._pos_cart.values())
        try:
            dtype, dval = self._read_pos_discount()
            calc, disc_err = self.commerce.calculate_pos_totals(entries, dtype, dval, rates), ""
        except ValueError as exc:
            calc, disc_err = self.commerce.calculate_pos_totals(entries, "Yok", 0.0, rates), str(exc)

        rows = []
        for ln in calc["lines"]:
            p, q = ln["product"], ln["quantity"]
            pr_txt = f"{format_currency(ln['unit_tl'])} (TOPTAN)" if ln["wholesale_applied"] else (f"{format_money(p['sale_price'], ln['currency'])} ({format_currency(ln['unit_tl'])})" if ln["currency"] != "TL" else format_currency(ln["unit_tl"]))
            rows.append((str(p["id"]), (p["sku"], p["name"], format_qty_with_unit(q, p["unit"]), pr_txt, f"%{int(p['vat_rate'])}", format_currency(ln["vat_amount"]), format_currency(ln["line_total"])),
                         "warning" if ln["wholesale_applied"] else "", self.img_mgr.get_tk_thumbnail(p.get("image_path", ""), size=(30, 30), dark=dark)))
        self._fill_tree(self.pos_tree, rows)
        self.pos_sub_lbl.configure(text=f"Net Ara Toplam (Hariç): {format_currency(calc['net_subtotal_excl'])}")
        if disc_err:
            self.pos_disc_lbl.configure(text=f"⚠️ {disc_err[:36]}", text_color=COLORS["danger"])
        else:
            parts = ([f"Toptan: -{format_currency(calc['wholesale_savings'])}"] if calc["wholesale_savings"] > 0 else []) + ([f"Kasa: -{format_currency(calc['discount_amount'])}"] if calc["discount_amount"] > 0 else [])
            self.pos_disc_lbl.configure(text=" | ".join(parts) if parts else "Toptan / İndirim: Yok", text_color=COLORS["warning" if parts else "text_muted"])
        self.pos_vat_lbl.configure(text=f"Toplam KDV: {format_currency(calc['vat_total'])}")
        self.pos_grand_lbl.configure(text=f"GENEL TOPLAM: {format_currency(calc['grand_total'])}")

    def _pos_checkout(self) -> None:
        try:
            cart = [{"product_id": pid, "quantity": e["quantity"]} for pid, e in self._pos_cart.items()]
            sel_cust = getattr(self, "_pos_cust_map", {}).get(self.pos_cust_var.get())
            pay, (dtype, dval) = self.pos_pay_var.get(), self._read_pos_discount()
            inv_id, inv_no = self.commerce.create_pos_sale_advanced(
                cart, self._pos_wh_map[self.pos_wh_var.get()], sel_cust["id"] if sel_cust else None,
                self.pos_customer.get(), self.pos_tax.get(), pay, dtype, dval, *self._actor,
            )
            self._last_pos_invoice_id = inv_id; self.pos_last_lbl.configure(text=f"Son Belge: {inv_no}")
            self._pos_cart.clear(); self.pos_disc_type_var.set("Yok"); self._set_e(self.pos_disc_val)
            self._refresh_pos(); self._refresh_notifications_badge()
            extra = "\nVeresiye tutarı seçilen müşterinin borç bakiyesine otomatik eklendi." if pay == "Veresiye" else ""
            messagebox.showinfo("Satış Tamamlandı", f"POS satışı kaydedildi: {inv_no}{extra}\nSatış Fişi veya e-Fatura / e-İrsaliye (PDF/XML) indirebilirsiniz.")
        except Exception as exc:
            messagebox.showerror("POS Hatası", str(exc))

    def _export_last_pos_receipt(self) -> None:
        if not self._last_pos_invoice_id:
            messagebox.showwarning("Belge Yok", "Önce POS üzerinden bir satış tamamlayınız."); return
        inv, items = self.db.get_invoice_detail(self._last_pos_invoice_id)
        self._export_file(f"satis_fisi_{inv['invoice_no']}.pdf", ".pdf", lambda p: export_sales_receipt_pdf(p, self.db.get_company_name(), inv, items))

    def _pos_thermal_preview(self) -> None:
        iid = self._last_pos_invoice_id
        if not iid:
            sales = self.db.get_invoices("Satış")
            if not sales:
                messagebox.showwarning("Belge Yok", "Önizlenecek satış belgesi bulunamadı."); return
            iid = int(sales[0]["id"])
        inv, items = self.db.get_invoice_detail(iid)
        ThermalReceiptPreviewDialog(self, inv, items)

    def _pos_open_drawer(self) -> None:
        try:
            ok, msg = self.printer.open_cash_drawer(*self._actor)
            (messagebox.showinfo if ok else messagebox.showwarning)("Kasa Çekmecesi", msg)
        except Exception as exc:
            messagebox.showerror("Çekmece Hatası", str(exc))

    def _open_invoice_return_dialog(self, invoice_id: Optional[int] = None) -> None:
        def _after_ret() -> None:
            if hasattr(self, "pos_tree") and self.pos_tree.winfo_exists():
                self._refresh_pos()
            if hasattr(self, "inv_tree") and self.inv_tree.winfo_exists():
                self._refresh_movements()
            self._refresh_notifications_badge()
        InvoiceReturnDialog(self, invoice_id=invoice_id, on_success=_after_ret)

    # === 2B. MÜŞTERİLER VE CARİ HESAP ===
    def _build_customers_page(self, parent: ctk.CTkFrame) -> None:
        right = self._page_header(parent, "Müşteriler & Cari Hesap", "Müşteri borç bakiyesi, veresiye takibi, tahsilat alma ve PDF cari hesap ekstresi")
        self._btn(right, "💰 Tahsilat Al", self._open_collection_dialog, "success", width=125).pack(side="left", padx=3)
        self._btn(right, "📄 PDF Ekstre", self._export_customer_pdf, "danger", width=115).pack(side="left", padx=3)
        self._btn(right, "📊 Excel", lambda: self._export_customers_tabular("xlsx"), "primary", width=80).pack(side="left", padx=3)
        self._btn(right, "CSV", lambda: self._export_customers_tabular("csv"), "teal", width=65).pack(side="left", padx=3)

        self._cust_kpis = self._kpi_row(parent, [("cnt", "Toplam Müşteri", "primary"), ("debtors", "Borçlu Müşteri Sayısı", "warning"), ("tot_bal", "Toplam Cari Alacak (Borç Bakiyesi)", "danger")])
        sbar = self._card(parent); sbar.pack(fill="x", pady=(0, 5))
        self.cust_search = ctk.CTkEntry(sbar, width=280, placeholder_text="Firma/kişi adı, telefon, vergi/TC no veya adres ara..."); self.cust_search.pack(side="left", padx=8, pady=7)
        self.cust_search.bind("<KeyRelease>", lambda _e: self._refresh_customers())
        self.cust_tree = self._make_table(parent, [("nm", "Firma / Kişi Adı", 200), ("ph", "Telefon", 125), ("tx", "Vergi / TC No", 115), ("ad", "Adres", 240), ("bl", "Güncel Borç Bakiyesi", 145), ("nt", "Not", 170)], height=8)
        self.cust_tree.bind("<<TreeviewSelect>>", self._on_customer_select)

        bot = self._row(parent); bot.pack(fill="both", expand=True, pady=(6, 0))
        bot.grid_columnconfigure(0, weight=2); bot.grid_columnconfigure(1, weight=3); bot.grid_rowconfigure(0, weight=1)
        form = self._card(bot); form.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self._lbl(form, "Müşteri Kartı", 13, True).pack(anchor="w", padx=10, pady=(8, 4))
        self.cf: Dict[str, ctk.CTkEntry] = {}
        for k, ph in (("name", "Firma / Kişi Adı *"), ("phone", "Telefon"), ("tax_no", "Vergi / TC No"), ("address", "Adres"), ("notes", "Notlar")):
            e = ctk.CTkEntry(form, placeholder_text=ph, height=29); e.pack(fill="x", padx=10, pady=3); self.cf[k] = e
        cb = self._row(form); cb.pack(fill="x", padx=10, pady=(6, 8))
        self._btn(cb, "➕ Ekle", self._add_customer, "success", width=78).pack(side="left", padx=2)
        self._btn(cb, "💾 Güncelle", self._update_customer, "primary", width=92).pack(side="left", padx=2)
        self._btn(cb, "Temizle", self._clear_customer_form, "muted", width=72).pack(side="left", padx=2)
        if self.is_admin:
            self._btn(cb, "🗑️ Sil", self._delete_customer, "danger", width=65).pack(side="right", padx=2)

        lcard = self._card(bot); lcard.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        self.cust_ledger_lbl = self._lbl(lcard, "Cari Hareketler / Ekstre (Müşteri seçiniz)", 12, True, "primary"); self.cust_ledger_lbl.pack(anchor="w", padx=10, pady=(6, 2))
        self.cust_ledger_tree = self._make_table(lcard, [("dt", "Tarih", 86), ("no", "Belge No", 105), ("kd", "İşlem", 125), ("db", "Borç (+)", 92), ("cr", "Alacak (-)", 92), ("bl", "Bakiye", 98)], height=7)

    def _refresh_customers(self) -> None:
        custs = self.finance.get_customers(self.cust_search.get()); self._last_customers = custs
        self._cust_kpis["cnt"].configure(text=str(len(custs)))
        self._cust_kpis["debtors"].configure(text=str(sum(1 for c in custs if float(c["balance"]) > 0.01)))
        self._cust_kpis["tot_bal"].configure(text=format_currency(sum(float(c["balance"]) for c in custs)))
        self._fill_tree(self.cust_tree, [(str(c["id"]), (c["name"], c["phone"], c["tax_no"], c["address"], format_currency(c["balance"]), c["notes"]), "warning" if float(c["balance"]) > 0.01 else "") for c in custs])
        if self._selected_customer_id:
            self._load_customer_ledger(self._selected_customer_id)

    def _on_customer_select(self, _e=None) -> None:
        sel = self.cust_tree.selection()
        c = self.finance.get_customer_by_id(int(sel[0])) if sel else None
        if not c:
            return
        self._selected_customer_id = c["id"]
        for k in ("name", "phone", "tax_no", "address", "notes"):
            self._set_e(self.cf[k], c.get(k, ""))
        self._load_customer_ledger(c["id"])

    def _load_customer_ledger(self, customer_id: int) -> None:
        c = self.finance.get_customer_by_id(customer_id)
        if c:
            self._fill_ledger(self.cust_ledger_tree, self.cust_ledger_lbl, "Cari Ekstre", c["name"], c["balance"], self.finance.get_customer_ledger(customer_id))

    def _clear_customer_form(self) -> None:
        self._selected_customer_id = None
        for e in self.cf.values():
            self._set_e(e)

    def _add_customer(self) -> None:
        self._safe(lambda: (self.finance.add_customer(self.cf["name"].get(), self.cf["phone"].get(), self.cf["address"].get(), self.cf["tax_no"].get(), self.cf["notes"].get(), *self._actor), self._clear_customer_form(), self._refresh_customers()))

    def _update_customer(self) -> None:
        if self._selected_customer_id:
            self._safe(lambda: (self.finance.update_customer(self._selected_customer_id, self.cf["name"].get(), self.cf["phone"].get(), self.cf["address"].get(), self.cf["tax_no"].get(), self.cf["notes"].get(), *self._actor), self._refresh_customers()))

    def _delete_customer(self) -> None:
        if self._selected_customer_id and messagebox.askyesno("Onay", "Seçili müşteriyi silmek istiyor musunuz?"):
            self._safe(lambda: (self.finance.delete_customer(self._selected_customer_id, *self._actor), self._clear_customer_form(), self._refresh_customers()), "Silme Hatası")

    def _open_collection_dialog(self) -> None:
        c = self.finance.get_customer_by_id(self._selected_customer_id) if self._selected_customer_id else None
        if not c:
            messagebox.showwarning("Seçim Yok", "Tahsilat almak için listeden bir müşteri seçiniz."); return
        if float(c["balance"]) <= 0:
            messagebox.showinfo("Borç Yok", f"'{c['name']}' müşterisinin güncel borç bakiyesi 0,00 ₺."); return
        CollectionDialog(self, c, lambda: (self._refresh_customers(), self._refresh_notifications_badge()))

    def _export_customer_pdf(self) -> None:
        c = self.finance.get_customer_by_id(self._selected_customer_id) if self._selected_customer_id else None
        if not c:
            messagebox.showwarning("Seçim Yok", "PDF hesap ekstresi almak için listeden bir müşteri seçiniz."); return
        ledger = self.finance.get_customer_ledger(c["id"])
        safe = "".join(ch if ch.isalnum() else "_" for ch in c["name"])[:24]
        self._export_file(f"cari_ekstre_{safe}.pdf", ".pdf", lambda p: export_customer_statement_pdf(p, self.db.get_company_name(), c, ledger))

    def _export_customers_tabular(self, fmt: str) -> None:
        custs = getattr(self, "_last_customers", self.finance.get_customers())
        self._export_tabular("musteri_cari_listesi", "Müşteri ve Cari Hesap Listesi", ["Firma/Kişi Adı", "Telefon", "Vergi/TC No", "Adres", "Borç Bakiyesi (₺)", "Not"],
                             [[c["name"], c["phone"], c["tax_no"], c["address"], c["balance"], c["notes"]] for c in custs], fmt)

    def _export_last_pos(self, doc_kind: str, ext: str) -> None:
        if not self._last_pos_invoice_id:
            messagebox.showwarning("Belge Yok", "Önce POS üzerinden satış yapın veya Hareketler > e-Belge sekmesinden fatura seçin."); return
        self._export_invoice_doc(self._last_pos_invoice_id, doc_kind, ext)

    def _export_invoice_doc(self, invoice_id: int, doc_kind: str, ext: str) -> None:
        inv, items = self.db.get_invoice_detail(invoice_id)
        fname = f"{'eirsaliye' if doc_kind == 'e-İrsaliye' else 'efatura'}_{inv['invoice_no']}{ext}"
        writer = (lambda p: export_efatura_with_discount_pdf(p, self.db.get_company_name(), inv, items, doc_kind)) if ext == ".pdf" else (lambda p: export_ubl_with_discount_xml(p, self.db.get_company_name(), inv, items, doc_kind))
        self._export_file(fname, ext, writer)

    # === 3. HIZLI BARKOD TERMİNALİ ===
    def _build_quick_page(self, parent: ctk.CTkFrame) -> None:
        self._page_header(parent, "Hızlı Barkod Terminali", "Barkod / SKU / QR okutup (klavye veya laptop kamerası) tek tıkla seri stok giriş-çıkışı yapın")
        card = self._card(parent, 12); card.pack(fill="x", pady=6)
        r1 = self._row(card); r1.pack(fill="x", padx=14, pady=10)
        self.quick_code = ctk.CTkEntry(r1, height=38, placeholder_text="Barkod / SKU / QR okutun ve Enter'a basın..."); self.quick_code.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.quick_code.bind("<Return>", lambda _e: self._quick_lookup())
        self._btn(r1, "📷 Kamerayla Okut", self._quick_scan_camera, "purple", height=38, width=148).pack(side="left", padx=(0, 6))
        self._btn(r1, "🔍 Ürünü Getir", self._quick_lookup, "primary", height=38, width=128).pack(side="left")

        info_row = self._row(card); info_row.pack(fill="x", padx=14, pady=(0, 8))
        self.quick_img_lbl = ctk.CTkLabel(info_row, text="", width=48, height=48); self.quick_img_lbl.pack(side="left", padx=(0, 10))
        self.quick_info = self._lbl(info_row, "Henüz ürün okutulmadı.", 13, True, "text_muted", justify="left"); self.quick_info.pack(side="left", fill="x", expand=True)
        self._update_quick_photo_preview("")

        r2 = self._row(card); r2.pack(fill="x", padx=14, pady=(0, 10))
        self.quick_wh_var = ctk.StringVar(value="Ana Depo")
        self.quick_wh_menu = ctk.CTkOptionMenu(r2, values=["Ana Depo"], variable=self.quick_wh_var, width=150); self.quick_wh_menu.pack(side="left", padx=(0, 8))
        self.quick_qty = ctk.CTkEntry(r2, width=80); self.quick_qty.insert(0, "1"); self.quick_qty.pack(side="left", padx=(0, 8))
        self.quick_conv_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(r2, text="Birim dönüşümü uygula", variable=self.quick_conv_var).pack(side="left", padx=(0, 10))
        self.quick_note = ctk.CTkEntry(r2, placeholder_text="Açıklama"); self.quick_note.pack(side="left", fill="x", expand=True)

        brow = self._row(card); brow.pack(fill="x", padx=14, pady=(0, 12))
        for mtype, col in ((MOV_PURCHASE, "success"), (MOV_SALE, "primary"), (MOV_RETURN, "teal"), (MOV_WASTE, "danger")):
            self._btn(brow, mtype, lambda m=mtype: self._quick_exec(m), col, height=36, font=ui_font(13, "bold")).pack(side="left", expand=True, fill="x", padx=4)
        self.quick_log = ctk.CTkTextbox(parent, height=280, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], font=ui_font(12))
        self.quick_log.pack(fill="both", expand=True, pady=(6, 0))

    def _update_quick_photo_preview(self, image_path: str) -> None:
        if hasattr(self, "quick_img_lbl") and self.quick_img_lbl.winfo_exists():
            self.quick_img_lbl.configure(image=self.img_mgr.get_ctk_preview(image_path, size=(48, 48), dark=(self.theme_mode == "dark")))

    def _quick_scan_camera(self) -> None:
        open_camera_scanner(self, self._on_quick_camera_code, title="📷 Hızlı İşlem Kamera Barkod / QR Okuyucu")

    def _on_quick_camera_code(self, code: str, _code_type: str) -> None:
        self._set_e(self.quick_code, code); self._quick_lookup()

    def _refresh_quick(self) -> None:
        self._quick_wh_map = {w["name"]: w["id"] for w in self.db.get_warehouses()}
        self._set_menu(self.quick_wh_menu, self.quick_wh_var, list(self._quick_wh_map.keys()) or ["Ana Depo"])

    def _quick_lookup(self) -> None:
        p = self.db.get_product_by_code(self.quick_code.get()); self._quick_product = p
        if not p:
            self._update_quick_photo_preview(""); self.quick_info.configure(text="Ürün bulunamadı! Kodu kontrol ediniz.", text_color=COLORS["danger"]); return
        self._update_quick_photo_preview(p.get("image_path", ""))
        conv = f" | 1 {p['conversion_unit']} = {format_qty(p['conversion_factor'])} {p['unit']}" if p.get("conversion_unit") and float(p["conversion_factor"]) > 1 else ""
        self.quick_info.configure(text=f"✅ {p['name']} ({p['brand']} {p['variant']}) | SKU: {p['sku']} | Stok: {format_qty_with_unit(p['quantity'], p['unit'])}{conv}", text_color=COLORS["text"])

    def _quick_exec(self, mtype: str) -> None:
        if not self._quick_product:
            self._quick_lookup()
        if not self._quick_product:
            return
        try:
            p = self._quick_product
            unit = p["conversion_unit"] if self.quick_conv_var.get() and p.get("conversion_unit") else p["unit"]
            qty = parse_quantity(self.quick_qty.get(), unit, "Miktar", False)
            mov_id, ntot = self.db.record_stock_movement(p["id"], mtype, qty, self.quick_note.get(), *self._actor, self._quick_wh_map.get(self.quick_wh_var.get()), use_conversion=self.quick_conv_var.get())
            self.finance.sync_movement_tl_prices(mov_id, p["id"])
            self._quick_product = self.db.get_product_by_id(p["id"]); self._quick_lookup(); self._refresh_notifications_badge()
            self.quick_log.insert("1.0", f"[{datetime.now().strftime('%H:%M:%S')}] {mtype} | {p['name']} | {format_qty_with_unit(qty, unit)} -> Yeni Toplam: {format_qty_with_unit(ntot, p['unit'])}\n")
        except Exception as exc:
            messagebox.showerror("Hata", str(exc))

    # === 4. ÜRÜN YÖNETİMİ ===
    def _build_products_page(self, parent: ctk.CTkFrame) -> None:
        right = self._page_header(parent, "Ürün Yönetimi", "Kurumsal ürün kartı, toptan fiyat kademesi, fotoğraf, Excel/CSV aktarım ve fiyat geçmişi")
        self._btn(right, "📥 Şablon İndir", self._download_import_template, "purple", width=116).pack(side="left", padx=2)
        self._btn(right, "📤 Toplu İçe Aktar", self._bulk_import_products, "warning", width=130).pack(side="left", padx=2)
        self._btn(right, "📑 PDF", lambda: self._export_file("stok_raporu.pdf", ".pdf", lambda p: reports.export_stock_report_pdf(p, self.db.get_company_name(), getattr(self, "_last_products", []), self.db.get_dashboard_stats())), "danger", width=68).pack(side="left", padx=2)
        self._btn(right, "📊 Excel", lambda: self._export_products_tabular("xlsx"), "success", width=74).pack(side="left", padx=2)
        self._btn(right, "📄 CSV", lambda: self._export_products_tabular("csv"), "teal", width=66).pack(side="left", padx=2)

        sbox = self._card(parent, border_color=COLORS["purple"]); sbox.pack(fill="x", pady=(0, 5))
        srow = self._row(sbox); srow.pack(fill="x", padx=8, pady=(6, 3))
        self._lbl(srow, "✨ Akıllı Arama:", 12, True, "purple").pack(side="left", padx=(2, 6))
        self.smart_search_e = ctk.CTkEntry(srow, placeholder_text="Doğal Türkçe yazın: örn. 'kritik seviyedeki gıda ürünleri', 'son 7 günde en çok satılan 5 ürün', 'en kârlı ürünler'...")
        self.smart_search_e.pack(side="left", fill="x", expand=True, padx=4); self.smart_search_e.bind("<Return>", lambda _e: self._run_smart_search())
        self._btn(srow, "✨ Akıllı Ara", self._run_smart_search, "purple", width=110).pack(side="left", padx=3)
        self._btn(srow, "Temizle", self._clear_smart_search, "muted", width=74).pack(side="left", padx=2)

        qchips = self._row(sbox); qchips.pack(fill="x", padx=8, pady=(0, 5))
        for sq in ("kritik seviyedeki gıda ürünleri", "son 7 günde en çok satılan 5 ürün", "en kârlı ürünler", "hareketsiz stoklar", "skt yaklaşan ürünler"):
            self._btn(qchips, sq, lambda q=sq: self._apply_smart_chip(q), "muted", height=22, font=ui_font(10)).pack(side="left", padx=2)
        self.smart_status_lbl = self._lbl(sbox, "", 11, True, "purple")

        fbar = self._card(parent); fbar.pack(fill="x", pady=(0, 5))
        self.prod_search = ctk.CTkEntry(fbar, width=250, placeholder_text="Standart filtre (Ctrl+F): barkod, SKU, ad, marka, lot..."); self.prod_search.pack(side="left", padx=8, pady=6)
        self.prod_search.bind("<KeyRelease>", lambda _e: self._on_standard_prod_filter())
        self.prod_cat_var, self.prod_sup_var = ctk.StringVar(value="Tümü"), ctk.StringVar(value="Tümü")
        self.prod_cat_menu = ctk.CTkOptionMenu(fbar, width=135, values=["Tümü"], variable=self.prod_cat_var, command=lambda _v: self._on_standard_prod_filter()); self.prod_cat_menu.pack(side="left", padx=4)
        self.prod_sup_menu = ctk.CTkOptionMenu(fbar, width=160, values=["Tümü"], variable=self.prod_sup_var, command=lambda _v: self._on_standard_prod_filter()); self.prod_sup_menu.pack(side="left", padx=4)
        self.prod_crit_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(fbar, text="Sadece Kritik", variable=self.prod_crit_var, command=self._on_standard_prod_filter).pack(side="left", padx=8)

        self.prod_tree = self._make_table(parent, [
            ("sku", "SKU", 78), ("bc", "Barkod", 102), ("name", "Ürün Adı", 148), ("mv", "Marka / Varyant", 115),
            ("cur", "Kur", 40), ("buy", "Alış (Orij.)", 80), ("btl", "TL Maliyet", 84),
            ("stl", "TL Satış (Dahil)", 92), ("mrg", "Marj", 52), ("qty", "Stok", 74), ("skt", "SKT", 74), ("st", "Durum", 64),
        ], height=7, with_icon_col=True, icon_width=46)
        self.prod_tree.bind("<<TreeviewSelect>>", self._on_product_select)

        bot_split = self._row(parent); bot_split.pack(fill="x", pady=(4, 0))
        bot_split.grid_columnconfigure(0, weight=3); bot_split.grid_columnconfigure(1, weight=2)

        form = self._card(bot_split); form.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        form.grid_columnconfigure((0, 1, 2, 3), weight=1)
        self.pf: Dict[str, ctk.CTkEntry] = {}
        for r, c, k, ph in (
            (0, 0, "barcode", "Barkod *"), (0, 1, "sku", "SKU Kodu"), (0, 2, "name", "Ürün Adı *"), (0, 3, "brand", "Marka"),
            (1, 0, "variant", "Varyant (Renk/Beden)"), (1, 1, "category", "Kategori *"),
            (2, 0, "conversion_unit", "Dönüşüm (örn. Koli)"), (2, 1, "conversion_factor", "Katsayı"),
            (3, 0, "purchase_price", "Alış Fiyatı *"), (3, 1, "sale_price", "Satış Fiyatı *"), (3, 2, "quantity", "Başlangıç / Mevcut Stok"), (3, 3, "critical_level", "Kritik Sınır"),
            (4, 0, "target_level", "Hedef Stok"), (4, 1, "lot_number", "Parti / Lot No"), (4, 2, "serial_number", "Seri No"), (4, 3, "expiry_date", "SKT (GG.AA.YYYY)"),
        ):
            e = ctk.CTkEntry(form, placeholder_text=ph, height=27); e.grid(row=r, column=c, sticky="ew", padx=3, pady=2); self.pf[k] = e
        self.pf["shelf_location"] = ctk.CTkEntry(form, placeholder_text="Başlangıç Raf", height=27)

        self.pf_sup_var, self.pf_unit_var, self.pf_vat_var, self.pf_cur_var = ctk.StringVar(value="Seçiniz"), ctk.StringVar(value=UNITS[0]), ctk.StringVar(value="%20 KDV"), ctk.StringVar(value=CURRENCIES[0])
        self.pf_sup_menu = ctk.CTkOptionMenu(form, values=["Seçiniz"], variable=self.pf_sup_var, height=27); self.pf_sup_menu.grid(row=1, column=2, sticky="ew", padx=3, pady=2)
        ctk.CTkOptionMenu(form, values=list(UNITS), variable=self.pf_unit_var, height=27).grid(row=1, column=3, sticky="ew", padx=3, pady=2)
        ctk.CTkOptionMenu(form, values=[f"%{v} KDV" for v in VAT_RATES], variable=self.pf_vat_var, height=27).grid(row=2, column=2, sticky="ew", padx=3, pady=2)
        ctk.CTkOptionMenu(form, values=list(CURRENCIES), variable=self.pf_cur_var, height=27).grid(row=2, column=3, sticky="ew", padx=3, pady=2)

        wrow = self._row(form); wrow.grid(row=5, column=0, columnspan=4, sticky="ew", padx=3, pady=(2, 1))
        self._lbl(wrow, "🏷️ Toptan Kademe:", 11, True, "teal").pack(side="left", padx=(2, 6))
        self.pf["wholesale_min_qty"] = ctk.CTkEntry(wrow, width=128, height=26, placeholder_text="Min Adet (örn. 10)"); self.pf["wholesale_min_qty"].pack(side="left", padx=(0, 6))
        self.pf["wholesale_price"] = ctk.CTkEntry(wrow, width=142, height=26, placeholder_text="Toptan Birim Fiyat"); self.pf["wholesale_price"].pack(side="left", padx=(0, 6))
        self._lbl(wrow, "(≥ min adette POS'ta otomatik uygulanır)", 10, False, "text_muted").pack(side="left")

        img_bar = ctk.CTkFrame(form, fg_color=COLORS["surface_alt"], corner_radius=8); img_bar.grid(row=6, column=0, columnspan=4, sticky="ew", padx=4, pady=(2, 2))
        self.prod_img_preview_lbl = ctk.CTkLabel(img_bar, text="", width=40, height=40); self.prod_img_preview_lbl.pack(side="left", padx=(6, 8), pady=3)
        self.prod_img_name_lbl = self._lbl(img_bar, "Fotoğraf yok (varsayılan simge kullanılıyor)", 11, False, "text_muted", anchor="w"); self.prod_img_name_lbl.pack(side="left", fill="x", expand=True)
        self._btn(img_bar, "🖼️ Fotoğraf Seç", self._pick_product_image, "primary", width=116, height=25, font=ui_font(11, "bold")).pack(side="left", padx=3)
        self._btn(img_bar, "✖ Kaldır", self._remove_product_image, "muted", width=72, height=25, font=ui_font(11)).pack(side="left", padx=(0, 6))
        self._update_product_photo_preview("")

        bbar = self._row(form); bbar.grid(row=7, column=0, columnspan=4, sticky="ew", padx=3, pady=(2, 5))
        for txt, cmd, st, w in (("➕ Ekle", self._add_product, "success", 74), ("💾 Güncelle", self._update_product, "primary", 86),
                                ("🔄 Stok", self._open_movement_dialog, "teal", 72), ("🏷️ Barkod/QR", self._open_barcode_qr, "purple", 94),
                                ("🖨️ Etiket", self._export_selected_label_pdf, "warning", 76), ("🧹", self._clear_product_form, "muted", 34)):
            self._btn(bbar, txt, cmd, st, width=w).pack(side="left", padx=2)
        if self.is_admin:
            self._btn(bbar, "🗑️ Sil", self._delete_product, "danger", width=60).pack(side="right", padx=2)

        pcard = self._card(bot_split, border_color=COLORS["teal"]); pcard.grid(row=0, column=1, sticky="nsew")
        phdr = self._row(pcard); phdr.pack(fill="x", padx=8, pady=(6, 2))
        self.price_chart_title = self._lbl(phdr, "📈 Fiyat Değişim Grafiği (Ürün seçiniz)", 11.5, True, "teal"); self.price_chart_title.pack(side="left")
        self._btn(phdr, "📋 Geçmiş", self._open_price_history_dialog, "muted", width=78, height=24, font=ui_font(10.5)).pack(side="right")
        self.price_meta_lbl = self._lbl(pcard, "Fiyat geçmişi için listeden bir ürün seçin.", 10.5, False, "text_muted"); self.price_meta_lbl.pack(anchor="w", padx=10)
        self.price_chart_box = self._row(pcard, height=150); self.price_chart_box.pack(fill="both", expand=True, padx=6, pady=(2, 6)); self.price_chart_box.pack_propagate(False)

    def _download_import_template(self) -> None:
        self._export_file("stokpro_toplu_urun_sablonu.xlsx", ".xlsx", generate_import_template_excel)

    def _bulk_import_products(self) -> None:
        path = filedialog.askopenfilename(title="Toplu Ürün Excel veya CSV Dosyası Seçin", filetypes=[("Excel ve CSV", "*.xlsx *.csv"), ("Excel", "*.xlsx"), ("CSV", "*.csv")])
        if not path:
            return
        try:
            res = bulk_import_products(self.db, self.finance, path, *self._actor)
            self._refresh_products(); self._refresh_notifications_badge(); BulkImportResultDialog(self, res)
        except Exception as exc:
            messagebox.showerror("İçe Aktarma Hatası", str(exc))

    def _update_product_photo_preview(self, image_path: str) -> None:
        if not hasattr(self, "prod_img_preview_lbl") or not self.prod_img_preview_lbl.winfo_exists():
            return
        self.prod_img_preview_lbl.configure(image=self.img_mgr.get_ctk_preview(image_path, size=(42, 42), dark=(self.theme_mode == "dark")))
        res = self.img_mgr.resolve_path(image_path)
        self.prod_img_name_lbl.configure(text=f"Fotoğraf: {os.path.basename(res)}" if res else "Fotoğraf yok (varsayılan boş simge)", text_color=COLORS["text" if res else "text_muted"])

    def _pick_product_image(self) -> None:
        src = filedialog.askopenfilename(title="Ürün Fotoğrafı Seçin", filetypes=[("Görsel Dosyaları", "*.png *.jpg *.jpeg *.webp *.bmp *.gif")])
        if not src:
            return
        try:
            rel = self.img_mgr.copy_product_image(src, hint=self.pf["sku"].get().strip() or self.pf["barcode"].get().strip() or "urun")
            self._pending_image_path = rel; self._update_product_photo_preview(rel)
            if self._selected_product_id:
                set_product_image_path(self.db, self._selected_product_id, rel, *self._actor); self._refresh_products()
        except Exception as exc:
            messagebox.showerror("Fotoğraf Hatası", str(exc))

    def _remove_product_image(self) -> None:
        self._pending_image_path = ""; self._update_product_photo_preview("")
        if self._selected_product_id:
            try:
                set_product_image_path(self.db, self._selected_product_id, "", *self._actor); self._refresh_products()
            except Exception as exc:
                messagebox.showerror("Hata", str(exc))

    def _render_products_table(self, prods: List[Dict[str, Any]]) -> None:
        rates, dark = self.finance.get_exchange_rates(), self.theme_mode == "dark"
        enriched = [self.finance.enrich_product(p, rates) for p in prods]; self._last_products = enriched
        self._fill_tree(self.prod_tree, [
            (str(p["id"]), (p["sku"], p["barcode"], p["name"], " / ".join(x for x in (p["brand"], p["variant"]) if x) or "-", p["currency"],
                            format_money(p["purchase_price"], p["currency"]), format_currency(p["purchase_price_tl"]), format_currency(p["sale_price_tl_incl"]),
                            f"%{p['profit_margin_pct']:.1f}", format_qty_with_unit(p["quantity"], p["unit"]), format_date_tr(p["expiry_date"]),
                            "KRİTİK" if is_critical_stock(p["quantity"], p["critical_level"]) else "Normal"),
             "critical" if is_critical_stock(p["quantity"], p["critical_level"]) else "",
             self.img_mgr.get_tk_thumbnail(p.get("image_path", ""), size=(30, 30), dark=dark))
            for p in enriched
        ])

    def _on_standard_prod_filter(self) -> None:
        self._smart_search_active = False; self.smart_status_lbl.pack_forget(); self._refresh_products()

    def _apply_smart_chip(self, query: str) -> None:
        self._set_e(self.smart_search_e, query); self._run_smart_search()

    def _run_smart_search(self) -> None:
        q = self.smart_search_e.get().strip()
        if not q:
            self._clear_smart_search(); return
        prods, summary = self.ai.smart_search_products(q)
        self._smart_search_active = True; self.smart_status_lbl.configure(text=summary); self.smart_status_lbl.pack(anchor="w", padx=12, pady=(0, 5))
        self._render_products_table(prods)

    def _clear_smart_search(self) -> None:
        self._set_e(self.smart_search_e); self._smart_search_active = False; self.smart_status_lbl.pack_forget(); self._refresh_products()

    def _refresh_products(self) -> None:
        self.prod_cat_menu.configure(values=["Tümü"] + self.db.get_categories())
        sups = [s["company_name"] for s in self.db.get_suppliers()]
        self.prod_sup_menu.configure(values=["Tümü"] + sups); self.pf_sup_menu.configure(values=["Seçiniz"] + sups)
        if self._smart_search_active and self.smart_search_e.get().strip():
            self._run_smart_search(); return
        self._render_products_table(self.db.get_products(self.prod_search.get(), self.prod_cat_var.get(), self.prod_sup_var.get(), self.prod_crit_var.get()))

    def _clear_product_form(self) -> None:
        self._selected_product_id = None; self._pending_image_path = ""
        for e in self.pf.values():
            e.configure(state="normal"); self._set_e(e)
        d_crit = self.db.get_default_critical_level()
        for k, v in (("conversion_factor", "1"), ("critical_level", d_crit), ("target_level", d_crit * 2), ("shelf_location", "A-01"), ("wholesale_min_qty", "0"), ("wholesale_price", "0")):
            self._set_e(self.pf[k], v)
        self.pf_unit_var.set("Adet"); self.pf_vat_var.set("%20 KDV"); self.pf_sup_var.set("Seçiniz"); self.pf_cur_var.set("TL")
        self._update_product_photo_preview("")

    def _on_product_select(self, _e=None) -> None:
        sel = self.prod_tree.selection()
        p = self.db.get_product_by_id(int(sel[0])) if sel else None
        if not p:
            return
        self._selected_product_id = p["id"]; self._pending_image_path = p.get("image_path", "") or ""
        self.pf["quantity"].configure(state="normal")
        for k in ("barcode", "sku", "name", "brand", "variant", "category", "conversion_unit", "conversion_factor", "purchase_price", "sale_price", "quantity", "critical_level", "target_level", "lot_number", "serial_number"):
            self._set_e(self.pf[k], p[k])
        self._set_e(self.pf["wholesale_min_qty"], p.get("wholesale_min_qty", 0))
        self._set_e(self.pf["wholesale_price"], p.get("wholesale_price", 0))
        self._set_e(self.pf["expiry_date"], format_date_tr(p["expiry_date"]) if p["expiry_date"] else "")
        self._set_e(self.pf["shelf_location"], "A-01")
        self.pf["quantity"].configure(state="disabled")
        self.pf_unit_var.set(p["unit"] if p["unit"] in UNITS else "Adet")
        self.pf_vat_var.set(f"%{int(p['vat_rate'])} KDV")
        self.pf_sup_var.set(p["supplier"] or "Seçiniz")
        self.pf_cur_var.set(p.get("currency") if p.get("currency") in CURRENCIES else "TL")
        self._update_product_photo_preview(self._pending_image_path); self._draw_price_history_chart(p)

    def _draw_price_history_chart(self, product: Dict[str, Any]) -> None:
        if not hasattr(self, "price_chart_box") or not self.price_chart_box.winfo_exists():
            return
        for w in self.price_chart_box.winfo_children():
            w.destroy()
        self._price_chart_canvas = None
        ep, hist = self.finance.enrich_product(product), self.finance.get_price_history(product["id"])
        self.price_chart_title.configure(text=f"📈 Fiyat Geçmişi — {product['name'][:22]} ({ep['currency']})")
        self.price_meta_lbl.configure(text=f"TL Maliyet: {format_currency(ep['purchase_price_tl'])} | Marj: %{ep['profit_margin_pct']:.1f} | Son: {hist[-1]['username'] if hist else '-'}")

        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        from matplotlib.figure import Figure

        bg, fg, gr = ("#1E293B", "#F8FAFC", "#334155") if self.theme_mode == "dark" else ("#FFFFFF", "#0F172A", "#CBD5E1")
        fig = Figure(figsize=(4.0, 1.85), dpi=88, facecolor=bg); ax = fig.add_subplot(111, facecolor=bg)
        if hist:
            xs = list(range(len(hist)))
            ax.plot(xs, [float(h["new_purchase_price"]) for h in hist], marker="o", ms=3.5, lw=1.8, color="#F59E0B", label="Alış")
            ax.plot(xs, [float(h["new_sale_price"]) for h in hist], marker="s", ms=3.5, lw=1.8, color="#22C55E", label="Satış")
            ax.set_xticks(xs); ax.set_xticklabels([format_date_tr(h["change_date"])[:5] for h in hist], fontsize=7)
            ax.legend(fontsize=7, facecolor=bg, edgecolor=gr, labelcolor=fg, loc="upper left")
        else:
            ax.text(0.5, 0.5, "Henüz fiyat değişimi yok", ha="center", va="center", color=fg, fontsize=8)
        ax.tick_params(colors=fg, labelsize=7); ax.grid(axis="y", linestyle="--", alpha=0.35, color=gr)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        for sp in ("left", "bottom"):
            ax.spines[sp].set_color(gr)
        fig.tight_layout(pad=0.6)
        cv = FigureCanvasTkAgg(fig, master=self.price_chart_box); cv.draw(); cv.get_tk_widget().pack(fill="both", expand=True)
        self._price_chart_canvas = cv

    def _open_price_history_dialog(self) -> None:
        p = self._selected_product()
        if p:
            PriceHistoryDialog(self, p)

    def _read_product_form(self, is_update: bool) -> Dict[str, Any]:
        u = self.pf_unit_var.get()
        data = {
            "barcode": self.pf["barcode"].get(), "sku": self.pf["sku"].get(), "name": self.pf["name"].get(),
            "brand": self.pf["brand"].get(), "variant": self.pf["variant"].get(), "category": self.pf["category"].get(),
            "supplier": "" if self.pf_sup_var.get() == "Seçiniz" else self.pf_sup_var.get(), "unit": u,
            "conversion_unit": self.pf["conversion_unit"].get(),
            "conversion_factor": parse_decimal(self.pf["conversion_factor"].get() or "1", "Dönüşüm Katsayısı", False),
            "vat_rate": float(self.pf_vat_var.get().replace("%", "").replace("KDV", "").strip()),
            "purchase_price": parse_decimal(self.pf["purchase_price"].get(), "Alış Fiyatı", True),
            "sale_price": parse_decimal(self.pf["sale_price"].get(), "Satış Fiyatı", True),
            "critical_level": parse_quantity(self.pf["critical_level"].get() or str(self.db.get_default_critical_level()), u, "Kritik Sınır", True),
            "target_level": parse_quantity(self.pf["target_level"].get() or "25", u, "Hedef Stok", True),
            "lot_number": self.pf["lot_number"].get(), "serial_number": self.pf["serial_number"].get(),
            "expiry_date": parse_date_iso(self.pf["expiry_date"].get(), "Son Kullanma Tarihi", True),
            "shelf_location": self.pf["shelf_location"].get() or "A-01",
        }
        if not is_update:
            data["quantity"] = parse_quantity(self.pf["quantity"].get() or "0", u, "Başlangıç Stoğu", True)
        return data

    def _add_product(self) -> None:
        try:
            w_min = parse_decimal(self.pf["wholesale_min_qty"].get() or "0", "Toptan Min Adet", allow_zero=True)
            w_pr = parse_decimal(self.pf["wholesale_price"].get() or "0", "Toptan Birim Fiyat", allow_zero=True)
            pid = self.db.add_product(self._read_product_form(False), *self._actor)
            self.finance.set_product_currency_and_log_price(pid, self.pf_cur_var.get(), None, *self._actor)
            if w_min > 0 or w_pr > 0:
                self.commerce.set_product_wholesale_tier(pid, w_min, w_pr, *self._actor)
            if self._pending_image_path:
                set_product_image_path(self.db, pid, self._pending_image_path, *self._actor)
            self._clear_product_form(); self._refresh_products(); self._refresh_notifications_badge(); messagebox.showinfo("Başarılı", "Ürün eklendi.")
        except Exception as exc:
            messagebox.showerror("Hata", str(exc))

    def _update_product(self) -> None:
        if not self._selected_product_id:
            messagebox.showwarning("Seçim Yok", "Güncellemek için ürün seçiniz."); return
        try:
            old_p = self.db.get_product_by_id(self._selected_product_id)
            w_min = parse_decimal(self.pf["wholesale_min_qty"].get() or "0", "Toptan Min Adet", allow_zero=True)
            w_pr = parse_decimal(self.pf["wholesale_price"].get() or "0", "Toptan Birim Fiyat", allow_zero=True)
            self.db.update_product(self._selected_product_id, self._read_product_form(True), *self._actor)
            self.finance.set_product_currency_and_log_price(self._selected_product_id, self.pf_cur_var.get(), old_p, *self._actor)
            self.commerce.set_product_wholesale_tier(self._selected_product_id, w_min, w_pr, *self._actor)
            if (old_p.get("image_path") or "") != self._pending_image_path:
                set_product_image_path(self.db, self._selected_product_id, self._pending_image_path, *self._actor)
            self._refresh_products(); self._refresh_notifications_badge()
            upd = self.db.get_product_by_id(self._selected_product_id)
            if upd:
                self._draw_price_history_chart(upd)
            messagebox.showinfo("Güncellendi", "Ürün güncellendi (stok kilitli korundu; fiyat değiştiyse geçmişe işlendi).")
        except Exception as exc:
            messagebox.showerror("Hata", str(exc))

    def _delete_product(self) -> None:
        if self._selected_product_id and messagebox.askyesno("Onay", "Seçili ürünü silmek istiyor musunuz?"):
            try:
                self.db.delete_product(self._selected_product_id, *self._actor); self._clear_product_form(); self._refresh_products(); self._refresh_notifications_badge()
            except Exception as exc:
                messagebox.showerror("Hata", str(exc))

    def _selected_product(self) -> Optional[Dict[str, Any]]:
        if not self._selected_product_id:
            messagebox.showwarning("Seçim Yok", "Önce listeden bir ürün seçiniz."); return None
        return self.db.get_product_by_id(self._selected_product_id)

    def _open_movement_dialog(self) -> None:
        p = self._selected_product()
        if p:
            StockMovementDialog(self, p, lambda: (self._refresh_products(), self._refresh_notifications_badge()))

    def _open_barcode_qr(self) -> None:
        p = self._selected_product()
        if p:
            BarcodeQrPreviewDialog(self, p)

    def _export_selected_label_pdf(self) -> None:
        p = self._selected_product()
        if p:
            self._export_file(f"etiket_{p['sku']}.pdf", ".pdf", lambda path: reports.export_product_label_pdf(path, self.db.get_company_name(), p, 4))

    def _export_products_tabular(self, fmt: str) -> None:
        prods = getattr(self, "_last_products", self.db.get_products())
        hdrs = ["SKU", "Barkod", "Ürün", "Marka", "Varyant", "Kategori", "Tedarikçi", "Birim", "KDV %", "Alış", "Satış", "Stok", "Lot", "Seri", "SKT"]
        rows = [[p["sku"], p["barcode"], p["name"], p["brand"], p["variant"], p["category"], p["supplier"], p["unit"], p["vat_rate"], p["purchase_price"], p["sale_price"], p["quantity"], p["lot_number"], p["serial_number"], format_date_tr(p["expiry_date"])] for p in prods]
        self._export_tabular("stok_listesi", "Stok Listesi", hdrs, rows, fmt)

    # === 5. DEPOLAR, RAF KONUMU & TRANSFER ===
    def _build_warehouses_page(self, parent: ctk.CTkFrame) -> None:
        self._page_header(parent, "Depolar, Raf Konumları & Transfer", "Çoklu depo stoklarını ve raf konumlarını yönetin, depolar arası transfer yapın")
        top = self._row(parent); top.pack(fill="x", pady=(0, 6)); top.grid_columnconfigure(0, weight=2); top.grid_columnconfigure(1, weight=1)
        wl = self._row(top); wl.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.wh_tree = self._make_table(wl, [("code", "Kod", 80), ("name", "Depo Adı", 155), ("addr", "Adres", 230), ("cnt", "Çeşit", 75), ("qty", "Toplam Stok", 100)], height=5)
        self.wh_tree.bind("<<TreeviewSelect>>", self._on_wh_select)

        wr = self._card(top); wr.grid(row=0, column=1, sticky="nsew")
        self._lbl(wr, "Depo Yönetimi", 13, True).pack(anchor="w", padx=10, pady=(8, 4))
        self.wh_name_e = ctk.CTkEntry(wr, placeholder_text="Depo Adı *"); self.wh_name_e.pack(fill="x", padx=10, pady=3)
        self.wh_code_e = ctk.CTkEntry(wr, placeholder_text="Depo Kodu"); self.wh_code_e.pack(fill="x", padx=10, pady=3)
        self.wh_addr_e = ctk.CTkEntry(wr, placeholder_text="Adres"); self.wh_addr_e.pack(fill="x", padx=10, pady=3)
        wb = self._row(wr); wb.pack(fill="x", padx=10, pady=6)
        self._btn(wb, "Ekle", self._add_warehouse, "success", width=70).pack(side="left", padx=2)
        self._btn(wb, "Güncelle", self._update_warehouse, "primary", width=80).pack(side="left", padx=2)
        if self.is_admin:
            self._btn(wb, "Sil", self._delete_warehouse, "danger", width=65).pack(side="right", padx=2)

        sbar = self._card(parent); sbar.pack(fill="x", pady=(0, 4))
        self.ws_filter_var = ctk.StringVar(value="Tümü")
        self.ws_filter_menu = ctk.CTkOptionMenu(sbar, values=["Tümü"], variable=self.ws_filter_var, command=lambda _v: self._refresh_warehouses()); self.ws_filter_menu.pack(side="left", padx=8, pady=6)
        self.ws_search = ctk.CTkEntry(sbar, width=210, placeholder_text="Ürün, SKU, raf ara..."); self.ws_search.pack(side="left", padx=4); self.ws_search.bind("<KeyRelease>", lambda _e: self._refresh_warehouses())
        self.ws_shelf_entry = ctk.CTkEntry(sbar, width=105, placeholder_text="Yeni Raf (B-04)"); self.ws_shelf_entry.pack(side="left", padx=(14, 4))
        self._btn(sbar, "📍 Rafı Güncelle", self._update_selected_shelf, "teal", width=118).pack(side="left", padx=4)
        self.ws_tree = self._make_table(parent, [("wh", "Depo", 125), ("sh", "Raf", 85), ("sku", "SKU", 95), ("name", "Ürün Adı", 240), ("mv", "Marka / Varyant", 160), ("qty", "Depo Stoğu", 115)], height=8)

        tbox = self._card(parent, border_color=COLORS["primary"]); tbox.pack(fill="x", pady=(6, 0))
        self._lbl(tbox, "🔁 Depolar Arası Transfer", 12, True, "primary").pack(anchor="w", padx=10, pady=(6, 2))
        trow = self._row(tbox); trow.pack(fill="x", padx=8, pady=(0, 8))
        self.tr_prod_var, self.tr_from_var, self.tr_to_var = ctk.StringVar(value="-"), ctk.StringVar(value="Ana Depo"), ctk.StringVar(value="Şube Depo")
        self.tr_prod_menu = ctk.CTkOptionMenu(trow, width=195, values=["-"], variable=self.tr_prod_var); self.tr_prod_menu.pack(side="left", padx=3)
        self.tr_from_menu = ctk.CTkOptionMenu(trow, width=125, values=["Ana Depo"], variable=self.tr_from_var); self.tr_from_menu.pack(side="left", padx=3)
        self._lbl(trow, "➡", 14, True).pack(side="left", padx=2)
        self.tr_to_menu = ctk.CTkOptionMenu(trow, width=125, values=["Şube Depo"], variable=self.tr_to_var); self.tr_to_menu.pack(side="left", padx=3)
        self.tr_shelf = ctk.CTkEntry(trow, width=80, placeholder_text="Hedef Raf"); self.tr_shelf.pack(side="left", padx=3)
        self.tr_qty = ctk.CTkEntry(trow, width=70, placeholder_text="Miktar"); self.tr_qty.pack(side="left", padx=3)
        self.tr_note = ctk.CTkEntry(trow, placeholder_text="Açıklama"); self.tr_note.pack(side="left", fill="x", expand=True, padx=3)
        self._btn(trow, "Transfer Et", self._execute_transfer, "primary", width=105).pack(side="left", padx=4)

    def _refresh_warehouses(self) -> None:
        whs = self.db.get_warehouses(); self._wh_name_to_id = {w["name"]: w["id"] for w in whs}
        wn = list(self._wh_name_to_id.keys()) or ["Ana Depo"]
        self._fill_tree(self.wh_tree, [(str(w["id"]), (w["code"], w["name"], w["address"], w["product_count"], format_qty(w["total_qty"])), "") for w in whs])
        self.ws_filter_menu.configure(values=["Tümü"] + wn)
        self._set_menu(self.tr_from_menu, self.tr_from_var, wn)
        self.tr_to_menu.configure(values=wn)
        if self.tr_to_var.get() not in wn:
            self.tr_to_var.set(wn[-1])
        self._tr_prod_map = {f"{p['sku']} — {p['name']}": p for p in self.db.get_products()}
        self._set_menu(self.tr_prod_menu, self.tr_prod_var, list(self._tr_prod_map.keys()) or ["-"])
        wid = self._wh_name_to_id.get(self.ws_filter_var.get()) if self.ws_filter_var.get() != "Tümü" else None
        ws_rows = self.db.get_warehouse_stocks(wid, self.ws_search.get())
        self._ws_row_map = {f"{r['product_id']}:{r['warehouse_id']}": r for r in ws_rows}
        self._fill_tree(self.ws_tree, [(f"{r['product_id']}:{r['warehouse_id']}", (r["warehouse_name"], r["shelf_location"], r["sku"], r["product_name"], f"{r['brand']} {r['variant']}".strip() or "-", format_qty_with_unit(r["quantity"], r["unit"])), "") for r in ws_rows])

    def _on_wh_select(self, _e=None) -> None:
        sel = self.wh_tree.selection()
        if sel:
            self._selected_warehouse_id = int(sel[0]); v = self.wh_tree.item(sel[0], "values")
            for ent, val in ((self.wh_code_e, v[0]), (self.wh_name_e, v[1]), (self.wh_addr_e, v[2])):
                self._set_e(ent, val)

    def _add_warehouse(self) -> None:
        self._safe(lambda: (self.db.add_warehouse(self.wh_name_e.get(), self.wh_code_e.get(), self.wh_addr_e.get(), *self._actor), self._refresh_warehouses()))

    def _update_warehouse(self) -> None:
        if self._selected_warehouse_id:
            self._safe(lambda: (self.db.update_warehouse(self._selected_warehouse_id, self.wh_name_e.get(), self.wh_code_e.get(), self.wh_addr_e.get(), *self._actor), self._refresh_warehouses()))

    def _delete_warehouse(self) -> None:
        if self._selected_warehouse_id and messagebox.askyesno("Onay", "Depoyu silmek istiyor musunuz?"):
            self._safe(lambda: (self.db.delete_warehouse(self._selected_warehouse_id, *self._actor), setattr(self, "_selected_warehouse_id", None), self._refresh_warehouses()))

    def _update_selected_shelf(self) -> None:
        sel = self.ws_tree.selection()
        if sel and sel[0] in self._ws_row_map:
            r = self._ws_row_map[sel[0]]
            self.db.update_shelf_location(r["product_id"], r["warehouse_id"], self.ws_shelf_entry.get(), *self._actor); self._refresh_warehouses()

    def _execute_transfer(self) -> None:
        try:
            p = self._tr_prod_map.get(self.tr_prod_var.get())
            if not p:
                raise ValueError("Ürün seçiniz.")
            q = parse_quantity(self.tr_qty.get(), p["unit"], "Transfer Miktarı", False)
            self.db.transfer_stock(p["id"], self._wh_name_to_id[self.tr_from_var.get()], self._wh_name_to_id[self.tr_to_var.get()], q, self.tr_shelf.get(), self.tr_note.get(), *self._actor)
            self._set_e(self.tr_qty); self._set_e(self.tr_note); self._refresh_warehouses(); messagebox.showinfo("Başarılı", "Depo transferi tamamlandı.")
        except Exception as exc:
            messagebox.showerror("Transfer Hatası", str(exc))

    # === 6. HAREKET GEÇMİŞİ & e-FATURA / e-İRSALİYE ===
    def _build_movements_page(self, parent: ctk.CTkFrame) -> None:
        self._page_header(parent, "Hareket Geçmişi & e-Belge", "Stok hareketleri, PDF hareket fişleri ve KDV dökümlü e-Fatura / e-İrsaliye (PDF & XML)")
        tabs = ctk.CTkTabview(parent, fg_color=COLORS["bg"]); tabs.pack(fill="both", expand=True)
        t_mov, t_inv = tabs.add("Stok Hareketleri"), tabs.add("e-Fatura & e-İrsaliye")

        mbar = self._card(t_mov); mbar.pack(fill="x", pady=(0, 6))
        self.mov_search = ctk.CTkEntry(mbar, width=210, placeholder_text="Ürün, barkod, not ara..."); self.mov_search.pack(side="left", padx=8, pady=7)
        self.mov_search.bind("<KeyRelease>", lambda _e: self._refresh_movements())
        self.mov_type_var = ctk.StringVar(value="Tümü")
        ctk.CTkOptionMenu(mbar, width=145, values=["Tümü"] + list(MOVEMENT_TYPES), variable=self.mov_type_var, command=lambda _v: self._refresh_movements()).pack(side="left", padx=4)
        self._btn(mbar, "🧾 Fiş PDF", self._export_selected_slip, "purple", width=95).pack(side="left", padx=3)
        self._btn(mbar, "📄 e-Belge Üret", self._convert_movement_to_invoice, "primary", width=115).pack(side="left", padx=3)
        self._btn(mbar, "Excel", lambda: self._export_movements_tabular("xlsx"), "success", width=68).pack(side="right", padx=3)
        self._btn(mbar, "CSV", lambda: self._export_movements_tabular("csv"), "teal", width=62).pack(side="right", padx=3)
        self.mov_tree = self._make_table(t_mov, [("dt", "Tarih/Saat", 120), ("tp", "Tür", 115), ("wh", "Depo", 100), ("pr", "Ürün", 190), ("q", "Miktar", 90), ("st", "Önceki -> Yeni", 115), ("u", "Kullanıcı", 80), ("n", "Açıklama", 220)], height=14)

        ibar = self._card(t_inv); ibar.pack(fill="x", pady=(0, 6))
        self.inv_type_var = ctk.StringVar(value="Tümü")
        ctk.CTkOptionMenu(ibar, width=108, values=["Tümü", "Satış", "Satın Alma"], variable=self.inv_type_var, command=lambda _v: self._refresh_movements()).pack(side="left", padx=6, pady=7)
        self.inv_search = ctk.CTkEntry(ibar, width=145, placeholder_text="Belge no, cari..."); self.inv_search.pack(side="left", padx=3); self.inv_search.bind("<KeyRelease>", lambda _e: self._refresh_movements())
        self._btn(ibar, "↩️ İptal/İade", self._cancel_return_selected_invoice, "danger", width=94).pack(side="left", padx=3)
        self._btn(ibar, "🖨️ Termal", self._thermal_print_selected_invoice, "teal", width=80).pack(side="left", padx=2)
        self._btn(ibar, "🚀 Entegratör", self._send_selected_invoice_integrator, "purple", width=96).pack(side="left", padx=2)
        self._btn(ibar, "Fiş PDF", self._export_selected_receipt_pdf, "success", width=68).pack(side="right", padx=2)
        for lbl, dk, ext, col in (("e-Fat PDF", "e-Fatura", ".pdf", "primary"), ("e-Fat XML", "e-Fatura", ".xml", "purple"), ("e-İrs PDF", "e-İrsaliye", ".pdf", "teal"), ("e-İrs XML", "e-İrsaliye", ".xml", "warning")):
            self._btn(ibar, lbl, lambda d=dk, e=ext: self._export_selected_invoice(d, e), col, width=76).pack(side="right", padx=2)
        self.inv_tree = self._make_table(t_inv, [("no", "Belge No", 118), ("tp", "Tür", 72), ("st", "Durum", 86), ("dt", "Tarih/Saat", 118), ("pa", "Müşteri / Tedarikçi", 175), ("tx", "VKN / TCKN", 96), ("sb", "KDV Hariç", 94), ("vt", "KDV", 80), ("gr", "Genel Toplam", 104)], height=14)

    def _refresh_movements(self) -> None:
        movs = self.db.get_movements(self.mov_search.get(), self.mov_type_var.get())
        self._last_movements = {str(m["id"]): m for m in movs}
        self._fill_tree(self.mov_tree, [(str(m["id"]), (f"{format_date_tr(m['movement_date'])} {m['movement_time'][:5]}", m["movement_type"], m["warehouse_name"], m["product_name"], format_qty_with_unit(m["quantity"], m["unit"]), f"{format_qty(m['previous_qty'], m['unit'])} -> {format_qty(m['new_qty'], m['unit'])}", m["username"], m["note"]), "") for m in movs])
        inv_rows = []
        for i in self.db.get_invoices(self.inv_type_var.get(), self.inv_search.get()):
            st = i.get("status") or "Tamamlandı"
            tag = "critical" if st == "İptal Edildi" else ("warning" if st == "Kısmi İade" else "")
            inv_rows.append((str(i["id"]), (i["invoice_no"], i["doc_type"], st, f"{format_date_tr(i['invoice_date'])} {i['invoice_time'][:5]}", i["party_name"], i["party_tax_no"], format_currency(i["subtotal_excl_vat"]), format_currency(i["vat_total"]), format_currency(i["grand_total"])), tag))
        self._fill_tree(self.inv_tree, inv_rows)

    def _export_selected_slip(self) -> None:
        sel = self.mov_tree.selection()
        if sel:
            m = self._last_movements[sel[0]]
            self._export_file(f"hareket_fisi_{m['id']}.pdf", ".pdf", lambda p: reports.export_movement_slip_pdf(p, self.db.get_company_name(), m))

    def _convert_movement_to_invoice(self) -> None:
        sel = self.mov_tree.selection()
        if not sel:
            messagebox.showwarning("Seçim Yok", "Bir Satış veya Satın Alma hareketi seçiniz."); return
        try:
            _, no = self.db.create_invoice_from_movement(int(sel[0]), "", "", *self._actor)
            self._refresh_movements(); messagebox.showinfo("Oluşturuldu", f"e-Belge taslağı oluşturuldu: {no}")
        except Exception as exc:
            messagebox.showerror("Hata", str(exc))

    def _export_selected_receipt_pdf(self) -> None:
        sel = self.inv_tree.selection()
        if not sel:
            messagebox.showwarning("Seçim Yok", "Listeden bir fatura seçiniz."); return
        inv, items = self.db.get_invoice_detail(int(sel[0]))
        self._export_file(f"satis_fisi_{inv['invoice_no']}.pdf", ".pdf", lambda p: export_sales_receipt_pdf(p, self.db.get_company_name(), inv, items))

    def _export_selected_invoice(self, doc_kind: str, ext: str) -> None:
        sel = self.inv_tree.selection()
        if sel:
            self._export_invoice_doc(int(sel[0]), doc_kind, ext)
        else:
            messagebox.showwarning("Seçim Yok", "Listeden bir fatura seçiniz.")

    def _cancel_return_selected_invoice(self) -> None:
        sel = self.inv_tree.selection()
        self._open_invoice_return_dialog(int(sel[0]) if sel else None)

    def _thermal_print_selected_invoice(self) -> None:
        sel = self.inv_tree.selection()
        if not sel:
            messagebox.showwarning("Seçim Yok", "Termal fiş önizlemek için listeden bir fatura seçiniz."); return
        inv, items = self.db.get_invoice_detail(int(sel[0]))
        ThermalReceiptPreviewDialog(self, inv, items)

    def _send_selected_invoice_integrator(self) -> None:
        sel = self.inv_tree.selection()
        if not sel:
            messagebox.showwarning("Seçim Yok", "Entegratöre göndermek için listeden bir fatura seçiniz."); return
        inv, items = self.db.get_invoice_detail(int(sel[0]))
        try:
            res = self.integrations.send_invoice_to_integrator(inv, items, "e-Fatura", *self._actor)
            (messagebox.showinfo if res["ok"] else messagebox.showwarning)("e-Fatura Entegratör Sonucu", res["message"])
        except Exception as exc:
            messagebox.showerror("Entegratör Hatası", str(exc))

    def _export_movements_tabular(self, fmt: str) -> None:
        movs = list(getattr(self, "_last_movements", {}).values())
        hdrs = ["Tarih", "Saat", "Tür", "Depo", "Barkod", "Ürün", "Miktar", "Birim", "Önceki", "Yeni", "Kullanıcı", "Açıklama"]
        rows = [[format_date_tr(m["movement_date"]), m["movement_time"], m["movement_type"], m["warehouse_name"], m["barcode"], m["product_name"], m["quantity"], m["unit"], m["previous_qty"], m["new_qty"], m["username"], m["note"]] for m in movs]
        self._export_tabular("stok_hareketleri", "Stok Hareketleri", hdrs, rows, fmt)

    # === 7. ÜRETİM REÇETESİ (BOM) ===
    def _build_bom_page(self, parent: ctk.CTkFrame) -> None:
        self._page_header(parent, "Üretim Reçetesi (BOM)", "Ham maddeleri reçeteye bağlayın; üretimde ham maddeler düşülüp mamul stoğa eklensin")
        tabs = ctk.CTkTabview(parent, fg_color=COLORS["bg"]); tabs.pack(fill="both", expand=True)
        t_run, t_def = tabs.add("Üretim Kaydı & Geçmiş"), tabs.add("Reçete Tanımlama")

        rbox = self._card(t_run); rbox.pack(fill="x", pady=(0, 8))
        r1 = self._row(rbox); r1.pack(fill="x", padx=10, pady=8)
        self.bom_run_var, self.bom_wh_var = ctk.StringVar(value="-"), ctk.StringVar(value="Ana Depo")
        self.bom_run_menu = ctk.CTkOptionMenu(r1, width=240, values=["-"], variable=self.bom_run_var, command=lambda _v: self._update_bom_preview()); self.bom_run_menu.pack(side="left", padx=4)
        self.bom_wh_menu = ctk.CTkOptionMenu(r1, width=135, values=["Ana Depo"], variable=self.bom_wh_var); self.bom_wh_menu.pack(side="left", padx=4)
        self.bom_qty_e = ctk.CTkEntry(r1, width=75); self.bom_qty_e.insert(0, "1"); self.bom_qty_e.pack(side="left", padx=4)
        self.bom_note_e = ctk.CTkEntry(r1, placeholder_text="Üretim notu"); self.bom_note_e.pack(side="left", fill="x", expand=True, padx=4)
        self._btn(r1, "⚙️ Üretimi Kaydet", self._run_production, "success", width=135).pack(side="left", padx=4)
        self.bom_preview_lbl = self._lbl(rbox, "", 12, False, "text_muted", justify="left"); self.bom_preview_lbl.pack(anchor="w", padx=12, pady=(0, 8))
        self.prod_runs_tree = self._make_table(t_run, [("dt", "Tarih/Saat", 130), ("pr", "Üretilen Mamul", 240), ("q", "Miktar", 95), ("wh", "Depo", 120), ("u", "Kullanıcı", 90), ("n", "Not", 240)], height=11)

        dbox = self._card(t_def); dbox.pack(fill="x", pady=(0, 6))
        d1 = self._row(dbox); d1.pack(fill="x", padx=8, pady=6)
        self.bom_fin_var, self.bom_mat_var = ctk.StringVar(value="-"), ctk.StringVar(value="-")
        self._lbl(d1, "Mamul:", 12, True).pack(side="left", padx=4)
        self.bom_fin_menu = ctk.CTkOptionMenu(d1, width=220, values=["-"], variable=self.bom_fin_var); self.bom_fin_menu.pack(side="left", padx=4)
        self.bom_rec_note = ctk.CTkEntry(d1, placeholder_text="Reçete notu"); self.bom_rec_note.pack(side="left", fill="x", expand=True, padx=4)
        d2 = self._row(dbox); d2.pack(fill="x", padx=8, pady=(0, 6))
        self._lbl(d2, "Ham Madde:", 12, True).pack(side="left", padx=4)
        self.bom_mat_menu = ctk.CTkOptionMenu(d2, width=220, values=["-"], variable=self.bom_mat_var); self.bom_mat_menu.pack(side="left", padx=4)
        self.bom_mat_qty = ctk.CTkEntry(d2, width=80); self.bom_mat_qty.insert(0, "1"); self.bom_mat_qty.pack(side="left", padx=4)
        self._btn(d2, "+ Ekle", self._bom_add_draft_mat, "teal", width=80).pack(side="left", padx=3)
        self._btn(d2, "Temizle", self._bom_clear_draft, "muted", width=75).pack(side="left", padx=3)
        self._btn(d2, "💾 Reçeteyi Kaydet", self._bom_save_recipe, "success", width=135).pack(side="right", padx=3)
        self.bom_draft_lbl = self._lbl(dbox, "Taslak: (Boş)", 11, False, "text_muted"); self.bom_draft_lbl.pack(anchor="w", padx=12, pady=(0, 6))
        self.bom_list_tree = self._make_table(t_def, [("sku", "SKU", 95), ("nm", "Mamul", 200), ("ms", "Ham Maddeler (1 Birim)", 360), ("mx", "Maks. Üretim", 110), ("nt", "Not", 150)], height=9)
        if self.is_admin:
            self._btn(t_def, "🗑️ Seçili Reçeteyi Sil", self._bom_delete_recipe, "danger", width=155).pack(anchor="e", pady=4)

    def _refresh_bom(self) -> None:
        self._bom_prod_map = {f"{p['sku']} — {p['name']}": p for p in self.db.get_products()}
        pn = list(self._bom_prod_map.keys()) or ["-"]
        self._set_menu(self.bom_fin_menu, self.bom_fin_var, pn); self._set_menu(self.bom_mat_menu, self.bom_mat_var, pn)
        self._bom_wh_map = {w["name"]: w["id"] for w in self.db.get_warehouses()}
        self._set_menu(self.bom_wh_menu, self.bom_wh_var, list(self._bom_wh_map.keys()) or ["Ana Depo"])
        recs = self.db.get_bom_recipes(); self._bom_rec_map = {f"{r['sku']} — {r['finished_name']}": r for r in recs}
        self._set_menu(self.bom_run_menu, self.bom_run_var, list(self._bom_rec_map.keys()) or ["-"])
        self._update_bom_preview()
        self._fill_tree(self.bom_list_tree, [(str(r["id"]), (r["sku"], r["finished_name"], ", ".join(f"{i['material_name']} ({format_qty_with_unit(i['quantity_per_unit'], i['unit'])})" for i in r["items"]), str(r["max_producible"]), r["notes"]), "") for r in recs])
        self._fill_tree(self.prod_runs_tree, [(str(x["id"]), (f"{format_date_tr(x['run_date'])} {x['run_time'][:5]}", x["finished_product_name"], format_qty(x["quantity_produced"]), x["warehouse_name"], x["username"], x["note"]), "") for x in self.db.get_production_runs()])

    def _update_bom_preview(self) -> None:
        rec = self._bom_rec_map.get(self.bom_run_var.get())
        if not rec:
            self.bom_preview_lbl.configure(text="Tanımlı reçete yok."); return
        self.bom_preview_lbl.configure(text=f"Tahmini Maks. Üretilebilir: {rec['max_producible']} {rec['finished_unit']}\n" + "\n".join(f"• {i['material_name']}: {format_qty_with_unit(i['quantity_per_unit'], i['unit'])} / birim (Mevcut: {format_qty_with_unit(i['available_qty'], i['unit'])})" for i in rec["items"]))

    def _bom_add_draft_mat(self) -> None:
        p = self._bom_prod_map.get(self.bom_mat_var.get())
        if p:
            try:
                q = parse_quantity(self.bom_mat_qty.get(), p["unit"], "Miktar", False)
                self._bom_draft_items.append((p["id"], p["name"], p["unit"], q))
                self.bom_draft_lbl.configure(text="Taslak: " + ", ".join(f"{n} ({format_qty_with_unit(v, u)})" for _, n, u, v in self._bom_draft_items))
            except Exception as exc:
                messagebox.showerror("Hata", str(exc))

    def _bom_clear_draft(self) -> None:
        self._bom_draft_items.clear(); self.bom_draft_lbl.configure(text="Taslak: (Boş)")

    def _bom_save_recipe(self) -> None:
        fin = self._bom_prod_map.get(self.bom_fin_var.get())
        if fin:
            try:
                self.db.save_bom_recipe(fin["id"], [(m, q) for m, _, _, q in self._bom_draft_items], self.bom_rec_note.get(), *self._actor)
                self._bom_clear_draft(); self._refresh_bom(); messagebox.showinfo("Kaydedildi", "Reçete kaydedildi.")
            except Exception as exc:
                messagebox.showerror("Hata", str(exc))

    def _bom_delete_recipe(self) -> None:
        sel = self.bom_list_tree.selection()
        if sel and messagebox.askyesno("Onay", "Reçeteyi silmek istiyor musunuz?"):
            try:
                self.db.delete_bom_recipe(int(sel[0]), *self._actor); self._refresh_bom()
            except Exception as exc:
                messagebox.showerror("Hata", str(exc))

    def _run_production(self) -> None:
        rec = self._bom_rec_map.get(self.bom_run_var.get())
        if not rec:
            return
        try:
            q = parse_quantity(self.bom_qty_e.get(), rec["finished_unit"], "Üretim Miktarı", False)
            self.db.execute_production(rec["id"], q, self._bom_wh_map[self.bom_wh_var.get()], self.bom_note_e.get(), *self._actor)
            self._refresh_bom(); self._refresh_notifications_badge(); messagebox.showinfo("Tamamlandı", "Üretim kaydedildi; ham maddeler düşülüp mamul eklendi.")
        except Exception as exc:
            messagebox.showerror("Üretim Hatası", str(exc))

    # === 8. TEDARİKÇİLER & CARİ, 9. SİPARİŞ ÖNERİSİ, 9B. SATIN ALMA SİPARİŞLERİ, 10. STOK SAYIM ===
    def _build_suppliers_page(self, parent: ctk.CTkFrame) -> None:
        right = self._page_header(parent, "Tedarikçiler & Tedarikçi Carisi", "Tedarikçi kartları, teslim alınan siparişlerden oluşan borç bakiyesi ve tedarikçi ödemeleri")
        self._btn(right, "💸 Tedarikçiye Ödeme Yap", self._open_supplier_payment_dialog, "success", width=180).pack(side="right", padx=3)

        sbar = self._card(parent); sbar.pack(fill="x", pady=(0, 6))
        self.sup_search = ctk.CTkEntry(sbar, width=260, placeholder_text="Firma, yetkili, telefon ara..."); self.sup_search.pack(side="left", padx=8, pady=7)
        self.sup_search.bind("<KeyRelease>", lambda _e: self._refresh_suppliers())
        self.sup_debt_lbl = self._lbl(sbar, "Toplam Tedarikçi Borcumuz: 0,00 ₺", 12, True, "danger"); self.sup_debt_lbl.pack(side="right", padx=12)
        self.sup_tree = self._make_table(parent, [("co", "Firma Adı", 190), ("ct", "Yetkili", 130), ("ph", "Telefon", 120), ("em", "E-Posta", 160), ("cn", "Ürün", 58), ("bl", "Borç Bakiyesi", 130), ("nt", "Not", 170)], height=8)
        self.sup_tree.bind("<<TreeviewSelect>>", self._on_sup_select)

        bot = self._row(parent); bot.pack(fill="both", expand=True, pady=(6, 0))
        bot.grid_columnconfigure(0, weight=2); bot.grid_columnconfigure(1, weight=3); bot.grid_rowconfigure(0, weight=1)
        form = self._card(bot); form.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self._lbl(form, "Tedarikçi Kartı", 13, True).pack(anchor="w", padx=10, pady=(8, 4))
        self.sf = {}
        for k, ph in (("company", "Firma Adı *"), ("contact", "Yetkili"), ("phone", "Telefon"), ("email", "E-Posta"), ("notes", "Not")):
            e = ctk.CTkEntry(form, placeholder_text=ph, height=28); e.pack(fill="x", padx=10, pady=3); self.sf[k] = e
        bar = self._row(form); bar.pack(fill="x", padx=10, pady=(6, 8))
        self._btn(bar, "➕ Ekle", self._add_supplier, "success", width=78).pack(side="left", padx=2)
        self._btn(bar, "💾 Güncelle", self._update_supplier, "primary", width=88).pack(side="left", padx=2)
        self._btn(bar, "Temizle", self._clear_sup_form, "muted", width=70).pack(side="left", padx=2)
        if self.is_admin:
            self._btn(bar, "🗑️ Sil", self._delete_supplier, "danger", width=64).pack(side="right", padx=2)

        lcard = self._card(bot); lcard.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        self.sup_ledger_lbl = self._lbl(lcard, "Tedarikçi Cari Ekstresi (Tedarikçi seçiniz)", 12, True, "primary"); self.sup_ledger_lbl.pack(anchor="w", padx=10, pady=(6, 2))
        self.sup_ledger_tree = self._make_table(lcard, [("dt", "Tarih", 86), ("no", "Belge No", 108), ("kd", "İşlem", 160), ("db", "Borç (+)", 92), ("cr", "Ödeme (-)", 92), ("bl", "Bakiye", 96)], height=7)

    def _refresh_suppliers(self) -> None:
        sups = self.db.get_suppliers(self.sup_search.get())
        self.sup_debt_lbl.configure(text=f"Toplam Tedarikçi Borcumuz: {format_currency(sum(float(s.get('balance', 0)) for s in sups))}")
        self._fill_tree(self.sup_tree, [(str(s["id"]), (s["company_name"], s["contact_person"], s["phone"], s["email"], s["product_count"], format_currency(s.get("balance", 0)), s["notes"]), "warning" if float(s.get("balance", 0)) > 0.01 else "") for s in sups])
        if self._selected_supplier_id:
            self._load_supplier_ledger(self._selected_supplier_id)

    def _on_sup_select(self, _e=None) -> None:
        sel = self.sup_tree.selection()
        if sel:
            self._selected_supplier_id = int(sel[0]); v = self.sup_tree.item(sel[0], "values")
            for k, val in zip(("company", "contact", "phone", "email", "notes"), (v[0], v[1], v[2], v[3], v[6])):
                self._set_e(self.sf[k], val)
            self._load_supplier_ledger(self._selected_supplier_id)

    def _load_supplier_ledger(self, supplier_id: int) -> None:
        s = self.commerce.get_supplier_by_id(supplier_id)
        if s:
            self._fill_ledger(self.sup_ledger_tree, self.sup_ledger_lbl, "Tedarikçi Carisi", s["company_name"], s.get("balance", 0), self.commerce.get_supplier_ledger(supplier_id))

    def _open_supplier_payment_dialog(self) -> None:
        s = self.commerce.get_supplier_by_id(self._selected_supplier_id) if self._selected_supplier_id else None
        if not s:
            messagebox.showwarning("Seçim Yok", "Ödeme kaydetmek için listeden bir tedarikçi seçiniz."); return
        if float(s.get("balance", 0)) <= 0:
            messagebox.showinfo("Borç Yok", f"'{s['company_name']}' tedarikçisine güncel borç bakiyesi 0,00 ₺."); return
        SupplierPaymentDialog(self, s, self._refresh_suppliers)

    def _clear_sup_form(self) -> None:
        self._selected_supplier_id = None
        for e in self.sf.values():
            self._set_e(e)

    def _add_supplier(self) -> None:
        self._safe(lambda: (self.db.add_supplier(self.sf["company"].get(), self.sf["contact"].get(), self.sf["phone"].get(), self.sf["email"].get(), self.sf["notes"].get(), *self._actor), self._clear_sup_form(), self._refresh_suppliers()))

    def _update_supplier(self) -> None:
        if self._selected_supplier_id:
            self._safe(lambda: (self.db.update_supplier(self._selected_supplier_id, self.sf["company"].get(), self.sf["contact"].get(), self.sf["phone"].get(), self.sf["email"].get(), self.sf["notes"].get(), *self._actor), self._refresh_suppliers()))

    def _delete_supplier(self) -> None:
        if self._selected_supplier_id and messagebox.askyesno("Onay", "Tedarikçiyi silmek istiyor musunuz?"):
            self._safe(lambda: (self.db.delete_supplier(self._selected_supplier_id, *self._actor), self._clear_sup_form(), self._refresh_suppliers()))

    def _build_orders_page(self, parent: ctk.CTkFrame) -> None:
        right = self._page_header(parent, "Otomatik Sipariş Önerisi", "Kritik / hedef altındaki ürünler için tedarikçi bazlı sipariş önerisi ve tek tıkla satın alma siparişi")
        self.ord_wh_var = ctk.StringVar(value="Ana Depo")
        self.ord_wh_menu = ctk.CTkOptionMenu(right, width=130, values=["Ana Depo"], variable=self.ord_wh_var); self.ord_wh_menu.pack(side="left", padx=3)
        self._btn(right, "📝 Sipariş Oluştur", self._create_po_from_suggestion, "purple", width=138).pack(side="left", padx=3)
        self._btn(right, "✅ Hemen Kabul Et", self._receive_order_suggestion, "success", width=132).pack(side="left", padx=3)
        self._btn(right, "📑 PDF", lambda: self._export_file("siparis_onerisi.pdf", ".pdf", lambda p: reports.export_order_suggestions_pdf(p, self.db.get_company_name(), list(getattr(self, "_last_suggestions", {}).values()))), "danger", width=66).pack(side="left", padx=2)
        self._btn(right, "📊 Excel", self._export_orders_excel, "primary", width=72).pack(side="left", padx=2)
        self.order_summary_lbl = self._lbl(parent, "", 12, True, "warning"); self.order_summary_lbl.pack(anchor="w", pady=2)
        self.order_tree = self._make_table(parent, [("sku", "SKU", 88), ("nm", "Ürün", 200), ("sup", "Tedarikçi", 155), ("cur", "Mevcut", 85), ("cr", "Kritik", 68), ("tg", "Hedef", 68), ("sug", "Önerilen", 110), ("cs", "Tutar (KDV Dahil)", 145), ("ur", "Öncelik", 85)], height=16)

    def _refresh_orders(self) -> None:
        self._ord_wh_map = {w["name"]: w["id"] for w in self.db.get_warehouses()}
        self._set_menu(self.ord_wh_menu, self.ord_wh_var, list(self._ord_wh_map.keys()) or ["Ana Depo"])
        sugs = self.db.get_order_suggestions(); self._last_suggestions = {str(s["id"]): s for s in sugs}
        self.order_summary_lbl.configure(text=f"Öneri Kalemi: {len(sugs)} | Toplam Tahmini Maliyet (KDV Dahil): {format_currency(sum(float(s['estimated_cost_incl']) for s in sugs))}")
        self._fill_tree(self.order_tree, [(str(s["id"]), (s["sku"], s["name"], s["supplier"] or "-", format_qty_with_unit(s["quantity"], s["unit"]), format_qty(s["critical_level"], s["unit"]), format_qty(s["target_level"], s["unit"]), format_qty_with_unit(s["suggested_qty"], s["unit"]), format_currency(s["estimated_cost_incl"]), s["urgency"]), "critical" if s["urgency"] == "KRİTİK" else "warning") for s in sugs])

    def _create_po_from_suggestion(self) -> None:
        sel = self.order_tree.selection()
        if not sel:
            messagebox.showwarning("Seçim Yok", "Satın alma siparişi oluşturmak için listeden bir ürün seçiniz."); return
        try:
            _, po_no = self.commerce.create_po_from_suggestion(self._last_suggestions[sel[0]], self._ord_wh_map[self.ord_wh_var.get()], *self._actor)
            self._refresh_notifications_badge()
            if messagebox.askyesno("Sipariş Oluşturuldu", f"Bekleyen satın alma siparişi oluşturuldu: {po_no}\n\n'Satın Alma Siparişleri' sekmesine gitmek ister misiniz?"):
                self.show_page("purchase_orders")
        except Exception as exc:
            messagebox.showerror("Sipariş Hatası", str(exc))

    def _receive_order_suggestion(self) -> None:
        sel = self.order_tree.selection()
        if not sel:
            return
        s = self._last_suggestions[sel[0]]
        if messagebox.askyesno("Kabul", f"'{s['name']}' için {format_qty_with_unit(s['suggested_qty'], s['unit'])} Satın Alma girişi yapılsın mı?"):
            self.db.record_stock_movement(s["id"], MOV_PURCHASE, s["suggested_qty"], f"Sipariş kabul ({s['supplier']})", *self._actor)
            self._refresh_orders(); self._refresh_notifications_badge()

    def _build_purchase_orders_page(self, parent: ctk.CTkFrame) -> None:
        right = self._page_header(parent, "Satın Alma Siparişleri", "Tedarikçi sipariş takibi — Teslim Alındı işaretlenince ürünler stoğa, tutar Tedarikçi Carisine borç yazılır")
        self._btn(right, "✅ Teslim Alındı İşaretle", self._po_mark_received, "success", width=172).pack(side="left", padx=3)
        self._btn(right, "❌ Siparişi İptal Et", self._po_cancel, "danger", width=136).pack(side="left", padx=3)

        fbar = self._card(parent); fbar.pack(fill="x", pady=(0, 6))
        self.po_status_var = ctk.StringVar(value="Tümü")
        ctk.CTkOptionMenu(fbar, width=135, values=["Tümü"] + list(PO_STATUSES), variable=self.po_status_var, command=lambda _v: self._refresh_purchase_orders()).pack(side="left", padx=8, pady=7)
        self.po_search = ctk.CTkEntry(fbar, width=230, placeholder_text="Sipariş no, tedarikçi, depo, not ara..."); self.po_search.pack(side="left", padx=4)
        self.po_search.bind("<KeyRelease>", lambda _e: self._refresh_purchase_orders())
        self.po_summary_lbl = self._lbl(fbar, "", 11.5, True, "warning"); self.po_summary_lbl.pack(side="right", padx=12)
        self.po_tree = self._make_table(parent, [("no", "Sipariş No", 120), ("dt", "Tarih", 92), ("sup", "Tedarikçi", 185), ("wh", "Hedef Depo", 125), ("cnt", "Kalem", 58), ("tot", "Tutar (KDV Dahil)", 130), ("st", "Durum", 110), ("nt", "Açıklama", 200)], height=8)
        self.po_tree.bind("<<TreeviewSelect>>", self._on_po_select)

        bot = self._row(parent); bot.pack(fill="both", expand=True, pady=(6, 0))
        bot.grid_columnconfigure(0, weight=3); bot.grid_columnconfigure(1, weight=2); bot.grid_rowconfigure(0, weight=1)
        dcard = self._card(bot); dcard.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self.po_detail_lbl = self._lbl(dcard, "Sipariş Kalemleri (Listeden sipariş seçiniz)", 12, True, "primary"); self.po_detail_lbl.pack(anchor="w", padx=10, pady=(6, 2))
        self.po_items_tree = self._make_table(dcard, [("sku", "SKU", 86), ("nm", "Ürün Adı", 190), ("q", "Miktar", 84), ("uc", "Birim Maliyet", 98), ("vr", "KDV %", 55), ("lt", "Satır Toplamı", 110)], height=6)

        ncard = self._card(bot); ncard.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        self._lbl(ncard, "➕ Yeni Satın Alma Siparişi Oluştur", 12.5, True).pack(anchor="w", padx=10, pady=(8, 4))
        r1 = self._row(ncard); r1.pack(fill="x", padx=10, pady=2)
        self.po_new_sup_var, self.po_new_wh_var, self.po_new_prod_var = ctk.StringVar(value="-"), ctk.StringVar(value="Ana Depo"), ctk.StringVar(value="-")
        self.po_new_sup_menu = ctk.CTkOptionMenu(r1, values=["-"], variable=self.po_new_sup_var, height=27); self.po_new_sup_menu.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.po_new_wh_menu = ctk.CTkOptionMenu(r1, width=125, values=["Ana Depo"], variable=self.po_new_wh_var, height=27); self.po_new_wh_menu.pack(side="left")
        r2 = self._row(ncard); r2.pack(fill="x", padx=10, pady=2)
        self.po_new_prod_menu = ctk.CTkOptionMenu(r2, values=["-"], variable=self.po_new_prod_var, height=27); self.po_new_prod_menu.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.po_new_qty = ctk.CTkEntry(r2, width=64, height=27); self.po_new_qty.insert(0, "10"); self.po_new_qty.pack(side="left", padx=(0, 4))
        self._btn(r2, "+ Ekle", self._po_add_draft_item, "teal", width=66, height=27).pack(side="left")
        self.po_new_note = ctk.CTkEntry(ncard, placeholder_text="Sipariş notu (isteğe bağlı)", height=27); self.po_new_note.pack(fill="x", padx=10, pady=3)
        self.po_draft_lbl = self._lbl(ncard, "Taslak Kalemler: (Boş)", 11, False, "text_muted", anchor="w", justify="left", wraplength=350); self.po_draft_lbl.pack(fill="x", padx=10, pady=3)
        r3 = self._row(ncard); r3.pack(fill="x", padx=10, pady=(4, 8))
        self._btn(r3, "💾 Bekleyen Sipariş Kaydet", self._po_save_manual, "primary").pack(side="left", fill="x", expand=True, padx=(0, 4))
        self._btn(r3, "Temizle", self._po_clear_draft, "muted", width=74).pack(side="left")

    def _refresh_purchase_orders(self) -> None:
        orders = self.commerce.get_purchase_orders(self.po_status_var.get(), self.po_search.get())
        pend = [o for o in orders if o["status"] == "Bekliyor"]
        self.po_summary_lbl.configure(text=f"Bekleyen Sipariş: {len(pend)} ({format_currency(sum(float(o['total_amount']) for o in pend))}) | Toplam: {len(orders)}")
        self._fill_tree(self.po_tree, [(str(o["id"]), (o["order_no"], format_date_tr(o["order_date"]), o["supplier_name"], o["warehouse_name"], o["item_count"], format_currency(o["total_amount"]), o["status"], o["notes"]), "warning" if o["status"] == "Bekliyor" else ("critical" if o["status"] == "İptal" else "")) for o in orders])
        self._po_sup_map = {s["company_name"]: s["id"] for s in self.db.get_suppliers()}
        self._set_menu(self.po_new_sup_menu, self.po_new_sup_var, list(self._po_sup_map.keys()) or ["-"])
        self._po_wh_map = {w["name"]: w["id"] for w in self.db.get_warehouses()}
        self._set_menu(self.po_new_wh_menu, self.po_new_wh_var, list(self._po_wh_map.keys()) or ["Ana Depo"])
        self._po_prod_map = {f"{p['sku']} — {p['name']}": p for p in self.db.get_products()}
        self._set_menu(self.po_new_prod_menu, self.po_new_prod_var, list(self._po_prod_map.keys()) or ["-"])
        if self._selected_po_id:
            try:
                self._load_po_detail(self._selected_po_id)
            except Exception:
                self._selected_po_id = None

    def _on_po_select(self, _e=None) -> None:
        sel = self.po_tree.selection()
        if sel:
            self._selected_po_id = int(sel[0]); self._load_po_detail(self._selected_po_id)

    def _load_po_detail(self, order_id: int) -> None:
        o, items = self.commerce.get_purchase_order_detail(order_id)
        rec = f" | Teslim: {o['received_at']}" if o.get("received_at") else ""
        self.po_detail_lbl.configure(text=f"{o['order_no']} — {o['supplier_name']} [{o['status']}] | Toplam: {format_currency(o['total_amount'])}{rec}")
        self._fill_tree(self.po_items_tree, [(str(i["id"]), (i["sku"], i["product_name"], format_qty_with_unit(i["quantity"], i["unit"]), format_currency(i["unit_cost_excl_vat"]), f"%{int(i['vat_rate'])}", format_currency(i["line_total"])), "") for i in items])

    def _po_add_draft_item(self) -> None:
        p = self._po_prod_map.get(self.po_new_prod_var.get())
        if p:
            try:
                q = parse_quantity(self.po_new_qty.get(), p["unit"], "Sipariş Miktarı", False)
                self._po_draft_items.append({"product_id": p["id"], "name": p["name"], "unit": p["unit"], "quantity": q})
                self.po_draft_lbl.configure(text="Taslak: " + ", ".join(f"{x['name']} ({format_qty_with_unit(x['quantity'], x['unit'])})" for x in self._po_draft_items))
            except Exception as exc:
                messagebox.showerror("Hata", str(exc))

    def _po_clear_draft(self) -> None:
        self._po_draft_items.clear(); self.po_draft_lbl.configure(text="Taslak Kalemler: (Boş)")

    def _po_save_manual(self) -> None:
        try:
            sup_nm = self.po_new_sup_var.get()
            _, po_no = self.commerce.create_purchase_order(self._po_sup_map.get(sup_nm), sup_nm, self._po_wh_map[self.po_new_wh_var.get()], self._po_draft_items, self.po_new_note.get(), *self._actor)
            self._po_clear_draft(); self._set_e(self.po_new_note); self._refresh_purchase_orders()
            messagebox.showinfo("Kaydedildi", f"Bekleyen satın alma siparişi oluşturuldu: {po_no}")
        except Exception as exc:
            messagebox.showerror("Sipariş Hatası", str(exc))

    def _po_mark_received(self) -> None:
        if not self._selected_po_id:
            messagebox.showwarning("Seçim Yok", "Teslim almak için 'Bekliyor' durumunda bir sipariş seçiniz."); return
        if messagebox.askyesno("Teslim Alma Onayı", "Seçili sipariş 'Teslim Alındı' olarak işaretlensin mi?\n\n• Ürünler hedef depo stoğuna otomatik eklenecek.\n• Sipariş tutarı Tedarikçi Carisine borç olarak işlenecek."):
            try:
                self.commerce.mark_purchase_order_received(self._selected_po_id, *self._actor)
                self._refresh_purchase_orders(); self._refresh_notifications_badge()
                messagebox.showinfo("Teslim Alındı", "Ürünler depo stoğuna eklendi ve sipariş tutarı Tedarikçi Carisine işlendi.")
            except Exception as exc:
                messagebox.showerror("Hata", str(exc))

    def _po_cancel(self) -> None:
        if not self._selected_po_id:
            messagebox.showwarning("Seçim Yok", "İptal etmek için bir sipariş seçiniz."); return
        if messagebox.askyesno("İptal Onayı", "Seçili bekleyen siparişi iptal etmek istiyor musunuz?"):
            try:
                self.commerce.cancel_purchase_order(self._selected_po_id, *self._actor); self._refresh_purchase_orders()
            except Exception as exc:
                messagebox.showerror("Hata", str(exc))

    def _export_orders_excel(self) -> None:
        sugs = list(getattr(self, "_last_suggestions", {}).values())
        self._export_tabular("siparis_onerisi", "Sipariş Önerisi", ["SKU", "Ürün", "Tedarikçi", "Mevcut", "Kritik", "Hedef", "Önerilen", "Birim", "Maliyet (KDV Dahil)", "Öncelik"],
                             [[s["sku"], s["name"], s["supplier"], s["quantity"], s["critical_level"], s["target_level"], s["suggested_qty"], s["unit"], s["estimated_cost_incl"], s["urgency"]] for s in sugs], "xlsx")

    def _build_count_page(self, parent: ctk.CTkFrame) -> None:
        self._page_header(parent, "Fiziksel Stok Sayım", "Depodaki gerçek sayımı sistemle karşılaştırıp tek tıkla Sayım Düzeltme işleyin")
        bar = self._card(parent); bar.pack(fill="x", pady=(0, 6))
        self.cnt_wh_var = ctk.StringVar(value="Ana Depo")
        self.cnt_wh_menu = ctk.CTkOptionMenu(bar, values=["Ana Depo"], variable=self.cnt_wh_var, command=lambda _v: self._refresh_count()); self.cnt_wh_menu.pack(side="left", padx=8, pady=7)
        self.cnt_val_e = ctk.CTkEntry(bar, width=115, placeholder_text="Sayılan Miktar"); self.cnt_val_e.pack(side="left", padx=4)
        self._btn(bar, "Seçiliye Yaz", self._set_count_value, "primary", width=105).pack(side="left", padx=4)
        self.cnt_note_e = ctk.CTkEntry(bar, placeholder_text="Sayım notu"); self.cnt_note_e.pack(side="left", fill="x", expand=True, padx=6)
        self._btn(bar, "✅ Farkları İşle", self._apply_stock_counts, "success", width=130).pack(side="right", padx=8)
        self.cnt_tree = self._make_table(parent, [("sku", "SKU", 95), ("nm", "Ürün", 230), ("sh", "Raf", 80), ("sy", "Sistem Stoğu", 120), ("rl", "Gerçek Sayım", 120), ("df", "Fark", 105), ("st", "Durum", 110)], height=16)

    def _refresh_count(self) -> None:
        self._cnt_wh_map = {w["name"]: w["id"] for w in self.db.get_warehouses()}
        self._set_menu(self.cnt_wh_menu, self.cnt_wh_var, list(self._cnt_wh_map.keys()) or ["Ana Depo"])
        prods = self.db.get_products(warehouse_id=self._cnt_wh_map[self.cnt_wh_var.get()]); self._cnt_prods = {p["id"]: p for p in prods}
        rows = []
        for p in prods:
            sq, rq = float(p.get("warehouse_qty", 0)), self._count_entries.get(p["id"], float(p.get("warehouse_qty", 0)))
            df = round(rq - sq, 3)
            rows.append((str(p["id"]), (p["sku"], p["name"], p.get("shelf_location", "-"), format_qty_with_unit(sq, p["unit"]), format_qty_with_unit(rq, p["unit"]), f"{df:+.2f}", "Fark Var" if abs(df) > 1e-6 else "Eşit"), "warning" if abs(df) > 1e-6 else ""))
        self._fill_tree(self.cnt_tree, rows)

    def _set_count_value(self) -> None:
        sel = self.cnt_tree.selection()
        if sel:
            try:
                pid = int(sel[0])
                self._count_entries[pid] = parse_quantity(self.cnt_val_e.get(), self._cnt_prods[pid]["unit"], "Sayım", True)
                self._set_e(self.cnt_val_e); self._refresh_count()
            except Exception as exc:
                messagebox.showerror("Hata", str(exc))

    def _apply_stock_counts(self) -> None:
        if not self._count_entries:
            messagebox.showinfo("Bilgi", "Fark girilen ürün yok."); return
        try:
            n = self.db.apply_stock_count_adjustments(list(self._count_entries.items()), self._cnt_wh_map[self.cnt_wh_var.get()], self.cnt_note_e.get(), *self._actor)
            self._count_entries.clear(); self._refresh_count(); self._refresh_notifications_badge(); messagebox.showinfo("Tamamlandı", f"{n} ürün için sayım düzeltmesi işlendi.")
        except Exception as exc:
            messagebox.showerror("Hata", str(exc))

    # === 11. PAZARYERİ EŞİTLEME & 12. GELİŞMİŞ RAPORLAR ===
    def _build_marketplace_page(self, parent: ctk.CTkFrame) -> None:
        self._page_header(parent, "Pazaryeri Stok Eşitleme (Trendyol / Hepsiburada)", "Pazaryeri uyumlu CSV/JSON dışa aktarın veya sipariş/stok eşitleme simülasyonu çalıştırın")
        bar = self._card(parent); bar.pack(fill="x", pady=(0, 6))
        self.mp_plat_var, self.mp_wh_var = ctk.StringVar(value=MARKETPLACE_PLATFORMS[0]), ctk.StringVar(value="Ana Depo")
        ctk.CTkOptionMenu(bar, width=135, values=list(MARKETPLACE_PLATFORMS), variable=self.mp_plat_var, command=lambda _v: self._refresh_marketplace()).pack(side="left", padx=8, pady=7)
        self.mp_wh_menu = ctk.CTkOptionMenu(bar, width=125, values=["Ana Depo"], variable=self.mp_wh_var); self.mp_wh_menu.pack(side="left", padx=4)
        self.mp_upd_price = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(bar, text="Fiyatı Eşitle", variable=self.mp_upd_price).pack(side="left", padx=6)
        self._btn(bar, "📄 CSV", lambda: self._export_file(f"{self.mp_plat_var.get().lower()}_akis.csv", ".csv", lambda p: reports.export_marketplace_csv(p, self.mp_plat_var.get(), self._last_mp_feed)), "teal", width=66).pack(side="left", padx=2)
        self._btn(bar, "{ } JSON", lambda: self._export_file(f"{self.mp_plat_var.get().lower()}_akis.json", ".json", lambda p: reports.export_marketplace_json(p, self.mp_plat_var.get(), self._last_mp_feed)), "primary", width=72).pack(side="left", padx=2)
        self._btn(bar, "📥 İçe Aktar", self._mp_import_sync, "purple", width=98).pack(side="left", padx=2)
        self._btn(bar, "🔌 API Test", self._mp_test_api, "muted", width=86).pack(side="right", padx=2)
        self._btn(bar, "🚀 Canlı API", self._mp_push_live_api, "success", width=96).pack(side="right", padx=2)
        self._btn(bar, "⚡ Simülasyon", self._mp_run_simulation, "warning", width=102).pack(side="right", padx=4)
        self.mp_tree = self._make_table(parent, [("sku", "SKU", 110), ("bc", "Barkod", 120), ("tt", "Ürün Adı", 220), ("br", "Marka", 100), ("vr", "Varyant", 130), ("st", "Stok", 75), ("pr", "Satış (Dahil)", 115), ("du", "Durum", 105)], height=11)
        self.mp_log = ctk.CTkTextbox(parent, height=120, fg_color=COLORS["surface"], border_width=1, border_color=COLORS["border"], font=ui_font(11)); self.mp_log.pack(fill="x", pady=(6, 0))

    def _refresh_marketplace(self) -> None:
        self._mp_wh_map = {w["name"]: w["id"] for w in self.db.get_warehouses()}
        self._set_menu(self.mp_wh_menu, self.mp_wh_var, list(self._mp_wh_map.keys()) or ["Ana Depo"])
        self._last_mp_feed = self.db.get_marketplace_feed(self.mp_plat_var.get())
        self._fill_tree(self.mp_tree, [(r["sku"], (r["sku"], r["barcode"], r["title"], r["brand"], r["variant"], format_qty(r["stock"]), format_currency(r["price_incl_vat"]), r["status"]), "critical" if r["stock"] <= 0 else "") for r in self._last_mp_feed])

    def _mp_import_sync(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("Pazaryeri", "*.csv *.json")])
        if path:
            try:
                res = self.db.apply_marketplace_sync(self.mp_plat_var.get(), reports.parse_marketplace_file(path), self._mp_wh_map[self.mp_wh_var.get()], self.mp_upd_price.get(), *self._actor)
                self._log_mp_result(f"Dosya ({os.path.basename(path)})", res); self._refresh_marketplace()
            except Exception as exc:
                messagebox.showerror("Hata", str(exc))

    def _mp_run_simulation(self) -> None:
        feed = [r for r in self._last_mp_feed if r["stock"] >= 2][:2]
        if not feed:
            messagebox.showwarning("Stok Yok", "Simülasyon için en az 2 adet stoğu bulunan ürün gerekir."); return
        sim = [{"sku": r["sku"], "barcode": r["barcode"], "stock": r["stock"] - 1, "price_incl_vat": r["price_incl_vat"]} for r in feed]
        res = self.db.apply_marketplace_sync(self.mp_plat_var.get(), sim, self._mp_wh_map[self.mp_wh_var.get()], False, *self._actor)
        self._log_mp_result(f"{self.mp_plat_var.get()} Sipariş Simülasyonu", res); self._refresh_marketplace()

    def _log_mp_result(self, title: str, res: Dict[str, Any]) -> None:
        line = f"[{datetime.now().strftime('%H:%M:%S')}] {title} -> Eşleşen:{res['matched']} | Stok:{res['updated_stock']} | Fiyat:{res['updated_price']} | Atlanan:{res['skipped']}\n"
        self.mp_log.insert("1.0", line + (f"  Detay: {', '.join(res['details'])}\n" if res["details"] else ""))

    def _mp_test_api(self) -> None:
        plat = self.mp_plat_var.get()
        def _w() -> None:
            try:
                ok, msg = self.integrations.test_marketplace_connection(plat)
                self.after(0, lambda: (messagebox.showinfo if ok else messagebox.showwarning)(f"{plat} API Testi", msg))
            except Exception as exc:
                self.after(0, lambda e=str(exc): messagebox.showerror(f"{plat} API Hatası", e))
        threading.Thread(target=_w, daemon=True).start()

    def _mp_push_live_api(self) -> None:
        plat = self.mp_plat_var.get()
        feed = list(getattr(self, "_last_mp_feed", []))
        if not feed:
            messagebox.showwarning("Veri Yok", "Gönderilecek ürün listesi boş."); return
        try:
            res = self.integrations.push_marketplace_inventory(plat, feed, *self._actor)
            self.mp_log.insert("1.0", f"[{datetime.now().strftime('%H:%M:%S')}] {res['message']}\n")
            (messagebox.showinfo if res["ok"] else messagebox.showwarning)(f"{plat} API Gönderim", res["message"])
        except Exception as exc:
            messagebox.showerror(f"{plat} API Hatası", str(exc))

    def _build_analytics_page(self, parent: ctk.CTkFrame) -> None:
        self._page_header(parent, "Gelişmiş Analitik & Kârlılık", "Hareketsiz ölü stok raporu, ürün bazlı stok devir hızı ve KDV dahil/hariç kârlılık")
        tabs = ctk.CTkTabview(parent, fg_color=COLORS["bg"]); tabs.pack(fill="both", expand=True)
        t_dead, t_turn = tabs.add("Ölü / Hareketsiz Stok"), tabs.add("Devir Hızı & KDV Kârlılık")

        dbar = self._card(t_dead); dbar.pack(fill="x", pady=(0, 6))
        self._lbl(dbar, "Hareketsizlik (Gün):", 12, True).pack(side="left", padx=(10, 4), pady=7)
        self.dead_days_e = ctk.CTkEntry(dbar, width=70); self.dead_days_e.insert(0, "30"); self.dead_days_e.pack(side="left", padx=4)
        for d in (15, 30, 60, 90):
            self._btn(dbar, f"{d}g", lambda v=d: (self._set_e(self.dead_days_e, v), self._refresh_analytics()), "muted", width=44).pack(side="left", padx=2)
        self._btn(dbar, "🔍 Analiz", self._refresh_analytics, "primary", width=95).pack(side="left", padx=6)
        self._btn(dbar, "PDF", lambda: self._export_dead("pdf"), "danger", width=62).pack(side="right", padx=3)
        self._btn(dbar, "Excel", lambda: self._export_dead("xlsx"), "success", width=68).pack(side="right", padx=3)
        self.dead_summary_lbl = self._lbl(t_dead, "", 12, True, "warning"); self.dead_summary_lbl.pack(anchor="w", pady=2)
        self.dead_tree = self._make_table(t_dead, [("sku", "SKU", 95), ("nm", "Ürün", 220), ("ct", "Kategori", 110), ("q", "Stok", 105), ("ls", "Son Hareket", 105), ("dy", "Hareketsiz Gün", 105), ("cs", "Bağlı Maliyet", 135), ("sl", "Satış Değeri (Dahil)", 140)], height=13)

        tbar = self._card(t_turn); tbar.pack(fill="x", pady=(0, 6))
        self.turn_summary_lbl = self._lbl(tbar, "", 12, True, "success"); self.turn_summary_lbl.pack(side="left", padx=12, pady=7)
        self._btn(tbar, "PDF", lambda: self._export_turn("pdf"), "danger", width=62).pack(side="right", padx=3)
        self._btn(tbar, "Excel", lambda: self._export_turn("xlsx"), "success", width=68).pack(side="right", padx=3)
        self.turn_tree = self._make_table(t_turn, [("sku", "SKU", 84), ("nm", "Ürün", 175), ("sl", "Net Satış", 82), ("cu", "Mevcut", 78), ("tr", "Devir", 72), ("vt", "KDV", 48), ("re", "Ciro (Hariç)", 98), ("ri", "Ciro (Dahil)", 98), ("ne", "Net Kâr (Hariç)", 106), ("ni", "Net Kâr (Dahil)", 106), ("mg", "Marj", 65)], height=14)

    def _refresh_analytics(self) -> None:
        try:
            days = parse_integer(self.dead_days_e.get() or "30", "Gün", False)
        except ValueError as exc:
            messagebox.showwarning("Hata", str(exc)); return
        dead = self.db.get_dead_stock_report(days); self._last_dead = (days, dead)
        self.dead_summary_lbl.configure(text=f"{days}+ gün hareketsiz ürün: {len(dead)} | Bağlı Sermaye: {format_currency(sum(x['tied_cost_value'] for x in dead))}")
        self._fill_tree(self.dead_tree, [(str(x["id"]), (x["sku"], x["name"], x["category"], format_qty_with_unit(x["quantity"], x["unit"]), format_date_tr(x["last_activity_date"]), f"{x['days_idle']} gün", format_currency(x["tied_cost_value"]), format_currency(x["tied_sale_incl"])), "warning") for x in dead])
        turn = self.db.get_turnover_and_profitability_report(); self._last_turn = turn
        self.turn_summary_lbl.configure(text=f"Toplam Net Kâr — KDV Hariç: {format_currency(sum(x['net_profit_excl'] for x in turn))} | KDV Dahil: {format_currency(sum(x['net_profit_incl'] for x in turn))}")
        self._fill_tree(self.turn_tree, [(x["sku"], (x["sku"], x["name"], format_qty_with_unit(x["sold_qty"], x["unit"]), format_qty_with_unit(x["current_qty"], x["unit"]), f"{x['turnover_rate']:.2f}x", f"%{int(x['vat_rate'])}", format_currency(x["revenue_excl"]), format_currency(x["revenue_incl"]), format_currency(x["net_profit_excl"]), format_currency(x["net_profit_incl"]), f"%{x['margin_pct']:.1f}"), "critical" if x["net_profit_excl"] < 0 else "") for x in turn])

    def _export_dead(self, fmt: str) -> None:
        days, dead = getattr(self, "_last_dead", (30, []))
        self._export_tabular("olu_stok_raporu", f"Ölü Stok Raporu ({days}+ Gün)", ["SKU", "Ürün", "Kategori", "Stok", "Son Hareket", "Hareketsiz Gün", "Bağlı Maliyet", "Satış Değeri (Dahil)"],
                             [[x["sku"], x["name"], x["category"], format_qty_with_unit(x["quantity"], x["unit"]), format_date_tr(x["last_activity_date"]), x["days_idle"], x["tied_cost_value"], x["tied_sale_incl"]] for x in dead], fmt)

    def _export_turn(self, fmt: str) -> None:
        turn = getattr(self, "_last_turn", [])
        self._export_tabular("devir_hizi_karlilik", "Devir Hızı & KDV Kârlılık", ["SKU", "Ürün", "Net Satış", "Mevcut", "Devir", "KDV %", "Ciro Hariç", "Ciro Dahil", "Net Kâr Hariç", "Net Kâr Dahil", "Marj %"],
                             [[x["sku"], x["name"], x["sold_qty"], x["current_qty"], x["turnover_rate"], x["vat_rate"], x["revenue_excl"], x["revenue_incl"], x["net_profit_excl"], x["net_profit_incl"], x["margin_pct"]] for x in turn], fmt)

    # === 13. STOK TÜKENME VE TALEP TAHMİNİ (YEREL AI) ===
    def _build_forecast_page(self, parent: ctk.CTkFrame) -> None:
        right = self._page_header(parent, "Stok Tükenme & Talep Tahmini (Yerel AI)", f"Son 30 ve 90 günlük satış hızına göre tükenme günü ve sipariş tahmini | Motor: {self.ai.engine_label}")
        self._btn(right, "✅ Seçili Öneriyi Satın Al", self._order_from_forecast, "success", width=165).pack(side="left", padx=3)
        self._btn(right, "PDF", lambda: self._export_forecast("pdf"), "danger", width=62).pack(side="left", padx=3)
        self._btn(right, "Excel", lambda: self._export_forecast("xlsx"), "primary", width=68).pack(side="left", padx=3)
        self._btn(right, "CSV", lambda: self._export_forecast("csv"), "teal", width=62).pack(side="left", padx=3)

        cbar = self._card(parent); cbar.pack(fill="x", pady=(0, 6))
        self._lbl(cbar, "ML Modeli:", 12, True).pack(side="left", padx=(10, 4), pady=7)
        self.fc_mode_var, self.fc_cover_var = ctk.StringVar(value="Hibrit (30+90g ML)"), ctk.StringVar(value="30 Gün")
        ctk.CTkOptionMenu(cbar, width=195, values=["Hibrit (30+90g ML)", "Ridge ML + Mevsimsellik", "Holt Çift Üstel Trend", "Son 30 Gün", "Son 90 Gün"], variable=self.fc_mode_var, command=lambda _v: self._refresh_forecast()).pack(side="left", padx=4)
        self._lbl(cbar, "Hedef Kapsama:", 12, True).pack(side="left", padx=(10, 4))
        ctk.CTkOptionMenu(cbar, width=105, values=["15 Gün", "30 Gün", "45 Gün", "60 Gün"], variable=self.fc_cover_var, command=lambda _v: self._refresh_forecast()).pack(side="left", padx=4)
        self._lbl(cbar, "Emniyet (Gün):", 12, True).pack(side="left", padx=(10, 4))
        self.fc_safety_e = ctk.CTkEntry(cbar, width=55); self.fc_safety_e.insert(0, "7"); self.fc_safety_e.pack(side="left", padx=4)
        self._btn(cbar, "🔄 Hesapla", self._refresh_forecast, "purple", width=100).pack(side="right", padx=8)

        self._fc_kpis = self._kpi_row(parent, [("urgent", "Acil Risk (≤7g / Tükendi)", "danger"), ("soon", "30 Gün İçinde Tükenecek", "warning"),
                                               ("ord_cnt", "Sipariş Önerilen Ürün", "primary"), ("budget", "Tahmini Sipariş Bütçesi (KDV Dahil)", "success")])
        self.fc_tree = self._make_table(parent, [("sku", "SKU", 80), ("nm", "Ürün Adı", 170), ("abc", "ABC-XYZ", 66), ("cur", "Mevcut", 82), ("s30", "30g/90g", 82), ("spd", "ML Hız", 80), ("mdl", "Model & Doğruluk", 150), ("rop", "Emniyet/ROP", 92), ("days", "Tükenme", 84), ("ord", "Sipariş", 90), ("cost", "Tutar", 98), ("rsk", "Risk", 98)], height=14)
        self.fc_tree.bind("<Double-1>", self._show_forecast_detail)

    def _refresh_forecast(self) -> None:
        try:
            safety = parse_integer(self.fc_safety_e.get() or "7", "Emniyet Günü", True)
        except ValueError as exc:
            messagebox.showwarning("Hata", str(exc)); return
        rows = self.ai.forecast_stock_depletion(self.fc_mode_var.get(), int(self.fc_cover_var.get().split()[0]), safety)
        self._last_forecast = {str(r["product_id"]): r for r in rows}
        self._fc_kpis["urgent"].configure(text=str(sum(1 for r in rows if r["risk"] in ("TÜKENDİ", "ACİL (≤7 Gün)"))))
        self._fc_kpis["soon"].configure(text=str(sum(1 for r in rows if r["days_until_stockout"] is not None and r["days_until_stockout"] <= 30)))
        self._fc_kpis["ord_cnt"].configure(text=str(sum(1 for r in rows if r["recommended_order_qty"] > 0)))
        self._fc_kpis["budget"].configure(text=format_currency(sum(r["estimated_cost_incl"] for r in rows)))
        self._fill_tree(self.fc_tree, [
            (str(r["product_id"]), (
                r["sku"], r["name"], r.get("abc_xyz", "-"), format_qty_with_unit(r["current_qty"], r["unit"]),
                f"{format_qty(r['sold_30d'], r['unit'])} / {format_qty(r['sold_90d'], r['unit'])}",
                f"{r['predicted_daily_demand']:.2f}/g ({r['trend_label'].split()[0]})",
                f"{r.get('model_used', '-')} (%{r.get('accuracy_pct', 0):.0f})",
                f"{r.get('safety_stock_qty', 0):.1f} / {r.get('reorder_point', 0):.1f}",
                "TÜKENDİ" if r["days_until_stockout"] == 0 else (f"{r['days_until_stockout']:.1f} gün" if r["days_until_stockout"] is not None else "Durağan"),
                format_qty_with_unit(r["recommended_order_qty"], r["unit"]), format_currency(r["estimated_cost_incl"]), r["risk"],
            ),
             "critical" if r["risk"] in ("TÜKENDİ", "ACİL (≤7 Gün)", "KRİTİK") else ("warning" if r["risk"] in ("YAKIN (≤15 Gün)", "PLANLA (≤30 Gün)") else ""))
            for r in rows
        ])

    def _show_forecast_detail(self, _e=None) -> None:
        sel = self.fc_tree.selection()
        if not sel or sel[0] not in getattr(self, "_last_forecast", {}):
            return
        r = self._last_forecast[sel[0]]
        wk_h = ", ".join(f"{v:.0f}" for v in r.get("weekly_history", []))
        wk_f = ", ".join(f"{v:.1f}" for v in r.get("weekly_forecast", []))
        messagebox.showinfo(
            f"🤖 ML Talep Detayı — {r['name']}",
            f"{r.get('ai_explanation', '')}\n\n"
            f"Son 8 Hafta Gerçek Satış: [{wk_h}]\n"
            f"Gelecek 4 Hafta ML Tahmini: [{wk_f}]\n"
            f"Önerilen Sipariş: {format_qty_with_unit(r['recommended_order_qty'], r['unit'])} ({format_currency(r['estimated_cost_incl'])})",
        )

    def _order_from_forecast(self) -> None:
        sel = self.fc_tree.selection()
        if not sel:
            messagebox.showwarning("Seçim Yok", "Satın alma girişi yapmak için tablodan bir ürün seçiniz."); return
        r = self._last_forecast[sel[0]]
        if r["recommended_order_qty"] <= 0:
            messagebox.showinfo("Bilgi", "Bu ürün için şu an ek sipariş önerisi bulunmuyor."); return
        if messagebox.askyesno("Sipariş Kabulü", f"'{r['name']}' için AI önerisi olan {format_qty_with_unit(r['recommended_order_qty'], r['unit'])} Satın Alma olarak işlensin mi?"):
            self.db.record_stock_movement(r["product_id"], MOV_PURCHASE, r["recommended_order_qty"], f"AI Talep Tahmini Siparişi ({r['risk']})", *self._actor)
            self._refresh_forecast(); self._refresh_notifications_badge()

    def _export_forecast(self, fmt: str) -> None:
        data = list(getattr(self, "_last_forecast", {}).values())
        self._export_tabular("ai_talep_tahmini", "Stok Tükenme & AI Talep Tahmini", ["SKU", "Ürün", "Mevcut", "30g Satış", "90g Satış", "Günlük Hız", "Trend", "Tükenme (Gün)", "Önerilen Sipariş", "Tahmini Tutar (KDV Dahil)", "Risk"],
                             [[r["sku"], r["name"], format_qty_with_unit(r["current_qty"], r["unit"]), r["sold_30d"], r["sold_90d"], r["predicted_daily_demand"], r["trend_label"], r["days_until_stockout"] if r["days_until_stockout"] is not None else "-", r["recommended_order_qty"], r["estimated_cost_incl"], r["risk"]] for r in data], fmt)

    # === 14. ADMİN PANELİ (YÖNETİCİ ÖZEL) ===
    def _build_admin_page(self, parent: ctk.CTkFrame) -> None:
        self._page_header(parent, "Admin Paneli", "Kullanıcı yetki yönetimi, AI anomali uyarıları, denetim kayıtları, ayarlar ve sunum demo verisi")
        self.admin_tabs = ctk.CTkTabview(parent, fg_color=COLORS["bg"]); self.admin_tabs.pack(fill="both", expand=True)
        t_usr, t_ano, t_aud, t_set_tab, t_pro = (
            self.admin_tabs.add("Kullanıcı Yönetimi"),
            self.admin_tabs.add("🚨 Anomali Uyarıları"),
            self.admin_tabs.add("Denetim Kayıtları"),
            self.admin_tabs.add("Ayarlar & Yedekleme"),
            self.admin_tabs.add("⚙️ Donanım, Ağ & API"),
        )
        t_set = ctk.CTkScrollableFrame(t_set_tab, fg_color="transparent")
        t_set.pack(fill="both", expand=True)
        build_pro_admin_tab(self, t_pro)

        anbar = self._card(t_ano, border_color=COLORS["danger"]); anbar.pack(fill="x", pady=(0, 6))
        self._lbl(anbar, "Mesai Başlangıç (Saat):", 11, True).pack(side="left", padx=(8, 4), pady=7)
        self.ano_start_e = ctk.CTkEntry(anbar, width=48); self.ano_start_e.insert(0, self.db.get_setting("work_start_hour", "8")); self.ano_start_e.pack(side="left", padx=2)
        self._lbl(anbar, "Bitiş:", 11, True).pack(side="left", padx=(8, 4))
        self.ano_end_e = ctk.CTkEntry(anbar, width=48); self.ano_end_e.insert(0, self.db.get_setting("work_end_hour", "20")); self.ano_end_e.pack(side="left", padx=2)
        self._lbl(anbar, "Fire Eşiği (%):", 11, True).pack(side="left", padx=(8, 4))
        self.ano_waste_e = ctk.CTkEntry(anbar, width=52); self.ano_waste_e.insert(0, "12"); self.ano_waste_e.pack(side="left", padx=2)
        self._btn(anbar, "🔍 Anomalileri Tara", self._refresh_anomalies, "danger", width=135).pack(side="left", padx=8)
        self._btn(anbar, "PDF", lambda: self._export_anomalies("pdf"), "danger", width=60).pack(side="right", padx=3)
        self._btn(anbar, "Excel", lambda: self._export_anomalies("xlsx"), "success", width=65).pack(side="right", padx=3)
        self.ano_summary_lbl = self._lbl(t_ano, "", 12, True, "danger"); self.ano_summary_lbl.pack(anchor="w", pady=2)
        self.ano_tree = self._make_table(t_ano, [("sv", "Önem", 72), ("tp", "Anomali Türü", 130), ("dt", "Tarih / Saat", 120), ("u", "Kullanıcı", 88), ("tg", "Ürün / Hedef", 175), ("wh", "Depo", 95), ("q", "Miktar", 88), ("mt", "Ölçüm", 105), ("rs", "Tespit Nedeni", 300)], height=14)

        self.user_tree = self._make_table(t_usr, [("u", "Kullanıcı", 115), ("fn", "Ad Soyad", 160), ("co", "Şirket / E-posta", 220), ("rl", "Rol", 95), ("st", "Durum", 75), ("cr", "Oluşturulma", 130), ("ll", "Son Giriş", 130)], height=10)
        self.user_tree.bind("<<TreeviewSelect>>", self._on_user_select)
        uform = self._card(t_usr); uform.pack(fill="x", pady=(6, 0))
        r1 = self._row(uform); r1.pack(fill="x", padx=8, pady=7)
        self.uf_user = ctk.CTkEntry(r1, width=135, placeholder_text="Kullanıcı Adı *"); self.uf_user.pack(side="left", padx=4)
        self.uf_name = ctk.CTkEntry(r1, width=170, placeholder_text="Ad Soyad *"); self.uf_name.pack(side="left", padx=4)
        self.uf_pass = ctk.CTkEntry(r1, width=140, placeholder_text="Şifre", show="•"); self.uf_pass.pack(side="left", padx=4)
        self.uf_role, self.uf_active = ctk.StringVar(value=ROLES[1]), ctk.BooleanVar(value=True)
        ctk.CTkOptionMenu(r1, width=115, values=list(ROLES), variable=self.uf_role).pack(side="left", padx=4)
        ctk.CTkCheckBox(r1, text="Aktif", variable=self.uf_active).pack(side="left", padx=6)
        r2 = self._row(uform); r2.pack(fill="x", padx=8, pady=(0, 7))
        self._btn(r2, "➕ Ekle", self._add_user, "success", width=110).pack(side="left", padx=3)
        self._btn(r2, "💾 Güncelle", self._update_user, "primary", width=105).pack(side="left", padx=3)
        self._btn(r2, "👁️ Üye & Şirket Detayı", self._show_user_detail, "teal", width=170).pack(side="left", padx=3)
        self._btn(r2, "🗑️ Sil", self._delete_user, "danger", width=95).pack(side="right", padx=3)

        abar = self._card(t_aud); abar.pack(fill="x", pady=(0, 6))
        self.aud_user_var, self.aud_act_var = ctk.StringVar(value="Tümü"), ctk.StringVar(value="Tümü")
        self.aud_user_menu = ctk.CTkOptionMenu(abar, width=125, values=["Tümü"], variable=self.aud_user_var, command=lambda _v: self._refresh_admin()); self.aud_user_menu.pack(side="left", padx=6, pady=7)
        ctk.CTkOptionMenu(abar, width=175, values=list(AUDIT_ACTIONS) + list(EXTRA_AUDIT_ACTIONS) + list(DESKTOP_AUDIT_ACTIONS) + list(COMMERCE_AUDIT_ACTIONS), variable=self.aud_act_var, command=lambda _v: self._refresh_admin()).pack(side="left", padx=4)
        self.aud_search = ctk.CTkEntry(abar, width=210, placeholder_text="Hedef veya detay ara..."); self.aud_search.pack(side="left", padx=4); self.aud_search.bind("<KeyRelease>", lambda _e: self._refresh_admin())
        self._btn(abar, "Excel", lambda: self._export_audit("xlsx"), "success", width=70).pack(side="right", padx=3)
        self._btn(abar, "CSV", lambda: self._export_audit("csv"), "teal", width=65).pack(side="right", padx=3)
        self.audit_tree = self._make_table(t_aud, [("dt", "Tarih/Saat", 125), ("u", "Kullanıcı", 95), ("rl", "Rol", 85), ("ac", "İşlem Türü", 150), ("tg", "Hedef", 165), ("de", "Detay", 320)], height=14)

        sbox = self._card(t_set, 12); sbox.pack(fill="x", pady=6, padx=4)
        self._lbl(sbox, "Genel İşletme Ayarları", 14, True).pack(anchor="w", padx=14, pady=(10, 4))
        srow = self._row(sbox); srow.pack(fill="x", padx=14, pady=(0, 10))
        self.set_comp_e = ctk.CTkEntry(srow, width=300, placeholder_text="İşletme Adı"); self.set_comp_e.pack(side="left", padx=(0, 8))
        self.set_crit_e = ctk.CTkEntry(srow, width=140, placeholder_text="Varsayılan Kritik"); self.set_crit_e.pack(side="left", padx=(0, 8))
        self._btn(srow, "💾 Ayarları Kaydet", self._save_settings, "primary", width=150).pack(side="left")

        fxbox = self._card(t_set, 12, COLORS["teal"]); fxbox.pack(fill="x", pady=6, padx=4)
        self._lbl(fxbox, "💱 Canlı Gerçek Zamanlı Döviz Kurları (WebSocket + Çoklu Kaynak: TL / USD / EUR)", 14, True, "teal").pack(anchor="w", padx=14, pady=(10, 4))
        fx_live_row = self._row(fxbox); fx_live_row.pack(fill="x", padx=14, pady=(0, 6))
        self.fx_live_var = ctk.BooleanVar(value=self.fx_stream.enabled)
        self.fx_src_var = ctk.StringVar(value=self.fx_stream.source)
        self.fx_iv_var = ctk.StringVar(value=self.fx_stream.interval_label)
        ctk.CTkCheckBox(fx_live_row, text="Canlı Otomatik Güncelle", variable=self.fx_live_var, command=self._on_fx_live_config_change).pack(side="left", padx=(0, 10))
        ctk.CTkOptionMenu(fx_live_row, width=235, values=list(FX_SOURCES), variable=self.fx_src_var, command=self._on_fx_live_config_change).pack(side="left", padx=(0, 8))
        ctk.CTkOptionMenu(fx_live_row, width=165, values=list(FX_INTERVAL_LABELS), variable=self.fx_iv_var, command=self._on_fx_live_config_change).pack(side="left", padx=(0, 8))
        self._btn(fx_live_row, "⚡ Şimdi Çek", self._force_fx_refresh, "success", width=110).pack(side="left")

        fxrow = self._row(fxbox); fxrow.pack(fill="x", padx=14, pady=(0, 4))
        self._lbl(fxrow, "1 USD (₺):", 12, True).pack(side="left", padx=(0, 4))
        self.set_usd_e = ctk.CTkEntry(fxrow, width=105); self.set_usd_e.pack(side="left", padx=(0, 14))
        self._lbl(fxrow, "1 EUR (₺):", 12, True).pack(side="left", padx=(0, 4))
        self.set_eur_e = ctk.CTkEntry(fxrow, width=105); self.set_eur_e.pack(side="left", padx=(0, 14))
        self._btn(fxrow, "💾 Manuel Kur Sabitle", self._save_fx_rates, "teal", width=165).pack(side="left")
        self.fx_live_status_lbl = self._lbl(fxbox, "", 11, True, "text_muted"); self.fx_live_status_lbl.pack(anchor="w", padx=14, pady=(0, 10))

        bbox = self._card(t_set, 12); bbox.pack(fill="x", pady=5, padx=4)
        self._lbl(bbox, "SQLite Veritabanı Yedekleme & Geri Yükleme", 14, True).pack(anchor="w", padx=14, pady=(10, 3))
        self.db_info_lbl = self._lbl(bbox, "", 11.5, False, "text_muted"); self.db_info_lbl.pack(anchor="w", padx=14, pady=(0, 6))
        bb = self._row(bbox); bb.pack(anchor="w", padx=14, pady=(0, 10))
        self._btn(bb, "💾 Klasöre Yedekle", self._backup_db, "success", width=150).pack(side="left", padx=(0, 8))
        self._btn(bb, "♻️ Yedekten Geri Yükle", self._restore_db, "warning", width=165).pack(side="left")

        dbox = self._card(t_set, 12, COLORS["purple"]); dbox.pack(fill="x", pady=5, padx=4)
        self._lbl(dbox, "🎬 Sunum & Demo Veri Yönetimi (Yalnızca Yönetici)", 14, True, "purple").pack(anchor="w", padx=14, pady=(10, 2))
        self._lbl(dbox, "Tek tıkla son 90 güne yayılmış satışlar, SKT/kritik/ölü stoklar, anomaliler, cari bakiyeler ve siparişlerle dolu sunum verisi yükleyin veya veritabanını temizleyin.", 11, False, "text_muted", wraplength=820, justify="left").pack(anchor="w", padx=14, pady=(0, 8))
        dbrow = self._row(dbox); dbrow.pack(anchor="w", padx=14, pady=(0, 10))
        self._btn(dbrow, "🚀 Zengin Demo Verisi Yükle", self._load_demo_data, "purple", width=210).pack(side="left", padx=(0, 10))
        self._btn(dbrow, "🗑️ Veritabanını Sıfırla", self._reset_db_action, "danger", width=180).pack(side="left")

    def _refresh_admin(self) -> None:
        if not self.is_admin:
            return
        users = self.db.get_users(self.current_user["role"])
        self._admin_users_map = {str(u["id"]): u for u in users}
        self._fill_tree(self.user_tree, [
            (str(u["id"]), (
                u["username"], u["full_name"],
                f"{u.get('company_name') or '-'} ({u.get('email') or '-'})" if (u.get("company_name") or u.get("email")) else "-",
                u["role"], "Aktif" if u["is_active"] else "Pasif", u["created_at"], u["last_login"],
            ), "warning" if not u["is_active"] else "")
            for u in users
        ])
        self.aud_user_menu.configure(values=["Tümü"] + [u["username"] for u in users] + ["sistem"])
        logs = self.db.get_audit_logs(self.aud_user_var.get(), self.aud_act_var.get(), self.aud_search.get()); self._last_audit = logs
        self._fill_tree(self.audit_tree, [(str(l["id"]), (f"{format_date_tr(l['log_date'])} {l['log_time'][:5]}", l["username"], l["user_role"], l["action_type"], l["target"], l["details"]), "") for l in logs])
        self._set_e(self.set_comp_e, self.db.get_company_name()); self._set_e(self.set_crit_e, self.db.get_default_critical_level())
        rates = self.finance.get_exchange_rates()
        self._set_e(self.set_usd_e, f"{rates['USD']:.4f}"); self._set_e(self.set_eur_e, f"{rates['EUR']:.4f}")
        self._paint_fx_topbar(self.fx_stream.get_snapshot())
        sz = format_filesize(os.path.getsize(self.db.db_path)) if os.path.isfile(self.db.db_path) else "0 B"
        self.db_info_lbl.configure(text=f"Veritabanı: {self.db.db_path}  |  Boyut: {sz}  |  Otomatik Yedek (Son 5 Gün): {len(self.auto_backup.list_auto_backups())} adet ({self.auto_backup.backups_dir})")
        self._refresh_anomalies()

    def _refresh_anomalies(self) -> None:
        if not self.is_admin or not hasattr(self, "ano_tree"):
            return
        try:
            ws = min(23, max(0, parse_integer(self.ano_start_e.get() or "8", "Mesai Başlangıç", True)))
            we = min(24, max(1, parse_integer(self.ano_end_e.get() or "20", "Mesai Bitiş", False)))
            w_pct = parse_decimal(self.ano_waste_e.get() or "12", "Fire Eşiği", False)
        except ValueError as exc:
            messagebox.showwarning("Parametre Hatası", str(exc)); return
        self.db.set_setting("work_start_hour", str(ws)); self.db.set_setting("work_end_hour", str(we))
        anoms = self.ai.detect_anomalies(work_start_hour=ws, work_end_hour=we, waste_ratio_threshold=w_pct / 100.0); self._last_anomalies = anoms
        hi = sum(1 for a in anoms if a["severity"] == "Yüksek")
        self.ano_summary_lbl.configure(
            text=f"🚨 Toplam Anomali: {len(anoms)} (Yüksek Risk: {hi} | Orta Risk: {len(anoms) - hi})  |  Motor: {self.ai.engine_label}" if anoms else f"✅ Olağandışı hareket tespit edilmedi ({ws:02d}:00-{we:02d}:00, Fire ≥%{w_pct:g}).",
            text_color=COLORS["danger" if anoms else "success"],
        )
        rows = [(str(i), (a["severity"], a["anomaly_type"], a["date_time"], a["username"], a["target"], a["warehouse"], a["qty_text"], a["metric"], a["reason"]), "critical") for i, a in enumerate(anoms, 1)]
        self._fill_tree(self.ano_tree, rows or [("ok", ("-", "Temiz", "-", "-", "Şüpheli veya olağandışı işlem bulunmadı.", "-", "-", "-", "-"), "even")])

    def _export_anomalies(self, fmt: str) -> None:
        anoms = getattr(self, "_last_anomalies", [])
        self._export_tabular("anomali_uyarilari", "AI Anomali Tespiti Uyarı Raporu", ["Önem", "Anomali Türü", "Tarih/Saat", "Kullanıcı", "Hedef", "Depo", "Miktar", "Ölçüm", "Açıklama"],
                             [[a["severity"], a["anomaly_type"], a["date_time"], a["username"], a["target"], a["warehouse"], a["qty_text"], a["metric"], a["reason"]] for a in anoms], fmt)

    def _on_user_select(self, _e=None) -> None:
        sel = self.user_tree.selection()
        if sel:
            self._selected_user_id = int(sel[0])
            u = getattr(self, "_admin_users_map", {}).get(sel[0])
            if u:
                self._set_e(self.uf_user, u["username"]); self._set_e(self.uf_name, u["full_name"]); self._set_e(self.uf_pass)
                self.uf_role.set(u["role"]); self.uf_active.set(bool(u["is_active"]))

    def _show_user_detail(self) -> None:
        if not self._selected_user_id:
            messagebox.showinfo("Bilgi", "Detaylarını görmek için listeden bir kullanıcı seçin."); return
        u = getattr(self, "_admin_users_map", {}).get(str(self._selected_user_id))
        if u:
            UserDetailDialog(self, u)

    def _add_user(self) -> None:
        self._safe(lambda: (self.db.add_user(self.uf_user.get(), self.uf_pass.get(), self.uf_name.get(), self.uf_role.get(), *self._actor), self._set_e(self.uf_pass), self._refresh_admin()))

    def _update_user(self) -> None:
        if self._selected_user_id:
            self._safe(lambda: (self.db.update_user(self._selected_user_id, self.uf_name.get(), self.uf_role.get(), self.uf_pass.get(), self.uf_active.get(), self.current_user["id"], *self._actor), self._set_e(self.uf_pass), self._refresh_admin()))

    def _delete_user(self) -> None:
        if self._selected_user_id and messagebox.askyesno("Onay", "Kullanıcıyı silmek istiyor musunuz?"):
            self._safe(lambda: (self.db.delete_user(self._selected_user_id, self.current_user["id"], *self._actor), setattr(self, "_selected_user_id", None), self._refresh_admin()), "Silme Engellendi")

    def _save_settings(self) -> None:
        try:
            self.db.update_general_settings(self.set_comp_e.get(), parse_integer(self.set_crit_e.get(), "Kritik Sınır", True), *self._actor)
            c = self.db.get_company_name(); self.sidebar_company_lbl.configure(text=c); self.title(self._make_window_title())
            if hasattr(self, "topbar_info_lbl") and self.topbar_info_lbl.winfo_exists():
                self.topbar_info_lbl.configure(text=f"{c} • {self.current_user['full_name']}")
            self._refresh_admin(); messagebox.showinfo("Kaydedildi", "Genel ayarlar güncellendi.")
        except Exception as exc:
            messagebox.showerror("Hata", str(exc))

    def _save_fx_rates(self) -> None:
        try:
            usd, eur = parse_decimal(self.set_usd_e.get(), "USD Kuru", False), parse_decimal(self.set_eur_e.get(), "EUR Kuru", False)
            # Manuel kur girildiğinde otomatik canlı akışı geçici olarak duraklat (isteğe bağlı tek tıkla yeniden açılır)
            self.db.set_setting("fx_live_enabled", "0")
            self.fx_stream.configure(False, self.fx_stream.source, self.fx_stream.interval_label)
            if hasattr(self, "fx_live_var"):
                self.fx_live_var.set(False)
            self.finance.update_exchange_rates(usd, eur, *self._actor)
            self.fx_stream.set_manual_rates(usd, eur)
            self._refresh_admin(); self._refresh_notifications_badge()
            messagebox.showinfo("Manuel Kur Sabitlendi", f"Kurlar sabitlendi (Canlı akış duraklatıldı):\n1 USD = {usd:.4f} ₺ | 1 EUR = {eur:.4f} ₺\nTekrar canlı piyasa verisine geçmek için 'Canlı Otomatik Güncelle' kutusunu işaretleyin.")
        except Exception as exc:
            messagebox.showerror("Kur Hatası", str(exc))

    def _load_demo_data(self) -> None:
        if not messagebox.askyesno("Zengin Demo Verisi Yükle", "Mevcut stok, hareket, cari, sipariş ve fatura kayıtları temizlenip son 90 güne yayılmış zengin sunum demo verisi yüklenecek (kullanıcı hesapları korunur).\n\nDevam etmek istiyor musunuz?"):
            return
        try:
            st = load_rich_demo_data(self.db, self.finance, self.commerce, *self._actor)
            self._pos_cart.clear(); self._po_draft_items.clear(); self._selected_product_id = self._selected_customer_id = self._selected_supplier_id = self._selected_po_id = None
            self._refresh_admin(); self._refresh_notifications_badge()
            messagebox.showinfo("Demo Verisi Yüklendi", f"Sunum verisi başarıyla oluşturuldu!\n\n• Ürünler (Kritik / SKT / Ölü / Toptan): {st['products']}\n• 90 Günlük Hareketler & Anomaliler: {st['movements']}\n• Müşteriler (Veresiye Carili): {st['customers']}\n• Tedarikçiler (Borç Carili): {st['suppliers']}\n• Satın Alma Siparişleri: {st['purchase_orders']}")
        except Exception as exc:
            messagebox.showerror("Demo Veri Hatası", str(exc))

    def _reset_db_action(self) -> None:
        if not messagebox.askyesno("Veritabanını Sıfırla", "DİKKAT: Tüm ürünler, stok hareketleri, faturalar, cari bakiyeler, siparişler ve denetim kayıtları kalıcı olarak silinecektir (kullanıcı hesapları korunur).\n\nDevam etmek istiyor musunuz?"):
            return
        try:
            reset_database(self.db, self.finance, self.commerce, *self._actor)
            self._pos_cart.clear(); self._po_draft_items.clear(); self._selected_product_id = self._selected_customer_id = self._selected_supplier_id = self._selected_po_id = None
            self._refresh_admin(); self._refresh_notifications_badge(); messagebox.showinfo("Sıfırlandı", "Veritabanı temiz başlangıç durumuna sıfırlandı.")
        except Exception as exc:
            messagebox.showerror("Sıfırlama Hatası", str(exc))

    def _backup_db(self) -> None:
        folder = filedialog.askdirectory(title="Yedek Klasörü Seçin")
        if folder:
            try:
                p = self.db.backup_database(folder, *self._actor); self._refresh_admin(); messagebox.showinfo("Yedek Alındı", f"Yedek oluşturuldu:\n{p}")
            except Exception as exc:
                messagebox.showerror("Hata", str(exc))

    def _restore_db(self) -> None:
        path = filedialog.askopenfilename(title="Yedek Seçin", filetypes=[("SQLite Yedeği", "*.db")])
        if path and messagebox.askyesno("Onay", "Mevcut veriler seçilen yedekle değiştirilecek. Devam edilsin mi?"):
            try:
                self.db.restore_database(path, *self._actor); self._refresh_admin(); self._refresh_notifications_badge(); messagebox.showinfo("Başarılı", "Veritabanı yedekten geri yüklendi.")
            except Exception as exc:
                messagebox.showerror("Hata", str(exc))

    def _export_audit(self, fmt: str) -> None:
        logs = getattr(self, "_last_audit", [])
        self._export_tabular("denetim_kayitlari", "Sistem Denetim Kayıtları", ["Tarih", "Saat", "Kullanıcı", "Rol", "İşlem Türü", "Hedef", "Detay"],
                             [[format_date_tr(l["log_date"]), l["log_time"], l["username"], l["user_role"], l["action_type"], l["target"], l["details"]] for l in logs], fmt)
