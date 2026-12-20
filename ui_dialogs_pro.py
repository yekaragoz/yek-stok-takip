# -*- coding: utf-8 -*-
"""StokPro Kurumsal v4.5 — Satış İptal/İade, Termal Fiş Önizleme, Log Görüntüleyici ve Donanım/Ağ/API Paneli."""

from __future__ import annotations

import os
import threading
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Any, Callable, Dict, List, Optional, Tuple

import customtkinter as ctk

from app_logger import clear_logs, get_log_path, load_db_config, read_recent_logs, save_db_config
from commerce import export_return_receipt_pdf, export_sales_receipt_pdf
from lan_sync import get_local_lan_ip, test_remote_lan_server
from models import ACCOUNT_TYPES, COLORS, format_currency, format_date_tr, format_qty, format_qty_with_unit, parse_quantity, ui_font
from thermal_printer import PAPER_WIDTHS, PRINTER_MODES, list_windows_printers, render_receipt_text


class _ProModal(ctk.CTkToplevel):
    """Yeni kurumsal modallar için ekran boyutuna uyumlu ortak taban sınıfı."""

    def __init__(self, app: Any, title: str, width: int, height: int, resizable: bool = True) -> None:
        super().__init__(app)
        self.app = app
        self.title(title)
        try:
            scale = max(1.0, float(app._get_window_scaling()))
        except Exception:
            scale = 1.0
        sw, sh = max(640, int(self.winfo_screenwidth() / scale)), max(480, int(self.winfo_screenheight() / scale))
        w, h = min(width, max(420, sw - 60)), min(height, max(340, sh - 80))
        x, y = max(0, (sw - w) // 2), max(0, (sh - h) // 2 - 15)
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.resizable(resizable, resizable)
        self.transient(app)
        self.grab_set()
        self.configure(fg_color=COLORS["bg"])
        self.bind("<Escape>", lambda _e: self.destroy())


class InvoiceReturnDialog(_ProModal):
    """Tamamlanmış POS satış belgesi için Tam İptal veya satır bazlı Kısmi İade penceresi."""

    def __init__(self, app: Any, invoice_id: Optional[int] = None, on_success: Optional[Callable[[], None]] = None) -> None:
        super().__init__(app, "↩️ Satış İptal & Kısmi İade İşlemi", 740, 520, True)
        self.on_success = on_success
        self._qty_entries: Dict[int, Tuple[Dict[str, Any], ctk.CTkEntry]] = {}
        self._sales = [
            i for i in app.db.get_invoices("Satış")
            if (i.get("status") or "Tamamlandı") != "İptal Edildi"
        ]
        self._sale_map = {
            f"{i['invoice_no']} — {i['party_name']} ({format_currency(i['grand_total'])}) [{i.get('status') or 'Tamamlandı'}]": int(i["id"])
            for i in self._sales
        }

        hdr = app._card(self, 12); hdr.pack(fill="x", padx=14, pady=(12, 6))
        app._lbl(hdr, "↩️ POS Satış İptali & Kısmi Müşteri İadesi", 15, True, "danger").pack(anchor="w", padx=12, pady=(8, 2))
        sel_row = app._row(hdr); sel_row.pack(fill="x", padx=12, pady=(2, 8))
        app._lbl(sel_row, "Satış Belgesi:", 11.5, True).pack(side="left", padx=(0, 6))
        choices = list(self._sale_map.keys()) or ["İade edilebilir satış yok"]
        default_choice = choices[0]
        if invoice_id is not None:
            for k, vid in self._sale_map.items():
                if vid == int(invoice_id):
                    default_choice = k
                    break
        self.sale_var = ctk.StringVar(value=default_choice)
        ctk.CTkOptionMenu(sel_row, values=choices, variable=self.sale_var, width=480, command=lambda _v: self._load_invoice()).pack(side="left", fill="x", expand=True)

        self.meta_lbl = app._lbl(self, "", 11.5, True, "text_muted")
        self.meta_lbl.pack(anchor="w", padx=18, pady=(0, 4))

        self.lines_box = ctk.CTkScrollableFrame(self, fg_color=COLORS["surface"], corner_radius=10, border_width=1, border_color=COLORS["border"])
        self.lines_box.pack(fill="both", expand=True, padx=14, pady=(0, 8))

        rrow = app._card(self, 10); rrow.pack(fill="x", padx=14, pady=(0, 8))
        app._lbl(rrow, "İptal / İade Nedeni:", 11.5, True).pack(side="left", padx=(10, 6), pady=8)
        self.reason_e = ctk.CTkEntry(rrow, placeholder_text="Örn: Müşteri vazgeçti / kusurlu ürün / yanlış ürün")
        self.reason_e.pack(side="left", fill="x", expand=True, padx=(0, 10), pady=8)

        bbar = app._row(self); bbar.pack(fill="x", padx=14, pady=(0, 12))
        app._btn(bbar, "↩️ Seçili Miktarları İade Al", self._process_partial, "warning", width=200).pack(side="left", padx=3)
        app._btn(bbar, "⛔ Belgeyi Tamamen İptal Et", self._process_full, "danger", width=195).pack(side="left", padx=3)
        app._btn(bbar, "Kapat", self.destroy, "muted", width=95).pack(side="right", padx=3)

        self._load_invoice()

    def _current_invoice_id(self) -> Optional[int]:
        return self._sale_map.get(self.sale_var.get())

    def _load_invoice(self) -> None:
        for w in self.lines_box.winfo_children():
            w.destroy()
        self._qty_entries.clear()
        iid = self._current_invoice_id()
        if not iid:
            self.meta_lbl.configure(text="İade veya iptal edilebilir açık satış belgesi bulunamadı.")
            return
        inv, items = self.app.db.get_invoice_detail(iid)
        self._current_inv = inv
        self.meta_lbl.configure(
            text=f"Müşteri: {inv['party_name']} | Depo: {inv['warehouse_name']} | Ödeme: {inv['payment_method']} | "
                 f"Tutar: {format_currency(inv['grand_total'])} | Önceki İade: {format_currency(inv.get('refunded_amount') or 0)}"
        )
        hdr = self.app._row(self.lines_box); hdr.pack(fill="x", padx=6, pady=(4, 2))
        for txt, w in (("Ürün / SKU", 260), ("Satılan", 85), ("İade Edilen", 85), ("Kalan", 85), ("İade Miktarı", 110)):
            self.app._lbl(hdr, txt, 11, True, "primary", width=w, anchor="w").pack(side="left", padx=4)

        for it in items:
            rem = round(max(0.0, float(it["quantity"]) - float(it.get("returned_qty") or 0.0)), 3)
            row = ctk.CTkFrame(self.lines_box, fg_color=COLORS["surface_alt"], corner_radius=8)
            row.pack(fill="x", padx=4, pady=3)
            self.app._lbl(row, f"{it['product_name'][:32]} ({it['sku']})", 11, True, "text", width=260, anchor="w").pack(side="left", padx=6, pady=6)
            self.app._lbl(row, format_qty_with_unit(it["quantity"], it["unit"]), 11, False, "text", width=85, anchor="w").pack(side="left", padx=4)
            self.app._lbl(row, format_qty_with_unit(it.get("returned_qty") or 0, it["unit"]), 11, False, "warning", width=85, anchor="w").pack(side="left", padx=4)
            self.app._lbl(row, format_qty_with_unit(rem, it["unit"]), 11, True, "success" if rem > 0 else "text_muted", width=85, anchor="w").pack(side="left", padx=4)
            ent = ctk.CTkEntry(row, width=105, height=26, placeholder_text="0")
            ent.insert(0, "0")
            if rem <= 0:
                ent.configure(state="disabled")
            ent.pack(side="left", padx=6, pady=4)
            self._qty_entries[int(it["id"])] = (it, ent)

    def _finish_result(self, res: Dict[str, Any]) -> None:
        if self.on_success:
            self.on_success()
        cred = f"\nMüşteri Veresiye Bakiyesi Güncellendi: {format_currency(res['new_customer_balance'])}" if res["new_customer_balance"] is not None else ""
        if messagebox.askyesno(
            "İade / İptal Tamamlandı",
            f"Belge: {res['invoice_no']} ({res['status']})\n"
            f"Depoya Geri Alınan Kalem: {len(res['returned_lines'])} ({res['warehouse_name']})\n"
            f"İade Tutarı: {format_currency(res['refund_amount'])}{cred}\n\n"
            "İade Fişi PDF olarak kaydedilsin mi?",
            parent=self,
        ):
            inv, _ = self.app.db.get_invoice_detail(res["invoice_id"])
            path = filedialog.asksaveasfilename(
                parent=self, defaultextension=".pdf",
                initialfile=f"iade_fisi_{res['invoice_no']}.pdf",
                filetypes=[("PDF", "*.pdf")],
            )
            if path:
                export_return_receipt_pdf(path, self.app.db.get_company_name(), inv, res["returned_lines"], res["refund_amount"], res["reason"])
                messagebox.showinfo("Kaydedildi", f"İade fişi kaydedildi:\n{path}", parent=self)
        self.destroy()

    def _process_partial(self) -> None:
        iid = self._current_invoice_id()
        if not iid:
            return
        try:
            rmap: Dict[int, float] = {}
            for item_id, (it, ent) in self._qty_entries.items():
                raw = ent.get().strip()
                if not raw or raw == "0":
                    continue
                q = parse_quantity(raw, it["unit"], f"{it['product_name']} İade Miktarı", allow_zero=True)
                if q > 0:
                    rmap[item_id] = q
            if not rmap:
                raise ValueError("Kısmi iade için en az bir satırda 0'dan büyük iade miktarı girin.")
            res = self.app.commerce.cancel_or_return_invoice(iid, rmap, self.reason_e.get(), *self.app._actor)
            self._finish_result(res)
        except Exception as exc:
            messagebox.showerror("İade Hatası", str(exc), parent=self)

    def _process_full(self) -> None:
        iid = self._current_invoice_id()
        if not iid:
            return
        if not messagebox.askyesno("Tam İptal Onayı", "Belgedeki tüm kalan ürünler depoya geri alınıp belge tamamen iptal edilecek. Devam edilsin mi?", parent=self):
            return
        try:
            res = self.app.commerce.cancel_or_return_invoice(iid, None, self.reason_e.get() or "Tam satış iptali", *self.app._actor)
            self._finish_result(res)
        except Exception as exc:
            messagebox.showerror("İptal Hatası", str(exc), parent=self)


class ThermalReceiptPreviewDialog(_ProModal):
    """58mm / 80mm ESC/POS termal fiş canlı önizleme, yazdırma ve kasa çekmecesi penceresi."""

    def __init__(self, app: Any, invoice: Dict[str, Any], items: List[Dict[str, Any]]) -> None:
        super().__init__(app, f"🖨️ Termal Fiş — {invoice['invoice_no']}", 520, 560, True)
        self.invoice, self.items = invoice, items
        cfg = app.printer.get_config()

        top = app._row(self); top.pack(fill="x", padx=14, pady=(10, 6))
        app._lbl(top, "Kağıt Genişliği:", 11.5, True).pack(side="left", padx=(0, 6))
        self.paper_var = ctk.StringVar(value=cfg["paper_width"])
        ctk.CTkOptionMenu(top, width=150, values=list(PAPER_WIDTHS), variable=self.paper_var, command=lambda _v: self._render()).pack(side="left", padx=4)
        app._lbl(top, f"Mod: {cfg['mode']}", 11, False, "text_muted").pack(side="right")

        self.txt = ctk.CTkTextbox(self, fg_color=("#FFFFFF", "#0B1220"), text_color=("#0F172A", "#E2E8F0"),
                                  border_width=1, border_color=COLORS["border"], font=("Consolas", 11))
        self.txt.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        self._render()

        bbar = app._row(self); bbar.pack(fill="x", padx=14, pady=(0, 12))
        app._btn(bbar, "🖨️ Termal Yazdır", self._do_print, "success", width=135).pack(side="left", padx=3)
        app._btn(bbar, "💵 Çekmece Aç", self._do_drawer, "warning", width=120).pack(side="left", padx=3)
        app._btn(bbar, "📄 PDF Kaydet", self._save_pdf, "primary", width=115).pack(side="left", padx=3)
        app._btn(bbar, "Kapat", self.destroy, "muted", width=80).pack(side="right", padx=3)

    def _render(self) -> None:
        cfg = self.app.printer.get_config()
        content = render_receipt_text(self.app.db.get_company_name(), self.invoice, self.items, self.paper_var.get(), cfg["footer_note"])
        self.txt.configure(state="normal")
        self.txt.delete("1.0", "end")
        self.txt.insert("1.0", content)
        self.txt.configure(state="disabled")

    def _do_print(self) -> None:
        try:
            ok, msg = self.app.printer.print_invoice_receipt(self.invoice, self.items, *self.app._actor)
            if ok:
                messagebox.showinfo("Yazdırıldı", msg, parent=self)
            else:
                messagebox.showwarning("Yazıcı Önizleme Modu", msg, parent=self)
        except Exception as exc:
            messagebox.showerror("Yazdırma Hatası", str(exc), parent=self)

    def _do_drawer(self) -> None:
        try:
            ok, msg = self.app.printer.open_cash_drawer(*self.app._actor)
            if ok:
                messagebox.showinfo("Kasa Çekmecesi", msg, parent=self)
            else:
                messagebox.showwarning("Kasa Çekmecesi", msg, parent=self)
        except Exception as exc:
            messagebox.showerror("Çekmece Hatası", str(exc), parent=self)

    def _save_pdf(self) -> None:
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".pdf", initialfile=f"satis_fisi_{self.invoice['invoice_no']}.pdf", filetypes=[("PDF", "*.pdf")])
        if path:
            export_sales_receipt_pdf(path, self.app.db.get_company_name(), self.invoice, self.items)
            messagebox.showinfo("Kaydedildi", f"PDF satış fişi kaydedildi:\n{path}", parent=self)


class AppLogViewerDialog(_ProModal):
    """Sistem hata ve çalışma günlüğünü (logs/app.log) gösteren pencere."""

    def __init__(self, app: Any) -> None:
        super().__init__(app, "📋 Sistem Hata & Çalışma Günlüğü (app.log)", 780, 500, True)
        hdr = app._row(self); hdr.pack(fill="x", padx=14, pady=(10, 4))
        app._lbl(hdr, f"Dosya: {get_log_path()}", 11, False, "text_muted").pack(side="left")
        app._btn(hdr, "🔄 Yenile", self._reload, "primary", width=88, height=26).pack(side="right", padx=3)
        app._btn(hdr, "🗑️ Temizle", self._clear, "danger", width=92, height=26).pack(side="right", padx=3)

        self.box = ctk.CTkTextbox(self, fg_color=("#FFFFFF", "#0B1220"), border_width=1, border_color=COLORS["border"], font=("Consolas", 10.5))
        self.box.pack(fill="both", expand=True, padx=14, pady=(0, 8))
        app._btn(self, "Kapat", self.destroy, "muted", width=100).pack(pady=(0, 10))
        self._reload()

    def _reload(self) -> None:
        self.box.configure(state="normal")
        self.box.delete("1.0", "end")
        self.box.insert("1.0", read_recent_logs(250))
        self.box.see("end")
        self.box.configure(state="disabled")

    def _clear(self) -> None:
        if messagebox.askyesno("Onay", "Günlük dosyası temizlensin mi?", parent=self):
            clear_logs(); self._reload()


def build_pro_admin_tab(app: Any, parent: ctk.CTkFrame) -> None:
    """Admin Paneli > '⚙️ Donanım, Ağ & API' sekmesini modüler olarak kurar."""
    scroll = ctk.CTkScrollableFrame(parent, fg_color="transparent")
    scroll.pack(fill="both", expand=True)

    # 1. Termal Fiş Yazıcı & Kasa Çekmecesi
    pcfg = app.printer.get_config()
    pbox = app._card(scroll, 12, COLORS["teal"]); pbox.pack(fill="x", pady=5, padx=4)
    app._lbl(pbox, "🖨️ Termal Fiş Yazıcı (58mm / 80mm ESC/POS) & Kasa Çekmecesi", 13.5, True, "teal").pack(anchor="w", padx=12, pady=(8, 4))
    pr1 = app._row(pbox); pr1.pack(fill="x", padx=12, pady=3)
    app.pr_mode_var = ctk.StringVar(value=pcfg["mode"])
    app.pr_paper_var = ctk.StringVar(value=pcfg["paper_width"])
    ctk.CTkOptionMenu(pr1, width=195, values=list(PRINTER_MODES), variable=app.pr_mode_var).pack(side="left", padx=(0, 6))
    ctk.CTkOptionMenu(pr1, width=130, values=list(PAPER_WIDTHS), variable=app.pr_paper_var).pack(side="left", padx=(0, 6))
    app.pr_host_e = ctk.CTkEntry(pr1, width=125, placeholder_text="Yazıcı IP"); app.pr_host_e.insert(0, pcfg["host"]); app.pr_host_e.pack(side="left", padx=(0, 4))
    app.pr_port_e = ctk.CTkEntry(pr1, width=62, placeholder_text="9100"); app.pr_port_e.insert(0, str(pcfg["port"])); app.pr_port_e.pack(side="left", padx=(0, 6))
    app.pr_com_e = ctk.CTkEntry(pr1, width=72, placeholder_text="COM3"); app.pr_com_e.insert(0, pcfg["com_port"]); app.pr_com_e.pack(side="left", padx=(0, 6))

    pr2 = app._row(pbox); pr2.pack(fill="x", padx=12, pady=(3, 8))
    win_printers = list_windows_printers() or [pcfg["printer_name"] or "(Yazıcı bulunamadı)"]
    app.pr_win_var = ctk.StringVar(value=pcfg["printer_name"] if pcfg["printer_name"] in win_printers else win_printers[0])
    app._lbl(pr2, "Win Yazıcı:", 11, True).pack(side="left", padx=(0, 4))
    ctk.CTkOptionMenu(pr2, width=190, values=win_printers, variable=app.pr_win_var).pack(side="left", padx=(0, 8))
    app.pr_cut_var = ctk.BooleanVar(value=pcfg["auto_cut"])
    app.pr_drw_var = ctk.BooleanVar(value=pcfg["open_drawer"])
    ctk.CTkCheckBox(pr2, text="Otomatik Kes", variable=app.pr_cut_var).pack(side="left", padx=4)
    ctk.CTkCheckBox(pr2, text="Satışta Çekmece Aç", variable=app.pr_drw_var).pack(side="left", padx=4)

    def _save_printer() -> None:
        try:
            app.printer.save_config({
                "mode": app.pr_mode_var.get(), "paper_width": app.pr_paper_var.get(),
                "host": app.pr_host_e.get(), "port": int(app.pr_port_e.get() or "9100"),
                "com_port": app.pr_com_e.get(), "printer_name": app.pr_win_var.get(),
                "auto_cut": app.pr_cut_var.get(), "open_drawer": app.pr_drw_var.get(),
            }, *app._actor)
            messagebox.showinfo("Kaydedildi", "Termal yazıcı ayarları kaydedildi.")
        except Exception as exc:
            messagebox.showerror("Yazıcı Ayar Hatası", str(exc))

    def _test_printer() -> None:
        try:
            ok, msg = app.printer.print_test_page(*app._actor)
            (messagebox.showinfo if ok else messagebox.showwarning)("Termal Test Fişi", msg)
        except Exception as exc:
            messagebox.showerror("Test Hatası", str(exc))

    def _test_drawer() -> None:
        try:
            ok, msg = app.printer.open_cash_drawer(*app._actor)
            (messagebox.showinfo if ok else messagebox.showwarning)("Kasa Çekmecesi", msg)
        except Exception as exc:
            messagebox.showerror("Çekmece Hatası", str(exc))

    app._btn(pr2, "💾 Kaydet", _save_printer, "teal", width=86).pack(side="right", padx=3)
    app._btn(pr2, "💵 Çekmece", _test_drawer, "warning", width=92).pack(side="right", padx=3)
    app._btn(pr2, "🖨️ Test", _test_printer, "primary", width=76).pack(side="right", padx=3)

    # 2. Canlı Pazaryeri & e-Fatura Entegratör API Ayarları
    icfg = app.integrations.get_config()
    abox = app._card(scroll, 12, COLORS["primary"]); abox.pack(fill="x", pady=5, padx=4)
    app._lbl(abox, "🌐 Canlı Pazaryeri (Trendyol / Hepsiburada) & e-Fatura Özel Entegratör API", 13.5, True, "primary").pack(anchor="w", padx=12, pady=(8, 4))

    tyr = app._row(abox); tyr.pack(fill="x", padx=12, pady=2)
    app._lbl(tyr, "Trendyol:", 11.5, True, width=90, anchor="w").pack(side="left")
    app.api_ty_sid = ctk.CTkEntry(tyr, width=115, placeholder_text="Seller ID"); app.api_ty_sid.insert(0, icfg["ty_seller_id"]); app.api_ty_sid.pack(side="left", padx=3)
    app.api_ty_key = ctk.CTkEntry(tyr, width=160, placeholder_text="API Key"); app.api_ty_key.insert(0, icfg["ty_api_key"]); app.api_ty_key.pack(side="left", padx=3)
    app.api_ty_sec = ctk.CTkEntry(tyr, width=160, placeholder_text="API Secret", show="•"); app.api_ty_sec.insert(0, icfg["ty_api_secret"]); app.api_ty_sec.pack(side="left", padx=3)
    app.api_ty_live = ctk.BooleanVar(value=icfg["ty_live"])
    ctk.CTkCheckBox(tyr, text="Canlı Mod", variable=app.api_ty_live).pack(side="left", padx=6)

    hbr = app._row(abox); hbr.pack(fill="x", padx=12, pady=2)
    app._lbl(hbr, "Hepsiburada:", 11.5, True, width=90, anchor="w").pack(side="left")
    app.api_hb_mid = ctk.CTkEntry(hbr, width=115, placeholder_text="Merchant ID"); app.api_hb_mid.insert(0, icfg["hb_merchant_id"]); app.api_hb_mid.pack(side="left", padx=3)
    app.api_hb_usr = ctk.CTkEntry(hbr, width=160, placeholder_text="Kullanıcı Adı"); app.api_hb_usr.insert(0, icfg["hb_username"]); app.api_hb_usr.pack(side="left", padx=3)
    app.api_hb_pwd = ctk.CTkEntry(hbr, width=160, placeholder_text="Şifre", show="•"); app.api_hb_pwd.insert(0, icfg["hb_password"]); app.api_hb_pwd.pack(side="left", padx=3)
    app.api_hb_live = ctk.BooleanVar(value=icfg["hb_live"])
    ctk.CTkCheckBox(hbr, text="Canlı Mod", variable=app.api_hb_live).pack(side="left", padx=6)

    efr = app._row(abox); efr.pack(fill="x", padx=12, pady=(2, 6))
    app._lbl(efr, "e-Fatura API:", 11.5, True, width=90, anchor="w").pack(side="left")
    app.api_ef_url = ctk.CTkEntry(efr, width=250, placeholder_text="Entegratör HTTPS Endpoint URL"); app.api_ef_url.insert(0, icfg["efat_url"]); app.api_ef_url.pack(side="left", padx=3)
    app.api_ef_tok = ctk.CTkEntry(efr, width=185, placeholder_text="Bearer API Token", show="•"); app.api_ef_tok.insert(0, icfg["efat_token"]); app.api_ef_tok.pack(side="left", padx=3)
    app.api_ef_test = ctk.BooleanVar(value=icfg["efat_test_mode"])
    ctk.CTkCheckBox(efr, text="Test/Taslak", variable=app.api_ef_test).pack(side="left", padx=6)

    abtn = app._row(abox); abtn.pack(fill="x", padx=12, pady=(0, 8))

    def _save_apis() -> None:
        app.integrations.save_config({
            "ty_seller_id": app.api_ty_sid.get(), "ty_api_key": app.api_ty_key.get(),
            "ty_api_secret": app.api_ty_sec.get(), "ty_live": app.api_ty_live.get(),
            "hb_merchant_id": app.api_hb_mid.get(), "hb_username": app.api_hb_usr.get(),
            "hb_password": app.api_hb_pwd.get(), "hb_live": app.api_hb_live.get(),
            "efat_url": app.api_ef_url.get(), "efat_token": app.api_ef_tok.get(),
            "efat_test_mode": app.api_ef_test.get(),
        }, *app._actor)
        messagebox.showinfo("Kaydedildi", "Canlı API entegrasyon ayarları kaydedildi.")

    def _test_api_async(label: str, fn: Callable[[], Any]) -> None:
        _save_apis()
        def _w() -> None:
            try:
                ok, msg = fn()
                app.after(0, lambda: (messagebox.showinfo if ok else messagebox.showwarning)(f"{label} Bağlantı Testi", msg))
            except Exception as exc:
                app.after(0, lambda e=str(exc): messagebox.showerror(f"{label} Hatası", e))
        threading.Thread(target=_w, daemon=True).start()

    app._btn(abtn, "💾 API Ayarlarını Kaydet", _save_apis, "primary", width=165).pack(side="left", padx=3)
    app._btn(abtn, "🔌 Trendyol Test", lambda: _test_api_async("Trendyol", lambda: app.integrations.test_marketplace_connection("Trendyol")), "warning", width=120).pack(side="left", padx=3)
    app._btn(abtn, "🔌 HB Test", lambda: _test_api_async("Hepsiburada", lambda: app.integrations.test_marketplace_connection("Hepsiburada")), "purple", width=95).pack(side="left", padx=3)
    app._btn(abtn, "🔌 e-Fatura Test", lambda: _test_api_async("e-Fatura", app.integrations.test_efatura_connection), "teal", width=120).pack(side="left", padx=3)

    # 3. Çoklu Bilgisayar / Yerel Ağ (LAN) Sunucusu & Paylaşılan DB Yolu
    lbox = app._card(scroll, 12, COLORS["purple"]); lbox.pack(fill="x", pady=5, padx=4)
    app._lbl(lbox, "🌍 Çoklu Bilgisayar — Yerel Ağ (LAN) Canlı Paylaşım & Paylaşılan Veritabanı", 13.5, True, "purple").pack(anchor="w", padx=12, pady=(8, 4))
    lr1 = app._row(lbox); lr1.pack(fill="x", padx=12, pady=2)
    app._lbl(lr1, f"Yerel IP: {get_local_lan_ip()} | Port:", 11.5, True).pack(side="left", padx=(0, 4))
    app.lan_port_e = ctk.CTkEntry(lr1, width=68); app.lan_port_e.insert(0, str(app.lan_server.port)); app.lan_port_e.pack(side="left", padx=(0, 8))
    app.lan_status_lbl = app._lbl(lr1, "", 11.5, True, "text_muted")
    app.lan_status_lbl.pack(side="left", fill="x", expand=True, padx=4)

    def _refresh_lan_lbl() -> None:
        if app.lan_server.is_running:
            app.lan_status_lbl.configure(text=f"🟢 AÇIK: {app.lan_server.url}/?token={app.lan_server.token}", text_color=COLORS["success"])
            app.lan_toggle_btn.configure(text="⏹ LAN Sunucusunu Durdur", fg_color=COLORS["danger"])
        else:
            app.lan_status_lbl.configure(text=f"⚪ KAPALI (Token: {app.lan_server.token})", text_color=COLORS["text_muted"])
            app.lan_toggle_btn.configure(text="▶ LAN Sunucusunu Başlat", fg_color=COLORS["success"])

    def _toggle_lan() -> None:
        try:
            if app.lan_server.is_running:
                app.lan_server.stop()
            else:
                url = app.lan_server.start(int(app.lan_port_e.get() or "8765"))
                app.db.log_audit(*app._actor, "Canlı Entegrasyon", "LAN Sunucu", f"Yerel ağ sunucusu başlatıldı: {url}")
            _refresh_lan_lbl()
        except Exception as exc:
            messagebox.showerror("LAN Sunucu Hatası", str(exc))

    def _copy_lan_url() -> None:
        u = f"{app.lan_server.url}/?token={app.lan_server.token}"
        app.clipboard_clear(); app.clipboard_append(u)
        messagebox.showinfo("Kopyalandı", f"Yerel ağ canlı erişim bağlantısı panoya kopyalandı:\n{u}")

    lr2 = app._row(lbox); lr2.pack(fill="x", padx=12, pady=(4, 4))
    app.lan_toggle_btn = app._btn(lr2, "▶ LAN Sunucusunu Başlat", _toggle_lan, "success", width=185)
    app.lan_toggle_btn.pack(side="left", padx=(0, 6))
    app._btn(lr2, "📋 Bağlantıyı Kopyala", _copy_lan_url, "muted", width=145).pack(side="left", padx=(0, 6))
    app._btn(lr2, "🔑 Yeni Token", lambda: (app.lan_server.regenerate_token(), _refresh_lan_lbl()), "muted", width=105).pack(side="left")
    _refresh_lan_lbl()

    dbcfg = load_db_config()
    lr3 = app._row(lbox); lr3.pack(fill="x", padx=12, pady=(4, 8))
    app._lbl(lr3, "Paylaşılan Ağ DB (WAL):", 11, True).pack(side="left", padx=(0, 6))
    app.shared_db_e = ctk.CTkEntry(lr3, placeholder_text="Boş bırakılırsa yerel stok_takip.db kullanılır (örn. \\\\SERVER\\Paylasim\\stok_takip.db)")
    if dbcfg["mode"] == "shared" and dbcfg["db_path"]:
        app.shared_db_e.insert(0, dbcfg["db_path"])
    app.shared_db_e.pack(side="left", fill="x", expand=True, padx=(0, 6))

    def _pick_shared_db() -> None:
        p = filedialog.asksaveasfilename(title="Paylaşılan Ağ Veritabanı Dosyası Seçin", defaultextension=".db", initialfile="stok_takip.db", filetypes=[("SQLite DB", "*.db")])
        if p:
            app._set_e(app.shared_db_e, p)

    def _save_shared_db() -> None:
        p = app.shared_db_e.get().strip()
        save_db_config("shared" if p else "local", p)
        messagebox.showinfo("Kaydedildi", f"Veritabanı konumu {'Paylaşılan: ' + p if p else 'Yerel varsayılan'} olarak ayarlandı.\nDeğişiklik bir sonraki açılışta geçerli olur.")

    app._btn(lr3, "📂 Seç", _pick_shared_db, "muted", width=66).pack(side="left", padx=2)
    app._btn(lr3, "💾 Kaydet", _save_shared_db, "purple", width=86).pack(side="left", padx=2)

    # 4. Sistem Hata Günlüğü & .EXE Paketleme Bilgisi
    tbox = app._card(scroll, 12); tbox.pack(fill="x", pady=5, padx=4)
    app._lbl(tbox, "🛠️ Sistem Hata Günlüğü (logs/app.log), Testler & Tek Tıkla .EXE Paketleme", 13.5, True).pack(anchor="w", padx=12, pady=(8, 4))
    app._lbl(tbox, "Hata kayıtlarını inceleyebilir veya proje klasöründeki build_exe.bat dosyasıyla tek tıkla bağımsız Windows .EXE kurulumu üretebilirsiniz.", 11, False, "text_muted").pack(anchor="w", padx=12, pady=(0, 6))
    tr = app._row(tbox); tr.pack(anchor="w", padx=12, pady=(0, 10))
    app._btn(tr, "📋 Hata Günlüğünü Görüntüle (app.log)", lambda: AppLogViewerDialog(app), "primary", width=240).pack(side="left", padx=(0, 8))
    app._btn(tr, "📦 .EXE Oluşturma Rehberi", lambda: messagebox.showinfo(
        "Tek Tıkla Windows .EXE Paketleme",
        f"Proje klasöründe hazır paketleme betikleri oluşturuldu:\n\n"
        f"1) Çift tıklayın: build_exe.bat\n"
        f"veya terminalden çalıştırın:\n"
        f"   pip install pyinstaller\n"
        f"   python build_exe.py\n\n"
        f"Çıktı klasörü: {os.path.join(app.project_dir, 'dist', 'YEK_Stok_Takip')}\n"
        f"Otomatik testler için: python -m unittest discover tests -v",
    ), "success", width=185).pack(side="left")


class RegisterDialog(_ProModal):
    """Tüm kimlik ve şirket alanlarını zorunlu tutan kurumsal üye kayıt penceresi."""

    def __init__(self, app: Any, on_success: Optional[Callable[[Dict[str, Any]], None]] = None) -> None:
        super().__init__(app, "📝 Yeni Hesap & Şirket Kaydı", 640, 620, True)
        self.on_success = on_success

        hdr = app._card(self, 12); hdr.pack(fill="x", padx=14, pady=(12, 6))
        app._lbl(hdr, "📝 Bireysel / Kurumsal Üye & İşletme Kaydı", 15, True, "primary").pack(anchor="w", padx=12, pady=(8, 2))
        app._lbl(
            hdr,
            "Bireysel/Şahıs kayıtlarında 11 haneli TCKN, Limited/A.Ş. kurumsal kayıtlarında 10 haneli VKN ile şirket bilgileri zorunludur.",
            11, False, "text_muted", wraplength=580, justify="left",
        ).pack(anchor="w", padx=12, pady=(0, 8))

        scroll = ctk.CTkScrollableFrame(self, fg_color=COLORS["surface"], corner_radius=10, border_width=1, border_color=COLORS["border"])
        scroll.pack(fill="both", expand=True, padx=14, pady=(0, 6))
        scroll.grid_columnconfigure((0, 1), weight=1)

        acct_cell = app._row(scroll); acct_cell.grid(row=0, column=0, columnspan=2, sticky="ew", padx=8, pady=(6, 4))
        app._lbl(acct_cell, "Hesap Türü *:", 11.5, True).pack(side="left", padx=(0, 8))
        self.acct_var = ctk.StringVar(value=ACCOUNT_TYPES[0])
        ctk.CTkOptionMenu(acct_cell, values=list(ACCOUNT_TYPES), variable=self.acct_var, width=260, command=self._on_acct_change).pack(side="left")

        self._fields: Dict[str, Any] = {}
        self._labels: Dict[str, Any] = {}
        pairs = [
            (("full_name", "Yetkili Ad Soyad *", "Örn: Ahmet Yılmaz", ""), ("tc_no", "TCKN / VKN (11 Haneli TCKN) *", "11 haneli TC Kimlik No", "")),
            (("email", "E-posta Adresi *", "ornek@sirket.com", ""), ("phone", "Telefon Numarası *", "05XX XXX XX XX", "")),
            (("username", "Kullanıcı Adı *", "En az 3 krk, boşluksuz", ""), ("company_name", "Şirket / İşletme Adı *", "Örn: Yıldız Ticaret Ltd. Şti.", "")),
            (("password", "Şifre (En Az 6 Krk) *", "Güçlü şifre belirleyin", "•"), ("password_confirm", "Şifre Tekrar *", "Şifreyi tekrar girin", "•")),
        ]
        for r_idx, pair in enumerate(pairs, start=1):
            for c_idx, (key, label, ph, show_ch) in enumerate(pair):
                cell = app._row(scroll)
                cell.grid(row=r_idx, column=c_idx, sticky="ew", padx=8, pady=5)
                lbl_w = app._lbl(cell, label, 11.5, True)
                lbl_w.pack(anchor="w", pady=(0, 2))
                self._labels[key] = lbl_w
                kw: Dict[str, Any] = {"placeholder_text": ph, "height": 34}
                if show_ch:
                    kw["show"] = show_ch
                ent = ctk.CTkEntry(cell, **kw)
                ent.pack(fill="x")
                self._fields[key] = ent

        addr_box = app._row(scroll); addr_box.grid(row=5, column=0, columnspan=2, sticky="ew", padx=8, pady=5)
        app._lbl(addr_box, "Şirket Adresi (Açık Adres) *", 11.5, True).pack(anchor="w", pady=(0, 2))
        self.addr_txt = ctk.CTkTextbox(addr_box, height=58, fg_color=COLORS["surface_alt"], border_width=1, border_color=COLORS["border"], font=ui_font(11.5))
        self.addr_txt.pack(fill="x")

        desc_box = app._row(scroll); desc_box.grid(row=6, column=0, columnspan=2, sticky="ew", padx=8, pady=(5, 10))
        app._lbl(desc_box, "Şirket Tarifi / Faaliyet Alanı *", 11.5, True).pack(anchor="w", pady=(0, 2))
        self.desc_txt = ctk.CTkTextbox(desc_box, height=64, fg_color=COLORS["surface_alt"], border_width=1, border_color=COLORS["border"], font=ui_font(11.5))
        self.desc_txt.pack(fill="x")

        self.err_lbl = app._lbl(self, "", 11.5, True, "danger", wraplength=590, justify="left")
        self.err_lbl.pack(anchor="w", padx=18, pady=(0, 4))

        bbar = app._row(self); bbar.pack(fill="x", padx=14, pady=(0, 12))
        app._btn(bbar, "✅ Kayıt Ol ve Giriş Yap", self._submit, "success", width=210, height=36).pack(side="left", padx=3)
        app._btn(bbar, "İptal", self.destroy, "muted", width=100, height=36).pack(side="right", padx=3)
        self._fields["full_name"].focus_set()

    def _on_acct_change(self, val: str) -> None:
        is_corp = "Kurumsal" in str(val)
        self._labels["tc_no"].configure(text="TCKN / VKN (10 Haneli VKN) *" if is_corp else "TCKN / VKN (11 Haneli TCKN) *")
        self._fields["tc_no"].configure(placeholder_text="10 haneli Vergi Kimlik No (VKN)" if is_corp else "11 haneli TC Kimlik No")
        self._labels["company_name"].configure(text="Şirket Unvanı (Ltd. / A.Ş.) *" if is_corp else "Şirket / İşletme Adı *")

    def _submit(self) -> None:
        self.err_lbl.configure(text="")
        payload = {k: w.get().strip() if k not in ("password", "password_confirm") else w.get() for k, w in self._fields.items()}
        payload["account_type"] = self.acct_var.get()
        payload["company_address"] = self.addr_txt.get("1.0", "end").strip()
        payload["company_description"] = self.desc_txt.get("1.0", "end").strip()
        try:
            user = self.app.db.register_user(payload)
            self.destroy()
            messagebox.showinfo(
                "Kayıt Tamamlandı",
                f"Hoş geldiniz, {user['full_name']}!\n\n"
                f"Şirket: {user.get('company_name', '-')}\n"
                f"Kullanıcı Adı: {user['username']} ({user['role']})\n\n"
                "Hesabınız başarıyla oluşturuldu, oturumunuz açılıyor.",
            )
            if self.on_success:
                self.on_success(user)
        except Exception as exc:
            self.err_lbl.configure(text=f"⚠️ {exc}")


class UserDetailDialog(_ProModal):
    """Admin Panelinde kayıtlı üyenin tüm kimlik ve şirket bilgilerini gösterir."""

    def __init__(self, app: Any, user: Dict[str, Any]) -> None:
        super().__init__(app, f"👤 Üye & Şirket Bilgileri — {user.get('username', '')}", 540, 460, True)
        box = ctk.CTkScrollableFrame(self, fg_color=COLORS["surface"], corner_radius=10, border_width=1, border_color=COLORS["border"])
        box.pack(fill="both", expand=True, padx=14, pady=(12, 8))
        rows = [
            ("Ad Soyad", user.get("full_name") or "-"),
            ("Kullanıcı Adı / Rol", f"{user.get('username', '-')}  ({user.get('role', '-')})  —  {'Aktif' if user.get('is_active') else 'Pasif'}"),
            ("Hesap Türü", user.get("account_type") or "Bireysel / Şahıs"),
            ("TCKN / VKN", f"{user.get('tc_no') or '-'} ({'10 Haneli VKN' if len(str(user.get('tc_no') or '')) == 10 else '11 Haneli TCKN'})" if user.get("tc_no") else "-"),
            ("E-posta", user.get("email") or "-"),
            ("Telefon", user.get("phone") or "-"),
            ("Şirket / İşletme Adı", user.get("company_name") or "-"),
            ("Şirket Adresi", user.get("company_address") or "-"),
            ("Şirket Tarifi / Faaliyet", user.get("company_description") or "-"),
            ("Kayıt Tarihi", user.get("created_at") or "-"),
            ("Son Giriş", user.get("last_login") or "-"),
        ]
        for lbl, val in rows:
            r = ctk.CTkFrame(box, fg_color=COLORS["surface_alt"], corner_radius=8)
            r.pack(fill="x", padx=6, pady=3)
            app._lbl(r, f"{lbl}:", 11.5, True, "primary", width=165, anchor="w").pack(side="left", padx=(10, 6), pady=6)
            app._lbl(r, str(val), 11.5, False, "text", wraplength=310, justify="left", anchor="w").pack(side="left", fill="x", expand=True, padx=(0, 10), pady=6)
        app._btn(self, "Kapat", self.destroy, "muted", width=105).pack(pady=(0, 12))
