# -*- coding: utf-8 -*-
"""Yusuf Efe Karagöz'ün Stok Takip Programı — YEK Logo, Uygulama Simgesi (.ico) ve Marka Varlıkları.

Logo tamamen kodla (Pillow) çizilir; dosyalar yoksa ilk açılışta assets/ klasörüne otomatik üretilir.
"""

from __future__ import annotations

import os
import sys
import tempfile
from typing import Any, Dict, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from app_logger import get_app_root, get_logger

log = get_logger("branding")

BRAND_MONOGRAM = "YEK"
BRAND_TAGLINE = "STOK TAKİP"
BRAND_OWNER = "Yusuf Efe Karagöz"

LOGO_PNG_NAME = "yek_logo.png"
LOGO_PNG_256_NAME = "yek_logo_256.png"
LOGO_ICO_NAME = "yek_logo.ico"
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)

# Gece mavisi -> kraliyet mavisi -> turkuaz çapraz geçiş + altın vurgu
_GRAD_STOPS: Tuple[Tuple[float, Tuple[int, int, int]], ...] = (
    (0.0, (11, 31, 77)),
    (0.55, (29, 78, 216)),
    (1.0, (6, 182, 212)),
)
_GOLD = (251, 191, 36, 255)

_PATH_CACHE: Dict[str, str] = {}
_CTK_IMAGE_CACHE: Dict[int, Any] = {}


# ------------------------------------------------------------------
# Çizim yardımcıları
# ------------------------------------------------------------------
def _font(px: int, heavy: bool = True) -> ImageFont.FreeTypeFont:
    fonts_dir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    names = ("seguibl.ttf", "segoeuib.ttf", "arialbd.ttf", "bahnschrift.ttf") if heavy else ("segoeuib.ttf", "arialbd.ttf", "segoeui.ttf")
    for nm in names:
        for path in (os.path.join(fonts_dir, nm), nm):
            try:
                return ImageFont.truetype(path, px)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=px)
    except TypeError:
        return ImageFont.load_default()


def _lerp(a: Tuple[int, int, int], b: Tuple[int, int, int], t: float) -> Tuple[int, int, int]:
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))  # type: ignore[return-value]


def _diagonal_gradient(size: int) -> Image.Image:
    n = 256
    img = Image.new("RGB", (n, n))
    px = img.load()
    last = len(_GRAD_STOPS) - 2
    for y in range(n):
        for x in range(n):
            t = (x + y) / (2 * (n - 1))
            for i in range(len(_GRAD_STOPS) - 1):
                t0, c0 = _GRAD_STOPS[i]
                t1, c1 = _GRAD_STOPS[i + 1]
                if t <= t1 or i == last:
                    px[x, y] = _lerp(c0, c1, max(0.0, min(1.0, (t - t0) / (t1 - t0))))
                    break
    return img.resize((size, size), Image.BICUBIC)


def _tracked_width(text: str, font: ImageFont.FreeTypeFont, tracking: float) -> float:
    return sum(font.getlength(ch) for ch in text) + tracking * (len(text) - 1)


def _draw_tracked(draw: ImageDraw.ImageDraw, xy: Tuple[float, float], text: str, font: ImageFont.FreeTypeFont, fill: Any, tracking: float) -> None:
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=font, fill=fill)
        x += font.getlength(ch) + tracking


def _clip_alpha(layer: Image.Image, mask: Image.Image) -> Image.Image:
    layer.putalpha(ImageChops.multiply(layer.getchannel("A"), mask))
    return layer


# ------------------------------------------------------------------
# Logo
# ------------------------------------------------------------------
def render_logo(size: int = 1024, simple: bool = False) -> Image.Image:
    """YEK monogramlı logoyu çizer. simple=True küçük simgeler (16-48 px) için sadeleştirilmiş sürümdür."""
    S = int(size)
    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    m = round(S * 0.04)
    r = round(S * 0.225)
    box = (m, m, S - m - 1, S - m - 1)

    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle(box, radius=r, fill=255)

    if not simple:
        off = round(S * 0.012)
        shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        ImageDraw.Draw(shadow).rounded_rectangle((m, m + off, S - m - 1, S - m - 1 + off), radius=r, fill=(2, 6, 23, 110))
        canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(S * 0.015)))

    tile = _diagonal_gradient(S).convert("RGBA")
    tile.putalpha(mask)
    canvas.alpha_composite(tile)

    gloss = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(gloss).ellipse((-S * 0.25, -S * 0.62, S * 1.25, S * 0.42), fill=(255, 255, 255, 30 if simple else 34))
    canvas.alpha_composite(_clip_alpha(gloss, mask))

    if not simple:
        inset = round(S * 0.022)
        border = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        ImageDraw.Draw(border).rounded_rectangle(
            (m + inset, m + inset, S - m - 1 - inset, S - m - 1 - inset),
            radius=max(4, r - inset), outline=(255, 255, 255, 64), width=max(2, round(S * 0.006)),
        )
        canvas.alpha_composite(border)

    # --- YEK monogramı ---
    if simple:
        font = _font(round(S * 0.40))
        tracking = -S * 0.012
        _, t, _, b = font.getbbox(BRAND_MONOGRAM)
        tx = (S - _tracked_width(BRAND_MONOGRAM, font, tracking)) / 2
        ty = (S - (b - t)) / 2 - t
    else:
        font = _font(round(S * 0.36))
        tracking = -S * 0.008
        _, t, _, b = font.getbbox(BRAND_MONOGRAM)
        tx = (S - _tracked_width(BRAND_MONOGRAM, font, tracking)) / 2
        ty = S * 0.20 - t

    txt_shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    _draw_tracked(ImageDraw.Draw(txt_shadow), (tx, ty + S * 0.014), BRAND_MONOGRAM, font, (2, 6, 23, 125), tracking)
    canvas.alpha_composite(txt_shadow.filter(ImageFilter.GaussianBlur(max(1, S * 0.012))))

    # Harflere beyazdan açık maviye hafif dikey geçiş
    txt_mask = Image.new("L", (S, S), 0)
    _draw_tracked(ImageDraw.Draw(txt_mask), (tx, ty), BRAND_MONOGRAM, font, 255, tracking)
    fill = Image.new("RGBA", (S, S), (255, 255, 255, 255))
    vgrad = Image.linear_gradient("L").resize((S, S))
    tint = Image.new("RGBA", (S, S), (191, 219, 254, 255))
    fill = Image.composite(tint, fill, vgrad.point(lambda v: int(v * 0.55)))
    fill.putalpha(txt_mask)
    canvas.alpha_composite(fill)

    if simple:
        return canvas

    # --- Altın ayırıcı çizgi ---
    deco = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    dd = ImageDraw.Draw(deco)
    line_y, line_h = S * 0.575, max(2, S * 0.008)
    dd.rounded_rectangle((S * 0.32, line_y, S * 0.68, line_y + line_h), radius=line_h / 2, fill=(251, 191, 36, 210))

    # --- Yükselen stok çubukları + "STOK TAKİP" yazısı ---
    tag_font = _font(round(S * 0.072), heavy=False)
    tag_tracking = S * 0.010
    tag_w = _tracked_width(BRAND_TAGLINE, tag_font, tag_tracking)
    bar_w, gap = S * 0.044, S * 0.022
    heights = (0.060, 0.096, 0.134)
    bars_w = 3 * bar_w + 2 * gap
    spacing = S * 0.04
    x0 = (S - (bars_w + spacing + tag_w)) / 2
    base_y = S * 0.795
    for i, h in enumerate(heights):
        bx = x0 + i * (bar_w + gap)
        dd.rounded_rectangle((bx, base_y - S * h, bx + bar_w, base_y), radius=bar_w * 0.28, fill=_GOLD)
    _, tt, _, tb = tag_font.getbbox(BRAND_TAGLINE)
    _draw_tracked(dd, (x0 + bars_w + spacing, base_y - (tb - tt) - tt), BRAND_TAGLINE, tag_font, (255, 255, 255, 238), tag_tracking)
    canvas.alpha_composite(deco)
    return canvas


def generate_brand_assets(target_dir: str) -> Dict[str, str]:
    """Logo PNG (1024 & 256) ve çok boyutlu Windows .ico dosyasını üretir."""
    os.makedirs(target_dir, exist_ok=True)
    paths = {
        "png": os.path.join(target_dir, LOGO_PNG_NAME),
        "png_256": os.path.join(target_dir, LOGO_PNG_256_NAME),
        "ico": os.path.join(target_dir, LOGO_ICO_NAME),
    }
    big = render_logo(1024)
    big.save(paths["png"], format="PNG")
    base_256 = big.resize((256, 256), Image.LANCZOS)
    base_256.save(paths["png_256"], format="PNG")

    simple_src = render_logo(256, simple=True)
    extra = [simple_src.resize((s, s), Image.LANCZOS) for s in (16, 24, 32, 48)]
    extra += [big.resize((s, s), Image.LANCZOS) for s in (64, 128)]
    sizes = [(s, s) for s in ICO_SIZES]
    try:
        base_256.save(paths["ico"], format="ICO", sizes=sizes, append_images=extra)
    except TypeError:
        base_256.save(paths["ico"], format="ICO", sizes=sizes)
    log.info("YEK marka varlıkları üretildi: %s", target_dir)
    return paths


def _paths_in(folder: str) -> Dict[str, str]:
    return {
        "png": os.path.join(folder, LOGO_PNG_NAME),
        "png_256": os.path.join(folder, LOGO_PNG_256_NAME),
        "ico": os.path.join(folder, LOGO_ICO_NAME),
    }


def ensure_brand_assets() -> Dict[str, str]:
    """Logo dosyalarını bulur; yoksa assets/ klasörüne (yazılamazsa geçici klasöre) üretir."""
    if _PATH_CACHE and all(os.path.isfile(p) for p in _PATH_CACHE.values()):
        return dict(_PATH_CACHE)
    search = [os.path.join(get_app_root(), "assets")]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        search.append(os.path.join(meipass, "assets"))
    for folder in search:
        paths = _paths_in(folder)
        if all(os.path.isfile(p) for p in paths.values()):
            _PATH_CACHE.update(paths)
            return dict(paths)
    for folder in (os.path.join(get_app_root(), "assets"), os.path.join(tempfile.gettempdir(), "yek_stok_takip_assets")):
        try:
            paths = generate_brand_assets(folder)
            _PATH_CACHE.update(paths)
            return dict(paths)
        except Exception as exc:
            log.warning("Logo üretilemedi (%s): %s", folder, exc)
    return {}


# ------------------------------------------------------------------
# Arayüz entegrasyonu
# ------------------------------------------------------------------
def get_logo_ctk_image(px: int) -> Any:
    """Verilen piksel boyutunda (DPI ölçekli) CTkImage logo döndürür; hata olursa None."""
    if px in _CTK_IMAGE_CACHE:
        return _CTK_IMAGE_CACHE[px]
    try:
        import customtkinter as ctk

        paths = ensure_brand_assets()
        if not paths:
            return None
        src = Image.open(paths["png"]).convert("RGBA")
        img = ctk.CTkImage(light_image=src, dark_image=src, size=(px, px))
        _CTK_IMAGE_CACHE[px] = img
        return img
    except Exception as exc:
        log.warning("Logo görseli yüklenemedi: %s", exc)
        return None


def apply_window_icon(win: Any) -> None:
    """Pencere başlığı ve görev çubuğu simgesini YEK logosu yapar."""
    paths = ensure_brand_assets()
    if not paths:
        return
    if os.name == "nt":
        try:
            win.iconbitmap(paths["ico"])
        except Exception as exc:
            log.warning("Pencere simgesi ayarlanamadı: %s", exc)
    try:
        import tkinter as tk

        photo = tk.PhotoImage(master=win, file=paths["png_256"])
        win.iconphoto(False, photo)
        win._yek_icon_ref = photo
    except Exception:
        pass


def install_toplevel_icon_patch() -> None:
    """Tüm CTkToplevel pencerelerinin (diyaloglar, kamera, rehber) varsayılan CTk simgesi yerine YEK logosunu kullanmasını sağlar."""
    try:
        import customtkinter as ctk
    except Exception:
        return
    cls = ctk.CTkToplevel
    if getattr(cls, "_yek_icon_patched", False) or not hasattr(cls, "_windows_set_titlebar_icon"):
        return
    original = cls._windows_set_titlebar_icon

    def _patched(self: Any) -> None:
        paths = ensure_brand_assets()
        try:
            if paths and not getattr(self, "_iconbitmap_method_called", False):
                self.iconbitmap(paths["ico"])
                return
        except Exception:
            pass
        original(self)

    cls._windows_set_titlebar_icon = _patched
    cls._yek_icon_patched = True


def set_windows_app_id(app_id: str = "YusufEfeKaragoz.YEKStokTakip.4") -> None:
    """Windows görev çubuğunda Python simgesi yerine uygulama simgesinin görünmesini sağlar."""
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


if __name__ == "__main__":
    out = generate_brand_assets(os.path.join(get_app_root(), "assets"))
    print("Logo dosyaları üretildi:")
    for k, v in out.items():
        print(f"  {k}: {v}")
