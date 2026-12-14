# -*- coding: utf-8 -*-
"""StokPro Kurumsal — Laptop Kamerası ile Canlı Barkod ve QR Kod Okuyucu Modülü (OpenCV + pyzbar)."""

from __future__ import annotations

import platform
import time
import tkinter as tk
from tkinter import messagebox
from typing import Any, Callable, Dict, List, Optional, Tuple

import customtkinter as ctk

from models import COLORS, ui_font


def check_scanner_dependencies() -> Tuple[bool, str, Any, Any]:
    """OpenCV (cv2) ve pyzbar kütüphanelerinin kurulu ve çalışır durumda olduğunu güvenli biçimde denetler."""
    try:
        import cv2  # type: ignore
    except Exception:
        return (
            False,
            "Kamera barkod/QR okuyucu için 'opencv-python' kütüphanesi kurulu değil.\n\n"
            "Kurulum komutu:\n  pip install opencv-python pyzbar",
            None,
            None,
        )

    try:
        from pyzbar import pyzbar  # type: ignore
    except FileNotFoundError:
        return (
            False,
            "pyzbar kurulu ancak Windows üzerinde ZBar sistem çalışma dosyası (VC++ Redistributable / libzbar) eksik.\n\n"
            "Çözüm:\n"
            "1) pip install opencv-python pyzbar\n"
            "2) Microsoft Visual C++ 2013/2015-2022 Redistributable (x64) paketini yükleyin.",
            cv2,
            None,
        )
    except OSError as exc:
        return (
            False,
            f"pyzbar barkod çözücü kütüphanesi başlatılamadı ({exc}).\n\n"
            "Kurulum / Onarım:\n  pip install --upgrade opencv-python pyzbar\n"
            "(Windows'ta Visual C++ Redistributable x64 gerekebilir.)",
            cv2,
            None,
        )
    except Exception:
        return (
            False,
            "Kamera barkod/QR okuyucu için 'pyzbar' kütüphanesi kurulu değil.\n\n"
            "Kurulum komutu:\n  pip install opencv-python pyzbar",
            cv2,
            None,
        )

    return True, "", cv2, pyzbar


def open_camera_capture(cv2_mod: Any, preferred_index: int = 0) -> Tuple[Optional[Any], str]:
    """Kullanılabilir web kamerasını açar; kamera yoksa çökmeden anlaşılır Türkçe uyarı döner."""
    indices: List[int] = []
    for idx in (preferred_index, 0, 1):
        if idx not in indices:
            indices.append(idx)

    is_windows = platform.system().lower() == "windows"
    for idx in indices:
        backends = [getattr(cv2_mod, "CAP_DSHOW", 700), getattr(cv2_mod, "CAP_ANY", 0)] if is_windows else [getattr(cv2_mod, "CAP_ANY", 0)]
        for backend in backends:
            cap = None
            try:
                cap = cv2_mod.VideoCapture(idx, backend)
                if cap is not None and cap.isOpened():
                    ok, frame = cap.read()
                    if ok and frame is not None:
                        return cap, ""
            except Exception:
                pass
            if cap is not None:
                try:
                    cap.release()
                except Exception:
                    pass

    return (
        None,
        "Bilgisayarda kullanılabilir bir kamera bulunamadı veya kamera şu anda başka bir uygulama tarafından kullanılıyor.\n\n"
        "Lütfen kamera bağlantınızı ve Windows kamera gizlilik izinlerini kontrol ediniz.",
    )


def decode_frame_codes(frame: Any, pyzbar_mod: Any) -> List[Dict[str, Any]]:
    """Verilen OpenCV karesindeki tüm barkod ve QR kodları çözümler."""
    results: List[Dict[str, Any]] = []
    if frame is None or pyzbar_mod is None:
        return results
    try:
        decoded = pyzbar_mod.decode(frame)
    except Exception:
        return results
    for obj in decoded:
        try:
            raw_text = obj.data.decode("utf-8", errors="replace").strip()
        except Exception:
            raw_text = str(obj.data).strip()
        if not raw_text:
            continue
        rect = obj.rect
        results.append({
            "data": raw_text,
            "type": str(getattr(obj, "type", "CODE") or "CODE"),
            "rect": (int(rect.left), int(rect.top), int(rect.width), int(rect.height)),
        })
    return results


class CameraScannerDialog(ctk.CTkToplevel):
    """CustomTkinter gömülü canlı kamera barkod ve QR kod okuma penceresi."""

    def __init__(
        self,
        parent: tk.Misc,
        cv2_mod: Any,
        pyzbar_mod: Any,
        cap: Any,
        on_detected: Callable[[str, str], None],
        title: str = "📷 Canlı Kamera Barkod / QR Okuyucu",
    ) -> None:
        super().__init__(parent)
        self._cv2 = cv2_mod
        self._pyzbar = pyzbar_mod
        self._cap = cap
        self._on_detected = on_detected
        self._running = True
        self._after_id: Optional[str] = None
        self._photo_ref: Optional[Any] = None
        self._last_code = ""
        self._last_read_ts = 0.0

        self.title(title)
        self.geometry("680x560")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self.configure(fg_color=COLORS["bg"])
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", lambda _e: self._close())

        hdr = ctk.CTkFrame(self, fg_color="transparent")
        hdr.pack(fill="x", padx=16, pady=(12, 6))
        ctk.CTkLabel(hdr, text="📷 Kameraya Barkod veya QR Kod Gösterin", font=ui_font(15, "bold"), text_color=COLORS["text"]).pack(side="left")
        self.auto_close_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(hdr, text="Okutunca otomatik kapat", variable=self.auto_close_var, font=ui_font(11.5)).pack(side="right")

        preview_card = ctk.CTkFrame(self, fg_color=COLORS["surface"], corner_radius=12, border_width=1, border_color=COLORS["border"])
        preview_card.pack(fill="both", expand=True, padx=16, pady=4)
        self.video_label = tk.Label(preview_card, bg="#0F172A", text="Kamera görüntüsü hazırlanıyor...", fg="#E2E8F0", font=("Segoe UI", 11))
        self.video_label.pack(fill="both", expand=True, padx=8, pady=8)

        foot = ctk.CTkFrame(self, fg_color="transparent")
        foot.pack(fill="x", padx=16, pady=(6, 12))
        self.status_lbl = ctk.CTkLabel(foot, text="Durum: Barkod veya QR kod aranıyor...", font=ui_font(12, "bold"), text_color=COLORS["primary"])
        self.status_lbl.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(foot, text="Kapat (Esc)", command=self._close, fg_color=COLORS["danger"], hover_color=COLORS["danger_hover"], width=110).pack(side="right")

        self._update_frame()

    def _update_frame(self) -> None:
        if not self._running or not self.winfo_exists():
            return
        try:
            ok, frame = self._cap.read()
        except Exception:
            ok, frame = False, None

        if not ok or frame is None:
            self.status_lbl.configure(text="Kamera görüntüsü alınamadı.", text_color=COLORS["danger"])
            self._after_id = self.after(150, self._update_frame)
            return

        codes = decode_frame_codes(frame, self._pyzbar)
        detected_item: Optional[Dict[str, Any]] = None
        for item in codes:
            x, y, w, h = item["rect"]
            self._cv2.rectangle(frame, (x, y), (x + w, y + h), (34, 197, 94), 3)
            label = f"{item['type']}: {item['data'][:32]}"
            self._cv2.putText(frame, label, (x, max(22, y - 10)), self._cv2.FONT_HERSHEY_SIMPLEX, 0.65, (34, 197, 94), 2)
            if detected_item is None:
                detected_item = item

        # OpenCV BGR -> PIL RGB -> Tkinter önizleme
        from PIL import Image, ImageTk

        rgb = self._cv2.cvtColor(frame, self._cv2.COLOR_BGR2RGB)
        img = Image.fromarray(rgb)
        img.thumbnail((630, 420))
        self._photo_ref = ImageTk.PhotoImage(image=img)
        self.video_label.configure(image=self._photo_ref, text="")

        if detected_item:
            now = time.monotonic()
            code_val = detected_item["data"]
            code_type = detected_item["type"]
            # Aynı kodu art arda milisaniye içinde tekrar tetiklemeyi önle
            if code_val != self._last_code or (now - self._last_read_ts) > 1.8:
                self._last_code = code_val
                self._last_read_ts = now
                self.status_lbl.configure(text=f"✅ Okundu ({code_type}): {code_val[:42]}", text_color=COLORS["success"])
                try:
                    self.bell()
                except Exception:
                    pass
                auto_close = bool(self.auto_close_var.get())
                if auto_close:
                    self._close()
                    self._on_detected(code_val, code_type)
                    return
                self._on_detected(code_val, code_type)

        self._after_id = self.after(30, self._update_frame)

    def _close(self) -> None:
        self._running = False
        if self._after_id:
            try:
                self.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass
            self._cap = None
        if self.winfo_exists():
            try:
                self.grab_release()
            except Exception:
                pass
            self.destroy()


def open_camera_scanner(
    parent: tk.Misc,
    on_detected: Callable[[str, str], None],
    title: str = "📷 Canlı Kamera Barkod / QR Okuyucu",
) -> Optional[CameraScannerDialog]:
    """Bağımlılık ve kamera kontrolü yaparak canlı barkod/QR tarayıcı penceresini açar; hata durumunda çökmeden uyarır."""
    ok, err_msg, cv2_mod, pyzbar_mod = check_scanner_dependencies()
    if not ok:
        messagebox.showwarning("Kamera Okuyucu Kullanılamıyor", err_msg, parent=parent)
        return None

    cap, cam_err = open_camera_capture(cv2_mod)
    if cap is None:
        messagebox.showwarning("Kamera Bulunamadı", cam_err, parent=parent)
        return None

    return CameraScannerDialog(parent, cv2_mod, pyzbar_mod, cap, on_detected, title=title)
