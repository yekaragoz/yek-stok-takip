# -*- coding: utf-8 -*-
"""StokPro Kurumsal v4.5 — Gerçek Zamanlı (WebSocket + Çoklu Kaynak REST) Canlı Döviz Kuru Akış Motoru."""

from __future__ import annotations

import base64
import json
import os
import socket
import ssl
import struct
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any, Callable, Dict, Optional, Tuple

FX_SOURCES = (
    "Canlı Akış (WebSocket — Saliselik)",
    "Truncgil Finans (Canlı TR)",
    "Yahoo Finance (Küresel Forex)",
    "Binance Spot (7/24)",
    "Open ER-API (Küresel)",
    "Frankfurter (ECB)",
    "TCMB (Merkez Bankası)",
)

FX_INTERVALS = (
    ("Anlık Akış (WebSocket)", 0.25),
    ("1 Saniye", 1.0),
    ("3 Saniye", 3.0),
    ("5 Saniye", 5.0),
    ("15 Saniye", 15.0),
    ("30 Saniye", 30.0),
    ("60 Saniye", 60.0),
)
FX_INTERVAL_LABELS = tuple(label for label, _ in FX_INTERVALS)
FX_INTERVAL_MAP = {label: sec for label, sec in FX_INTERVALS}

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) StokPro/4.5"


def _http_get(url: str, timeout: float = 5.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept": "application/json,text/xml,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def _parse_tr_float(val: Any) -> float:
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace("$", "").replace("€", "").replace("₺", "").replace(" ", "")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    return float(s)


def _validate_rates(usd: float, eur: float) -> Tuple[float, float]:
    if not (1.0 < usd < 5000.0 and 1.0 < eur < 5000.0):
        raise ValueError(f"Geçersiz kur aralığı: USD={usd}, EUR={eur}")
    return round(usd, 4), round(eur, 4)


def fetch_truncgil(timeout: float = 4.5) -> Dict[str, Any]:
    data = json.loads(_http_get("https://finans.truncgil.com/v4/today.json", timeout))
    usd_o, eur_o = data.get("USD") or {}, data.get("EUR") or {}
    usd = _parse_tr_float(usd_o.get("Selling") or usd_o.get("Buying"))
    eur = _parse_tr_float(eur_o.get("Selling") or eur_o.get("Buying"))
    usd, eur = _validate_rates(usd, eur)
    return {
        "USD": usd, "EUR": eur, "source": "Truncgil Finans (TR)", "mode": "rest",
        "usd_change_pct": float(usd_o["Change"]) if usd_o.get("Change") is not None else None,
        "eur_change_pct": float(eur_o["Change"]) if eur_o.get("Change") is not None else None,
    }


def fetch_yahoo(timeout: float = 5.0) -> Dict[str, Any]:
    y_usd = json.loads(_http_get("https://query1.finance.yahoo.com/v8/finance/chart/USDTRY=X?interval=1m&range=1d", timeout))
    y_eur = json.loads(_http_get("https://query1.finance.yahoo.com/v8/finance/chart/EURTRY=X?interval=1m&range=1d", timeout))
    m_u = y_usd["chart"]["result"][0]["meta"]
    m_e = y_eur["chart"]["result"][0]["meta"]
    usd, eur = _validate_rates(float(m_u["regularMarketPrice"]), float(m_e["regularMarketPrice"]))
    prev_u, prev_e = float(m_u.get("chartPreviousClose") or usd), float(m_e.get("chartPreviousClose") or eur)
    return {
        "USD": usd, "EUR": eur, "source": "Yahoo Finance (Forex)", "mode": "rest",
        "usd_change_pct": round(((usd - prev_u) / prev_u) * 100.0, 2) if prev_u > 0 else None,
        "eur_change_pct": round(((eur - prev_e) / prev_e) * 100.0, 2) if prev_e > 0 else None,
    }


def fetch_binance_rest(timeout: float = 4.5) -> Dict[str, Any]:
    raw = json.loads(_http_get('https://api.binance.com/api/v3/ticker/price?symbols=%5B%22USDTTRY%22,%22EURUSDT%22%5D', timeout))
    mp = {item["symbol"]: float(item["price"]) for item in raw}
    usd = mp["USDTTRY"]
    eur = usd * mp["EURUSDT"]
    usd, eur = _validate_rates(usd, eur)
    return {"USD": usd, "EUR": eur, "source": "Binance Spot (7/24)", "mode": "rest", "usd_change_pct": None, "eur_change_pct": None}


def fetch_open_er(timeout: float = 5.0) -> Dict[str, Any]:
    data = json.loads(_http_get("https://open.er-api.com/v6/latest/USD", timeout))
    rates = data["rates"]
    usd = float(rates["TRY"])
    eur = usd / float(rates["EUR"])
    usd, eur = _validate_rates(usd, eur)
    return {"USD": usd, "EUR": eur, "source": "Open ER-API", "mode": "rest", "usd_change_pct": None, "eur_change_pct": None}


def fetch_frankfurter(timeout: float = 5.0) -> Dict[str, Any]:
    data = json.loads(_http_get("https://api.frankfurter.app/latest?from=USD&to=TRY,EUR", timeout))
    rates = data["rates"]
    usd = float(rates["TRY"])
    eur = usd / float(rates["EUR"])
    usd, eur = _validate_rates(usd, eur)
    return {"USD": usd, "EUR": eur, "source": "Frankfurter (ECB)", "mode": "rest", "usd_change_pct": None, "eur_change_pct": None}


def fetch_tcmb(timeout: float = 5.0) -> Dict[str, Any]:
    xml_txt = _http_get("https://www.tcmb.gov.tr/kurlar/today.xml", timeout)
    root = ET.fromstring(xml_txt)
    vals: Dict[str, float] = {}
    for cur in root.findall("Currency"):
        code = cur.attrib.get("CurrencyCode") or cur.attrib.get("Kod")
        if code in ("USD", "EUR"):
            el = cur.find("ForexSelling")
            if el is None or not (el.text or "").strip():
                el = cur.find("ForexBuying")
            if el is not None and (el.text or "").strip():
                vals[code] = _parse_tr_float(el.text)
    usd, eur = _validate_rates(vals["USD"], vals["EUR"])
    return {"USD": usd, "EUR": eur, "source": "TCMB (Merkez Bankası)", "mode": "rest", "usd_change_pct": None, "eur_change_pct": None}


_PROVIDER_MAP: Dict[str, Callable[[float], Dict[str, Any]]] = {
    "Truncgil Finans (Canlı TR)": fetch_truncgil,
    "Yahoo Finance (Küresel Forex)": fetch_yahoo,
    "Binance Spot (7/24)": fetch_binance_rest,
    "Open ER-API (Küresel)": fetch_open_er,
    "Frankfurter (ECB)": fetch_frankfurter,
    "TCMB (Merkez Bankası)": fetch_tcmb,
}
_FALLBACK_ORDER = (
    fetch_truncgil,
    fetch_binance_rest,
    fetch_yahoo,
    fetch_open_er,
    fetch_frankfurter,
    fetch_tcmb,
)


def fetch_live_fx_rates(preferred_source: str = FX_SOURCES[0], timeout: float = 4.5) -> Dict[str, Any]:
    """Seçilen gerçek kur kaynağından (hata halinde otomatik yedek kaynaklardan) anlık USD/TRY ve EUR/TRY çeker."""
    chain = []
    if preferred_source in _PROVIDER_MAP:
        chain.append(_PROVIDER_MAP[preferred_source])
    for fn in _FALLBACK_ORDER:
        if fn not in chain:
            chain.append(fn)
    errors = []
    for fn in chain:
        try:
            res = fn(timeout)
            now = datetime.now()
            res["fetched_at"] = now.strftime("%H:%M:%S.%f")[:-5]
            res["timestamp"] = time.time()
            return res
        except Exception as exc:
            errors.append(f"{fn.__name__}: {exc}")
    raise RuntimeError("Canlı döviz kuru kaynaklarına ulaşılamadı: " + " | ".join(errors[:3]))


class LiveFXStream:
    """
    Arka planda çalışan gerçek zamanlı döviz akış motoru.
    - 'Canlı Akış (WebSocket — Saliselik)' modunda ek kütüphane olmadan saf Python SSL/Socket RFC 6455
      WebSocket bağlantısıyla Binance canlı emir defteri (USDTTRY + EURUSDT) akışından saliselik tik alır;
      bağlantı koparsa veya başka kaynak seçilirse otomatik olarak çoklu REST kaynaklarına geçer.
    - Veritabanı kilitlenmesini önlemek için bellekte her tikte günceller, SQLite kaydını ise akıllıca seyreltir.
    """

    WS_HOST = "stream.binance.com"
    WS_PORT = 9443
    WS_PATH = "/stream?streams=usdttry@bookTicker/eurusdt@bookTicker"

    def __init__(
        self,
        finance_service: Any,
        on_update: Optional[Callable[[Dict[str, Any]], None]] = None,
        enabled: bool = True,
        source: str = FX_SOURCES[0],
        interval_label: str = FX_INTERVAL_LABELS[0],
    ) -> None:
        self.finance = finance_service
        self.on_update = on_update
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self.enabled: bool = bool(enabled)
        self.source: str = source if source in FX_SOURCES else FX_SOURCES[0]
        self.interval_label: str = interval_label if interval_label in FX_INTERVAL_MAP else FX_INTERVAL_LABELS[0]

        init_r = self.finance.get_exchange_rates()
        self._last_usd: float = float(init_r["USD"])
        self._last_eur: float = float(init_r["EUR"])
        self._last_db_save: float = 0.0
        self._last_db_rates: Tuple[float, float] = (self._last_usd, self._last_eur)
        self._tick_count: int = 0
        self._last_snapshot: Dict[str, Any] = {
            "USD": self._last_usd, "EUR": self._last_eur, "usd_dir": "flat", "eur_dir": "flat",
            "source": "Veritabanı", "mode": "cache", "connected": False, "enabled": self.enabled,
            "fetched_at": datetime.now().strftime("%H:%M:%S.0"), "tick_count": 0, "error": "",
            "changed": False, "usd_change_pct": None, "eur_change_pct": None,
        }

    def get_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._last_snapshot)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._wake_event.set()
        self._thread = threading.Thread(target=self._run_loop, name="StokPro-LiveFX", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()

    def configure(self, enabled: bool, source: str, interval_label: str) -> None:
        with self._lock:
            self.enabled = bool(enabled)
            if source in FX_SOURCES:
                self.source = source
            if interval_label in FX_INTERVAL_MAP:
                self.interval_label = interval_label
            self._last_snapshot["enabled"] = self.enabled
        self._wake_event.set()
        if not self.enabled:
            self._emit_snapshot(changed=False)

    def set_manual_rates(self, usd: float, eur: float) -> None:
        usd, eur = _validate_rates(usd, eur)
        with self._lock:
            self._last_usd, self._last_eur = usd, eur
            self._last_db_rates = (usd, eur)
            self._last_snapshot.update({
                "USD": usd, "EUR": eur, "usd_dir": "flat", "eur_dir": "flat",
                "source": "Manuel Sabit", "mode": "manual", "connected": False, "enabled": False,
                "fetched_at": datetime.now().strftime("%H:%M:%S.0"), "error": "",
            })
        self._emit_snapshot(changed=True)

    def force_refresh(self) -> Dict[str, Any]:
        """Tek seferlik anında canlı kur çekimi yapar ve tüm dinleyicileri tetikler."""
        with self._lock:
            src = self.source
        data = fetch_live_fx_rates(src, timeout=4.5)
        self._apply_tick(data["USD"], data["EUR"], data["source"], data.get("mode", "rest"),
                         data.get("usd_change_pct"), data.get("eur_change_pct"), force_persist=True)
        return self.get_snapshot()

    def _emit_snapshot(self, changed: bool) -> None:
        snap = self.get_snapshot()
        snap["changed"] = changed
        if self.on_update:
            try:
                self.on_update(snap)
            except Exception:
                pass

    def _apply_tick(
        self, usd: float, eur: float, source: str, mode: str,
        usd_chg: Optional[float] = None, eur_chg: Optional[float] = None, force_persist: bool = False,
    ) -> None:
        usd, eur = _validate_rates(usd, eur)
        now_t = time.time()
        with self._lock:
            prev_u, prev_e = self._last_usd, self._last_eur
            usd_dir = "up" if usd > prev_u + 1e-6 else ("down" if usd < prev_u - 1e-6 else self._last_snapshot.get("usd_dir", "flat"))
            eur_dir = "up" if eur > prev_e + 1e-6 else ("down" if eur < prev_e - 1e-6 else self._last_snapshot.get("eur_dir", "flat"))
            changed = abs(usd - prev_u) >= 0.0001 or abs(eur - prev_e) >= 0.0001
            self._last_usd, self._last_eur = usd, eur
            self._tick_count += 1
            self._last_snapshot.update({
                "USD": usd, "EUR": eur, "usd_dir": usd_dir, "eur_dir": eur_dir,
                "source": source, "mode": mode, "connected": True, "enabled": self.enabled,
                "fetched_at": datetime.now().strftime("%H:%M:%S.%f")[:-5],
                "tick_count": self._tick_count, "error": "",
                "usd_change_pct": usd_chg if usd_chg is not None else self._last_snapshot.get("usd_change_pct"),
                "eur_change_pct": eur_chg if eur_chg is not None else self._last_snapshot.get("eur_change_pct"),
            })
            should_save = force_persist or (
                (abs(usd - self._last_db_rates[0]) >= 0.0005 or abs(eur - self._last_db_rates[1]) >= 0.0005)
                and (now_t - self._last_db_save >= 1.5)
            )
            if should_save:
                self._last_db_save = now_t
                self._last_db_rates = (usd, eur)

        # Bellek içi canlı kurları anında güncelle (UI ve hesaplamalar milisaniyede görsün)
        if hasattr(self.finance, "set_live_rates"):
            self.finance.set_live_rates(usd, eur, persist=should_save)
        self._emit_snapshot(changed=changed)

    def _set_error(self, msg: str) -> None:
        with self._lock:
            self._last_snapshot["connected"] = False
            self._last_snapshot["error"] = msg
        self._emit_snapshot(changed=False)

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            with self._lock:
                enabled, src, iv_lbl = self.enabled, self.source, self.interval_label
            if not enabled:
                self._wake_event.clear()
                self._wake_event.wait(timeout=0.5)
                continue

            # İlk bağlantıda anında güncel REST fotoğrafı al (açılışta gecikme olmadan doğru kurlar gelsin)
            try:
                snap = fetch_live_fx_rates(src, timeout=4.5)
                self._apply_tick(snap["USD"], snap["EUR"], snap["source"], "rest", snap.get("usd_change_pct"), snap.get("eur_change_pct"), force_persist=True)
            except Exception as exc:
                self._set_error(str(exc)[:90])

            use_ws = (src == FX_SOURCES[0] and iv_lbl == FX_INTERVAL_LABELS[0])
            if use_ws:
                self._stream_websocket_until_change()
            else:
                self._poll_rest_until_change()

    def _poll_rest_until_change(self) -> None:
        while not self._stop_event.is_set():
            with self._lock:
                enabled, src, iv_lbl = self.enabled, self.source, self.interval_label
            if not enabled or (src == FX_SOURCES[0] and iv_lbl == FX_INTERVAL_LABELS[0]):
                return
            wait_s = max(1.0, float(FX_INTERVAL_MAP.get(iv_lbl, 3.0)))
            self._wake_event.clear()
            if self._wake_event.wait(timeout=wait_s):
                # Ayar değişikliği veya manuel tetikleme
                continue
            if self._stop_event.is_set():
                return
            try:
                snap = fetch_live_fx_rates(src, timeout=4.5)
                self._apply_tick(snap["USD"], snap["EUR"], snap["source"], "rest", snap.get("usd_change_pct"), snap.get("eur_change_pct"))
            except Exception as exc:
                self._set_error(str(exc)[:90])

    def _stream_websocket_until_change(self) -> None:
        """Saf Python SSL+Socket RFC 6455 WebSocket istemcisi ile saliselik gerçek zamanlı kur akışı."""
        backoff = 1.0
        while not self._stop_event.is_set():
            with self._lock:
                if not self.enabled or self.source != FX_SOURCES[0] or self.interval_label != FX_INTERVAL_LABELS[0]:
                    return
            sock = None
            try:
                ctx = ssl.create_default_context()
                raw = socket.create_connection((self.WS_HOST, self.WS_PORT), timeout=5.0)
                sock = ctx.wrap_socket(raw, server_hostname=self.WS_HOST)
                sock.settimeout(2.0)

                ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
                handshake = (
                    f"GET {self.WS_PATH} HTTP/1.1\r\n"
                    f"Host: {self.WS_HOST}\r\n"
                    f"Upgrade: websocket\r\n"
                    f"Connection: Upgrade\r\n"
                    f"Sec-WebSocket-Key: {ws_key}\r\n"
                    f"Sec-WebSocket-Version: 13\r\n"
                    f"User-Agent: {_UA}\r\n\r\n"
                )
                sock.sendall(handshake.encode("ascii"))
                hdr = b""
                while b"\r\n\r\n" not in hdr and len(hdr) < 8192:
                    ch = sock.recv(1)
                    if not ch:
                        raise EOFError("WebSocket el sıkışması kapandı.")
                    hdr += ch
                if b" 101 " not in hdr.splitlines()[0]:
                    raise ConnectionError("WebSocket 101 yanıtı alınamadı.")

                backoff = 1.0
                usdt_try: Optional[float] = self._last_usd
                eur_usdt: Optional[float] = (self._last_eur / self._last_usd) if self._last_usd > 0 else None
                last_emit = 0.0
                last_rx = time.time()

                def recv_exact(n: int) -> bytes:
                    buf = bytearray()
                    while len(buf) < n:
                        part = sock.recv(n - len(buf))
                        if not part:
                            raise EOFError("Akış sonlandı.")
                        buf.extend(part)
                    return bytes(buf)

                while not self._stop_event.is_set():
                    with self._lock:
                        if not self.enabled or self.source != FX_SOURCES[0] or self.interval_label != FX_INTERVAL_LABELS[0]:
                            return
                    try:
                        b1, b2 = recv_exact(2)
                    except socket.timeout:
                        # Gece/hafta sonu sakin piyasada bağlantı canlıysa periyodik canlı saat tiki yayınla
                        if time.time() - last_rx >= 3.0:
                            last_rx = time.time()
                            with self._lock:
                                self._last_snapshot["fetched_at"] = datetime.now().strftime("%H:%M:%S.%f")[:-5]
                                self._last_snapshot["connected"] = True
                            self._emit_snapshot(changed=False)
                        continue
                    last_rx = time.time()
                    opcode = b1 & 0x0F
                    masked = bool(b2 & 0x80)
                    length = b2 & 0x7F
                    if length == 126:
                        length = struct.unpack("!H", recv_exact(2))[0]
                    elif length == 127:
                        length = struct.unpack("!Q", recv_exact(8))[0]
                    mask_key = recv_exact(4) if masked else b""
                    payload = recv_exact(length)
                    if masked:
                        payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))

                    if opcode == 0x8:  # Close
                        break
                    if opcode == 0x9:  # Ping -> masked Pong yanıtı gönder
                        pm = os.urandom(4)
                        mpay = bytes(b ^ pm[i % 4] for i, b in enumerate(payload))
                        if len(payload) < 126:
                            sock.sendall(bytes([0x8A, 0x80 | len(payload)]) + pm + mpay)
                        continue
                    if opcode != 0x1:  # Text frame değilse geç
                        continue

                    msg = json.loads(payload.decode("utf-8", errors="ignore"))
                    stream = msg.get("stream", "")
                    d = msg.get("data") or {}
                    bid, ask = float(d.get("b") or 0), float(d.get("a") or 0)
                    if bid <= 0 or ask <= 0:
                        continue
                    mid = (bid + ask) * 0.5
                    if "usdttry" in stream:
                        usdt_try = mid
                    elif "eurusdt" in stream:
                        eur_usdt = mid

                    now_t = time.time()
                    if usdt_try and eur_usdt and (now_t - last_emit >= 0.15):
                        last_emit = now_t
                        self._apply_tick(round(usdt_try, 4), round(usdt_try * eur_usdt, 4), "Canlı Akış (WS)", "ws")
            except Exception as exc:
                self._set_error(f"WS yeniden bağlanıyor ({str(exc)[:45]})")
                # WS koparsa hemen REST yedek kaynakla anlık kuru tazele
                try:
                    fb = fetch_live_fx_rates("Truncgil Finans (Canlı TR)", timeout=4.0)
                    self._apply_tick(fb["USD"], fb["EUR"], f"{fb['source']} (Yedek)", "rest", fb.get("usd_change_pct"), fb.get("eur_change_pct"))
                except Exception:
                    pass
                self._wake_event.clear()
                self._wake_event.wait(timeout=backoff)
                backoff = min(8.0, backoff * 1.6)
            finally:
                if sock is not None:
                    try:
                        sock.close()
                    except Exception:
                        pass
