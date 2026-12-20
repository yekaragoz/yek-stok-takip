# -*- coding: utf-8 -*-
"""Yusuf Efe Karagöz'ün Stok Takip Programı (YEK) — Tam 16 Modüllü FastAPI Backend & Mobil PWA Sunucusu."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import io
import json
import os
import secrets
import sys
import tempfile
import time
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)

import reports
from analytics import LocalAIAnalytics
from app_logger import clear_logs, get_logger, read_recent_logs, setup_logging
from branding import ensure_brand_assets
from commerce import (
    CommerceService,
    export_efatura_with_discount_pdf,
    export_sales_receipt_pdf,
    export_ubl_with_discount_xml,
)
from database import DatabaseManager
from demo_data import load_rich_demo_data, reset_database
from desktop_extras import (
    ProductImageManager,
    bulk_import_products,
    ensure_image_column,
    generate_import_template_excel,
    set_product_image_path,
)
from finance import FinanceService, export_customer_statement_pdf
from fx_live import FX_INTERVAL_LABELS, FX_SOURCES, LiveFXStream
from integrations import IntegrationManager
from models import APP_DEVELOPER_FOOTER, APP_NAME, APP_OWNER, APP_SHORT_NAME, APP_VERSION, ROLE_ADMIN
from thermal_printer import PAPER_WIDTHS, PRINTER_MODES, ThermalPrinterService, render_receipt_text

setup_logging()
log = get_logger("web_api")

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
ASSETS_DIR = os.path.join(PROJECT_DIR, "assets")
IMAGES_DIR = os.path.join(PROJECT_DIR, "images")
os.makedirs(IMAGES_DIR, exist_ok=True)


class _AppServices:
    def __init__(self) -> None:
        t0 = time.perf_counter()
        self.boot_ts = time.time()
        ensure_brand_assets()
        db_path = os.environ.get("YEK_DB_PATH") or os.environ.get("STOKPRO_DB_PATH") or None
        self.db = DatabaseManager(db_path=db_path)
        ensure_image_column(self.db)
        self.finance = FinanceService(self.db)
        self.commerce = CommerceService(self.db, self.finance)
        self.ai = LocalAIAnalytics(self.db)
        self.printer = ThermalPrinterService(self.db)
        self.integrations = IntegrationManager(self.db)
        self.img_mgr = ProductImageManager(PROJECT_DIR)

        fx_en = self.db.get_setting("fx_live_enabled", "1") == "1"
        fx_src = self.db.get_setting("fx_live_source", FX_SOURCES[0])
        fx_iv = self.db.get_setting("fx_live_interval", FX_INTERVAL_LABELS[0])
        self.fx_stream = LiveFXStream(self.finance, enabled=fx_en, source=fx_src, interval_label=fx_iv)

        secret = os.environ.get("YEK_SECRET_KEY", "").strip()
        if not secret:
            secret = self.db.get_setting("web_token_secret", "")
            if not secret:
                secret = secrets.token_hex(32)
                self.db.set_setting("web_token_secret", secret)
        self.secret = secret.encode("utf-8")
        self.boot_ms = round((time.perf_counter() - t0) * 1000.0, 1)


svc: Optional[_AppServices] = None


def get_svc() -> _AppServices:
    global svc
    if svc is None:
        svc = _AppServices()
    return svc


def _is_cloud_demo_mode() -> bool:
    return bool(os.environ.get("RENDER") or os.environ.get("YEK_DEMO_AUTO_RESET") == "1")


def _minutes_until_next_hour() -> int:
    now = datetime.now()
    return max(1, 60 - now.minute)


async def _hourly_cloud_demo_reset_loop() -> None:
    """Yalnızca bulut/Render vitrin ortamında saat başı temiz 90 günlük demo verisine sıfırlar (yerel DB'ye asla dokunmaz)."""
    while True:
        wait_sec = max(30, _minutes_until_next_hour() * 60)
        await asyncio.sleep(wait_sec)
        try:
            s = get_svc()
            load_rich_demo_data(s.db, s.finance, s.commerce, "sistem", ROLE_ADMIN)
            log.info("Saatlik vitrin demo verisi otomatik yenilendi.")
        except Exception as exc:
            log.warning("Saatlik demo yenileme atlandı: %s", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    s = get_svc()
    s.fx_stream.start()
    reset_task = None
    if _is_cloud_demo_mode():
        try:
            if len(s.db.get_movements(limit=25)) < 20:
                load_rich_demo_data(s.db, s.finance, s.commerce, "sistem", ROLE_ADMIN)
                log.info("Bulut vitrin modu: 90 günlük zengin demo verisi otomatik yüklendi.")
        except Exception as exc:
            log.warning("İlk demo yüklemesi atlandı: %s", exc)
        reset_task = asyncio.create_task(_hourly_cloud_demo_reset_loop())
    log.info("YEK ERP Web & Mobil PWA API başlatıldı (DB: %s)", s.db.db_path)
    try:
        yield
    finally:
        if reset_task is not None:
            reset_task.cancel()
        s.fx_stream.stop()
        log.info("YEK ERP Web & Mobil PWA API kapatıldı.")


app = FastAPI(title=f"{APP_NAME} ({APP_SHORT_NAME}) API", version=APP_VERSION, lifespan=lifespan)

cors_origins = [o.strip() for o in os.environ.get("YEK_CORS_ORIGINS", "*").split(",") if o.strip()]
app.add_middleware(GZipMiddleware, minimum_size=500)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins or ["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def performance_and_cache_middleware(request: Request, call_next):
    t0 = time.perf_counter()
    resp = await call_next(request)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    resp.headers["X-Response-Time-Ms"] = str(elapsed_ms)
    path = request.url.path
    if path in ("/", "/sw.js", "/manifest.json") or path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    elif path.startswith("/assets/"):
        resp.headers.setdefault("Cache-Control", "public, max-age=604800, stale-while-revalidate=2592000")
    elif path.startswith("/static/"):
        resp.headers.setdefault("Cache-Control", "public, max-age=86400, stale-while-revalidate=604800")
    return resp


# ------------------------------------------------------------------
# İmzalı Token (HMAC-SHA256) Kimlik Doğrulama & RBAC
# ------------------------------------------------------------------
def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(txt: str) -> bytes:
    return base64.urlsafe_b64decode(txt + "=" * ((4 - len(txt) % 4) % 4))


def create_token(user: Dict[str, Any], ttl_seconds: int = 7 * 86400, is_demo: bool = False) -> str:
    s = get_svc()
    payload = {
        "uid": int(user["id"]),
        "u": user["username"],
        "r": user["role"],
        "fn": user["full_name"],
        "demo": bool(is_demo),
        "exp": int(time.time()) + ttl_seconds,
    }
    body = _b64e(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    sig = _b64e(hmac.new(s.secret, body.encode("ascii"), hashlib.sha256).digest())
    return f"{body}.{sig}"


def verify_token(token: str) -> Dict[str, Any]:
    s = get_svc()
    if "." not in token:
        raise HTTPException(status_code=401, detail="Geçersiz oturum anahtarı.")
    body, sig = token.split(".", 1)
    expected = _b64e(hmac.new(s.secret, body.encode("ascii"), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        raise HTTPException(status_code=401, detail="Oturum doğrulanamadı.")
    try:
        data = json.loads(_b64d(body).decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Bozuk oturum verisi.") from exc
    if int(data.get("exp", 0)) < int(time.time()):
        raise HTTPException(status_code=401, detail="Oturum süresi doldu, tekrar giriş yapın.")
    return data


def current_user(
    authorization: Optional[str] = Header(default=None),
    token: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    raw = ""
    if authorization and authorization.lower().startswith("bearer "):
        raw = authorization[7:].strip()
    elif token:
        raw = token.strip()
    if not raw:
        raise HTTPException(status_code=401, detail="Giriş yapmanız gerekiyor.")
    return verify_token(raw)


def is_local_request(request: Request) -> bool:
    """Admin Paneli erişimini yalnızca yerel bilgisayarla (localhost / 127.0.0.1) sınırlar."""
    if os.environ.get("RENDER") or os.environ.get("YEK_DISABLE_ADMIN") == "1":
        return False
    if request.headers.get("x-forwarded-for") or request.headers.get("cf-connecting-ip"):
        return False
    client_host = (request.client.host if request.client else "").strip().lower()
    host_hdr = (request.headers.get("host") or "").split(":")[0].strip().lower()
    return client_host in ("127.0.0.1", "::1", "localhost") and host_hdr in ("127.0.0.1", "localhost", "::1", "")


def require_admin(request: Request, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    if user.get("r") != ROLE_ADMIN:
        raise HTTPException(status_code=403, detail="Bu işlem için Yönetici yetkisi gereklidir.")
    if not is_local_request(request):
        raise HTTPException(status_code=403, detail="Admin Paneli güvenlik gereği yalnızca yerel bilgisayardan (localhost) erişilebilir.")
    return user


def _temp_file_response(suffix: str, filename: str, media_type: str, writer) -> Response:
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    tmp.close()
    try:
        writer(tmp.name)
        with open(tmp.name, "rb") as fh:
            data = fh.read()
        return Response(content=data, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{filename}"'})
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


# ------------------------------------------------------------------
# İstek Şemaları
# ------------------------------------------------------------------
class LoginIn(BaseModel):
    username: str
    password: str


class DemoLoginIn(BaseModel):
    role: str = "staff"  # "admin" | "staff"


class RegisterIn(BaseModel):
    account_type: str = ""
    full_name: str
    tc_no: str
    email: str
    phone: str
    username: str
    password: str
    password_confirm: str
    company_name: str
    company_address: str
    company_description: str


class ProductIn(BaseModel):
    barcode: str
    name: str
    category: str = "Genel"
    sku: str = ""
    brand: str = ""
    variant: str = ""
    supplier: str = ""
    unit: str = "Adet"
    currency: str = "TL"
    conversion_unit: str = ""
    conversion_factor: float = 1.0
    vat_rate: float = 20.0
    purchase_price: float = 0.0
    sale_price: float = 0.0
    quantity: float = 0.0
    critical_level: float = 10.0
    target_level: float = 25.0
    lot_number: str = ""
    serial_number: str = ""
    expiry_date: str = ""
    shelf_location: str = "A-01"
    wholesale_min_qty: float = 0.0
    wholesale_price: float = 0.0


class MovementIn(BaseModel):
    product_id: int
    movement_type: str
    quantity: float = Field(gt=0)
    warehouse_id: Optional[int] = None
    direction_override: Optional[str] = None
    note: str = ""


class PosCartLineIn(BaseModel):
    product_id: int
    quantity: float = Field(gt=0)


class PosCheckoutIn(BaseModel):
    items: List[PosCartLineIn]
    warehouse_id: Optional[int] = None
    customer_id: Optional[int] = None
    party_name: str = "Perakende Müşteri"
    party_tax_no: str = ""
    payment_method: str = "Nakit"
    discount_type: str = "Yok"
    discount_value: float = 0.0


class InvoiceReturnIn(BaseModel):
    reason: str = "Satış iptal / iade"
    return_quantities: Optional[Dict[int, float]] = None


class CustomerIn(BaseModel):
    name: str
    phone: str = ""
    address: str = ""
    tax_no: str = ""
    notes: str = ""


class CollectIn(BaseModel):
    amount: float = Field(gt=0)
    payment_method: str = "Nakit"
    note: str = ""


class WarehouseIn(BaseModel):
    name: str
    code: str = ""
    address: str = ""


class ShelfIn(BaseModel):
    product_id: int
    warehouse_id: int
    shelf_location: str


class TransferIn(BaseModel):
    product_id: int
    from_warehouse_id: int
    to_warehouse_id: int
    quantity: float = Field(gt=0)
    target_shelf: str = ""
    note: str = ""


class SupplierIn(BaseModel):
    company_name: str
    contact_person: str = ""
    phone: str = ""
    email: str = ""
    notes: str = ""


class BomSaveIn(BaseModel):
    finished_product_id: int
    materials: List[List[float]]  # [[material_product_id, qty_per_unit], ...]
    notes: str = ""


class BomProduceIn(BaseModel):
    recipe_id: int
    quantity: float = Field(gt=0)
    warehouse_id: int
    note: str = ""


class OrderFromSuggestionIn(BaseModel):
    suggestion: Dict[str, Any]
    warehouse_id: int


class StockCountApplyIn(BaseModel):
    warehouse_id: int
    counts: List[List[float]]  # [[product_id, real_qty], ...]
    note: str = "Web / Mobil stok sayımı"


class MarketplaceActionIn(BaseModel):
    platform: str = "Trendyol"
    warehouse_id: Optional[int] = None


class UserCreateIn(BaseModel):
    username: str
    password: str
    full_name: str
    role: str = "Personel"


class UserUpdateIn(BaseModel):
    full_name: str
    role: str
    new_password: str = ""
    is_active: bool = True


class SettingsIn(BaseModel):
    company_name: str
    default_critical_level: int = 10


class FxRatesIn(BaseModel):
    usd_rate: float = Field(gt=0)
    eur_rate: float = Field(gt=0)
    live_enabled: bool = False


# ------------------------------------------------------------------
# 0. Sağlık, Giriş & Canlı Kurlar
# ------------------------------------------------------------------
@app.api_route("/api/health", methods=["GET", "HEAD"])
def api_health() -> Dict[str, Any]:
    s = get_svc()
    rates = s.finance.get_exchange_rates()
    return {
        "ok": True,
        "app": APP_NAME,
        "short_name": APP_SHORT_NAME,
        "developer": APP_OWNER,
        "developer_footer": APP_DEVELOPER_FOOTER,
        "version": APP_VERSION,
        "company": s.db.get_company_name(),
        "usd_rate": rates["USD"],
        "eur_rate": rates["EUR"],
        "uptime_sec": int(max(0.0, time.time() - s.boot_ts)),
        "boot_ms": s.boot_ms,
        "ai_engine": s.ai.engine_label,
        "ml_active": bool(getattr(s.ai, "ml_active", True)),
        "modules_count": 16,
        "keepalive_ready": True,
        "demo_reset_enabled": _is_cloud_demo_mode(),
        "next_reset_min": _minutes_until_next_hour(),
    }


@app.post("/api/auth/login")
def api_login(body: LoginIn, request: Request) -> Dict[str, Any]:
    s = get_svc()
    user, err = s.db.authenticate(body.username, body.password)
    if err or not user:
        raise HTTPException(status_code=401, detail=err or "Kullanıcı adı veya şifre hatalı.")
    can_admin = (user["role"] == ROLE_ADMIN) and is_local_request(request)
    return {
        "token": create_token(user),
        "user": {"id": user["id"], "username": user["username"], "full_name": user["full_name"], "role": user["role"]},
        "can_admin": can_admin,
        "is_demo": False,
        "company": s.db.get_company_name(),
        "app_name": APP_NAME,
        "developer_footer": APP_DEVELOPER_FOOTER,
        "rates": s.fx_stream.get_snapshot(),
    }


@app.post("/api/auth/demo-login")
def api_demo_login(body: DemoLoginIn, request: Request) -> Dict[str, Any]:
    """Şifreleri istemciye göstermeden tek tıkla imzalı vitrin/demo oturumu başlatır."""
    s = get_svc()
    user, err = s.db.authenticate_demo_role(body.role)
    if err or not user:
        raise HTTPException(status_code=400, detail=err or "Demo oturumu başlatılamadı.")
    can_admin = (user["role"] == ROLE_ADMIN) and is_local_request(request)
    return {
        "ok": True,
        "token": create_token(user, ttl_seconds=2 * 3600, is_demo=True),
        "user": {"id": user["id"], "username": user["username"], "full_name": user["full_name"], "role": user["role"]},
        "can_admin": can_admin,
        "is_demo": True,
        "demo_reset_note": f"Vitrin Modu: Test ortamındaki değişiklikler saat başı otomatik olarak temiz demo verisine sıfırlanır (~{_minutes_until_next_hour()} dk).",
        "company": s.db.get_company_name(),
        "app_name": APP_NAME,
        "developer_footer": APP_DEVELOPER_FOOTER,
        "rates": s.fx_stream.get_snapshot(),
    }


@app.post("/api/auth/register")
def api_register(body: RegisterIn) -> Dict[str, Any]:
    s = get_svc()
    try:
        user = s.db.register_user(body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "ok": True,
        "token": create_token(user),
        "user": {
            "id": user["id"], "username": user["username"], "full_name": user["full_name"],
            "role": user["role"], "account_type": user.get("account_type", "Bireysel / Şahıs"),
            "company_name": user.get("company_name", ""),
        },
        "can_admin": False,
        "company": user.get("company_name") or s.db.get_company_name(),
        "app_name": APP_NAME,
        "rates": s.fx_stream.get_snapshot(),
    }


@app.get("/api/me")
def api_me(request: Request, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    s = get_svc()
    can_admin = (user.get("r") == ROLE_ADMIN) and is_local_request(request)
    return {
        "user": user,
        "can_admin": can_admin,
        "is_demo": bool(user.get("demo", False)),
        "company": s.db.get_company_name(),
        "developer_footer": APP_DEVELOPER_FOOTER,
        "rates": s.fx_stream.get_snapshot(),
    }


@app.get("/api/rates")
def api_rates() -> Dict[str, Any]:
    return get_svc().fx_stream.get_snapshot()


@app.post("/api/rates/refresh")
def api_rates_refresh(_user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    s = get_svc()
    try:
        s.fx_stream.force_refresh()
    except Exception:
        pass
    return s.fx_stream.get_snapshot()


# ------------------------------------------------------------------
# 1. Ana Panel & Bildirimler
# ------------------------------------------------------------------
@app.get("/api/dashboard")
def api_dashboard(request: Request, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    s = get_svc()
    st = s.finance.get_dashboard_stats_tl()
    can_admin = (user.get("r") == ROLE_ADMIN) and is_local_request(request)
    alerts = s.commerce.collect_notifications(s.ai if can_admin else None, can_admin)
    return {
        "company": s.db.get_company_name(),
        "developer_footer": APP_DEVELOPER_FOOTER,
        "rates": s.fx_stream.get_snapshot(),
        "stats": {
            "total_types": st["total_types"],
            "total_qty": st["total_qty"],
            "total_cost": st["total_cost"],
            "total_sale": st.get("total_sale", 0),
            "realized_net_profit": st["realized_net_profit"],
            "critical_count": st["critical_count"],
            "expiring_count": st["expiring_count"],
            "total_receivables": st.get("total_receivables", 0),
        },
        "ai_insights": s.ai.build_dashboard_ai_insights(limit=3),
        "expiring_items": st.get("expiring_items", [])[:20],
        "category_dist": st.get("category_dist", []),
        "monthly_labels": st.get("monthly_labels", []),
        "monthly_in": st.get("monthly_in", []),
        "monthly_out": st.get("monthly_out", []),
        "top_moving": st.get("top_moving", []),
        "alert_count": len(alerts),
        "alerts": alerts[:40],
    }


# ------------------------------------------------------------------
# 2. Ürün Yönetimi, Barkod/QR, Fiyat Geçmişi & Dışa Aktarım
# ------------------------------------------------------------------
@app.get("/api/products")
def api_products(
    q: str = Query(default=""),
    smart_q: str = Query(default=""),
    category: str = Query(default="Tümü"),
    supplier: str = Query(default="Tümü"),
    critical_only: bool = Query(default=False),
    _user: Dict[str, Any] = Depends(current_user),
) -> Dict[str, Any]:
    s = get_svc()
    rates = s.finance.get_exchange_rates()
    if smart_q.strip():
        found, explanation = s.ai.smart_search_products(smart_q.strip())
        prods = [s.finance.enrich_product(p, rates) for p in found]
        return {"mode": "smart", "explanation": explanation, "count": len(prods), "products": prods, "categories": s.db.get_categories()}
    prods = [s.finance.enrich_product(p, rates) for p in s.db.get_products(search=q, category=category, supplier=supplier, critical_only=critical_only)]
    return {"mode": "standard", "explanation": "", "count": len(prods), "products": prods, "categories": s.db.get_categories()}


@app.get("/api/products/import-template")
def api_import_template(_user: Dict[str, Any] = Depends(current_user)) -> Response:
    return _temp_file_response(".xlsx", "yek_toplu_urun_sablonu.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", generate_import_template_excel)


@app.post("/api/products/bulk-import")
async def api_bulk_import(file: UploadFile = File(...), user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    s = get_svc()
    ext = os.path.splitext(file.filename or ".xlsx")[1].lower()
    if ext not in (".xlsx", ".csv"):
        raise HTTPException(status_code=400, detail="Yalnızca .xlsx veya .csv dosyaları desteklenir.")
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=ext)
    try:
        tmp.write(await file.read())
        tmp.close()
        return bulk_import_products(s.db, s.finance, tmp.name, user["u"], user["r"])
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


@app.post("/api/products/{product_id}/image")
async def api_upload_product_image(product_id: int, file: UploadFile = File(...), user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    s = get_svc()
    prod = s.db.get_product_by_id(product_id)
    if not prod:
        raise HTTPException(status_code=404, detail="Ürün bulunamadı.")
    ext = os.path.splitext(file.filename or ".png")[1].lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
        raise HTTPException(status_code=400, detail="Desteklenen görsel formatları: PNG, JPG, WEBP, BMP.")
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=ext)
    try:
        tmp.write(await file.read())
        tmp.close()
        rel_path = s.img_mgr.import_product_image(tmp.name, prod["sku"] or str(product_id))
        set_product_image_path(s.db, product_id, rel_path, user["u"], user["r"])
        return {"ok": True, "image_path": rel_path, "image_url": f"/{rel_path.replace(os.sep, '/')}"}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


@app.get("/api/products/by-code/{code}")
def api_product_by_code(code: str, _user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    s = get_svc()
    prod = s.db.get_product_by_code(code.strip())
    if not prod:
        raise HTTPException(status_code=404, detail=f"'{code}' barkod/SKU/QR kodu bulunamadı.")
    return s.finance.enrich_product(prod, s.finance.get_exchange_rates())


@app.post("/api/products")
def api_create_product(body: ProductIn, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    s = get_svc()
    try:
        pid = s.db.add_product(body.model_dump(), user["u"], user["r"])
        s.finance.set_product_currency_and_log_price(pid, body.currency, None, user["u"], user["r"])
        if body.wholesale_min_qty > 0 and body.wholesale_price > 0:
            s.commerce.set_product_wholesale_tier(pid, body.wholesale_min_qty, body.wholesale_price, user["u"], user["r"])
        return {"ok": True, "product": s.finance.enrich_product(s.db.get_product_by_id(pid))}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/products/{product_id}")
def api_update_product(product_id: int, body: ProductIn, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    s = get_svc()
    try:
        old = s.db.get_product_by_id(product_id)
        if not old:
            raise HTTPException(status_code=404, detail="Ürün bulunamadı.")
        s.db.update_product(product_id, body.model_dump(), user["u"], user["r"])
        s.finance.set_product_currency_and_log_price(product_id, body.currency, old, user["u"], user["r"])
        s.commerce.set_product_wholesale_tier(product_id, body.wholesale_min_qty, body.wholesale_price, user["u"], user["r"])
        return {"ok": True, "product": s.finance.enrich_product(s.db.get_product_by_id(product_id))}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/products/{product_id}")
def api_delete_product(product_id: int, admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    try:
        get_svc().db.delete_product(product_id, admin["u"], admin["r"])
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/products/{product_id}/price-history")
def api_price_history(product_id: int, _user: Dict[str, Any] = Depends(current_user)) -> List[Dict[str, Any]]:
    return get_svc().finance.get_price_history(product_id)


@app.get("/api/products/{product_id}/barcode-png")
def api_barcode_png(product_id: int, _user: Dict[str, Any] = Depends(current_user)) -> Response:
    p = get_svc().db.get_product_by_id(product_id)
    if not p:
        raise HTTPException(status_code=404, detail="Ürün bulunamadı.")
    img = reports.generate_barcode_image(p)
    buf = io.BytesIO(); img.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png")


@app.get("/api/products/{product_id}/qr-png")
def api_qr_png(product_id: int, _user: Dict[str, Any] = Depends(current_user)) -> Response:
    p = get_svc().db.get_product_by_id(product_id)
    if not p:
        raise HTTPException(status_code=404, detail="Ürün bulunamadı.")
    img = reports.generate_qr_image(p)
    buf = io.BytesIO(); img.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png")


@app.get("/api/products/{product_id}/label-pdf")
def api_label_pdf(product_id: int, _user: Dict[str, Any] = Depends(current_user)) -> Response:
    s = get_svc()
    p = s.db.get_product_by_id(product_id)
    if not p:
        raise HTTPException(status_code=404, detail="Ürün bulunamadı.")
    return _temp_file_response(".pdf", f"etiket_{p['sku']}.pdf", "application/pdf", lambda path: reports.export_product_label_pdf(path, s.db.get_company_name(), p, 4))


@app.get("/api/export/products/{fmt}")
def api_export_products(fmt: str, _user: Dict[str, Any] = Depends(current_user)) -> Response:
    s = get_svc()
    rates = s.finance.get_exchange_rates()
    prods = [s.finance.enrich_product(p, rates) for p in s.db.get_products()]
    hdrs = ["SKU", "Barkod", "Ürün Adı", "Kategori", "Para Birimi", "Alış (TL)", "Satış KDV Dahil (TL)", "Stok", "Birim", "Kritik"]
    rows = [[p["sku"], p["barcode"], p["name"], p["category"], p["currency"], p["purchase_price_tl"], p["sale_price_tl_incl"], p["quantity"], p["unit"], p["critical_level"]] for p in prods]
    if fmt == "xlsx":
        return _temp_file_response(".xlsx", "yek_stok_listesi.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", lambda path: reports.export_to_excel(path, f"{s.db.get_company_name()} — Stok Listesi", hdrs, rows, "Stoklar"))
    if fmt == "csv":
        return _temp_file_response(".csv", "yek_stok_listesi.csv", "text/csv; charset=utf-8", lambda path: reports.export_to_csv(path, hdrs, rows))
    return _temp_file_response(".pdf", "yek_stok_listesi.pdf", "application/pdf", lambda path: reports.export_table_report_pdf(path, s.db.get_company_name(), "Mevcut Stok Raporu", f"Toplam {len(rows)} ürün", hdrs, rows))


# ------------------------------------------------------------------
# 3. POS Satış, Faturalar, İptal/İade, PDF/XML & Termal Önizleme
# ------------------------------------------------------------------
@app.post("/api/pos/checkout")
def api_pos_checkout(body: PosCheckoutIn, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    s = get_svc()
    try:
        wh_id = body.warehouse_id or s.db.get_warehouses()[0]["id"]
        cart = [{"product_id": it.product_id, "quantity": it.quantity} for it in body.items]
        inv_id, inv_no = s.commerce.create_pos_sale_advanced(
            cart, wh_id, body.customer_id, body.party_name, body.party_tax_no,
            body.payment_method, body.discount_type, body.discount_value, user["u"], user["r"],
        )
        inv, items = s.db.get_invoice_detail(inv_id)
        return {"ok": True, "invoice_id": inv_id, "invoice_no": inv_no, "invoice": inv, "items": items}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/invoices/{invoice_id}")
def api_invoice_detail(invoice_id: int, _user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    inv, items = get_svc().db.get_invoice_detail(invoice_id)
    return {"invoice": inv, "items": items}


@app.post("/api/invoices/{invoice_id}/return")
def api_invoice_return(invoice_id: int, body: InvoiceReturnIn, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    try:
        res = get_svc().commerce.cancel_or_return_invoice(invoice_id, body.return_quantities, body.reason, user["u"], user["r"])
        return {"ok": True, "result": res}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/invoices/{invoice_id}/receipt-pdf")
def api_invoice_receipt_pdf(invoice_id: int, _user: Dict[str, Any] = Depends(current_user)) -> Response:
    s = get_svc()
    inv, items = s.db.get_invoice_detail(invoice_id)
    return _temp_file_response(".pdf", f"satis_fisi_{inv['invoice_no']}.pdf", "application/pdf", lambda path: export_sales_receipt_pdf(path, s.db.get_company_name(), inv, items))


@app.get("/api/invoices/{invoice_id}/efatura/{fmt}")
def api_invoice_efatura(invoice_id: int, fmt: str, doc_kind: str = Query(default="e-Fatura"), _user: Dict[str, Any] = Depends(current_user)) -> Response:
    s = get_svc()
    inv, items = s.db.get_invoice_detail(invoice_id)
    if fmt == "xml":
        return _temp_file_response(".xml", f"efatura_{inv['invoice_no']}.xml", "application/xml", lambda path: export_ubl_with_discount_xml(path, s.db.get_company_name(), inv, items, doc_kind))
    return _temp_file_response(".pdf", f"efatura_{inv['invoice_no']}.pdf", "application/pdf", lambda path: export_efatura_with_discount_pdf(path, s.db.get_company_name(), inv, items, doc_kind))


@app.get("/api/invoices/{invoice_id}/thermal")
def api_invoice_thermal(invoice_id: int, paper: str = Query(default="80mm (48 krk)"), _user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    s = get_svc()
    inv, items = s.db.get_invoice_detail(invoice_id)
    return {"invoice_no": inv["invoice_no"], "text": render_receipt_text(s.db.get_company_name(), inv, items, paper)}


@app.post("/api/invoices/{invoice_id}/send-integrator")
def api_invoice_send_integrator(invoice_id: int, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    s = get_svc()
    inv, items = s.db.get_invoice_detail(invoice_id)
    return s.integrations.send_invoice_to_integrator(inv, items, "e-Fatura", user["u"], user["r"])


# ------------------------------------------------------------------
# 4. Hareketler, Depolar & Raf Transferi
# ------------------------------------------------------------------
@app.post("/api/movements")
def api_record_movement(body: MovementIn, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    s = get_svc()
    try:
        mov_id, new_qty = s.db.record_stock_movement(
            body.product_id, body.movement_type, body.quantity, body.note,
            user["u"], user["r"], warehouse_id=body.warehouse_id, direction_override=body.direction_override,
        )
        s.finance.sync_movement_tl_prices(mov_id, body.product_id)
        return {"ok": True, "movement_id": mov_id, "new_quantity": new_qty}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/movements")
def api_list_movements(q: str = Query(default=""), mtype: str = Query(default="Tümü"), _user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    s = get_svc()
    return {"movements": s.db.get_movements(q, mtype)[:120], "invoices": s.db.get_invoices("Tümü", q)[:80]}


@app.get("/api/warehouses")
def api_warehouses(_user: Dict[str, Any] = Depends(current_user)) -> List[Dict[str, Any]]:
    return get_svc().db.get_warehouses()


@app.post("/api/warehouses")
def api_add_warehouse(body: WarehouseIn, admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    try:
        wid = get_svc().db.add_warehouse(body.name, body.code, body.address, admin["u"], admin["r"])
        return {"ok": True, "id": wid}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/movements/{movement_id}/slip-pdf")
def api_movement_slip_pdf(movement_id: int, _user: Dict[str, Any] = Depends(current_user)) -> Response:
    s = get_svc()
    movs = s.db.get_movements(limit=1000)
    m = next((x for x in movs if int(x["id"]) == movement_id), None)
    if not m:
        raise HTTPException(status_code=404, detail="Stok hareketi bulunamadı.")
    return _temp_file_response(".pdf", f"hareket_fisi_{movement_id}.pdf", "application/pdf", lambda path: reports.export_movement_slip_pdf(path, s.db.get_company_name(), m))


@app.post("/api/movements/{movement_id}/create-invoice")
def api_movement_to_invoice(movement_id: int, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    try:
        iid, no = get_svc().db.create_invoice_from_movement(movement_id, "", "", user["u"], user["r"])
        return {"ok": True, "invoice_id": iid, "invoice_no": no}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/warehouses/{warehouse_id}")
def api_upd_warehouse(warehouse_id: int, body: WarehouseIn, admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    try:
        get_svc().db.update_warehouse(warehouse_id, body.name, body.code, body.address, admin["u"], admin["r"])
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/warehouses/{warehouse_id}")
def api_del_warehouse(warehouse_id: int, admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    try:
        get_svc().db.delete_warehouse(warehouse_id, admin["u"], admin["r"])
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/warehouse-stocks")
def api_warehouse_stocks(warehouse_id: Optional[int] = Query(default=None), q: str = Query(default=""), _user: Dict[str, Any] = Depends(current_user)) -> List[Dict[str, Any]]:
    return get_svc().db.get_warehouse_stocks(warehouse_id, q)


@app.put("/api/warehouse-stocks/shelf")
def api_update_shelf(body: ShelfIn, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    try:
        get_svc().db.update_shelf_location(body.product_id, body.warehouse_id, body.shelf_location, user["u"], user["r"])
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/warehouses/transfer")
def api_transfer_stock(body: TransferIn, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    try:
        get_svc().db.transfer_stock(body.product_id, body.from_warehouse_id, body.to_warehouse_id, body.quantity, body.target_shelf, body.note, user["u"], user["r"])
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ------------------------------------------------------------------
# 5. Müşteriler & Tedarikçiler (Cari & Tahsilat / Ödeme)
# ------------------------------------------------------------------
@app.get("/api/customers")
def api_customers(q: str = Query(default=""), _user: Dict[str, Any] = Depends(current_user)) -> List[Dict[str, Any]]:
    return get_svc().finance.get_customers(q)


@app.post("/api/customers")
def api_add_customer(body: CustomerIn, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    try:
        cid = get_svc().finance.add_customer(body.name, body.phone, body.address, body.tax_no, body.notes, user["u"], user["r"])
        return {"ok": True, "id": cid}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/customers/{customer_id}")
def api_upd_customer(customer_id: int, body: CustomerIn, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    try:
        get_svc().finance.update_customer(customer_id, body.name, body.phone, body.address, body.tax_no, body.notes, user["u"], user["r"])
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/customers/{customer_id}/ledger")
def api_customer_ledger(customer_id: int, _user: Dict[str, Any] = Depends(current_user)) -> List[Dict[str, Any]]:
    return get_svc().finance.get_customer_ledger(customer_id)


@app.delete("/api/customers/{customer_id}")
def api_del_customer(customer_id: int, admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    try:
        get_svc().finance.delete_customer(customer_id, admin["u"], admin["r"])
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/customers/{customer_id}/collect")
def api_collect(customer_id: int, body: CollectIn, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    try:
        cid, new_bal = get_svc().finance.record_collection(customer_id, body.amount, body.payment_method, body.note, user["u"], user["r"])
        return {"ok": True, "collection_id": cid, "new_balance": new_bal}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/customers/{customer_id}/statement-pdf")
def api_customer_statement_pdf(customer_id: int, _user: Dict[str, Any] = Depends(current_user)) -> Response:
    s = get_svc()
    cust = s.finance.get_customer_by_id(customer_id)
    if not cust:
        raise HTTPException(status_code=404, detail="Müşteri bulunamadı.")
    ledger = s.finance.get_customer_ledger(customer_id)
    return _temp_file_response(".pdf", f"ekstre_{customer_id}.pdf", "application/pdf", lambda path: export_customer_statement_pdf(path, s.db.get_company_name(), cust, ledger))


@app.get("/api/suppliers")
def api_suppliers(q: str = Query(default=""), _user: Dict[str, Any] = Depends(current_user)) -> List[Dict[str, Any]]:
    return get_svc().db.get_suppliers(q)


@app.post("/api/suppliers")
def api_add_supplier(body: SupplierIn, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    try:
        sid = get_svc().db.add_supplier(body.company_name, body.contact_person, body.phone, body.email, body.notes, user["u"], user["r"])
        return {"ok": True, "id": sid}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/suppliers/{supplier_id}")
def api_upd_supplier(supplier_id: int, body: SupplierIn, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    try:
        get_svc().db.update_supplier(supplier_id, body.company_name, body.contact_person, body.phone, body.email, body.notes, user["u"], user["r"])
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/suppliers/{supplier_id}/ledger")
def api_supplier_ledger(supplier_id: int, _user: Dict[str, Any] = Depends(current_user)) -> List[Dict[str, Any]]:
    return get_svc().commerce.get_supplier_ledger(supplier_id)


@app.delete("/api/suppliers/{supplier_id}")
def api_del_supplier(supplier_id: int, admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    try:
        get_svc().db.delete_supplier(supplier_id, admin["u"], admin["r"])
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/suppliers/{supplier_id}/pay")
def api_pay_supplier(supplier_id: int, body: CollectIn, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    try:
        pid, new_bal = get_svc().commerce.record_supplier_payment(supplier_id, body.amount, body.payment_method, body.note, user["u"], user["r"])
        return {"ok": True, "payment_id": pid, "new_balance": new_bal}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ------------------------------------------------------------------
# 6. Üretim Reçetesi (BOM), Sipariş Önerisi, Satın Alma Siparişleri, Sayım
# ------------------------------------------------------------------
@app.get("/api/bom")
def api_bom_list(_user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    s = get_svc()
    return {"recipes": s.db.get_bom_recipes(), "runs": s.db.get_production_runs(50)}


@app.post("/api/bom")
def api_bom_save(body: BomSaveIn, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    try:
        mats = [(int(m[0]), float(m[1])) for m in body.materials]
        rid = get_svc().db.save_bom_recipe(body.finished_product_id, mats, body.notes, user["u"], user["r"])
        return {"ok": True, "recipe_id": rid}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/bom/produce")
def api_bom_produce(body: BomProduceIn, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    try:
        run_id = get_svc().db.execute_production(body.recipe_id, body.quantity, body.warehouse_id, body.note, user["u"], user["r"])
        return {"ok": True, "run_id": run_id}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/order-suggestions")
def api_order_suggestions(_user: Dict[str, Any] = Depends(current_user)) -> List[Dict[str, Any]]:
    return get_svc().db.get_order_suggestions()


@app.post("/api/order-suggestions/create-po")
def api_po_from_suggestion(body: OrderFromSuggestionIn, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    try:
        oid, po_no = get_svc().commerce.create_po_from_suggestion(body.suggestion, body.warehouse_id, user["u"], user["r"])
        return {"ok": True, "order_id": oid, "order_no": po_no}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/purchase-orders")
def api_po_list(status: str = Query(default="Tümü"), q: str = Query(default=""), _user: Dict[str, Any] = Depends(current_user)) -> List[Dict[str, Any]]:
    return get_svc().commerce.get_purchase_orders(status, q)


@app.post("/api/purchase-orders/{order_id}/receive")
def api_po_receive(order_id: int, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    try:
        get_svc().commerce.mark_purchase_order_received(order_id, user["u"], user["r"])
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/purchase-orders/{order_id}/cancel")
def api_po_cancel(order_id: int, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    try:
        get_svc().commerce.cancel_purchase_order(order_id, user["u"], user["r"])
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/count/{warehouse_id}")
def api_count_list(warehouse_id: int, _user: Dict[str, Any] = Depends(current_user)) -> List[Dict[str, Any]]:
    return get_svc().db.get_products(warehouse_id=warehouse_id)


@app.post("/api/count/apply")
def api_count_apply(body: StockCountApplyIn, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    try:
        pairs = [(int(x[0]), float(x[1])) for x in body.counts]
        n = get_svc().db.apply_stock_count_adjustments(pairs, body.warehouse_id, body.note, user["u"], user["r"])
        return {"ok": True, "adjusted_count": n}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ------------------------------------------------------------------
# 7. Pazaryeri, Yapay Zeka & Gelişmiş Raporlar
# ------------------------------------------------------------------
@app.get("/api/marketplace")
def api_marketplace(platform: str = Query(default="Trendyol"), _user: Dict[str, Any] = Depends(current_user)) -> List[Dict[str, Any]]:
    return get_svc().db.get_marketplace_feed(platform)


@app.post("/api/marketplace/simulate")
def api_marketplace_simulate(body: MarketplaceActionIn, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    s = get_svc()
    feed = [r for r in s.db.get_marketplace_feed(body.platform) if float(r["stock"]) >= 2][:2]
    if not feed:
        raise HTTPException(status_code=400, detail="Simülasyon için en az 2 adet stoğu olan ürün gerekir.")
    wh_id = body.warehouse_id or s.db.get_warehouses()[0]["id"]
    sim = [{"sku": r["sku"], "barcode": r["barcode"], "stock": r["stock"] - 1, "price_incl_vat": r["price_incl_vat"]} for r in feed]
    return s.db.apply_marketplace_sync(body.platform, sim, wh_id, False, user["u"], user["r"])


@app.post("/api/marketplace/push")
def api_marketplace_push(body: MarketplaceActionIn, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    s = get_svc()
    feed = s.db.get_marketplace_feed(body.platform)
    return s.integrations.push_marketplace_inventory(body.platform, feed, user["u"], user["r"])


@app.post("/api/marketplace/test")
def api_marketplace_test(body: MarketplaceActionIn, _user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    ok, msg = get_svc().integrations.test_marketplace_connection(body.platform)
    return {"ok": ok, "message": msg}


@app.get("/api/marketplace/export/{fmt}")
def api_marketplace_export(fmt: str, platform: str = Query(default="Trendyol"), _user: Dict[str, Any] = Depends(current_user)) -> Response:
    s = get_svc()
    feed = s.db.get_marketplace_feed(platform)
    if fmt == "json":
        return _temp_file_response(".json", f"{platform.lower()}_akis.json", "application/json", lambda path: reports.export_marketplace_json(path, platform, feed))
    return _temp_file_response(".csv", f"{platform.lower()}_akis.csv", "text/csv; charset=utf-8", lambda path: reports.export_marketplace_csv(path, platform, feed))


@app.get("/api/analytics/dead-stock")
def api_dead_stock(days: int = Query(default=30), _user: Dict[str, Any] = Depends(current_user)) -> List[Dict[str, Any]]:
    return get_svc().db.get_dead_stock_report(days)


@app.get("/api/analytics/turnover")
def api_turnover(_user: Dict[str, Any] = Depends(current_user)) -> List[Dict[str, Any]]:
    return get_svc().db.get_turnover_and_profitability_report()


@app.get("/api/forecast")
def api_forecast(
    mode: str = Query(default="Hibrit (30+90g ML)"),
    cover_days: int = Query(default=30, ge=1, le=365),
    safety_days: int = Query(default=7, ge=0, le=90),
    _user: Dict[str, Any] = Depends(current_user),
) -> Dict[str, Any]:
    s = get_svc()
    rows = s.ai.forecast_stock_depletion(mode=mode, cover_days=cover_days, safety_days=safety_days)
    active_accs = [float(r["accuracy_pct"]) for r in rows if float(r.get("sold_90d", 0)) > 0 and float(r.get("accuracy_pct", 0)) > 0]
    avg_acc = round(sum(active_accs) / len(active_accs), 1) if active_accs else 0.0
    abc_counts = {"A": 0, "B": 0, "C": 0}
    for r in rows:
        cls = str(r.get("abc_xyz", "CZ"))[:1]
        if cls in abc_counts:
            abc_counts[cls] += 1
    return {
        "engine": s.ai.engine_label,
        "ml_active": bool(getattr(s.ai, "ml_active", False)),
        "mode": mode,
        "cover_days": cover_days,
        "safety_days": safety_days,
        "summary": {
            "total": len(rows),
            "avg_accuracy_pct": avg_acc,
            "abc_counts": abc_counts,
            "urgent_count": sum(1 for r in rows if r["risk"] in ("TÜKENDİ", "ACİL (≤7 Gün)")),
            "order_count": sum(1 for r in rows if float(r["recommended_order_qty"]) > 0),
            "total_budget_incl": round(sum(float(r["estimated_cost_incl"]) for r in rows), 2),
        },
        "rows": rows,
    }


@app.get("/api/forecast/export/{fmt}")
def api_forecast_export(
    fmt: str,
    mode: str = Query(default="Hibrit (30+90g ML)"),
    cover_days: int = Query(default=30, ge=1, le=365),
    safety_days: int = Query(default=7, ge=0, le=90),
    _user: Dict[str, Any] = Depends(current_user),
) -> Response:
    s = get_svc()
    rows = s.ai.forecast_stock_depletion(mode=mode, cover_days=cover_days, safety_days=safety_days)
    hdrs = ["SKU", "Ürün", "ABC-XYZ", "Mevcut", "30g Satış", "90g Satış", "ML Günlük Hız", "Model", "Doğruluk %", "Emniyet Stoğu", "ROP", "Tükenme", "Önerilen Sipariş", "Tutar (Dahil)", "Risk"]
    data = [
        [
            r["sku"], r["name"], r.get("abc_xyz", "-"), r["current_qty"], r["sold_30d"], r["sold_90d"],
            r["predicted_daily_demand"], r.get("model_used", "-"), f"%{r.get('accuracy_pct', 0):.0f}",
            r.get("safety_stock_qty", 0), r.get("reorder_point", 0),
            "TÜKENDİ" if r["days_until_stockout"] == 0 else (f"{r['days_until_stockout']:.1f}g" if r["days_until_stockout"] is not None else "Durağan"),
            r["recommended_order_qty"], r["estimated_cost_incl"], r["risk"],
        ]
        for r in rows
    ]
    if fmt == "pdf":
        return _temp_file_response(".pdf", "yek_ai_talep_tahmini.pdf", "application/pdf", lambda p: reports.export_table_report_pdf(p, s.db.get_company_name(), f"AI ML Talep Tahmini ({mode})", f"Motor: {s.ai.engine_label} | Kapsama: {cover_days}g, Emniyet: {safety_days}g", hdrs, data))
    if fmt == "csv":
        return _temp_file_response(".csv", "yek_ai_talep_tahmini.csv", "text/csv; charset=utf-8", lambda p: reports.export_to_csv(p, hdrs, data))
    return _temp_file_response(".xlsx", "yek_ai_talep_tahmini.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", lambda p: reports.export_to_excel(p, f"{s.db.get_company_name()} — AI ML Talep Tahmini", hdrs, data, "AI_Tahmin"))


class FxConfigIn(BaseModel):
    live_enabled: bool = True
    source: str = ""
    interval_label: str = ""
    usd_rate: Optional[float] = None
    eur_rate: Optional[float] = None


@app.get("/api/anomalies")
def api_anomalies(
    work_start: int = Query(default=8, ge=0, le=23),
    work_end: int = Query(default=20, ge=1, le=24),
    waste_pct: float = Query(default=12.0, gt=0, le=100),
    _admin: Dict[str, Any] = Depends(require_admin),
) -> Dict[str, Any]:
    s = get_svc()
    s.db.set_setting("work_start_hour", str(work_start))
    s.db.set_setting("work_end_hour", str(work_end))
    return {
        "engine": s.ai.engine_label,
        "work_start": work_start,
        "work_end": work_end,
        "waste_pct": waste_pct,
        "anomalies": s.ai.detect_anomalies(work_start_hour=work_start, work_end_hour=work_end, waste_ratio_threshold=waste_pct / 100.0),
    }


@app.get("/api/admin/anomalies/export/{fmt}")
def api_export_anomalies(
    fmt: str,
    work_start: int = Query(default=8),
    work_end: int = Query(default=20),
    waste_pct: float = Query(default=12.0),
    _admin: Dict[str, Any] = Depends(require_admin),
) -> Response:
    s = get_svc()
    anoms = s.ai.detect_anomalies(work_start_hour=work_start, work_end_hour=work_end, waste_ratio_threshold=waste_pct / 100.0)
    hdrs = ["Önem", "Tür", "Tarih/Saat", "Kullanıcı", "Hedef", "Depo", "Miktar", "Ölçüm", "Neden"]
    rows = [[a["severity"], a["anomaly_type"], a["date_time"], a["username"], a["target"], a["warehouse"], a["qty_text"], a["metric"], a["reason"]] for a in anoms]
    if fmt == "pdf":
        return _temp_file_response(".pdf", "yek_anomali_raporu.pdf", "application/pdf", lambda p: reports.export_table_report_pdf(p, s.db.get_company_name(), "AI Anomali Uyarıları", f"Toplam {len(rows)} uyarı", hdrs, rows))
    return _temp_file_response(".xlsx", "yek_anomali_raporu.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", lambda p: reports.export_to_excel(p, f"{s.db.get_company_name()} — AI Anomali Uyarıları", hdrs, rows, "Anomaliler"))


# ------------------------------------------------------------------
# 8. Admin Paneli (Kullanıcılar, Denetim, Ayarlar, Kur, Demo, Yedek, Log)
# ------------------------------------------------------------------
@app.get("/api/admin/users")
def api_admin_users(admin: Dict[str, Any] = Depends(require_admin)) -> List[Dict[str, Any]]:
    return get_svc().db.get_users(admin["r"])


@app.post("/api/admin/users")
def api_admin_add_user(body: UserCreateIn, admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    try:
        uid = get_svc().db.add_user(body.username, body.password, body.full_name, body.role, admin["u"], admin["r"])
        return {"ok": True, "id": uid}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/admin/users/{user_id}")
def api_admin_upd_user(user_id: int, body: UserUpdateIn, admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    try:
        get_svc().db.update_user(user_id, body.full_name, body.role, body.new_password, body.is_active, admin["uid"], admin["u"], admin["r"])
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/admin/users/{user_id}")
def api_admin_del_user(user_id: int, admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    try:
        get_svc().db.delete_user(user_id, admin["uid"], admin["u"], admin["r"])
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/admin/audit-logs")
def api_admin_audit(
    username: str = Query(default="Tümü"),
    action_type: str = Query(default="Tümü"),
    q: str = Query(default=""),
    _admin: Dict[str, Any] = Depends(require_admin),
) -> List[Dict[str, Any]]:
    return get_svc().db.get_audit_logs(username, action_type, q, limit=300)


@app.get("/api/admin/audit-logs/export/{fmt}")
def api_admin_audit_export(
    fmt: str,
    username: str = Query(default="Tümü"),
    action_type: str = Query(default="Tümü"),
    q: str = Query(default=""),
    _admin: Dict[str, Any] = Depends(require_admin),
) -> Response:
    s = get_svc()
    logs = s.db.get_audit_logs(username, action_type, q, limit=500)
    hdrs = ["Tarih", "Saat", "Kullanıcı", "Rol", "İşlem Türü", "Hedef", "Detay"]
    rows = [[l["log_date"], l["log_time"], l["username"], l["user_role"], l["action_type"], l["target"], l["details"]] for l in logs]
    if fmt == "csv":
        return _temp_file_response(".csv", "yek_denetim_kayitlari.csv", "text/csv; charset=utf-8", lambda p: reports.export_to_csv(p, hdrs, rows))
    return _temp_file_response(".xlsx", "yek_denetim_kayitlari.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", lambda p: reports.export_to_excel(p, f"{s.db.get_company_name()} — Denetim Kayıtları", hdrs, rows, "Denetim"))


@app.get("/api/admin/settings")
def api_admin_get_settings(_admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    s = get_svc()
    db_sz = os.path.getsize(s.db.db_path) if os.path.isfile(s.db.db_path) else 0
    return {
        "company_name": s.db.get_company_name(),
        "default_critical_level": s.db.get_default_critical_level(),
        "work_start_hour": int(s.db.get_setting("work_start_hour", "8") or "8"),
        "work_end_hour": int(s.db.get_setting("work_end_hour", "20") or "20"),
        "rates": s.fx_stream.get_snapshot(),
        "fx_live_enabled": s.fx_stream.enabled,
        "fx_source": s.fx_stream.source,
        "fx_interval": s.fx_stream.interval_label,
        "fx_sources": list(FX_SOURCES),
        "fx_intervals": list(FX_INTERVAL_LABELS),
        "printer_modes": list(PRINTER_MODES),
        "paper_widths": list(PAPER_WIDTHS),
        "db_path": s.db.db_path,
        "db_size_kb": round(db_sz / 1024.0, 1),
    }


@app.post("/api/admin/fx-config")
def api_admin_fx_config(body: FxConfigIn, admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    s = get_svc()
    src = body.source if body.source in FX_SOURCES else s.fx_stream.source
    iv = body.interval_label if body.interval_label in FX_INTERVAL_LABELS else s.fx_stream.interval_label
    s.db.set_setting("fx_live_enabled", "1" if body.live_enabled else "0")
    s.db.set_setting("fx_live_source", src)
    s.db.set_setting("fx_live_interval", iv)
    s.fx_stream.configure(body.live_enabled, src, iv)
    if not body.live_enabled and body.usd_rate and body.eur_rate:
        s.finance.update_exchange_rates(body.usd_rate, body.eur_rate, admin["u"], admin["r"])
        s.fx_stream.set_manual_rates(body.usd_rate, body.eur_rate)
    elif body.live_enabled:
        try:
            s.fx_stream.force_refresh()
        except Exception:
            pass
    return {"ok": True, "rates": s.fx_stream.get_snapshot()}


@app.post("/api/admin/restore")
async def api_admin_restore(file: UploadFile = File(...), admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    s = get_svc()
    if not (file.filename or "").lower().endswith(".db"):
        raise HTTPException(status_code=400, detail="Yalnızca geçerli bir SQLite .db yedek dosyası seçiniz.")
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".db")
    try:
        tmp.write(await file.read())
        tmp.close()
        s.db.restore_database(tmp.name, admin["u"], admin["r"])
        return {"ok": True, "message": "Veritabanı yedekten başarıyla geri yüklendi."}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


@app.post("/api/admin/printer/test")
def api_admin_printer_test(admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    try:
        ok, msg = get_svc().printer.print_test_page(admin["u"], admin["r"])
        return {"ok": ok, "message": msg}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/admin/printer/drawer")
def api_admin_printer_drawer(admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    try:
        ok, msg = get_svc().printer.open_cash_drawer(admin["u"], admin["r"])
        return {"ok": ok, "message": msg}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/admin/efatura/test")
def api_admin_efatura_test(_admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    ok, msg = get_svc().integrations.test_efatura_connection()
    return {"ok": ok, "message": msg}


@app.post("/api/admin/logs/clear")
def api_admin_logs_clear(_admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    clear_logs()
    return {"ok": True}


@app.put("/api/admin/settings")
def api_admin_save_settings(body: SettingsIn, admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    try:
        get_svc().db.update_general_settings(body.company_name, body.default_critical_level, admin["u"], admin["r"])
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/admin/fx-rates")
def api_admin_fx_rates(body: FxRatesIn, admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    s = get_svc()
    s.db.set_setting("fx_live_enabled", "1" if body.live_enabled else "0")
    s.fx_stream.configure(body.live_enabled, s.fx_stream.source, s.fx_stream.interval_label)
    if not body.live_enabled:
        s.finance.update_exchange_rates(body.usd_rate, body.eur_rate, admin["u"], admin["r"])
        s.fx_stream.set_manual_rates(body.usd_rate, body.eur_rate)
    else:
        try:
            s.fx_stream.force_refresh()
        except Exception:
            pass
    return {"ok": True, "rates": s.fx_stream.get_snapshot()}


@app.post("/api/admin/demo")
def api_load_demo(admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    s = get_svc()
    return {"ok": True, "stats": load_rich_demo_data(s.db, s.finance, s.commerce, admin["u"], admin["r"])}


@app.post("/api/admin/reset")
def api_reset_db(admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    s = get_svc()
    reset_database(s.db, s.finance, s.commerce, admin["u"], admin["r"])
    return {"ok": True}


@app.get("/api/admin/backup-download")
def api_backup_download(admin: Dict[str, Any] = Depends(require_admin)) -> Response:
    s = get_svc()
    tmp_dir = tempfile.mkdtemp(prefix="yek_bk_")
    try:
        bk_path = s.db.backup_database(tmp_dir, admin["u"], admin["r"])
        with open(bk_path, "rb") as fh:
            data = fh.read()
        return Response(content=data, media_type="application/octet-stream", headers={"Content-Disposition": f'attachment; filename="{os.path.basename(bk_path)}"'})
    finally:
        import shutil
        shutil.rmtree(tmp_dir, ignore_errors=True)


@app.get("/api/admin/hardware-api")
def api_admin_get_hw(_admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    s = get_svc()
    return {"printer": s.printer.get_config(), "integrations": s.integrations.get_config()}


@app.put("/api/admin/hardware-api")
def api_admin_save_hw(body: Dict[str, Any], admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    s = get_svc()
    if "printer" in body and isinstance(body["printer"], dict):
        s.printer.save_config(body["printer"], admin["u"], admin["r"])
    if "integrations" in body and isinstance(body["integrations"], dict):
        s.integrations.save_config(body["integrations"], admin["u"], admin["r"])
    return {"ok": True}


@app.get("/api/admin/logs")
def api_admin_logs(_admin: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    return {"logs": read_recent_logs(200)}


# ------------------------------------------------------------------
# PWA Manifest, Service Worker, YEK Logosu ve Ön Yüz Sunumu
# ------------------------------------------------------------------
@app.get("/manifest.json")
def pwa_manifest() -> JSONResponse:
    return JSONResponse(
        content={
            "name": APP_NAME,
            "short_name": APP_SHORT_NAME,
            "description": "YEK ERP | Akıllı Stok, POS, Cari, Üretim & Yapay Zeka Yönetim Sistemi — Geliştirici: Yusuf Efe Karagöz",
            "start_url": "/",
            "display": "standalone",
            "background_color": "#0F172A",
            "theme_color": "#1D4ED8",
            "icons": [
                {"src": "/assets/yek_logo_256.png", "sizes": "256x256", "type": "image/png", "purpose": "any maskable"},
                {"src": "/assets/yek_logo.png", "sizes": "1024x1024", "type": "image/png", "purpose": "any maskable"},
            ],
        },
        media_type="application/manifest+json",
    )


@app.get("/sw.js")
def pwa_sw() -> FileResponse:
    return FileResponse(os.path.join(STATIC_DIR, "sw.js"), media_type="application/javascript")


if os.path.isdir(ASSETS_DIR):
    app.mount("/assets", StaticFiles(directory=ASSETS_DIR), name="assets")
if os.path.isdir(IMAGES_DIR):
    app.mount("/images", StaticFiles(directory=IMAGES_DIR), name="images")
if os.path.isdir(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.api_route("/", methods=["GET", "HEAD"])
def index_page() -> FileResponse:
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run("web_app.server:app", host="0.0.0.0", port=port, reload=False)
