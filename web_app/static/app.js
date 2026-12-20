let TOKEN = localStorage.getItem("yek_token") || "";
let USER = null;
let CAN_ADMIN = false;
let IS_DEMO = false;
let ACTIVE_PAGE = "dashboard";
let CART = {};
let LAST_INV_ID = null;
let PRODS_CACHE = [];
let WH_CACHE = [];
let CUST_CACHE = [];
let SUP_CACHE = [];
let ALERTS_CACHE = [];
let DEFERRED_INSTALL = null;
let SCAN_STREAM = null, SCAN_TIMER = null, SCAN_CB = null;

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtTL = (n) => Number(n || 0).toLocaleString("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + " ₺";
const fmtQ = (n) => Number(n || 0).toLocaleString("tr-TR", { maximumFractionDigits: 2 });
const isAdmin = () => Boolean(CAN_ADMIN);
const CHART_PALETTE = ["#3B82F6", "#10B981", "#F59E0B", "#8B5CF6", "#EC4899", "#06B6D4", "#EF4444", "#84CC16"];

const NAV_ITEMS = [
  ["dashboard", "📊 Ana Panel"],
  ["pos", "💳 Hızlı Satış POS"],
  ["customers", "👥 Müşteriler & Cari"],
  ["quick", "⚡ Hızlı Barkod"],
  ["products", "📦 Ürün Yönetimi"],
  ["warehouses", "🏭 Depolar & Transfer"],
  ["movements", "🔄 Hareketler & e-Belge"],
  ["bom", "⚙️ Üretim Reçetesi"],
  ["suppliers", "🏢 Tedarikçiler"],
  ["orders", "🛒 Sipariş Önerisi"],
  ["purchase_orders", "🛍️ Satın Alma Siparişleri"],
  ["forecast", "🤖 Talep Tahmini (AI)"],
  ["count", "📋 Stok Sayım"],
  ["marketplace", "🌐 Pazaryeri"],
  ["analytics", "📈 Gelişmiş Raporlar"],
  ["admin", "🛡️ Admin Paneli", true],
];

function toast(msg) {
  const el = $("toast"); el.textContent = msg; el.classList.remove("hidden");
  clearTimeout(window._tId); window._tId = setTimeout(() => el.classList.add("hidden"), 3200);
}

async function api(path, opts = {}) {
  const headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
  if (TOKEN) headers["Authorization"] = `Bearer ${TOKEN}`;
  const maxRetries = opts.noRetry ? 0 : 2;
  let lastErr = null;
  for (let attempt = 0; attempt <= maxRetries; attempt++) {
    try {
      const res = await fetch(path, { ...opts, headers });
      if ((res.status === 502 || res.status === 503 || res.status === 504) && attempt < maxRetries) {
        toast("⏳ Bulut sunucu uyandırılıyor, otomatik yeniden deneniyor...");
        await new Promise((r) => setTimeout(r, 2200 * (attempt + 1)));
        continue;
      }
      const data = await res.json().catch(() => ({}));
      if (res.status === 401) { logout(true); throw new Error(data.detail || "Oturum süresi doldu."); }
      if (!res.ok) throw new Error(data.detail || `Hata (${res.status})`);
      return data;
    } catch (err) {
      lastErr = err;
      if (attempt < maxRetries && (err.name === "TypeError" || String(err.message).includes("Failed to fetch"))) {
        toast("⏳ Sunucu bağlantısı bekleniyor, yeniden deneniyor...");
        await new Promise((r) => setTimeout(r, 2200 * (attempt + 1)));
        continue;
      }
      throw err;
    }
  }
  throw lastErr || new Error("Sunucuya ulaşılamadı.");
}
function dlUrl(path) { return path + (path.includes("?") ? "&" : "?") + "token=" + encodeURIComponent(TOKEN); }

// PWA & Tema & Tam Ekran
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").then((reg) => reg.update?.()).catch(() => {});
  let _swReloaded = false;
  navigator.serviceWorker.addEventListener("controllerchange", () => {
    if (!_swReloaded) { _swReloaded = true; window.location.reload(); }
  });
}
window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault(); DEFERRED_INSTALL = e;
  $("install-btn-login")?.classList.remove("hidden"); $("install-btn-top")?.classList.remove("hidden");
});
async function triggerInstall() {
  if (!DEFERRED_INSTALL) return toast("iPhone: Paylaş -> Ana Ekrana Ekle | Android: Menü -> Uygulamayı Yükle");
  DEFERRED_INSTALL.prompt(); await DEFERRED_INSTALL.userChoice; DEFERRED_INSTALL = null;
}
$("install-btn-login")?.addEventListener("click", triggerInstall);
$("install-btn-top")?.addEventListener("click", triggerInstall);

if (localStorage.getItem("yek_theme") === "light") document.body.classList.add("light");
function syncThemeBtn() {
  const b = $("theme-toggle-btn");
  if (b) b.textContent = document.body.classList.contains("light") ? "🌙 Koyu Tema" : "☀️ Açık Tema";
}
window.toggleTheme = () => {
  document.body.classList.toggle("light");
  localStorage.setItem("yek_theme", document.body.classList.contains("light") ? "light" : "dark");
  syncThemeBtn();
};
window.showShortcuts = () => {
  openModal("⌨️ Kısayollar & Hızlı Erişim", `<div class="muted">• <b>F11 / ⛶ Tam Ekran:</b> Tam ekran modu aç/kapat<br/>• <b>Enter:</b> Barkod/SKU okutma, arama ve giriş onayı<br/>• <b>Admin Paneli:</b> Güvenlik gereği yalnızca yerel bilgisayarda (localhost) görünür.</div>`);
};
window.toggleFullscreen = () => {
  if (!document.fullscreenElement) document.documentElement.requestFullscreen?.().catch(() => {});
  else document.exitFullscreen?.().catch(() => {});
};
window.openDrawer = () => { $("sidebar").classList.add("open"); $("drawer-backdrop").classList.remove("hidden"); };
window.closeDrawer = () => { $("sidebar").classList.remove("open"); $("drawer-backdrop").classList.add("hidden"); };
window.openModal = (title, html) => { $("modal-title").textContent = title; $("modal-body").innerHTML = html; $("modal-wrap").classList.remove("hidden"); };
window.closeModal = () => $("modal-wrap").classList.add("hidden");

// Giriş / Kayıt Sekme Geçişi & Oturum
window.switchAuthTab = (mode) => {
  const isReg = mode === "register";
  $("login-form")?.classList.toggle("hidden", isReg);
  $("register-form")?.classList.toggle("hidden", !isReg);
  $("atab-login")?.classList.toggle("active", !isReg);
  $("atab-reg")?.classList.toggle("active", isReg);
  $("auth-card")?.classList.toggle("wide", isReg);
  if ($("login-err")) $("login-err").textContent = "";
  if ($("reg-err")) $("reg-err").textContent = "";
};

window.onRegAcctTypeChange = () => {
  const isCorp = ($("reg-acct-type")?.value || "").includes("Kurumsal");
  if ($("reg-tc-lbl")) $("reg-tc-lbl").textContent = isCorp ? "TCKN / VKN (10 Haneli VKN) *" : "TCKN / VKN (11 Haneli TCKN) *";
  if ($("reg-tc")) {
    $("reg-tc").maxLength = isCorp ? 10 : 11;
    $("reg-tc").placeholder = isCorp ? "10 haneli Vergi Kimlik No (VKN)" : "11 haneli TC Kimlik No";
  }
  if ($("reg-comp-lbl")) $("reg-comp-lbl").textContent = isCorp ? "Şirket Unvanı (Ltd. / A.Ş.) *" : "Şirket / İşletme Adı *";
  if ($("reg-comp")) $("reg-comp").placeholder = isCorp ? "Örn: Yıldız Ticaret Ltd. Şti." : "Firma / Şahıs İşletmesi Adı";
};

$("register-form")?.addEventListener("submit", async (e) => {
  e.preventDefault(); $("reg-err").textContent = "";
  const p1 = $("reg-pass").value, p2 = $("reg-pass2").value;
  if (p1 !== p2) { $("reg-err").textContent = "Girilen şifreler birbiriyle eşleşmiyor."; return; }
  try {
    const d = await api("/api/auth/register", {
      method: "POST",
      body: JSON.stringify({
        account_type: $("reg-acct-type")?.value || "Bireysel / Şahıs",
        full_name: $("reg-fname").value.trim(),
        tc_no: $("reg-tc").value.trim(),
        email: $("reg-email").value.trim(),
        phone: $("reg-phone").value.trim(),
        username: $("reg-user").value.trim(),
        password: p1,
        password_confirm: p2,
        company_name: $("reg-comp").value.trim(),
        company_address: $("reg-addr").value.trim(),
        company_description: $("reg-desc").value.trim(),
      }),
    });
    TOKEN = d.token; USER = d.user; CAN_ADMIN = Boolean(d.can_admin); IS_DEMO = false; localStorage.setItem("yek_token", TOKEN);
    e.target.reset();
    toast("✅ Kaydınız oluşturuldu, hoş geldiniz!");
    enterApp(d.company, d.rates);
  } catch (err) { $("reg-err").textContent = err.message; }
});

window.demoLogin = async (role) => {
  if ($("login-err")) $("login-err").textContent = "";
  try {
    const d = await api("/api/auth/demo-login", { method: "POST", body: JSON.stringify({ role }) });
    TOKEN = d.token; USER = d.user; CAN_ADMIN = Boolean(d.can_admin); IS_DEMO = true; localStorage.setItem("yek_token", TOKEN);
    toast(role === "admin" ? "🛡️ Yönetici Demosu açıldı (güvenli token)." : "👤 Personel Demosu açıldı (güvenli token).");
    enterApp(d.company, d.rates, d.demo_reset_note);
  } catch (err) {
    if ($("login-err")) $("login-err").textContent = err.message;
    toast(err.message);
  }
};

$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault(); $("login-err").textContent = "";
  try {
    const d = await api("/api/auth/login", { method: "POST", body: JSON.stringify({ username: $("login-user").value, password: $("login-pass").value }) });
    TOKEN = d.token; USER = d.user; CAN_ADMIN = Boolean(d.can_admin); IS_DEMO = false; localStorage.setItem("yek_token", TOKEN);
    enterApp(d.company, d.rates);
  } catch (err) { $("login-err").textContent = err.message; }
});
window.logout = (silent = false) => {
  TOKEN = ""; USER = null; CAN_ADMIN = false; IS_DEMO = false; localStorage.removeItem("yek_token"); clearInterval(window._fxTimer);
  $("demo-banner")?.classList.add("hidden");
  $("app-view").classList.add("hidden"); $("login-view").classList.remove("hidden");
  if (!silent) toast("Oturum kapatıldı.");
};

function paintFx(r) {
  if (!r) return;
  $("fx-ticker").textContent = `${r.enabled ? "🟢" : "⚪"} USD: ${Number(r.USD || 0).toFixed(4)}₺ | EUR: ${Number(r.EUR || 0).toFixed(4)}₺`;
}
window.refreshRatesNow = async () => { try { paintFx(await api("/api/rates/refresh", { method: "POST" })); toast("Kurlar güncellendi."); } catch (e) { toast(e.message); } };

function buildSidebar() {
  $("sb-nav").innerHTML = NAV_ITEMS.filter((it) => !it[2] || isAdmin()).map(([k, lbl]) =>
    `<button class="sb-item ${ACTIVE_PAGE === k ? "active" : ""}" data-p="${k}" onclick="goPage('${k}')">${lbl}</button>`
  ).join("");
}

async function enterApp(company, rates, demoNote = "") {
  const brand = company || "YEK ERP | Akıllı Stok, POS ve Cari Yönetim Sistemi";
  $("login-view").classList.add("hidden"); $("app-view").classList.remove("hidden");
  $("sb-company").textContent = brand;
  $("sb-user").textContent = `${USER.full_name} (${USER.role}${IS_DEMO ? " • Demo" : ""})`;
  if ($("tb-info")) $("tb-info").textContent = `${brand} • ${USER.full_name}`;
  const dbn = $("demo-banner");
  if (dbn) {
    dbn.classList.toggle("hidden", !IS_DEMO);
    if (IS_DEMO && demoNote) dbn.innerHTML = `<span>✨ <b>${esc(demoNote)}</b></span>`;
  }
  syncThemeBtn();
  paintFx(rates);
  buildSidebar();
  await goPage("dashboard");
  clearInterval(window._fxTimer);
  window._fxTimer = setInterval(async () => { try { paintFx(await api("/api/rates")); } catch {} }, 5000);
}

window.goPage = async (key) => {
  if (key === "admin" && !CAN_ADMIN) return toast("Admin Paneli yalnızca yerel bilgisayardan (localhost) erişilebilir.");
  ACTIVE_PAGE = key;
  closeDrawer();
  document.querySelectorAll(".sb-item").forEach((b) => b.classList.toggle("active", b.dataset.p === key));
  document.querySelectorAll(".bnav-btn").forEach((b) => b.classList.toggle("active", b.dataset.page === key));
  $("page-root").innerHTML = `<div class="card muted center">Yükleniyor...</div>`;
  try {
    const map = {
      dashboard: renderDashboard, pos: renderPOS, customers: renderCustomers, quick: renderQuick,
      products: renderProducts, warehouses: renderWarehouses, movements: renderMovements, bom: renderBOM,
      suppliers: renderSuppliers, orders: renderOrders, purchase_orders: renderPurchaseOrders,
      forecast: renderForecast, count: renderCount, marketplace: renderMarketplace,
      analytics: renderAnalytics, admin: renderAdmin,
    };
    if (map[key]) await map[key]();
  } catch (err) {
    $("page-root").innerHTML = `<div class="card err-msg">Hata: ${esc(err.message)}</div>`;
  }
};

window.openNotifications = () => {
  const html = ALERTS_CACHE.length
    ? ALERTS_CACHE.map((a) => `<div class="card" style="margin-bottom:8px;border-color:${a.severity === "critical" ? "var(--danger)" : "var(--warning)"}"><strong>${a.icon || "⚠️"} ${esc(a.title)}</strong><div class="muted mt6">${esc(a.detail)}</div></div>`).join("")
    : `<div class="muted center">✅ Aktif uyarı bulunmuyor.</div>`;
  openModal(`🔔 Bildirim Merkezi (${ALERTS_CACHE.length})`, html);
};

// Matplotlib-tarzı SVG Grafikler (Kategori Dikey Bar + Aylık Giriş/Çıkış Çizgi + En Çok Hareket)
function svgVerticalBars(items) {
  if (!items || !items.length) return `<div class="muted center" style="padding:40px 0">Veri yok</div>`;
  const list = items.slice(0, 7);
  const W = 460, H = 220, padL = 36, padB = 42, padT = 16, cw = W - padL - 12, ch = H - padT - padB;
  const maxV = Math.max(...list.map((x) => Number(x[1] || 0)), 1);
  const bw = Math.max(18, Math.floor(cw / list.length) - 14);
  const step = cw / list.length;
  const grid = [0, 0.25, 0.5, 0.75, 1].map((t) => {
    const y = padT + ch * (1 - t);
    return `<line x1="${padL}" y1="${y}" x2="${W - 8}" y2="${y}" stroke="var(--border)" stroke-dasharray="3,3" stroke-opacity="0.5"/><text x="${padL - 5}" y="${y + 3}" text-anchor="end" fill="var(--muted)" font-size="9.5">${Math.round(maxV * t)}</text>`;
  }).join("");
  const bars = list.map(([lbl, val], i) => {
    const h = Math.max(3, (Number(val || 0) / maxV) * ch);
    const x = padL + i * step + (step - bw) / 2;
    const y = padT + ch - h;
    const col = CHART_PALETTE[i % CHART_PALETTE.length];
    return `<rect x="${x}" y="${y}" width="${bw}" height="${h}" rx="4" fill="${col}"/><text x="${x + bw / 2}" y="${H - 18}" text-anchor="middle" fill="var(--text)" font-size="9.5">${esc(String(lbl).slice(0, 10))}</text><text x="${x + bw / 2}" y="${y - 4}" text-anchor="middle" fill="var(--muted)" font-size="9">${fmtQ(val)}</text>`;
  }).join("");
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block">${grid}${bars}</svg>`;
}

function svgMonthlyTrend(labels, inArr, outArr) {
  if (!labels || !labels.length) return `<div class="muted center" style="padding:20px 0">Hareket verisi yok</div>`;
  const W = 460, H = 128, padL = 34, padR = 12, padT = 16, padB = 22, cw = W - padL - padR, ch = H - padT - padB;
  const maxV = Math.max(...inArr, ...outArr, 1);
  const px = (i) => padL + (labels.length === 1 ? cw / 2 : (i / (labels.length - 1)) * cw);
  const py = (v) => padT + ch - (Number(v || 0) / maxV) * ch;
  const line = (arr, col) => {
    const pts = arr.map((v, i) => `${px(i)},${py(v)}`).join(" ");
    const dots = arr.map((v, i) => `<circle cx="${px(i)}" cy="${py(v)}" r="3.2" fill="${col}"/>`).join("");
    return `<polyline fill="none" stroke="${col}" stroke-width="2.2" points="${pts}"/>${dots}`;
  };
  const xlbls = labels.map((l, i) => `<text x="${px(i)}" y="${H - 5}" text-anchor="middle" fill="var(--muted)" font-size="9.5">${esc(l)}</text>`).join("");
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block">
    <line x1="${padL}" y1="${padT + ch}" x2="${W - padR}" y2="${padT + ch}" stroke="var(--border)"/>
    <line x1="${padL}" y1="${padT + ch / 2}" x2="${W - padR}" y2="${padT + ch / 2}" stroke="var(--border)" stroke-dasharray="3,3" stroke-opacity="0.5"/>
    ${line(inArr, "#22C55E")}${line(outArr, "#EF4444")}${xlbls}
    <circle cx="${W - 102}" cy="9" r="3.5" fill="#22C55E"/><text x="${W - 94}" y="12" fill="var(--text)" font-size="9.5">Giriş</text>
    <circle cx="${W - 52}" cy="9" r="3.5" fill="#EF4444"/><text x="${W - 44}" y="12" fill="var(--text)" font-size="9.5">Çıkış</text>
  </svg>`;
}

function svgBars(items, color = "#3b82f6") {
  if (!items || !items.length) return `<div class="muted center">Veri yok</div>`;
  const maxV = Math.max(...items.map((x) => Number(x[1] || 0)), 1);
  return items.slice(0, 5).map(([lbl, val]) => {
    const pct = Math.max(4, Math.round((Number(val || 0) / maxV) * 100));
    return `<div style="margin-bottom:5px"><div class="row" style="justify-content:space-between;font-size:11.5px"><span>${esc(String(lbl).slice(0, 24))}</span><b>${fmtQ(val)}</b></div><div style="height:7px;background:var(--surface-alt);border-radius:99px;overflow:hidden;margin-top:2px"><div style="width:${pct}%;height:100%;background:${color};border-radius:99px"></div></div></div>`;
  }).join("");
}

// SVG Halka Grafik (Stok Sağlık Dağılımı)
function svgHealthDonut(totalTypes, critCount, expCount) {
  const safe = Math.max(0, Number(totalTypes || 0) - Number(critCount || 0));
  const crit = Math.max(0, Number(critCount || 0));
  const exp = Math.max(0, Number(expCount || 0));
  const sum = Math.max(1, safe + crit + exp);
  const R = 52, C = 2 * Math.PI * R;
  const segs = [
    { v: safe, col: "#22C55E", lbl: "Sağlıklı" },
    { v: crit, col: "#EF4444", lbl: "Kritik Stok" },
    { v: exp, col: "#F59E0B", lbl: "SKT Uyarısı" },
  ];
  let off = 0;
  const circles = segs.map((s) => {
    const len = (s.v / sum) * C;
    const el = `<circle cx="70" cy="70" r="${R}" fill="none" stroke="${s.col}" stroke-width="16" stroke-dasharray="${len.toFixed(1)} ${(C - len).toFixed(1)}" stroke-dashoffset="${(-off).toFixed(1)}" transform="rotate(-90 70 70)"/>`;
    off += len;
    return el;
  }).join("");
  const healthPct = Math.round((safe / Math.max(1, Number(totalTypes || 1))) * 100);
  return `<div class="row gap" style="justify-content:center;padding:8px 0">
    <svg width="140" height="140" viewBox="0 0 140 140">
      <circle cx="70" cy="70" r="${R}" fill="none" stroke="var(--surface-alt)" stroke-width="16"/>
      ${circles}
      <text x="70" y="67" text-anchor="middle" fill="var(--text)" font-size="20" font-weight="800">%${healthPct}</text>
      <text x="70" y="84" text-anchor="middle" fill="var(--muted)" font-size="10">Stok Sağlığı</text>
    </svg>
    <div style="display:flex;flex-direction:column;gap:8px;font-size:12px">
      <div><span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:#22C55E;margin-right:6px"></span>Sağlıklı Ürün: <b>${safe}</b></div>
      <div><span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:#EF4444;margin-right:6px"></span>Kritik Stok: <b>${crit}</b></div>
      <div><span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:#F59E0B;margin-right:6px"></span>SKT Yaklaşan: <b>${exp}</b></div>
    </div>
  </div>`;
}

// === 1. ANA PANEL (Görsel Hero Banner + 5 KPI + Halka/Bar/Çizgi Grafikler + SKT) ===
async function renderDashboard() {
  const d = await api("/api/dashboard");
  paintFx(d.rates); ALERTS_CACHE = d.alerts || []; $("notif-cnt").textContent = d.alert_count || 0;
  const s = d.stats;
  const ai = d.ai_insights || {};
  window._dashAiActions = ai.top_actions || [];
  $("page-root").innerHTML = `
    <div class="hero-banner">
      <img src="/assets/hero_banner.webp" alt="" class="hero-banner-bg" onerror="this.onerror=null;this.src='/assets/hero_banner.png'" />
      <div class="hero-overlay">
        <div class="hero-left">
          <img src="/assets/yek_logo_256.png" alt="YEK ERP" class="hero-logo" />
          <div>
            <h2 class="hero-title">${esc(d.company || "YEK ERP | Akıllı Stok, POS ve Cari Yönetim Sistemi")}</h2>
            <p class="hero-sub">Hoş geldin, <b>${esc(USER?.full_name || "Kullanıcı")}</b> • Gerçek zamanlı envanter, canlı döviz kurları ve yerel ML yapay zeka</p>
            <div class="hero-badges">
              <span class="hero-pill">🟢 Canlı USD: ${Number(d.rates?.USD || 0).toFixed(4)} ₺</span>
              <span class="hero-pill">💶 Canlı EUR: ${Number(d.rates?.EUR || 0).toFixed(4)} ₺</span>
              <span class="hero-pill">🔔 ${d.alert_count || 0} Aktif Uyarı</span>
            </div>
          </div>
        </div>
        <div class="hero-actions">
          <button class="qa-btn" onclick="goPage('pos')">💳 Hızlı Satış POS</button>
          <button class="qa-btn" onclick="goPage('products')">📦 Ürün Yönetimi</button>
          <button class="qa-btn" onclick="goPage('quick')">⚡ Barkod Okut</button>
          <button class="qa-btn" onclick="goPage('forecast')">🤖 AI Tahmin</button>
        </div>
      </div>
    </div>
    <div class="ai-insight-card">
      <div class="card-hdr">
        <h3>🤖 Yapay Zeka Akıllı Öngörü Kartı</h3>
        <div class="row gap">
          <span class="badge b-ok">${esc(ai.engine || "Yerel ML")}</span>
          ${ai.avg_accuracy_pct ? `<span class="badge b-warn">🎯 Backtest Doğruluk: %${Number(ai.avg_accuracy_pct).toFixed(1)}</span>` : ""}
          <button class="btn btn-sm btn-purple" onclick="goPage('forecast')">Tüm AI Tahminleri →</button>
        </div>
      </div>
      <div class="ai-headline">${esc(ai.headline || "AI talep öngörüsü hesaplanıyor...")}</div>
      ${(ai.top_actions || []).length ? `<div class="ai-action-grid">
        ${(ai.top_actions || []).map((a) => `<div class="ai-act-item ${a.risk.includes("ACİL") || a.risk.includes("TÜKENDİ") ? "crit" : "warn"}">
          <div>
            <div class="row" style="justify-content:space-between"><b>${esc(a.name)}</b><span class="badge ${a.risk.includes("ACİL") || a.risk.includes("TÜKENDİ") ? "b-crit" : "b-warn"}">${esc(a.abc_xyz || "-")} • ${esc(a.risk)}</span></div>
            <div class="muted mt6">${esc(a.action_text)}</div>
          </div>
          <div class="row" style="justify-content:space-between;margin-top:4px">
            <span class="muted">${esc(a.model_used || "ML")} ${a.accuracy_pct ? `(%${Number(a.accuracy_pct).toFixed(0)})` : ""}</span>
            ${Number(a.recommended_order_qty || 0) > 0 && a.supplier && a.supplier !== "-" ? `<button class="btn btn-sm btn-success" onclick="dashCreateAiPo(${a.product_id})">🛒 Sipariş (${fmtQ(a.recommended_order_qty)})</button>` : `<button class="btn btn-sm btn-teal" onclick="goPage('forecast')">🔍 İncele</button>`}
          </div>
        </div>`).join("")}
      </div>` : ""}
    </div>
    <div class="kpi-grid">
      <div class="kpi"><span>📦 Ürün Çeşidi</span><strong>${s.total_types}</strong></div>
      <div class="kpi teal"><span>📊 Toplam Stok</span><strong>${fmtQ(s.total_qty)}</strong></div>
      <div class="kpi purple"><span>💰 Stok Maliyet Değeri</span><strong>${fmtTL(s.total_cost)}</strong></div>
      <div class="kpi success"><span>📈 Net Kâr (Fire/İade Düş.)</span><strong>${fmtTL(s.realized_net_profit)}</strong></div>
      <div class="kpi danger"><span>🚨 Kritik / SKT Uyarısı</span><strong>${s.critical_count} Kritik | ${s.expiring_count} SKT</strong></div>
    </div>
    <div class="grid3">
      <div class="card"><div class="card-hdr"><h3>🎯 Envanter Sağlık Durumu</h3></div>${svgHealthDonut(s.total_types, s.critical_count, s.expiring_count)}</div>
      <div class="card"><div class="card-hdr"><h3>📊 Kategori Bazlı Stok Dağılımı</h3></div>${svgVerticalBars(d.category_dist)}</div>
      <div class="card">
        <div class="card-hdr"><h3>📈 Aylık Giriş-Çıkış Trendi</h3></div>
        ${svgMonthlyTrend(d.monthly_labels, d.monthly_in, d.monthly_out)}
        <div class="card-hdr mt10"><h3>🔥 En Çok Hareket Görenler</h3></div>
        ${svgBars(d.top_moving, "#3B82F6")}
      </div>
    </div>
    <div class="card warn-border">
      <div class="card-hdr"><h3 style="color:var(--warning)">⏰ SKT (Son Kullanma Tarihi) Uyarıları (30 Gün İçinde Dolacak veya Geçmiş Ürünler)</h3><button class="btn btn-sm btn-ghost" onclick="goPage('dashboard')">🔄 Yenile</button></div>
      <div class="tbl-wrap"><table><thead><tr><th>SKU</th><th>Ürün Adı</th><th>Parti / Lot No</th><th>SKT</th><th>Stok</th><th>SKT Durumu</th></tr></thead><tbody>
        ${(d.expiring_items || []).map((i) => `<tr class="${i.days_left <= 0 ? "crit" : "warn"}"><td>${esc(i.sku)}</td><td>${esc(i.name)}</td><td>${esc(i.lot_number || "-")}</td><td>${esc(i.expiry_date)}</td><td>${fmtQ(i.quantity)} ${esc(i.unit)}</td><td>${esc(i.expiry_status)}</td></tr>`).join("") || `<tr><td colspan="6" class="muted center">30 gün içinde SKT uyarısı bulunan ürün yok.</td></tr>`}
      </tbody></table></div>
    </div>`;
}

// === 2. HIZLI SATIŞ POS ===
async function renderPOS() {
  const [pr, whs, custs] = await Promise.all([api("/api/products"), api("/api/warehouses"), api("/api/customers")]);
  PRODS_CACHE = pr.products || []; WH_CACHE = whs; CUST_CACHE = custs;
  $("page-root").innerHTML = `
    <div class="card row gap">
      <input id="pos-code" class="grow" placeholder="Barkod / SKU / QR okutun ve Enter'a basın..." />
      <button class="btn btn-purple" onclick="openScanner((c)=>posAddByCode(c))">📷 Kamerayla Okut</button>
      <select id="pos-sel" class="grow">${PRODS_CACHE.map((p) => `<option value="${p.id}">${esc(p.sku)} — ${esc(p.name)} (${fmtTL(p.sale_price_tl_incl)})</option>`).join("")}</select>
      <input id="pos-qty" type="number" step="any" value="1" style="width:74px" />
      <button class="btn btn-primary" onclick="posAddSel()">+ Sepete Ekle</button>
    </div>
    <div class="grid2">
      <div class="card">
        <div class="card-hdr"><h3>🛒 Satış Sepeti</h3><button class="btn btn-sm btn-ghost" onclick="CART={};drawPosCart()">Temizle</button></div>
        <div id="pos-cart-box"></div>
      </div>
      <div class="card">
        <div class="card-hdr"><h3>💳 Ödeme, İndirim &amp; e-Belge</h3></div>
        <div class="form-grid">
          <select id="pos-wh">${WH_CACHE.map((w) => `<option value="${w.id}">${esc(w.name)}</option>`).join("")}</select>
          <select id="pos-cust"><option value="">Perakende (Kayıtsız)</option>${CUST_CACHE.map((c) => `<option value="${c.id}">${esc(c.name)} (Borç: ${fmtTL(c.balance)})</option>`).join("")}</select>
          <select id="pos-pay"><option>Nakit</option><option>Kredi Kartı</option><option>Veresiye</option><option>Havale / EFT</option></select>
          <select id="pos-dtype" onchange="drawPosCart()"><option>Yok</option><option>Yüzde (%)</option><option>Sabit Tutar (₺)</option></select>
          <input id="pos-dval" type="number" step="any" placeholder="İndirim (0)" oninput="drawPosCart()" />
        </div>
        <div id="pos-totals" class="card mt10" style="background:var(--surface-alt)"></div>
        <button class="btn btn-success btn-full" onclick="posCheckout()">✅ Satışı Tamamla &amp; Stoktan Düş</button>
        <div id="pos-last-actions" class="row gap mt10"></div>
      </div>
    </div>`;
  $("pos-code").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); posAddByCode(); } });
  drawPosCart();
  drawLastPosActions();
}
function addCartProd(p, q = 1) {
  if (!p) return;
  if (CART[p.id]) CART[p.id].qty += q; else CART[p.id] = { p, qty: q };
  drawPosCart(); toast(`🛒 ${p.name} eklendi.`);
}
window.posAddSel = () => { const id = Number($("pos-sel").value); addCartProd(PRODS_CACHE.find((x) => x.id === id), Number($("pos-qty").value || 1)); };
window.posAddByCode = async (codeArg) => {
  const code = (codeArg || $("pos-code").value || "").trim(); if (!code) return;
  try { addCartProd(await api(`/api/products/by-code/${encodeURIComponent(code)}`), Number($("pos-qty").value || 1)); $("pos-code").value = ""; }
  catch (e) { toast(e.message); }
};
window.adjCart = (id, d) => { if (!CART[id]) return; CART[id].qty += d; if (CART[id].qty <= 0) delete CART[id]; drawPosCart(); };
window.drawPosCart = () => {
  const rows = Object.values(CART);
  let gross = 0;
  $("pos-cart-box").innerHTML = rows.length ? `<div class="tbl-wrap"><table><thead><tr><th>Ürün</th><th>Miktar</th><th>Birim (Dahil)</th><th>Tutar</th><th></th></tr></thead><tbody>${rows.map(({ p, qty }) => {
    const line = Number(p.sale_price_tl_incl) * qty; gross += line;
    return `<tr><td>${esc(p.name)}</td><td>${fmtQ(qty)} ${esc(p.unit)}</td><td>${fmtTL(p.sale_price_tl_incl)}</td><td><b>${fmtTL(line)}</b></td><td><button class="btn btn-sm btn-ghost" onclick="adjCart(${p.id},-1)">-</button> <button class="btn btn-sm btn-ghost" onclick="adjCart(${p.id},1)">+</button></td></tr>`;
  }).join("")}</tbody></table></div>` : `<div class="muted center">Sepet boş.</div>`;
  const dt = $("pos-dtype")?.value || "Yok", dv = Number($("pos-dval")?.value || 0);
  const disc = dt === "Yüzde (%)" ? gross * Math.min(100, Math.max(0, dv)) / 100 : (dt === "Sabit Tutar (₺)" ? Math.min(gross, Math.max(0, dv)) : 0);
  const net = Math.max(0, gross - disc);
  $("pos-totals").innerHTML = `<div class="muted">Brüt Toplam: ${fmtTL(gross)} | İndirim: -${fmtTL(disc)}</div><div style="font-size:19px;font-weight:800;color:var(--success);margin-top:4px">GENEL TOPLAM: ${fmtTL(net)}</div>`;
};
function drawLastPosActions() {
  if (!LAST_INV_ID) return;
  $("pos-last-actions").innerHTML = `
    <a class="btn btn-sm btn-success" target="_blank" href="${dlUrl(`/api/invoices/${LAST_INV_ID}/receipt-pdf`)}">🧾 Satış Fişi PDF</a>
    <a class="btn btn-sm btn-primary" target="_blank" href="${dlUrl(`/api/invoices/${LAST_INV_ID}/efatura/pdf`)}">📄 e-Fatura PDF</a>
    <a class="btn btn-sm btn-purple" target="_blank" href="${dlUrl(`/api/invoices/${LAST_INV_ID}/efatura/xml`)}">{ } e-Fatura XML</a>
    <button class="btn btn-sm btn-teal" onclick="showThermal(${LAST_INV_ID})">🖨️ Termal Önizle</button>`;
}
window.showThermal = async (iid) => {
  const r = await api(`/api/invoices/${iid}/thermal`);
  openModal(`🖨️ Termal Fiş — ${r.invoice_no}`, `<pre class="term">${esc(r.text)}</pre>`);
};
window.posCheckout = async () => {
  const rows = Object.values(CART); if (!rows.length) return toast("Sepet boş.");
  try {
    const res = await api("/api/pos/checkout", {
      method: "POST", body: JSON.stringify({
        items: rows.map(({ p, qty }) => ({ product_id: p.id, quantity: qty })),
        warehouse_id: Number($("pos-wh").value),
        customer_id: $("pos-cust").value ? Number($("pos-cust").value) : null,
        payment_method: $("pos-pay").value, discount_type: $("pos-dtype").value, discount_value: Number($("pos-dval").value || 0),
      }),
    });
    LAST_INV_ID = res.invoice_id; CART = {}; drawPosCart(); drawLastPosActions();
    toast(`✅ Satış tamamlandı: ${res.invoice_no}`);
  } catch (e) { toast(e.message); }
};

// === 3. MÜŞTERİLER & CARİ ===
async function renderCustomers() {
  CUST_CACHE = await api("/api/customers");
  const totBal = CUST_CACHE.reduce((a, c) => a + Number(c.balance || 0), 0);
  $("page-root").innerHTML = `
    <div class="kpi-grid">
      <div class="kpi"><span>Toplam Müşteri</span><strong>${CUST_CACHE.length}</strong></div>
      <div class="kpi warning"><span>Borçlu Müşteri</span><strong>${CUST_CACHE.filter((c) => Number(c.balance) > 0).length}</strong></div>
      <div class="kpi danger"><span>Toplam Cari Alacak</span><strong>${fmtTL(totBal)}</strong></div>
    </div>
    <div class="card">
      <div class="card-hdr"><h3>➕ Yeni Müşteri Ekle</h3></div>
      <form id="cust-form" class="form-grid">
        <input id="c-name" placeholder="Firma / Kişi Adı *" required />
        <input id="c-phone" placeholder="Telefon" />
        <input id="c-tax" placeholder="VKN / TCKN" />
        <input id="c-addr" placeholder="Adres" />
        <input id="c-note" placeholder="Not" />
        <button class="btn btn-success" type="submit">Kaydet</button>
      </form>
    </div>
    <div class="card tbl-wrap"><table><thead><tr><th>Müşteri</th><th>Telefon</th><th>VKN/TC</th><th>Borç Bakiyesi</th><th>İşlemler</th></tr></thead><tbody>
      ${CUST_CACHE.map((c) => `<tr class="${Number(c.balance) > 0 ? "warn" : ""}"><td><b>${esc(c.name)}</b></td><td>${esc(c.phone || "-")}</td><td>${esc(c.tax_no || "-")}</td><td><b>${fmtTL(c.balance)}</b></td><td class="row gap">
        ${Number(c.balance) > 0 ? `<button class="btn btn-sm btn-success" onclick="collectCust(${c.id},'${esc(c.name)}',${c.balance})">💰 Tahsilat</button>` : ""}
        <a class="btn btn-sm btn-primary" target="_blank" href="${dlUrl(`/api/customers/${c.id}/statement-pdf`)}">📄 PDF Ekstre</a>
        ${isAdmin() ? `<button class="btn btn-sm btn-danger" onclick="delCust(${c.id})">🗑️</button>` : ""}
      </td></tr>`).join("")}
    </tbody></table></div>`;
  $("cust-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/customers", { method: "POST", body: JSON.stringify({ name: $("c-name").value, phone: $("c-phone").value, tax_no: $("c-tax").value, address: $("c-addr").value, notes: $("c-note").value }) });
      toast("✅ Müşteri eklendi."); renderCustomers();
    } catch (err) { toast(err.message); }
  });
}
window.collectCust = async (id, nm, bal) => {
  const amt = prompt(`${nm} tahsilat tutarı (₺) — Borç: ${fmtTL(bal)}`, String(bal));
  if (!amt || Number(amt) <= 0) return;
  try { await api(`/api/customers/${id}/collect`, { method: "POST", body: JSON.stringify({ amount: Number(amt), payment_method: "Nakit", note: "Web/Mobil tahsilat" }) }); toast("✅ Tahsilat işlendi."); renderCustomers(); }
  catch (e) { toast(e.message); }
};
window.delCust = async (id) => { if (!confirm("Müşteri silinsin mi?")) return; try { await api(`/api/customers/${id}`, { method: "DELETE" }); toast("Silindi."); renderCustomers(); } catch (e) { toast(e.message); } };

// === 4. HIZLI BARKOD TERMİNALİ ===
async function renderQuick() {
  WH_CACHE = await api("/api/warehouses");
  $("page-root").innerHTML = `
    <div class="card">
      <div class="card-hdr"><h3>⚡ Hızlı Barkod / QR Stok Giriş-Çıkış</h3></div>
      <div class="row gap">
        <input id="q-code" class="grow" placeholder="Barkod / SKU / QR okutun ve Enter'a basın..." />
        <button class="btn btn-purple" onclick="openScanner((c)=>{$('q-code').value=c;quickLookup();})">📷 Kamerayla Okut</button>
        <button class="btn btn-primary" onclick="quickLookup()">🔍 Bul</button>
      </div>
      <div id="q-prod-box" class="mt10 muted">Ürün okutulmayı bekliyor...</div>
      <div class="form-grid mt10">
        <select id="q-wh">${WH_CACHE.map((w) => `<option value="${w.id}">${esc(w.name)}</option>`).join("")}</select>
        <select id="q-type"><option>Satın Alma</option><option>Satış</option><option>Müşteri İadesi</option><option>Fire / Zayi</option></select>
        <input id="q-qty" type="number" step="any" value="1" placeholder="Miktar" />
        <input id="q-note" placeholder="Açıklama" />
        <button class="btn btn-success" onclick="quickApply()">✅ Hareketi İşle</button>
      </div>
    </div>`;
  $("q-code").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); quickLookup(); } });
}
window._qProd = null;
window.quickLookup = async () => {
  try {
    const p = await api(`/api/products/by-code/${encodeURIComponent($("q-code").value.trim())}`);
    window._qProd = p;
    $("q-prod-box").innerHTML = `<div class="card" style="background:var(--surface-alt)"><b>${esc(p.name)}</b> (${esc(p.sku)})<br/>Stok: <b>${fmtQ(p.quantity)} ${esc(p.unit)}</b> | Satış (KDV Dahil): <b>${fmtTL(p.sale_price_tl_incl)}</b></div>`;
  } catch (e) { window._qProd = null; $("q-prod-box").innerHTML = `<span class="err-msg">${esc(e.message)}</span>`; }
};
window.quickApply = async () => {
  if (!window._qProd) return toast("Önce barkod okutun.");
  try {
    const r = await api("/api/movements", { method: "POST", body: JSON.stringify({ product_id: window._qProd.id, movement_type: $("q-type").value, quantity: Number($("q-qty").value || 1), warehouse_id: Number($("q-wh").value), note: $("q-note").value }) });
    toast(`✅ İşlendi! Yeni stok: ${fmtQ(r.new_quantity)}`); quickLookup();
  } catch (e) { toast(e.message); }
};

// === 5. ÜRÜN YÖNETİMİ ===
async function renderProducts(smartQ = "") {
  const q = $("p-search")?.value?.trim() || "";
  const url = smartQ ? `/api/products?smart_q=${encodeURIComponent(smartQ)}` : `/api/products?q=${encodeURIComponent(q)}`;
  const [res, sups] = await Promise.all([api(url), api("/api/suppliers")]);
  PRODS_CACHE = res.products || []; SUP_CACHE = sups;
  $("page-root").innerHTML = `
    <div class="card">
      <div class="row gap">
        <input id="p-search" class="grow" value="${esc(smartQ || q)}" placeholder="Standart veya Akıllı Türkçe Arama (örn: kritik seviyedeki ürünler, en kârlı ürünler)..." />
        <button class="btn btn-primary" onclick="renderProducts()">🔍 Ara</button>
        <button class="btn btn-purple" onclick="renderProducts($('p-search').value||'kritik seviyedeki ürünler')">🤖 Akıllı Ara</button>
        <button class="btn btn-success" onclick="$('p-add-card').classList.toggle('hidden')">➕ Yeni Ürün</button>
        <a class="btn btn-teal" target="_blank" href="${dlUrl('/api/export/products/xlsx')}">📊 Excel</a>
        <a class="btn btn-ghost" target="_blank" href="${dlUrl('/api/export/products/pdf')}">📄 PDF</a>
      </div>
      ${res.mode === "smart" ? `<div class="mt6" style="color:#c4b5fd;font-size:12px;font-weight:700">🤖 ${esc(res.explanation)} (${res.count} ürün)</div>` : ""}
    </div>
    <div id="p-add-card" class="card hidden">
      <div class="card-hdr"><h3>➕ Yeni Ürün Kartı</h3></div>
      <form id="p-add-form" class="form-grid">
        <input id="np-bc" placeholder="Barkod *" required /><input id="np-sku" placeholder="SKU Kodu" />
        <input id="np-nm" placeholder="Ürün Adı *" required /><input id="np-br" placeholder="Marka" />
        <input id="np-vr" placeholder="Varyant (Renk/Beden)" /><input id="np-ct" placeholder="Kategori *" value="Genel" required />
        <select id="np-sup"><option value="">Tedarikçi Seçiniz</option>${SUP_CACHE.map((s) => `<option value="${esc(s.company_name)}">${esc(s.company_name)}</option>`).join("")}</select>
        <select id="np-un"><option>Adet</option><option>Kg</option><option>Litre</option><option>Koli</option><option>Paket</option></select>
        <select id="np-cur"><option>TL</option><option>USD</option><option>EUR</option></select>
        <select id="np-vat"><option value="20">%20 KDV</option><option value="10">%10 KDV</option><option value="1">%1 KDV</option><option value="0">%0 KDV</option></select>
        <input id="np-buy" type="number" step="any" placeholder="Alış Fiyatı *" required />
        <input id="np-sel" type="number" step="any" placeholder="Satış Fiyatı *" required />
        <input id="np-qty" type="number" step="any" placeholder="Başlangıç Stok" value="10" />
        <input id="np-cri" type="number" step="any" placeholder="Kritik Sınır" value="5" />
        <input id="np-lot" placeholder="Parti / Lot No" /><input id="np-skt" placeholder="SKT (YYYY-AA-GG)" />
        <input id="np-wmin" type="number" step="any" placeholder="Toptan Min Adet" value="0" />
        <input id="np-wpr" type="number" step="any" placeholder="Toptan Birim Fiyat" value="0" />
        <button class="btn btn-success" type="submit">💾 Ürünü Kaydet</button>
      </form>
    </div>
    <div class="card tbl-wrap"><table><thead><tr><th>SKU</th><th>Ürün</th><th>Kur</th><th>TL Maliyet</th><th>TL Satış (Dahil)</th><th>Marj</th><th>Stok</th><th>İşlemler</th></tr></thead><tbody>
      ${PRODS_CACHE.map((p) => `<tr class="${Number(p.quantity) <= Number(p.critical_level) ? "crit" : ""}">
        <td>${esc(p.sku)}</td><td><b>${esc(p.name)}</b><div class="muted">${esc(p.category)} • ${esc(p.barcode)}</div></td>
        <td>${esc(p.currency)}</td><td>${fmtTL(p.purchase_price_tl)}</td><td><b>${fmtTL(p.sale_price_tl_incl)}</b></td>
        <td>%${Number(p.profit_margin_pct || 0).toFixed(1)}</td><td><b>${fmtQ(p.quantity)} ${esc(p.unit)}</b></td>
        <td class="row gap">
          <button class="btn btn-sm btn-teal" onclick="showPriceHist(${p.id},'${esc(p.name)}')">📈</button>
          <a class="btn btn-sm btn-purple" target="_blank" href="${dlUrl(`/api/products/${p.id}/label-pdf`)}">🏷️ Etiket</a>
          <a class="btn btn-sm btn-ghost" target="_blank" href="${dlUrl(`/api/products/${p.id}/qr-png`)}">QR</a>
          ${isAdmin() ? `<button class="btn btn-sm btn-danger" onclick="delProd(${p.id})">🗑️</button>` : ""}
        </td></tr>`).join("")}
    </tbody></table></div>`;
  $("p-search").addEventListener("keydown", (e) => { if (e.key === "Enter") renderProducts(); });
  $("p-add-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/products", {
        method: "POST", body: JSON.stringify({
          barcode: $("np-bc").value, sku: $("np-sku").value, name: $("np-nm").value, brand: $("np-br").value,
          variant: $("np-vr").value, category: $("np-ct").value, supplier: $("np-sup").value, unit: $("np-un").value,
          currency: $("np-cur").value, vat_rate: Number($("np-vat").value), purchase_price: Number($("np-buy").value),
          sale_price: Number($("np-sel").value), quantity: Number($("np-qty").value || 0), critical_level: Number($("np-cri").value || 5),
          lot_number: $("np-lot").value, expiry_date: $("np-skt").value, wholesale_min_qty: Number($("np-wmin").value || 0), wholesale_price: Number($("np-wpr").value || 0),
        }),
      });
      toast("✅ Ürün eklendi."); renderProducts();
    } catch (err) { toast(err.message); }
  });
}
window.delProd = async (id) => { if (!confirm("Ürün silinsin mi?")) return; try { await api(`/api/products/${id}`, { method: "DELETE" }); toast("Ürün silindi."); renderProducts(); } catch (e) { toast(e.message); } };
window.showPriceHist = async (id, nm) => {
  const h = await api(`/api/products/${id}/price-history`);
  openModal(`📈 Fiyat Geçmişi — ${nm}`, `<div class="tbl-wrap"><table><thead><tr><th>Tarih</th><th>Kur</th><th>Eski Alış</th><th>Yeni Alış</th><th>Eski Satış</th><th>Yeni Satış</th><th>Kullanıcı</th></tr></thead><tbody>${h.map((x) => `<tr><td>${esc(x.change_date)}</td><td>${esc(x.currency)}</td><td>${x.old_purchase_price}</td><td>${x.new_purchase_price}</td><td>${x.old_sale_price}</td><td>${x.new_sale_price}</td><td>${esc(x.username)}</td></tr>`).join("")}</tbody></table></div>`);
};

// === 6. DEPOLAR & TRANSFER ===
async function renderWarehouses() {
  const [whs, ws, pr] = await Promise.all([api("/api/warehouses"), api("/api/warehouse-stocks"), api("/api/products")]);
  WH_CACHE = whs; PRODS_CACHE = pr.products || [];
  $("page-root").innerHTML = `
    <div class="grid2">
      <div class="card">
        <div class="card-hdr"><h3>🏭 Depolar (${whs.length})</h3></div>
        ${isAdmin() ? `<form id="wh-form" class="row gap mt6"><input id="w-code" placeholder="Kod" style="width:85px" /><input id="w-name" class="grow" placeholder="Depo Adı *" required /><input id="w-addr" placeholder="Adres" /><button class="btn btn-success btn-sm" type="submit">➕ Ekle</button></form>` : ""}
        <div class="tbl-wrap mt10"><table><thead><tr><th>Kod</th><th>Depo</th><th>Ürün</th><th>Toplam</th></tr></thead><tbody>
          ${whs.map((w) => `<tr><td>${esc(w.code)}</td><td><b>${esc(w.name)}</b></td><td>${w.product_count}</td><td>${fmtQ(w.total_qty)}</td></tr>`).join("")}
        </tbody></table></div>
      </div>
      <div class="card">
        <div class="card-hdr"><h3>🔁 Depolar Arası Transfer</h3></div>
        <form id="tr-form" class="form-grid">
          <select id="tr-prod">${PRODS_CACHE.map((p) => `<option value="${p.id}">${esc(p.sku)} — ${esc(p.name)}</option>`).join("")}</select>
          <select id="tr-from">${whs.map((w) => `<option value="${w.id}">Kaynak: ${esc(w.name)}</option>`).join("")}</select>
          <select id="tr-to">${whs.map((w) => `<option value="${w.id}">Hedef: ${esc(w.name)}</option>`).join("")}</select>
          <input id="tr-qty" type="number" step="any" placeholder="Miktar *" required />
          <input id="tr-shelf" placeholder="Hedef Raf (B-02)" />
          <button class="btn btn-primary" type="submit">🔁 Transfer Et</button>
        </form>
      </div>
    </div>
    <div class="card tbl-wrap"><table><thead><tr><th>Depo</th><th>Raf</th><th>SKU</th><th>Ürün</th><th>Depo Stoğu</th></tr></thead><tbody>
      ${ws.map((r) => `<tr><td>${esc(r.warehouse_name)}</td><td><b>${esc(r.shelf_location)}</b></td><td>${esc(r.sku)}</td><td>${esc(r.product_name)}</td><td><b>${fmtQ(r.quantity)} ${esc(r.unit)}</b></td></tr>`).join("")}
    </tbody></table></div>`;
  $("wh-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try { await api("/api/warehouses", { method: "POST", body: JSON.stringify({ code: $("w-code").value, name: $("w-name").value, address: $("w-addr").value }) }); toast("✅ Depo eklendi."); renderWarehouses(); } catch (err) { toast(err.message); }
  });
  $("tr-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try { await api("/api/warehouses/transfer", { method: "POST", body: JSON.stringify({ product_id: Number($("tr-prod").value), from_warehouse_id: Number($("tr-from").value), to_warehouse_id: Number($("tr-to").value), quantity: Number($("tr-qty").value), target_shelf: $("tr-shelf").value }) }); toast("✅ Transfer tamamlandı."); renderWarehouses(); } catch (err) { toast(err.message); }
  });
}

// === 7. HAREKETLER & e-BELGE ===
async function renderMovements() {
  const d = await api("/api/movements");
  $("page-root").innerHTML = `
    <div class="card">
      <div class="card-hdr"><h3>🧾 e-Fatura, e-İrsaliye &amp; Satış İptal / İade (${d.invoices.length})</h3></div>
      <div class="tbl-wrap"><table><thead><tr><th>Belge No</th><th>Tür</th><th>Durum</th><th>Cari</th><th>Toplam</th><th>İşlemler</th></tr></thead><tbody>
        ${d.invoices.map((i) => {
          const st = i.status || "Tamamlandı";
          return `<tr class="${st === "İptal Edildi" ? "crit" : st === "Kısmi İade" ? "warn" : ""}"><td><b>${esc(i.invoice_no)}</b></td><td>${esc(i.doc_type)}</td><td>${esc(st)}</td><td>${esc(i.party_name)}</td><td><b>${fmtTL(i.grand_total)}</b></td><td class="row gap">
            <a class="btn btn-sm btn-success" target="_blank" href="${dlUrl(`/api/invoices/${i.id}/receipt-pdf`)}">Fiş</a>
            <a class="btn btn-sm btn-primary" target="_blank" href="${dlUrl(`/api/invoices/${i.id}/efatura/pdf`)}">e-Fat PDF</a>
            <a class="btn btn-sm btn-purple" target="_blank" href="${dlUrl(`/api/invoices/${i.id}/efatura/xml`)}">XML</a>
            <button class="btn btn-sm btn-teal" onclick="showThermal(${i.id})">🖨️</button>
            ${i.doc_type === "Satış" && st !== "İptal Edildi" ? `<button class="btn btn-sm btn-danger" onclick="cancelInv(${i.id},'${esc(i.invoice_no)}')">↩️ İptal</button>` : ""}
          </td></tr>`;
        }).join("")}
      </tbody></table></div>
    </div>
    <div class="card">
      <div class="card-hdr"><h3>🔄 Son Stok Hareketleri (${d.movements.length})</h3></div>
      <div class="tbl-wrap"><table><thead><tr><th>Tarih</th><th>Tür</th><th>Depo</th><th>Ürün</th><th>Miktar</th><th>Önceki → Yeni</th><th>Kullanıcı</th></tr></thead><tbody>
        ${d.movements.slice(0, 60).map((m) => `<tr><td>${esc(m.movement_date)} ${esc(String(m.movement_time).slice(0, 5))}</td><td>${esc(m.movement_type)}</td><td>${esc(m.warehouse_name)}</td><td><b>${esc(m.product_name)}</b></td><td>${fmtQ(m.quantity)} ${esc(m.unit)}</td><td>${fmtQ(m.previous_qty)} → ${fmtQ(m.new_qty)}</td><td>${esc(m.username)}</td></tr>`).join("")}
      </tbody></table></div>
    </div>`;
}
window.cancelInv = async (id, no) => {
  if (!confirm(`${no} numaralı satış iptal edilip stoklar geri alınsın mı?`)) return;
  try { await api(`/api/invoices/${id}/return`, { method: "POST", body: JSON.stringify({ reason: "Web/Mobil tam iptal" }) }); toast(`↩️ ${no} iptal edildi.`); renderMovements(); } catch (e) { toast(e.message); }
};

// === 8. ÜRETİM REÇETESİ (BOM) ===
async function renderBOM() {
  const [b, whs] = await Promise.all([api("/api/bom"), api("/api/warehouses")]);
  $("page-root").innerHTML = `
    <div class="card">
      <div class="card-hdr"><h3>⚙️ Üretim Kaydı Çalıştır</h3></div>
      ${b.recipes.length ? `<form id="bom-run" class="form-grid">
        <select id="bm-rec">${b.recipes.map((r) => `<option value="${r.id}">${esc(r.finished_sku)} — ${esc(r.finished_name)}</option>`).join("")}</select>
        <select id="bm-wh">${whs.map((w) => `<option value="${w.id}">${esc(w.name)}</option>`).join("")}</select>
        <input id="bm-qty" type="number" step="any" value="1" required />
        <button class="btn btn-success" type="submit">🏭 Üretimi Gerçekleştir</button>
      </form>` : `<div class="muted">Tanımlı reçete bulunmuyor.</div>`}
    </div>
    <div class="card">
      <div class="card-hdr"><h3>📋 Tanımlı Reçeteler (${b.recipes.length})</h3></div>
      ${b.recipes.map((r) => `<div class="card" style="background:var(--surface-alt)"><b>${esc(r.finished_name)} (${esc(r.finished_sku)})</b><div class="muted mt6">${(r.materials || []).map((m) => `• ${esc(m.material_name)}: ${fmtQ(m.quantity_per_unit)} ${esc(m.unit)}`).join(" | ")}</div></div>`).join("")}
    </div>`;
  $("bom-run")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try { await api("/api/bom/produce", { method: "POST", body: JSON.stringify({ recipe_id: Number($("bm-rec").value), warehouse_id: Number($("bm-wh").value), quantity: Number($("bm-qty").value), note: "Web üretim" }) }); toast("✅ Üretim işlendi!"); renderBOM(); } catch (err) { toast(err.message); }
  });
}

// === 9. TEDARİKÇİLER ===
async function renderSuppliers() {
  SUP_CACHE = await api("/api/suppliers");
  $("page-root").innerHTML = `
    <div class="card">
      <div class="card-hdr"><h3>➕ Yeni Tedarikçi</h3></div>
      <form id="sup-form" class="form-grid">
        <input id="s-nm" placeholder="Firma Adı *" required /><input id="s-ct" placeholder="Yetkili" />
        <input id="s-ph" placeholder="Telefon" /><input id="s-em" placeholder="E-posta" />
        <button class="btn btn-success" type="submit">Kaydet</button>
      </form>
    </div>
    <div class="card tbl-wrap"><table><thead><tr><th>Firma</th><th>Yetkili</th><th>Telefon</th><th>Borcumuz</th><th>İşlem</th></tr></thead><tbody>
      ${SUP_CACHE.map((s) => `<tr class="${Number(s.balance || 0) > 0 ? "warn" : ""}"><td><b>${esc(s.company_name)}</b></td><td>${esc(s.contact_person || "-")}</td><td>${esc(s.phone || "-")}</td><td><b>${fmtTL(s.balance || 0)}</b></td><td>
        ${Number(s.balance || 0) > 0 ? `<button class="btn btn-sm btn-warning" onclick="paySup(${s.id},'${esc(s.company_name)}',${s.balance})">💸 Ödeme Yap</button>` : "-"}
      </td></tr>`).join("")}
    </tbody></table></div>`;
  $("sup-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try { await api("/api/suppliers", { method: "POST", body: JSON.stringify({ company_name: $("s-nm").value, contact_person: $("s-ct").value, phone: $("s-ph").value, email: $("s-em").value }) }); toast("✅ Tedarikçi eklendi."); renderSuppliers(); } catch (err) { toast(err.message); }
  });
}
window.paySup = async (id, nm, bal) => {
  const amt = prompt(`${nm} ödeme tutarı (₺) — Borcumuz: ${fmtTL(bal)}`, String(bal));
  if (!amt || Number(amt) <= 0) return;
  try { await api(`/api/suppliers/${id}/pay`, { method: "POST", body: JSON.stringify({ amount: Number(amt), payment_method: "Havale / EFT", note: "Web ödeme" }) }); toast("✅ Ödeme kaydedildi."); renderSuppliers(); } catch (e) { toast(e.message); }
};

// === 10. SİPARİŞ ÖNERİSİ & 11. SATIN ALMA SİPARİŞLERİ ===
async function renderOrders() {
  const [sugs, whs] = await Promise.all([api("/api/order-suggestions"), api("/api/warehouses")]);
  window._sugs = sugs; WH_CACHE = whs;
  const tot = sugs.reduce((a, x) => a + Number(x.estimated_cost_incl || 0), 0);
  $("page-root").innerHTML = `
    <div class="card row gap"><b>Öneri Kalemi: ${sugs.length} | Tahmini Maliyet: ${fmtTL(tot)}</b><select id="ord-wh">${whs.map((w) => `<option value="${w.id}">${esc(w.name)}</option>`).join("")}</select></div>
    <div class="card tbl-wrap"><table><thead><tr><th>SKU</th><th>Ürün</th><th>Tedarikçi</th><th>Mevcut</th><th>Önerilen</th><th>Tahmini Tutar</th><th></th></tr></thead><tbody>
      ${sugs.map((s, idx) => `<tr class="crit"><td>${esc(s.sku)}</td><td><b>${esc(s.name)}</b></td><td>${esc(s.supplier || "-")}</td><td>${fmtQ(s.quantity)}</td><td><b>${fmtQ(s.suggested_order)} ${esc(s.unit)}</b></td><td>${fmtTL(s.estimated_cost_incl)}</td><td><button class="btn btn-sm btn-primary" onclick="mkPo(${idx})">🛍️ Sipariş Aç</button></td></tr>`).join("") || `<tr><td colspan="7" class="muted center">Kritik stok önerisi yok.</td></tr>`}
    </tbody></table></div>`;
}
window.mkPo = async (idx) => {
  try { const r = await api("/api/order-suggestions/create-po", { method: "POST", body: JSON.stringify({ suggestion: window._sugs[idx], warehouse_id: Number($("ord-wh").value) }) }); toast(`✅ Sipariş oluşturuldu: ${r.order_no}`); } catch (e) { toast(e.message); }
};

async function renderPurchaseOrders() {
  const pos = await api("/api/purchase-orders");
  $("page-root").innerHTML = `
    <div class="card tbl-wrap"><table><thead><tr><th>Sipariş No</th><th>Tarih</th><th>Tedarikçi</th><th>Depo</th><th>Durum</th><th>Tutar</th><th>İşlem</th></tr></thead><tbody>
      ${pos.map((o) => `<tr class="${o.status === "Bekliyor" ? "warn" : ""}"><td><b>${esc(o.order_no)}</b></td><td>${esc(o.order_date)}</td><td>${esc(o.supplier_name)}</td><td>${esc(o.warehouse_name)}</td><td><b>${esc(o.status)}</b></td><td>${fmtTL(o.total_amount)}</td><td class="row gap">
        ${o.status === "Bekliyor" ? `<button class="btn btn-sm btn-success" onclick="poAct(${o.id},'receive')">✅ Teslim Al</button><button class="btn btn-sm btn-danger" onclick="poAct(${o.id},'cancel')">✖ İptal</button>` : "-"}
      </td></tr>`).join("") || `<tr><td colspan="7" class="muted center">Satın alma siparişi yok.</td></tr>`}
    </tbody></table></div>`;
}
window.poAct = async (id, act) => {
  try { await api(`/api/purchase-orders/${id}/${act}`, { method: "POST" }); toast(act === "receive" ? "✅ Stoklara eklendi ve tedarikçi carisine yazıldı!" : "Sipariş iptal edildi."); renderPurchaseOrders(); } catch (e) { toast(e.message); }
};

// === 12. TALEP TAHMİNİ (AI) ===
async function renderForecast() {
  const fc = await api("/api/forecast");
  $("page-root").innerHTML = `
    <div class="card"><b>🤖 Tahmin Motoru:</b> ${esc(fc.engine)}</div>
    <div class="card tbl-wrap"><table><thead><tr><th>SKU</th><th>Ürün</th><th>Mevcut</th><th>30g Satış</th><th>Günlük Hız</th><th>Tükenme</th><th>Önerilen Sipariş</th><th>Tahmini Bütçe</th><th>Risk</th></tr></thead><tbody>
      ${(fc.rows || []).map((r) => `<tr class="${r.risk.includes("ACİL") || r.risk.includes("TÜKENDİ") ? "crit" : r.risk.includes("YAKIN") ? "warn" : ""}"><td>${esc(r.sku)}</td><td><b>${esc(r.name)}</b></td><td>${fmtQ(r.current_qty)}</td><td>${fmtQ(r.sold_30d)}</td><td>${Number(r.predicted_daily_demand || 0).toFixed(2)}</td><td>${r.days_until_stockout === 0 ? "TÜKENDİ" : r.days_until_stockout ? r.days_until_stockout.toFixed(1) + " gün" : "Durağan"}</td><td><b>${fmtQ(r.recommended_order_qty)}</b></td><td>${fmtTL(r.estimated_cost_incl)}</td><td><b>${esc(r.risk)}</b></td></tr>`).join("")}
    </tbody></table></div>`;
}

// === 13. STOK SAYIM ===
async function renderCount(whId) {
  WH_CACHE = await api("/api/warehouses");
  const wid = whId || WH_CACHE[0]?.id;
  const rows = await api(`/api/count/${wid}`);
  $("page-root").innerHTML = `
    <div class="card row gap">
      <select id="cnt-wh" onchange="renderCount(Number(this.value))">${WH_CACHE.map((w) => `<option value="${w.id}" ${w.id === wid ? "selected" : ""}>${esc(w.name)}</option>`).join("")}</select>
      <button class="btn btn-success" onclick="applyCount(${wid})">✅ Sayım Farklarını İşle</button>
    </div>
    <div class="card tbl-wrap"><table><thead><tr><th>SKU</th><th>Ürün</th><th>Sistem Stoğu</th><th>Gerçek Sayım</th></tr></thead><tbody>
      ${rows.map((p) => `<tr><td>${esc(p.sku)}</td><td><b>${esc(p.name)}</b></td><td>${fmtQ(p.warehouse_qty)} ${esc(p.unit)}</td><td><input class="cnt-inp" data-pid="${p.id}" data-sys="${p.warehouse_qty}" type="number" step="any" value="${p.warehouse_qty}" style="width:95px" /></td></tr>`).join("")}
    </tbody></table></div>`;
}
window.applyCount = async (wid) => {
  const counts = [];
  document.querySelectorAll(".cnt-inp").forEach((el) => {
    const rq = Number(el.value), sq = Number(el.dataset.sys);
    if (Math.abs(rq - sq) > 1e-6) counts.push([Number(el.dataset.pid), rq]);
  });
  if (!counts.length) return toast("Fark girilen ürün yok.");
  try { const r = await api("/api/count/apply", { method: "POST", body: JSON.stringify({ warehouse_id: wid, counts }) }); toast(`✅ ${r.adjusted_count} ürün düzeltildi.`); renderCount(wid); } catch (e) { toast(e.message); }
};

// === 14. PAZARYERİ ===
async function renderMarketplace(plat = "Trendyol") {
  const feed = await api(`/api/marketplace?platform=${encodeURIComponent(plat)}`);
  $("page-root").innerHTML = `
    <div class="card row gap">
      <select id="mp-plat" onchange="renderMarketplace(this.value)"><option ${plat === "Trendyol" ? "selected" : ""}>Trendyol</option><option ${plat === "Hepsiburada" ? "selected" : ""}>Hepsiburada</option></select>
      <button class="btn btn-warning" onclick="mpAct('${plat}','simulate')">⚡ Sipariş Simülasyonu</button>
      <button class="btn btn-success" onclick="mpAct('${plat}','push')">🚀 Canlı API'ye Gönder</button>
    </div>
    <div class="card tbl-wrap"><table><thead><tr><th>SKU</th><th>Barkod</th><th>Ürün</th><th>Stok</th><th>Satış (KDV Dahil)</th><th>Durum</th></tr></thead><tbody>
      ${feed.map((r) => `<tr class="${r.stock <= 0 ? "crit" : ""}"><td>${esc(r.sku)}</td><td>${esc(r.barcode)}</td><td><b>${esc(r.title)}</b></td><td>${fmtQ(r.stock)}</td><td><b>${fmtTL(r.price_incl_vat)}</b></td><td>${esc(r.status)}</td></tr>`).join("")}
    </tbody></table></div>`;
}
window.mpAct = async (plat, act) => {
  try { const r = await api(`/api/marketplace/${act}`, { method: "POST", body: JSON.stringify({ platform: plat }) }); toast(r.message || `Eşleşen: ${r.matched}, Stok güncellenen: ${r.updated_stock}`); renderMarketplace(plat); } catch (e) { toast(e.message); }
};

// === 15. GELİŞMİŞ RAPORLAR ===
async function renderAnalytics(days = 30) {
  const [dead, turn] = await Promise.all([api(`/api/analytics/dead-stock?days=${days}`), api("/api/analytics/turnover")]);
  $("page-root").innerHTML = `
    <div class="card">
      <div class="card-hdr"><h3>💤 Hareketsiz / Ölü Stoklar (${days}+ Gün)</h3><div class="row gap">${[15, 30, 60, 90].map((d) => `<button class="btn btn-sm ${d === days ? "btn-primary" : "btn-ghost"}" onclick="renderAnalytics(${d})">${d}g</button>`).join("")}</div></div>
      <div class="tbl-wrap"><table><thead><tr><th>SKU</th><th>Ürün</th><th>Stok</th><th>Hareketsiz Gün</th><th>Bağlı Maliyet</th><th>Satış Değeri</th></tr></thead><tbody>
        ${dead.map((x) => `<tr class="warn"><td>${esc(x.sku)}</td><td><b>${esc(x.name)}</b></td><td>${fmtQ(x.quantity)}</td><td>${x.days_idle}</td><td>${fmtTL(x.tied_cost_value)}</td><td>${fmtTL(x.tied_sale_incl)}</td></tr>`).join("") || `<tr><td colspan="6" class="muted center">Hareketsiz ürün yok.</td></tr>`}
      </tbody></table></div>
    </div>
    <div class="card">
      <div class="card-hdr"><h3>📈 Stok Devir Hızı &amp; Kârlılık</h3></div>
      <div class="tbl-wrap"><table><thead><tr><th>SKU</th><th>Ürün</th><th>Satılan</th><th>Devir Hızı</th><th>Net Kâr</th><th>Marj</th></tr></thead><tbody>
        ${turn.slice(0, 25).map((x) => `<tr><td>${esc(x.sku)}</td><td><b>${esc(x.name)}</b></td><td>${fmtQ(x.sold_qty)}</td><td>${Number(x.turnover_rate || 0).toFixed(2)}</td><td><b>${fmtTL(x.net_profit)}</b></td><td>%${Number(x.margin_pct || 0).toFixed(1)}</td></tr>`).join("")}
      </tbody></table></div>
    </div>`;
}

// === 16. ADMİN PANELİ ===
async function renderAdmin() {
  if (!isAdmin()) { $("page-root").innerHTML = `<div class="card err-msg">Yalnızca Yönetici erişebilir.</div>`; return; }
  const [users, anoms, logs, st] = await Promise.all([api("/api/admin/users"), api("/api/anomalies"), api("/api/admin/audit-logs"), api("/api/admin/settings")]);
  $("page-root").innerHTML = `
    <div class="grid2">
      <div class="card">
        <div class="card-hdr"><h3>⚙️ İşletme &amp; Canlı Kur Ayarları</h3></div>
        <form id="adm-set" class="form-grid">
          <input id="as-comp" value="${esc(st.company_name)}" placeholder="İşletme Adı" />
          <input id="as-crit" type="number" value="${st.default_critical_level}" placeholder="Kritik Sınır" />
          <button class="btn btn-primary" type="submit">💾 Ayarları Kaydet</button>
        </form>
        <div class="row gap mt10">
          <input id="as-usd" type="number" step="any" value="${Number(st.rates.USD).toFixed(4)}" style="width:110px" />
          <input id="as-eur" type="number" step="any" value="${Number(st.rates.EUR).toFixed(4)}" style="width:110px" />
          <button class="btn btn-teal btn-sm" onclick="saveFx(false)">💾 Manuel Sabitle</button>
          <button class="btn btn-success btn-sm" onclick="saveFx(true)">🟢 Canlı Akış Aç</button>
        </div>
        <div class="row gap mt10">
          <button class="btn btn-purple btn-sm" onclick="admDemo()">🚀 Zengin Demo Yükle</button>
          <button class="btn btn-danger btn-sm" onclick="admReset()">🗑️ Veritabanını Sıfırla</button>
          <a class="btn btn-success btn-sm" target="_blank" href="${dlUrl('/api/admin/backup-download')}">💾 DB Yedek İndir</a>
          <button class="btn btn-ghost btn-sm" onclick="showAppLogs()">📋 Sistem Logu</button>
        </div>
      </div>
      <div class="card">
        <div class="card-hdr"><h3>👤 Kullanıcı Yönetimi (${users.length})</h3></div>
        <form id="adm-usr" class="form-grid">
          <input id="au-u" placeholder="Kullanıcı Adı *" required /><input id="au-fn" placeholder="Ad Soyad *" required />
          <input id="au-p" type="password" placeholder="Şifre *" required />
          <select id="au-r"><option>Personel</option><option>Yönetici</option></select>
          <button class="btn btn-success btn-sm" type="submit">➕ Ekle</button>
        </form>
        <div class="tbl-wrap mt10"><table><thead><tr><th>Kullanıcı</th><th>Ad</th><th>Rol</th><th>Durum</th><th></th></tr></thead><tbody>
          ${users.map((u) => `<tr><td><b>${esc(u.username)}</b></td><td>${esc(u.full_name)}</td><td>${esc(u.role)}</td><td>${u.is_active ? "Aktif" : "Pasif"}</td><td><button class="btn btn-sm btn-danger" onclick="delUser(${u.id})">🗑️</button></td></tr>`).join("")}
        </tbody></table></div>
      </div>
    </div>
    <div class="card">
      <div class="card-hdr"><h3>🚨 AI Anomali Uyarıları (${(anoms.anomalies || []).length})</h3></div>
      <div class="tbl-wrap"><table><thead><tr><th>Önem</th><th>Tür</th><th>Tarih</th><th>Kullanıcı</th><th>Hedef</th><th>Neden</th></tr></thead><tbody>
        ${(anoms.anomalies || []).slice(0, 20).map((a) => `<tr class="crit"><td><b>${esc(a.severity)}</b></td><td>${esc(a.anomaly_type)}</td><td>${esc(a.date_time)}</td><td>${esc(a.username)}</td><td>${esc(a.target)}</td><td>${esc(a.reason)}</td></tr>`).join("") || `<tr><td colspan="6" class="muted center">✅ Anomali tespit edilmedi.</td></tr>`}
      </tbody></table></div>
    </div>
    <div class="card">
      <div class="card-hdr"><h3>📜 Denetim Kayıtları (Son ${logs.length})</h3></div>
      <div class="tbl-wrap"><table><thead><tr><th>Tarih</th><th>Kullanıcı</th><th>İşlem</th><th>Hedef</th><th>Detay</th></tr></thead><tbody>
        ${logs.slice(0, 40).map((l) => `<tr><td>${esc(l.log_date)} ${esc(String(l.log_time).slice(0, 5))}</td><td>${esc(l.username)}</td><td><b>${esc(l.action_type)}</b></td><td>${esc(l.target)}</td><td>${esc(l.details)}</td></tr>`).join("")}
      </tbody></table></div>
    </div>`;
  $("adm-set").addEventListener("submit", async (e) => {
    e.preventDefault();
    try { await api("/api/admin/settings", { method: "PUT", body: JSON.stringify({ company_name: $("as-comp").value, default_critical_level: Number($("as-crit").value || 10) }) }); $("sb-company").textContent = $("as-comp").value; toast("✅ Ayarlar kaydedildi."); } catch (err) { toast(err.message); }
  });
  $("adm-usr").addEventListener("submit", async (e) => {
    e.preventDefault();
    try { await api("/api/admin/users", { method: "POST", body: JSON.stringify({ username: $("au-u").value, full_name: $("au-fn").value, password: $("au-p").value, role: $("au-r").value }) }); toast("✅ Kullanıcı eklendi."); renderAdmin(); } catch (err) { toast(err.message); }
  });
}
window.saveFx = async (live) => { try { const r = await api("/api/admin/fx-rates", { method: "POST", body: JSON.stringify({ usd_rate: Number($("as-usd").value), eur_rate: Number($("as-eur").value), live_enabled: live }) }); paintFx(r.rates); toast(live ? "🟢 Canlı kur akışı açıldı." : "💾 Manuel kur sabitlendi."); } catch (e) { toast(e.message); } };
window.admDemo = async () => { if (!confirm("Zengin 90 günlük demo verisi yüklensin mi?")) return; try { const r = await api("/api/admin/demo", { method: "POST" }); toast(`🚀 Demo yüklendi (${r.stats.products} ürün, ${r.stats.movements} hareket)`); renderAdmin(); } catch (e) { toast(e.message); } };
window.admReset = async () => { if (!confirm("Veritabanı sıfırlansın mı?")) return; try { await api("/api/admin/reset", { method: "POST" }); toast("Veritabanı sıfırlandı."); renderAdmin(); } catch (e) { toast(e.message); } };
window.delUser = async (id) => { if (!confirm("Kullanıcı silinsin mi?")) return; try { await api(`/api/admin/users/${id}`, { method: "DELETE" }); toast("Kullanıcı silindi."); renderAdmin(); } catch (e) { toast(e.message); } };
window.showAppLogs = async () => { const r = await api("/api/admin/logs"); openModal("📋 Sistem Hata Günlüğü (app.log)", `<pre class="term">${esc(r.logs)}</pre>`); };

// Kamera Barkod Okuyucu
window.openScanner = async (cb) => {
  SCAN_CB = cb; $("scanner-modal").classList.remove("hidden"); $("scanner-status").textContent = "Kamera açılıyor...";
  try {
    SCAN_STREAM = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
    const vid = $("scanner-video"); vid.srcObject = SCAN_STREAM;
    if ("BarcodeDetector" in window) {
      const det = new window.BarcodeDetector({ formats: ["ean_13", "ean_8", "code_128", "qr_code", "upc_a"] });
      $("scanner-status").textContent = "Barkod veya QR koda tutun...";
      SCAN_TIMER = setInterval(async () => {
        try {
          const cs = await det.detect(vid);
          if (cs.length && cs[0].rawValue) { const v = cs[0].rawValue; closeScanner(); if (SCAN_CB) SCAN_CB(v); }
        } catch {}
      }, 280);
    } else $("scanner-status").textContent = "Tarayıcı yerleşik barkod algılayıcıyı desteklemiyor (Chrome Android önerilir).";
  } catch (e) { $("scanner-status").textContent = "Kamera izni alınamadı (telefonda HTTPS gereklidir): " + e.message; }
};
window.closeScanner = () => { clearInterval(SCAN_TIMER); if (SCAN_STREAM) SCAN_STREAM.getTracks().forEach((t) => t.stop()); SCAN_STREAM = null; $("scanner-modal").classList.add("hidden"); };

// Bulut Sunucu Sağlık & Uyku Modu Otomatik Uyandırma İzleyicisi
async function pingServerWithAutoWake(attempt = 1) {
  const el = $("srv-status-bar");
  const t0 = performance.now();
  const slowTimer = setTimeout(() => {
    if (el) {
      el.className = "srv-pill srv-wait";
      el.textContent = `⏳ Bulut sunucu uyku modundan uyandırılıyor... (Deneme ${attempt})`;
    }
  }, 1500);
  try {
    const ctrl = new AbortController();
    const tid = setTimeout(() => ctrl.abort(), 18000);
    const res = await fetch("/api/health", { cache: "no-store", signal: ctrl.signal });
    clearTimeout(tid); clearTimeout(slowTimer);
    if (!res.ok) throw new Error("HTTP " + res.status);
    const h = await res.json();
    const ms = Math.max(1, Math.round(performance.now() - t0));
    if (el) {
      el.className = "srv-pill srv-ok";
      const aiTxt = h.ml_active ? "🤖 ML Aktif" : "📊 İstatistiksel AI";
      el.textContent = `🟢 Sunucu Hazır (${ms} ms) • ${aiTxt} • ${h.modules_count || 16} Modül`;
    }
    return h;
  } catch {
    clearTimeout(slowTimer);
    if (attempt < 8) {
      if (el) {
        el.className = "srv-pill srv-wait";
        el.textContent = `⏳ Sunucu başlatılıyor, otomatik yeniden bağlanılıyor... (${attempt}/8)`;
      }
      setTimeout(() => pingServerWithAutoWake(attempt + 1), 2500);
    } else if (el) {
      el.className = "srv-pill srv-err";
      el.innerHTML = `🔴 Sunucu yanıt vermedi <button type="button" class="btn btn-sm btn-ghost" onclick="pingServerWithAutoWake(1)">🔄 Tekrar Dene</button>`;
    }
    return null;
  }
}
window.pingServerWithAutoWake = pingServerWithAutoWake;

window.dashCreateAiPo = async (pid) => {
  const a = (window._dashAiActions || []).find((x) => x.product_id === pid); if (!a) return;
  try {
    if (!WH_CACHE.length) WH_CACHE = await api("/api/warehouses");
    const whId = WH_CACHE[0]?.id; if (!whId) return toast("Depo bulunamadı.");
    const res = await api("/api/order-suggestions/create-po", {
      method: "POST",
      body: JSON.stringify({
        suggestion: { id: a.product_id, name: a.name, supplier: a.supplier, suggested_qty: a.recommended_order_qty, urgency: a.risk },
        warehouse_id: whId,
      }),
    });
    toast(`✅ AI Öngörüsünden Satın Alma Siparişi oluşturuldu: ${res.order_no}`);
  } catch (e) { toast(e.message); }
};

// Başlangıç
(async function boot() {
  pingServerWithAutoWake(1);
  if (!TOKEN) return;
  try {
    const me = await api("/api/me");
    USER = { id: me.user.uid, username: me.user.u, full_name: me.user.fn, role: me.user.r };
    CAN_ADMIN = Boolean(me.can_admin);
    IS_DEMO = Boolean(me.is_demo);
    enterApp(me.company, me.rates);
  } catch { logout(true); }
})();
