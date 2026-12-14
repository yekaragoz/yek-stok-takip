# -*- coding: utf-8 -*-
"""StokPro Kurumsal v4.0 — PDF, Excel, CSV, Barkod, QR, Etiket, e-Fatura/e-İrsaliye (PDF & XML) ve Pazaryeri."""

from __future__ import annotations

import csv
import io
import json
import os
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

import barcode
try:
    import matplotlib
except ImportError:
    matplotlib = None  # type: ignore[assignment]
import openpyxl
import qrcode
from barcode.writer import ImageWriter
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors as rl_colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image as RLImage
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from models import format_currency, format_date_tr, format_qty, format_qty_with_unit

_PDF_FONTS_READY: Optional[Tuple[str, str]] = None


def _find_ttf_pair() -> Tuple[Optional[str], Optional[str]]:
    mpl_ttf = os.path.join(matplotlib.get_data_path(), "fonts", "ttf") if matplotlib is not None else ""
    candidates = [
        (r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\segoeuib.ttf"),
        (r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\arialbd.ttf"),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ]
    if mpl_ttf:
        candidates.insert(2, (os.path.join(mpl_ttf, "DejaVuSans.ttf"), os.path.join(mpl_ttf, "DejaVuSans-Bold.ttf")))
    for reg, bold in candidates:
        if os.path.isfile(reg):
            return reg, bold if os.path.isfile(bold) else reg
    return None, None


def _get_pdf_fonts() -> Tuple[str, str]:
    global _PDF_FONTS_READY
    if _PDF_FONTS_READY is not None:
        return _PDF_FONTS_READY
    reg_path, bold_path = _find_ttf_pair()
    if reg_path:
        try:
            pdfmetrics.registerFont(TTFont("StokTR", reg_path))
            pdfmetrics.registerFont(TTFont("StokTR-Bold", bold_path or reg_path))
            _PDF_FONTS_READY = ("StokTR", "StokTR-Bold")
            return _PDF_FONTS_READY
        except Exception:
            pass
    _PDF_FONTS_READY = ("Helvetica", "Helvetica-Bold")
    return _PDF_FONTS_READY


def _load_pil_font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    reg_path, bold_path = _find_ttf_pair()
    target = (bold_path if bold else reg_path) or reg_path
    if target:
        try:
            return ImageFont.truetype(target, size)
        except Exception:
            pass
    return ImageFont.load_default()


# ------------------------------------------------------------------
# CSV ve Excel Dışa Aktarma
# ------------------------------------------------------------------
def export_to_csv(filepath: str, headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> None:
    with open(filepath, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(list(headers))
        for r in rows:
            writer.writerow(list(r))


def export_to_excel(
    filepath: str, title: str, headers: Sequence[str], rows: Sequence[Sequence[Any]], sheet_name: str = "Rapor",
) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_name[:31]

    title_font = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    body_font = Font(name="Calibri", size=10, color="0F172A")
    title_fill = PatternFill("solid", fgColor="1E3A8A")
    header_fill = PatternFill("solid", fgColor="2563EB")
    zebra_fill = PatternFill("solid", fgColor="F1F5F9")
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    col_count = max(len(headers), 1)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=col_count)
    c1 = ws.cell(row=1, column=1, value=f"{title}  |  Oluşturma: {datetime.now().strftime('%d.%m.%Y %H:%M')}")
    c1.font = title_font
    c1.fill = title_fill
    c1.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 28

    for c_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=2, column=c_idx, value=str(h))
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border
    ws.row_dimensions[2].height = 22

    for r_idx, row in enumerate(rows, start=3):
        for c_idx, val in enumerate(row, start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.font = body_font
            cell.border = border
            cell.alignment = Alignment(horizontal="left", vertical="center")
            if r_idx % 2 == 1:
                cell.fill = zebra_fill

    for c_idx in range(1, col_count + 1):
        max_len = len(str(headers[c_idx - 1])) if c_idx <= len(headers) else 10
        for r_idx in range(3, len(rows) + 3):
            val = ws.cell(row=r_idx, column=c_idx).value
            if val is not None:
                max_len = max(max_len, len(str(val)))
        ws.column_dimensions[get_column_letter(c_idx)].width = min(max_len + 4, 42)
    ws.freeze_panes = "A3"
    wb.save(filepath)


# ------------------------------------------------------------------
# Barkod PNG, QR Kod PNG ve Yazdırılabilir Ürün Etiketi PDF
# ------------------------------------------------------------------
def build_qr_payload(product: Dict[str, Any]) -> str:
    price_incl = float(product.get("sale_price", 0)) * (1.0 + float(product.get("vat_rate", 20)) / 100.0)
    parts = [
        "STOKPRO",
        f"SKU:{product.get('sku', '-')}",
        f"BARKOD:{product.get('barcode', '-')}",
        f"AD:{product.get('name', '-')}",
        f"FIYAT:{price_incl:.2f}TL",
    ]
    if product.get("lot_number"):
        parts.append(f"LOT:{product['lot_number']}")
    if product.get("expiry_date"):
        parts.append(f"SKT:{format_date_tr(product['expiry_date'])}")
    return "|".join(parts)


def generate_barcode_image(product: Dict[str, Any], filepath: Optional[str] = None) -> Image.Image:
    code_val = str(product.get("barcode", "")).strip() or "00000000"
    code128 = barcode.get("code128", code_val, writer=ImageWriter())
    buf = io.BytesIO()
    code128.write(buf, options={"module_width": 0.32, "module_height": 14.0, "font_size": 10, "text_distance": 4.0, "quiet_zone": 4.0})
    buf.seek(0)
    with Image.open(buf) as raw_img:
        bc_img = raw_img.convert("RGB")

    w = max(bc_img.width + 40, 420)
    h = bc_img.height + 92
    card = Image.new("RGB", (w, h), "white")
    draw = ImageDraw.Draw(card)
    f_bold = _load_pil_font(16, bold=True)
    f_sm = _load_pil_font(12, bold=False)

    title = f"{product.get('name', '')[:38]}"
    price_incl = float(product.get("sale_price", 0)) * (1.0 + float(product.get("vat_rate", 20)) / 100.0)
    sub = f"SKU: {product.get('sku', '-')}  |  {product.get('brand', '')} {product.get('variant', '')}".strip(" |")
    draw.rectangle([1, 1, w - 2, h - 2], outline="#CBD5E1", width=2)
    draw.text((16, 10), title, fill="#0F172A", font=f_bold)
    draw.text((16, 34), sub[:54], fill="#475569", font=f_sm)
    card.paste(bc_img, ((w - bc_img.width) // 2, 54))
    draw.text((16, h - 26), f"KDV Dahil: {format_currency(price_incl)}", fill="#1D4ED8", font=f_bold)
    if filepath:
        card.save(filepath, "PNG")
    return card


def generate_qr_image(product: Dict[str, Any], filepath: Optional[str] = None) -> Image.Image:
    qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=6, border=2)
    qr.add_data(build_qr_payload(product))
    qr.make(fit=True)
    qr_img = qr.make_image(fill_color="#0F172A", back_color="white").convert("RGB")
    qr_img = qr_img.resize((210, 210), Image.Resampling.NEAREST)

    w, h = 320, 300
    card = Image.new("RGB", (w, h), "white")
    draw = ImageDraw.Draw(card)
    f_bold = _load_pil_font(14, bold=True)
    f_sm = _load_pil_font(11, bold=False)

    draw.rectangle([1, 1, w - 2, h - 2], outline="#CBD5E1", width=2)
    draw.text((14, 10), str(product.get("name", ""))[:32], fill="#0F172A", font=f_bold)
    draw.text((14, 30), f"SKU: {product.get('sku', '-')}  |  Barkod: {product.get('barcode', '-')}", fill="#475569", font=f_sm)
    card.paste(qr_img, ((w - 210) // 2, 52))
    price_incl = float(product.get("sale_price", 0)) * (1.0 + float(product.get("vat_rate", 20)) / 100.0)
    draw.text((14, 270), f"Fiyat (KDV Dahil): {format_currency(price_incl)}", fill="#1D4ED8", font=f_bold)
    if filepath:
        card.save(filepath, "PNG")
    return card


def export_product_label_pdf(filepath: str, company_name: str, product: Dict[str, Any], copies: int = 4) -> None:
    """Yazdırmaya hazır Barkod + QR kodlu ürün etiketi PDF sayfası oluşturur."""
    reg, bold = _get_pdf_fonts()
    bc_pil = generate_barcode_image(product)
    qr_pil = generate_qr_image(product)

    bc_buf, qr_buf = io.BytesIO(), io.BytesIO()
    bc_pil.save(bc_buf, format="PNG")
    qr_pil.save(qr_buf, format="PNG")

    doc = SimpleDocTemplate(filepath, pagesize=A4, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm)
    st_co = ParagraphStyle("lbl_co", fontName=bold, fontSize=8, textColor=rl_colors.HexColor("#475569"))
    st_name = ParagraphStyle("lbl_nm", fontName=bold, fontSize=10, textColor=rl_colors.HexColor("#0F172A"), leading=12)
    st_meta = ParagraphStyle("lbl_mt", fontName=reg, fontSize=8, textColor=rl_colors.HexColor("#334155"), leading=10)
    st_price = ParagraphStyle("lbl_pr", fontName=bold, fontSize=11, textColor=rl_colors.HexColor("#1D4ED8"))

    price_incl = float(product.get("sale_price", 0)) * (1.0 + float(product.get("vat_rate", 20)) / 100.0)
    meta_parts = [f"SKU: {product.get('sku', '-')}", f"Barkod: {product.get('barcode', '-')}"]
    if product.get("brand"):
        meta_parts.append(f"Marka: {product['brand']}")
    if product.get("variant"):
        meta_parts.append(f"Varyant: {product['variant']}")
    if product.get("lot_number"):
        meta_parts.append(f"Lot: {product['lot_number']}")
    if product.get("expiry_date"):
        meta_parts.append(f"SKT: {format_date_tr(product['expiry_date'])}")

    def make_label_cell() -> Table:
        bc_img = RLImage(io.BytesIO(bc_buf.getvalue()), width=54 * mm, height=22 * mm)
        qr_img = RLImage(io.BytesIO(qr_buf.getvalue()), width=25 * mm, height=24 * mm)
        info_col = [
            Paragraph(company_name, st_co),
            Paragraph(str(product.get("name", "")), st_name),
            Paragraph(" | ".join(meta_parts), st_meta),
            Spacer(1, 2),
            Paragraph(f"KDV Dahil: {format_currency(price_incl)} (KDV %{int(product.get('vat_rate', 20))})", st_price),
        ]
        inner = Table([[info_col, qr_img], [bc_img, ""]], colWidths=[58 * mm, 28 * mm])
        inner.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.8, rl_colors.HexColor("#94A3B8")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (1, 0), (1, 0), "CENTER"),
            ("SPAN", (0, 1), (1, 1)),
            ("ALIGN", (0, 1), (1, 1), "CENTER"),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ]))
        return inner

    grid_rows = []
    n = max(1, min(copies, 8))
    row_pair = []
    for _ in range(n):
        row_pair.append(make_label_cell())
        if len(row_pair) == 2:
            grid_rows.append(row_pair)
            row_pair = []
    if row_pair:
        row_pair.append("")
        grid_rows.append(row_pair)

    outer = Table(grid_rows, colWidths=[92 * mm, 92 * mm])
    outer.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    doc.build([outer])


# ------------------------------------------------------------------
# Standart Kurumsal PDF Raporları
# ------------------------------------------------------------------
def export_table_report_pdf(
    filepath: str, company_name: str, title: str, subtitle: str,
    headers: Sequence[str], rows: Sequence[Sequence[Any]], col_widths: Optional[Sequence[float]] = None,
) -> None:
    reg, bold = _get_pdf_fonts()
    doc = SimpleDocTemplate(filepath, pagesize=landscape(A4), leftMargin=10 * mm, rightMargin=10 * mm, topMargin=12 * mm, bottomMargin=12 * mm)
    st_h = ParagraphStyle("rh", fontName=bold, fontSize=14, textColor=rl_colors.HexColor("#1E3A8A"), spaceAfter=4)
    st_sub = ParagraphStyle("rs", fontName=reg, fontSize=9, textColor=rl_colors.HexColor("#475569"), spaceAfter=8)
    st_cell = ParagraphStyle("rc", fontName=reg, fontSize=7.5, textColor=rl_colors.HexColor("#0F172A"), leading=9.5)
    st_hdr = ParagraphStyle("rcb", fontName=bold, fontSize=8, textColor=rl_colors.white, leading=10)

    story = [
        Paragraph(f"{company_name} — {title}", st_h),
        Paragraph(f"{subtitle}  |  Rapor Tarihi: {datetime.now().strftime('%d.%m.%Y %H:%M')}", st_sub),
    ]
    data = [[Paragraph(str(h), st_hdr) for h in headers]]
    for r in rows:
        data.append([Paragraph(str(c), st_cell) for c in r])
    if len(data) == 1:
        data.append([Paragraph("Kayıt bulunamadı.", st_cell)] + [""] * (len(headers) - 1))

    avail_w = 277 * mm
    widths = [w * mm for w in col_widths] if col_widths else [avail_w / max(len(headers), 1)] * len(headers)
    tbl = Table(data, colWidths=widths, repeatRows=1)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), rl_colors.HexColor("#1E3A8A")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [rl_colors.white, rl_colors.HexColor("#F8FAFC")]),
        ("GRID", (0, 0), (-1, -1), 0.35, rl_colors.HexColor("#CBD5E1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(tbl)
    doc.build(story)


def export_stock_report_pdf(filepath: str, company_name: str, products: List[Dict[str, Any]], stats: Dict[str, Any]) -> None:
    headers = ["SKU", "Barkod", "Ürün Adı", "Marka / Varyant", "Kategori", "KDV %", "Alış (Hariç)", "Satış (Dahil)", "Stok", "SKT", "Durum"]
    rows = []
    for p in products:
        sale_incl = float(p["sale_price"]) * (1.0 + float(p["vat_rate"]) / 100.0)
        mv = " / ".join(x for x in (p.get("brand", ""), p.get("variant", "")) if x) or "-"
        status = "KRİTİK" if float(p["quantity"]) <= float(p["critical_level"]) else "Normal"
        rows.append([
            p["sku"], p["barcode"], p["name"], mv, p["category"], f"%{int(p['vat_rate'])}",
            format_currency(p["purchase_price"]), format_currency(sale_incl),
            format_qty_with_unit(p["quantity"], p["unit"]), format_date_tr(p.get("expiry_date", "")), status,
        ])
    sub = (
        f"Toplam Çeşit: {stats['total_types']} | Toplam Stok: {format_qty(stats['total_qty'])} | "
        f"Maliyet Değeri: {format_currency(stats['total_cost'])} | Kritik Ürün: {stats['critical_count']}"
    )
    export_table_report_pdf(filepath, company_name, "Kurumsal Stok Durum Raporu", sub, headers, rows,
                            col_widths=[20, 26, 44, 34, 22, 13, 24, 24, 24, 22, 24])


def export_movement_slip_pdf(filepath: str, company_name: str, movement: Dict[str, Any]) -> None:
    reg, bold = _get_pdf_fonts()
    doc = SimpleDocTemplate(filepath, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=18 * mm, bottomMargin=18 * mm)
    styles = getSampleStyleSheet()
    st_h = ParagraphStyle("mh", parent=styles["Normal"], fontName=bold, fontSize=15, textColor=rl_colors.HexColor("#1E3A8A"), spaceAfter=6)
    st_p = ParagraphStyle("mp", parent=styles["Normal"], fontName=reg, fontSize=10, textColor=rl_colors.HexColor("#334155"), spaceAfter=10)
    st_b = ParagraphStyle("mb", parent=styles["Normal"], fontName=bold, fontSize=9.5, textColor=rl_colors.HexColor("#0F172A"))
    st_v = ParagraphStyle("mv", parent=styles["Normal"], fontName=reg, fontSize=9.5, textColor=rl_colors.HexColor("#0F172A"))

    rows = [
        ("Fiş No", f"HRK-{int(movement['id']):06d}"),
        ("Tarih / Saat", f"{format_date_tr(movement['movement_date'])}  {movement['movement_time']}"),
        ("İşlem Türü / Yön", f"{movement['movement_type']} ({movement.get('direction', '-')})"),
        ("Depo / Hedef Depo", f"{movement.get('warehouse_name', 'Ana Depo')}" + (f" -> {movement['target_warehouse_name']}" if movement.get("target_warehouse_name") else "")),
        ("Barkod", movement["barcode"]),
        ("Ürün Adı", movement["product_name"]),
        ("İşlem Miktarı", format_qty_with_unit(movement["quantity"], movement.get("unit", "Adet"))),
        ("Önceki / Yeni Toplam Stok", f"{format_qty(movement['previous_qty'], movement.get('unit', 'Adet'))} -> {format_qty(movement['new_qty'], movement.get('unit', 'Adet'))}"),
        ("Birim Alış / Satış (KDV Hariç)", f"{format_currency(movement.get('unit_cost', 0))} / {format_currency(movement.get('unit_sale', 0))}"),
        ("Lot / Seri No", f"{movement.get('lot_number') or '-'} / {movement.get('serial_number') or '-'}"),
        ("İşlemi Yapan", movement.get("username", "-")),
        ("Açıklama", movement.get("note", "-") or "-"),
    ]
    tbl = Table([[Paragraph(k, st_b), Paragraph(str(v), st_v)] for k, v in rows], colWidths=[62 * mm, 110 * mm])
    tbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, rl_colors.HexColor("#CBD5E1")),
        ("BACKGROUND", (0, 0), (0, -1), rl_colors.HexColor("#F1F5F9")),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
    ]))
    doc.build([
        Paragraph(f"{company_name}", st_h),
        Paragraph("STOK HAREKET FİŞİ", st_p),
        tbl,
        Spacer(1, 20),
        Paragraph("Teslim Eden: ________________________          Teslim Alan: ________________________", st_v),
    ])


def export_order_suggestions_pdf(filepath: str, company_name: str, suggestions: List[Dict[str, Any]]) -> None:
    headers = ["SKU", "Ürün Adı", "Tedarikçi", "Yetkili / Tel", "Mevcut", "Kritik", "Hedef", "Önerilen Sipariş", "Tahmini Tutar (KDV Dahil)", "Öncelik"]
    rows = []
    tot_incl = 0.0
    for s in suggestions:
        tot_incl += float(s["estimated_cost_incl"])
        contact = " / ".join(x for x in (s.get("supplier_contact", ""), s.get("supplier_phone", "")) if x) or "-"
        rows.append([
            s["sku"], s["name"], s["supplier"] or "-", contact,
            format_qty_with_unit(s["quantity"], s["unit"]), format_qty(s["critical_level"], s["unit"]),
            format_qty(s["target_level"], s["unit"]), format_qty_with_unit(s["suggested_qty"], s["unit"]),
            format_currency(s["estimated_cost_incl"]), s["urgency"],
        ])
    sub = f"Toplam Öneri Kalemi: {len(suggestions)} | Toplam Tahmini Maliyet (KDV Dahil): {format_currency(tot_incl)}"
    export_table_report_pdf(filepath, company_name, "Otomatik Sipariş Önerisi Raporu", sub, headers, rows,
                            col_widths=[22, 46, 36, 36, 22, 16, 16, 28, 35, 20])


# ------------------------------------------------------------------
# KDV Dökümlü e-Fatura ve e-İrsaliye Taslağı (PDF + UBL-TR XML)
# ------------------------------------------------------------------
def _group_vat_summary(items: List[Dict[str, Any]]) -> List[Tuple[float, float, float]]:
    bucket: Dict[float, List[float]] = {}
    for it in items:
        rate = float(it["vat_rate"])
        sub = round(float(it["unit_price_excl_vat"]) * float(it["quantity"]), 2)
        vat = round(float(it["vat_amount"]), 2)
        if rate not in bucket:
            bucket[rate] = [0.0, 0.0]
        bucket[rate][0] += sub
        bucket[rate][1] += vat
    return [(rate, round(vals[0], 2), round(vals[1], 2)) for rate, vals in sorted(bucket.items())]


def export_efatura_pdf(
    filepath: str, company_name: str, invoice: Dict[str, Any], items: List[Dict[str, Any]], doc_kind: str = "e-Fatura",
) -> None:
    """KDV oran dökümlü e-Fatura veya e-İrsaliye taslağı PDF üretir."""
    reg, bold = _get_pdf_fonts()
    doc = SimpleDocTemplate(filepath, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=14 * mm, bottomMargin=14 * mm)
    st_h = ParagraphStyle("ef_h", fontName=bold, fontSize=14, textColor=rl_colors.HexColor("#1E3A8A"), spaceAfter=2)
    st_sub = ParagraphStyle("ef_s", fontName=bold, fontSize=10, textColor=rl_colors.HexColor("#DC2626"), spaceAfter=8)
    st_b = ParagraphStyle("ef_b", fontName=bold, fontSize=8.5, textColor=rl_colors.HexColor("#0F172A"))
    st_v = ParagraphStyle("ef_v", fontName=reg, fontSize=8.5, textColor=rl_colors.HexColor("#0F172A"), leading=11)
    st_th = ParagraphStyle("ef_th", fontName=bold, fontSize=8, textColor=rl_colors.white)

    belge_no = invoice["invoice_no"].replace("EFAT", "EIRS") if doc_kind == "e-İrsaliye" else invoice["invoice_no"]
    party_label = "Alıcı / Müşteri" if invoice["doc_type"] == "Satış" else "Tedarikçi / Satıcı"

    meta_tbl = Table([
        [Paragraph(f"<b>Düzenleyen Firma:</b><br/>{company_name}<br/>Depo: {invoice.get('warehouse_name', 'Ana Depo')}", st_v),
         Paragraph(f"<b>Belge Türü:</b> {doc_kind} Taslağı ({invoice['doc_type']})<br/><b>Belge No:</b> {belge_no}<br/>"
                   f"<b>Tarih / Saat:</b> {format_date_tr(invoice['invoice_date'])} {invoice['invoice_time']}", st_v)],
        [Paragraph(f"<b>{party_label}:</b><br/>{invoice['party_name']}<br/><b>VKN / TCKN:</b> {invoice['party_tax_no']}", st_v),
         Paragraph(f"<b>Ödeme Yöntemi:</b> {invoice['payment_method']}<br/><b>Düzenleyen Kullanıcı:</b> {invoice['username']}", st_v)],
    ], colWidths=[91 * mm, 91 * mm])
    meta_tbl.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.7, rl_colors.HexColor("#94A3B8")),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, rl_colors.HexColor("#CBD5E1")),
        ("BACKGROUND", (0, 0), (-1, -1), rl_colors.HexColor("#F8FAFC")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
    ]))

    headers = ["#", "SKU / Barkod", "Mal / Hizmet Adı", "Miktar", "Birim Fiyat (Hariç)", "KDV %", "KDV Tutarı", "Toplam (Dahil)"]
    item_rows = [[Paragraph(h, st_th) for h in headers]]
    for idx, it in enumerate(items, start=1):
        item_rows.append([
            Paragraph(str(idx), st_v),
            Paragraph(f"{it['sku']}<br/>{it['barcode']}", st_v),
            Paragraph(str(it["product_name"]), st_v),
            Paragraph(format_qty_with_unit(it["quantity"], it["unit"]), st_v),
            Paragraph(format_currency(it["unit_price_excl_vat"]), st_v),
            Paragraph(f"%{int(it['vat_rate'])}", st_v),
            Paragraph(format_currency(it["vat_amount"]), st_v),
            Paragraph(format_currency(it["line_total"]), st_v),
        ])
    items_tbl = Table(item_rows, colWidths=[8 * mm, 30 * mm, 48 * mm, 20 * mm, 24 * mm, 13 * mm, 19 * mm, 20 * mm], repeatRows=1)
    items_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), rl_colors.HexColor("#1E3A8A")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [rl_colors.white, rl_colors.HexColor("#F8FAFC")]),
        ("GRID", (0, 0), (-1, -1), 0.4, rl_colors.HexColor("#CBD5E1")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))

    # KDV Oran Dökümü + Genel Toplamlar
    vat_rows = [[Paragraph("KDV Oranı", st_b), Paragraph("Matrah (KDV Hariç)", st_b), Paragraph("Hesaplanan KDV", st_b)]]
    for rate, matrah, vat_a in _group_vat_summary(items):
        vat_rows.append([Paragraph(f"%{int(rate)}", st_v), Paragraph(format_currency(matrah), st_v), Paragraph(format_currency(vat_a), st_v)])
    vat_tbl = Table(vat_rows, colWidths=[24 * mm, 34 * mm, 32 * mm])
    vat_tbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, rl_colors.HexColor("#CBD5E1")),
        ("BACKGROUND", (0, 0), (-1, 0), rl_colors.HexColor("#E2E8F0")),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))

    tot_tbl = Table([
        [Paragraph("Ara Toplam (KDV Hariç):", st_b), Paragraph(format_currency(invoice["subtotal_excl_vat"]), st_v)],
        [Paragraph("Toplam KDV:", st_b), Paragraph(format_currency(invoice["vat_total"]), st_v)],
        [Paragraph("GENEL TOPLAM (KDV Dahil):", st_b), Paragraph(f"<b>{format_currency(invoice['grand_total'])}</b>", st_b)],
    ], colWidths=[50 * mm, 34 * mm])
    tot_tbl.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, rl_colors.HexColor("#94A3B8")),
        ("BACKGROUND", (0, 2), (-1, 2), rl_colors.HexColor("#DBEAFE")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))

    bottom = Table([[vat_tbl, tot_tbl]], colWidths=[96 * mm, 86 * mm])
    bottom.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))

    story = [
        Paragraph(company_name, st_h),
        Paragraph(f"{doc_kind.upper()} TASLAĞI (MALİ DEĞERİ YOKTUR — ÖN İZLEME)", st_sub),
        meta_tbl, Spacer(1, 8), items_tbl, Spacer(1, 10), bottom, Spacer(1, 14),
    ]
    if doc_kind == "e-İrsaliye":
        story.append(Paragraph(
            f"<b>Sevk Tarihi:</b> {format_date_tr(invoice['invoice_date'])} &nbsp;&nbsp;|&nbsp;&nbsp; "
            "<b>Teslim Eden İmza:</b> ___________________ &nbsp;&nbsp;|&nbsp;&nbsp; "
            "<b>Teslim Alan İmza:</b> ___________________", st_v,
        ))
    doc.build(story)


def export_ubl_xml(
    filepath: str, company_name: str, invoice: Dict[str, Any], items: List[Dict[str, Any]], doc_kind: str = "e-Fatura",
) -> None:
    """UBL-TR yapısına uyumlu e-Fatura (Invoice) veya e-İrsaliye (DespatchAdvice) XML taslağı üretir."""
    is_despatch = doc_kind == "e-İrsaliye"
    root_tag = "DespatchAdvice" if is_despatch else "Invoice"
    belge_no = invoice["invoice_no"].replace("EFAT", "EIRS") if is_despatch else invoice["invoice_no"]

    root = ET.Element(root_tag, {
        "xmlns:cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
        "xmlns:cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    })
    ET.SubElement(root, "cbc:UBLVersionID").text = "2.1"
    ET.SubElement(root, "cbc:CustomizationID").text = "TR1.2"
    ET.SubElement(root, "cbc:ProfileID").text = "TEMELIRSALIYE" if is_despatch else "TICARIFATURA"
    ET.SubElement(root, "cbc:ID").text = belge_no
    ET.SubElement(root, "cbc:IssueDate").text = invoice["invoice_date"]
    ET.SubElement(root, "cbc:IssueTime").text = invoice["invoice_time"]
    ET.SubElement(root, "cbc:DocumentCurrencyCode").text = "TRY"
    ET.SubElement(root, "cbc:Note").text = f"{invoice['doc_type']} | Depo: {invoice.get('warehouse_name', 'Ana Depo')} | Ödeme: {invoice['payment_method']}"

    sup_wrap = ET.SubElement(root, "cac:DespatchSupplierParty" if is_despatch else "cac:AccountingSupplierParty")
    sup_party = ET.SubElement(sup_wrap, "cac:Party")
    ET.SubElement(ET.SubElement(sup_party, "cac:PartyName"), "cbc:Name").text = company_name

    cust_wrap = ET.SubElement(root, "cac:DeliveryCustomerParty" if is_despatch else "cac:AccountingCustomerParty")
    cust_party = ET.SubElement(cust_wrap, "cac:Party")
    ET.SubElement(ET.SubElement(cust_party, "cac:PartyIdentification"), "cbc:ID", {"schemeID": "VKN"}).text = invoice["party_tax_no"]
    ET.SubElement(ET.SubElement(cust_party, "cac:PartyName"), "cbc:Name").text = invoice["party_name"]

    if not is_despatch:
        tax_total = ET.SubElement(root, "cac:TaxTotal")
        ET.SubElement(tax_total, "cbc:TaxAmount", {"currencyID": "TRY"}).text = f"{float(invoice['vat_total']):.2f}"
        for rate, matrah, vat_a in _group_vat_summary(items):
            sub_el = ET.SubElement(tax_total, "cac:TaxSubtotal")
            ET.SubElement(sub_el, "cbc:TaxableAmount", {"currencyID": "TRY"}).text = f"{matrah:.2f}"
            ET.SubElement(sub_el, "cbc:TaxAmount", {"currencyID": "TRY"}).text = f"{vat_a:.2f}"
            ET.SubElement(sub_el, "cbc:Percent").text = f"{int(rate)}"
            cat = ET.SubElement(sub_el, "cac:TaxCategory")
            scheme = ET.SubElement(cat, "cac:TaxScheme")
            ET.SubElement(scheme, "cbc:Name").text = "KDV"
            ET.SubElement(scheme, "cbc:TaxTypeCode").text = "0015"

        mon = ET.SubElement(root, "cac:LegalMonetaryTotal")
        ET.SubElement(mon, "cbc:LineExtensionAmount", {"currencyID": "TRY"}).text = f"{float(invoice['subtotal_excl_vat']):.2f}"
        ET.SubElement(mon, "cbc:TaxExclusiveAmount", {"currencyID": "TRY"}).text = f"{float(invoice['subtotal_excl_vat']):.2f}"
        ET.SubElement(mon, "cbc:TaxInclusiveAmount", {"currencyID": "TRY"}).text = f"{float(invoice['grand_total']):.2f}"
        ET.SubElement(mon, "cbc:PayableAmount", {"currencyID": "TRY"}).text = f"{float(invoice['grand_total']):.2f}"

    line_tag = "cac:DespatchLine" if is_despatch else "cac:InvoiceLine"
    qty_tag = "cbc:DeliveredQuantity" if is_despatch else "cbc:InvoicedQuantity"
    for idx, it in enumerate(items, start=1):
        ln = ET.SubElement(root, line_tag)
        ET.SubElement(ln, "cbc:ID").text = str(idx)
        ET.SubElement(ln, qty_tag, {"unitCode": it["unit"]}).text = f"{float(it['quantity']):.3f}"
        if not is_despatch:
            sub_val = round(float(it["unit_price_excl_vat"]) * float(it["quantity"]), 2)
            ET.SubElement(ln, "cbc:LineExtensionAmount", {"currencyID": "TRY"}).text = f"{sub_val:.2f}"
            ltax = ET.SubElement(ln, "cac:TaxTotal")
            ET.SubElement(ltax, "cbc:TaxAmount", {"currencyID": "TRY"}).text = f"{float(it['vat_amount']):.2f}"
            lprice = ET.SubElement(ln, "cac:Price")
            ET.SubElement(lprice, "cbc:PriceAmount", {"currencyID": "TRY"}).text = f"{float(it['unit_price_excl_vat']):.2f}"
        item_el = ET.SubElement(ln, "cac:Item")
        ET.SubElement(item_el, "cbc:Name").text = str(it["product_name"])
        ET.SubElement(ET.SubElement(item_el, "cac:SellersItemIdentification"), "cbc:ID").text = str(it["sku"])
        ET.SubElement(ET.SubElement(item_el, "cac:StandardItemIdentification"), "cbc:ID").text = str(it["barcode"])

    ET.indent(root, space="  ")
    ET.ElementTree(root).write(filepath, encoding="utf-8", xml_declaration=True)


# ------------------------------------------------------------------
# Pazaryeri (Trendyol / Hepsiburada) CSV ve JSON Dışa/İçe Aktarma
# ------------------------------------------------------------------
def export_marketplace_csv(filepath: str, platform: str, feed_rows: List[Dict[str, Any]]) -> None:
    if platform == "Trendyol":
        headers = ["barcode", "stockCode", "title", "brand", "variant", "categoryName", "quantity", "salePrice", "vatRate", "status"]
    else:
        headers = ["merchantSku", "barcode", "productName", "brand", "variant", "category", "availableStock", "price", "vatRate", "status"]
    rows = []
    for r in feed_rows:
        if platform == "Trendyol":
            rows.append([r["barcode"], r["sku"], r["title"], r["brand"], r["variant"], r["category"], r["stock"], r["price_incl_vat"], int(r["vat_rate"]), r["status"]])
        else:
            rows.append([r["sku"], r["barcode"], r["title"], r["brand"], r["variant"], r["category"], r["stock"], r["price_incl_vat"], int(r["vat_rate"]), r["status"]])
    export_to_csv(filepath, headers, rows)


def export_marketplace_json(filepath: str, platform: str, feed_rows: List[Dict[str, Any]]) -> None:
    payload = {
        "platform": platform,
        "exportedAt": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "currency": "TRY",
        "items": [
            {
                "barcode": r["barcode"],
                "stockCode" if platform == "Trendyol" else "merchantSku": r["sku"],
                "title": r["title"],
                "brand": r["brand"],
                "variant": r["variant"],
                "quantity" if platform == "Trendyol" else "availableStock": r["stock"],
                "salePrice" if platform == "Trendyol" else "price": r["price_incl_vat"],
                "vatRate": int(r["vat_rate"]),
            }
            for r in feed_rows
        ],
    }
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def parse_marketplace_file(filepath: str) -> List[Dict[str, Any]]:
    """Trendyol veya Hepsiburada uyumlu CSV / JSON dosyasını standart eşitleme listesine çevirir."""
    ext = os.path.splitext(filepath)[1].lower()
    raw_items: List[Dict[str, Any]] = []
    if ext == ".json":
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)
        raw_items = data.get("items", data) if isinstance(data, dict) else data
        if not isinstance(raw_items, list):
            raise ValueError("JSON dosyası geçerli bir ürün listesi ('items') içermiyor.")
    elif ext == ".csv":
        with open(filepath, "r", encoding="utf-8-sig") as f:
            sample = f.read(2048)
            f.seek(0)
            delim = ";" if sample.count(";") >= sample.count(",") else ","
            raw_items = list(csv.DictReader(f, delimiter=delim))
    else:
        raise ValueError("Yalnızca .csv veya .json uzantılı pazaryeri dosyaları içe aktarılabilir.")

    normalized = []
    for row in raw_items:
        sku = row.get("stockCode") or row.get("merchantSku") or row.get("sku") or row.get("SKU") or ""
        barcode_val = row.get("barcode") or row.get("Barcode") or row.get("barkod") or ""
        stock_raw = row.get("quantity", row.get("availableStock", row.get("stock")))
        price_raw = row.get("salePrice", row.get("price", row.get("price_incl_vat")))
        stock_val = float(str(stock_raw).replace(",", ".")) if stock_raw not in (None, "") else None
        price_val = float(str(price_raw).replace(",", ".")) if price_raw not in (None, "") else None
        normalized.append({"sku": str(sku).strip(), "barcode": str(barcode_val).strip(), "stock": stock_val, "price_incl_vat": price_val})
    return normalized
