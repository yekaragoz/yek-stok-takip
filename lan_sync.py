# -*- coding: utf-8 -*-
"""StokPro Kurumsal — Çoklu Bilgisayar Yerel Ağ (LAN) Paylaşım Sunucusu (Saf Python, ek paket yok)."""

from __future__ import annotations

import json
import secrets
import socket
import threading
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional, Tuple

from app_logger import get_logger
from models import APP_NAME, APP_VERSION

log = get_logger("lan_sync")


def get_local_lan_ip() -> str:
    """Bilgisayarın yerel ağ (Wi-Fi / Ethernet) IP adresini bulur."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        sock.close()


def test_remote_lan_server(base_url: str, token: str, timeout: float = 4.0) -> Tuple[bool, str]:
    """Başka bir bilgisayarda çalışan StokPro LAN sunucusunun erişilebilirliğini test eder."""
    url = base_url.strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        url = f"http://{url}"
    req = urllib.request.Request(
        f"{url}/api/health",
        headers={"X-API-Token": token.strip(), "User-Agent": "StokPro-LAN-Client"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return True, f"Bağlandı: {data.get('company', '-')} | Ürün: {data.get('product_count', 0)} | 1 USD: {data.get('usd_rate', 0):.4f} ₺"
    except Exception as exc:
        return False, f"LAN sunucusuna bağlanılamadı: {exc}"


class LanSyncServer:
    """Aynı yerel ağdaki diğer kasa/depo cihazlarına canlı stok, kur ve özet sunan gömülü HTTP/JSON sunucusu."""

    def __init__(self, db: Any, finance: Any) -> None:
        self.db = db
        self.finance = finance
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._port: int = int(db.get_setting("lan_port", "8765") or "8765")
        tok = db.get_setting("lan_token", "")
        if not tok:
            tok = secrets.token_hex(12)
            db.set_setting("lan_token", tok)
        self.token: str = tok

    @property
    def is_running(self) -> bool:
        return self._server is not None

    @property
    def port(self) -> int:
        return self._port

    @property
    def url(self) -> str:
        return f"http://{get_local_lan_ip()}:{self._port}"

    def regenerate_token(self) -> str:
        self.token = secrets.token_hex(12)
        self.db.set_setting("lan_token", self.token)
        return self.token

    def start(self, port: Optional[int] = None, host: str = "0.0.0.0") -> str:
        if self._server is not None:
            return self.url
        if port is not None:
            self._port = max(1024, min(65535, int(port)))
            self.db.set_setting("lan_port", str(self._port))

        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, _fmt: str, *_args: Any) -> None:
                return  # Konsol çıktısını kirletme

            def _send_json(self, code: int, obj: Any) -> None:
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _send_html(self, code: int, html: str) -> None:
                raw = html.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _check_auth(self, query: Dict[str, Any]) -> bool:
                hdr_tok = (self.headers.get("X-API-Token") or "").strip()
                q_tok = (query.get("token", [""])[0] or "").strip()
                return secrets.compare_digest(hdr_tok or q_tok, parent.token)

            def do_GET(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                query = urllib.parse.parse_qs(parsed.query)
                if not self._check_auth(query):
                    self._send_json(401, {"error": "Yetkisiz erişim. Geçerli X-API-Token veya ?token= gerekli."})
                    return
                try:
                    if parsed.path == "/api/health":
                        rates = parent.finance.get_exchange_rates()
                        prods = parent.db.get_products()
                        self._send_json(200, {
                            "ok": True, "app": f"{APP_NAME} v{APP_VERSION}",
                            "company": parent.db.get_company_name(),
                            "product_count": len(prods),
                            "usd_rate": rates["USD"], "eur_rate": rates["EUR"],
                        })
                    elif parsed.path == "/api/summary":
                        st = parent.finance.get_dashboard_stats_tl()
                        rates = parent.finance.get_exchange_rates()
                        self._send_json(200, {
                            "company": parent.db.get_company_name(),
                            "rates": rates,
                            "total_types": st["total_types"],
                            "total_qty": st["total_qty"],
                            "total_cost_tl": st["total_cost"],
                            "realized_net_profit_tl": st["realized_net_profit"],
                            "critical_count": st["critical_count"],
                            "expiring_count": st["expiring_count"],
                            "total_receivables_tl": st.get("total_receivables", 0),
                        })
                    elif parsed.path == "/api/rates":
                        self._send_json(200, parent.finance.get_exchange_rates())
                    elif parsed.path == "/api/warehouses":
                        self._send_json(200, {"warehouses": parent.db.get_warehouses()})
                    elif parsed.path == "/api/products":
                        q = query.get("q", [""])[0]
                        rates = parent.finance.get_exchange_rates()
                        items = [parent.finance.enrich_product(p, rates) for p in parent.db.get_products(search=q)]
                        self._send_json(200, {"count": len(items), "rates": rates, "products": items})
                    elif parsed.path == "/":
                        st = parent.finance.get_dashboard_stats_tl()
                        rates = parent.finance.get_exchange_rates()
                        html = (
                            f"<!doctype html><html lang='tr'><head><meta charset='utf-8'>"
                            f"<meta http-equiv='refresh' content='5'><title>{parent.db.get_company_name()} — LAN Canlı Panel</title>"
                            f"<style>body{{font-family:Segoe UI,sans-serif;background:#0f172a;color:#f8fafc;margin:24px}}"
                            f".grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px}}"
                            f".card{{background:#1e293b;border:1px solid #334155;border-radius:10px;padding:14px}}"
                            f".v{{font-size:22px;font-weight:700;color:#38bdf8}}</style></head><body>"
                            f"<h2>{parent.db.get_company_name()} — Yerel Ağ (LAN) Canlı Stok Özeti</h2>"
                            f"<p>1 USD: <b>{rates['USD']:.4f} ₺</b> | 1 EUR: <b>{rates['EUR']:.4f} ₺</b> (5 saniyede bir otomatik yenilenir)</p>"
                            f"<div class='grid'>"
                            f"<div class='card'><div>Ürün Çeşidi</div><div class='v'>{st['total_types']}</div></div>"
                            f"<div class='card'><div>Toplam Stok</div><div class='v'>{st['total_qty']:.1f}</div></div>"
                            f"<div class='card'><div>Stok Maliyeti</div><div class='v'>{st['total_cost']:,.2f} ₺</div></div>"
                            f"<div class='card'><div>Kritik / SKT</div><div class='v'>{st['critical_count']} / {st['expiring_count']}</div></div>"
                            f"</div><p style='color:#94a3b8;margin-top:16px'>JSON Uç Noktalar: /api/health, /api/summary, /api/products, /api/warehouses, /api/rates</p>"
                            f"</body></html>"
                        )
                        self._send_html(200, html)
                    else:
                        self._send_json(404, {"error": "Bilinmeyen uç nokta."})
                except Exception as exc:
                    log.exception("LAN API isteği hatası")
                    self._send_json(500, {"error": str(exc)})

        self._server = ThreadingHTTPServer((host, self._port), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True, name="StokPro-LAN")
        self._thread.start()
        log.info("Yerel Ağ (LAN) sunucusu başlatıldı: %s", self.url)
        return self.url

    def stop(self) -> None:
        srv = self._server
        self._server = None
        if srv is not None:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:
                pass
            log.info("Yerel Ağ (LAN) sunucusu durduruldu.")
