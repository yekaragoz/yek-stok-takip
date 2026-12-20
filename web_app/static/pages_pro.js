// Yusuf Efe Karagöz'ün Stok Takip Programı (YEK) — Tam 16 Modül 1-to-1 Masaüstü Eşleme

async function apiUpload(path, file) {
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch(path, { method: "POST", headers: TOKEN ? { Authorization: `Bearer ${TOKEN}` } : {}, body: fd });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Yükleme hatası (${res.status})`);
  return data;
}

// === POS (Ürün Önizleme, Müşteri/VKN, Toptan Kademe, e-İrsaliye, Termal, İptal/İade) ===
renderPOS = async function () {
  const [pr, whs, custs] = await Promise.all([api("/api/products"), api("/api/warehouses"), api("/api/customers")]);
  PRODS_CACHE = pr.products || []; WH_CACHE = whs; CUST_CACHE = custs;
  $("page-root").innerHTML = `
    <div class="page-hdr"><div><h2>Hızlı Satış POS</h2><p>Barkod/QR (klavye veya kamera), toptan kademe, kasa indirimi, cari veresiye, termal fiş ve e-Belge</p></div></div>
    <div class="card row gap">
      <input id="pos-code" class="grow" placeholder="Barkod / SKU / QR okutun ve Enter'a basın..." />
      <button class="btn btn-purple" onclick="openScanner((c)=>posAddByCode(c))">📷 Kamerayla Okut</button>
      <select id="pos-sel" class="grow" onchange="updatePosPreview()">${PRODS_CACHE.map((p) => `<option value="${p.id}">${esc(p.sku)} — ${esc(p.name)} (${fmtTL(p.sale_price_tl_incl)})</option>`).join("")}</select>
      <input id="pos-qty" type="number" step="any" value="1" style="width:70px" />
      <button class="btn btn-primary" onclick="posAddSel()">+ Sepete Ekle</button>
    </div>
    <div class="grid2">
      <div class="card">
        <div class="card-hdr"><h3>🛒 Satış Sepeti</h3><button class="btn btn-sm btn-ghost" onclick="CART={};drawPosCart()">Temizle</button></div>
        <div id="pos-cart-box"></div>
      </div>
      <div class="card">
        <div id="pos-prev" class="card" style="background:var(--surface-alt);margin-bottom:8px"></div>
        <div class="card-hdr"><h3>💳 Ödeme, Cari, İndirim &amp; e-Belge</h3></div>
        <div class="form-grid">
          <select id="pos-wh">${WH_CACHE.map((w) => `<option value="${w.id}">${esc(w.name)}</option>`).join("")}</select>
          <select id="pos-cust" onchange="onPosCustChg()"><option value="">Perakende (Kayıtsız)</option>${CUST_CACHE.map((c) => `<option value="${c.id}">${esc(c.name)} (Borç: ${fmtTL(c.balance)})</option>`).join("")}</select>
          <input id="pos-party" placeholder="Müşteri / Firma Adı" value="Perakende Müşteri" />
          <input id="pos-tax" placeholder="VKN / TCKN" />
          <select id="pos-pay"><option>Nakit</option><option>Kredi Kartı</option><option>Veresiye</option><option>Havale / EFT</option></select>
          <select id="pos-dtype" onchange="drawPosCart()"><option>Yok</option><option>Yüzde (%)</option><option>Sabit Tutar (₺)</option></select>
          <input id="pos-dval" type="number" step="any" placeholder="İndirim (0)" oninput="drawPosCart()" />
        </div>
        <div id="pos-totals" class="card mt10" style="background:var(--surface-alt)"></div>
        <button class="btn btn-success btn-full" onclick="posCheckoutPro()">✅ Satışı Tamamla &amp; Stoktan Düş</button>
        <div class="row gap mt6">
          <button class="btn btn-sm btn-teal grow" onclick="LAST_INV_ID?showThermal(LAST_INV_ID):toast('Önce satış tamamlayın')">🖨️ Termal Önizle</button>
          <button class="btn btn-sm btn-danger grow" onclick="LAST_INV_ID?openPartialReturn(LAST_INV_ID):goPage('movements')">↩️ İptal / İade</button>
        </div>
        <div id="pos-last-actions" class="row gap mt10"></div>
      </div>
    </div>`;
  $("pos-code").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); posAddByCode(); } });
  updatePosPreview(); drawPosCart(); drawLastPosActionsPro();
};
window.updatePosPreview = () => {
  const p = PRODS_CACHE.find((x) => x.id === Number($("pos-sel")?.value));
  if (!p) return;
  const img = p.image_path ? `<img src="/${esc(p.image_path.replace(/\\/g, "/"))}" style="width:46px;height:46px;border-radius:8px;object-fit:cover"/>` : `<span style="font-size:28px">📦</span>`;
  $("pos-prev").innerHTML = `<div class="row gap">${img}<div><b>${esc(p.name)}</b><div class="muted">SKU: ${esc(p.sku)} | Stok: ${fmtQ(p.quantity)} ${esc(p.unit)} | KDV Dahil: <b>${fmtTL(p.sale_price_tl_incl)}</b>${p.wholesale_min_qty > 0 ? ` | Toptan (${fmtQ(p.wholesale_min_qty)}+): ${p.wholesale_price} ${esc(p.currency)}` : ""}</div></div></div>`;
};
window.onPosCustChg = () => {
  const c = CUST_CACHE.find((x) => x.id === Number($("pos-cust").value));
  $("pos-party").value = c ? c.name : "Perakende Müşteri";
  $("pos-tax").value = c ? (c.tax_no || "") : "";
};
function drawLastPosActionsPro() {
  if (!LAST_INV_ID || !$("pos-last-actions")) return;
  $("pos-last-actions").innerHTML = `
    <a class="btn btn-sm btn-success" target="_blank" href="${dlUrl(`/api/invoices/${LAST_INV_ID}/receipt-pdf`)}">🧾 Fiş PDF</a>
    <a class="btn btn-sm btn-primary" target="_blank" href="${dlUrl(`/api/invoices/${LAST_INV_ID}/efatura/pdf?doc_kind=e-Fatura`)}">e-Fat PDF</a>
    <a class="btn btn-sm btn-purple" target="_blank" href="${dlUrl(`/api/invoices/${LAST_INV_ID}/efatura/xml?doc_kind=e-Fatura`)}">e-Fat XML</a>
    <a class="btn btn-sm btn-teal" target="_blank" href="${dlUrl(`/api/invoices/${LAST_INV_ID}/efatura/pdf?doc_kind=e-İrsaliye`)}">e-İrs PDF</a>
    <a class="btn btn-sm btn-warning" target="_blank" href="${dlUrl(`/api/invoices/${LAST_INV_ID}/efatura/xml?doc_kind=e-İrsaliye`)}">e-İrs XML</a>`;
}
window.posCheckoutPro = async () => {
  const rows = Object.values(CART); if (!rows.length) return toast("Sepet boş.");
  try {
    const res = await api("/api/pos/checkout", {
      method: "POST", body: JSON.stringify({
        items: rows.map(({ p, qty }) => ({ product_id: p.id, quantity: qty })),
        warehouse_id: Number($("pos-wh").value),
        customer_id: $("pos-cust").value ? Number($("pos-cust").value) : null,
        party_name: $("pos-party").value, party_tax_no: $("pos-tax").value,
        payment_method: $("pos-pay").value, discount_type: $("pos-dtype").value, discount_value: Number($("pos-dval").value || 0),
      }),
    });
    LAST_INV_ID = res.invoice_id; CART = {}; drawPosCart(); drawLastPosActionsPro();
    toast(`✅ Satış tamamlandı: ${res.invoice_no}`);
  } catch (e) { toast(e.message); }
};

// === ÜRÜN YÖNETİMİ (Düzenle, Hızlı Stok, Foto, Barkod+QR, Fiyat Grafiği, Toplu Excel, Akıllı Çipler) ===
renderProducts = async function (smartQ = "") {
  const q = $("p-search")?.value?.trim() || "";
  const cat = $("p-cat-f")?.value || "Tümü";
  const sup = $("p-sup-f")?.value || "Tümü";
  const crit = $("p-crit-f")?.checked ? "true" : "false";
  const url = smartQ
    ? `/api/products?smart_q=${encodeURIComponent(smartQ)}`
    : `/api/products?q=${encodeURIComponent(q)}&category=${encodeURIComponent(cat)}&supplier=${encodeURIComponent(sup)}&critical_only=${crit}`;
  const [res, sups, whs] = await Promise.all([api(url), api("/api/suppliers"), api("/api/warehouses")]);
  PRODS_CACHE = res.products || []; SUP_CACHE = sups; WH_CACHE = whs;
  const cats = res.categories || [];
  const chips = ["kritik seviyedeki gıda ürünleri", "son 7 günde en çok satılan 5 ürün", "en kârlı ürünler", "hareketsiz stoklar", "skt yaklaşan ürünler"];

  $("page-root").innerHTML = `
    <div class="page-hdr">
      <div><h2>Ürün Yönetimi</h2><p>Barkod/QR, çoklu para birimi (TL/USD/EUR), fotoğraf, toplu Excel/CSV aktarım ve Türkçe Akıllı Arama</p></div>
      <div class="row gap">
        <button class="btn btn-sm btn-success" onclick="$('p-add-card').classList.toggle('hidden')">➕ Yeni Ürün</button>
        <a class="btn btn-sm btn-teal" target="_blank" href="${dlUrl('/api/products/import-template')}">📥 Şablon</a>
        <button class="btn btn-sm btn-purple" onclick="$('bulk-file').click()">📤 Toplu Aktar</button>
        <input id="bulk-file" type="file" accept=".xlsx,.csv" class="hidden" onchange="doBulkImport(this)" />
        <a class="btn btn-sm btn-primary" target="_blank" href="${dlUrl('/api/export/products/xlsx')}">Excel</a>
        <a class="btn btn-sm btn-ghost" target="_blank" href="${dlUrl('/api/export/products/csv')}">CSV</a>
        <a class="btn btn-sm btn-danger" target="_blank" href="${dlUrl('/api/export/products/pdf')}">PDF</a>
      </div>
    </div>
    <div class="card" style="border-color:var(--purple)">
      <div class="row gap">
        <input id="p-smart" class="grow" value="${esc(smartQ)}" placeholder="🤖 Akıllı Türkçe Arama (örn: kritik seviyedeki gıda ürünleri, en kârlı ürünler)..." />
        <button class="btn btn-sm btn-purple" onclick="renderProducts($('p-smart').value)">🔍 Akıllı Ara</button>
        <button class="btn btn-sm btn-ghost" onclick="renderProducts('')">✖ Temizle</button>
      </div>
      <div class="row gap mt6">${chips.map((c) => `<button class="btn btn-sm btn-ghost" style="font-size:10.5px;padding:3px 7px" onclick="renderProducts('${c}')">${c}</button>`).join("")}</div>
      ${res.mode === "smart" ? `<div class="mt6" style="color:#c4b5fd;font-size:12px;font-weight:700">🤖 ${esc(res.explanation)} (${res.count} ürün)</div>` : ""}
    </div>
    <div class="card row gap">
      <input id="p-search" class="grow" value="${esc(q)}" placeholder="Standart filtre: barkod, SKU, ürün adı, marka, lot..." />
      <select id="p-cat-f" onchange="renderProducts()"><option value="Tümü">Kategori: Tümü</option>${cats.map((c) => `<option ${c === cat ? "selected" : ""}>${esc(c)}</option>`).join("")}</select>
      <select id="p-sup-f" onchange="renderProducts()"><option value="Tümü">Tedarikçi: Tümü</option>${SUP_CACHE.map((s) => `<option ${s.company_name === sup ? "selected" : ""}>${esc(s.company_name)}</option>`).join("")}</select>
      <label class="row gap" style="font-size:12px"><input id="p-crit-f" type="checkbox" ${crit === "true" ? "checked" : ""} onchange="renderProducts()" /> Sadece Kritik</label>
      <button class="btn btn-sm btn-primary" onclick="renderProducts()">Filtrele</button>
    </div>
    <div id="p-add-card" class="card hidden">
      <div class="card-hdr"><h3>➕ Yeni Ürün Kartı</h3></div>
      <form id="p-add-form" class="form-grid">
        <input id="np-bc" placeholder="Barkod *" required /><input id="np-sku" placeholder="SKU Kodu" />
        <input id="np-nm" placeholder="Ürün Adı *" required /><input id="np-br" placeholder="Marka" />
        <input id="np-vr" placeholder="Varyant" /><input id="np-ct" placeholder="Kategori *" value="Genel" required />
        <select id="np-sup"><option value="">Tedarikçi Seçiniz</option>${SUP_CACHE.map((s) => `<option>${esc(s.company_name)}</option>`).join("")}</select>
        <select id="np-un"><option>Adet</option><option>Kg</option><option>Litre</option><option>Koli</option><option>Paket</option></select>
        <select id="np-cur"><option>TL</option><option>USD</option><option>EUR</option></select>
        <select id="np-vat"><option value="20">%20 KDV</option><option value="10">%10 KDV</option><option value="1">%1 KDV</option><option value="0">%0 KDV</option></select>
        <input id="np-buy" type="number" step="any" placeholder="Alış Fiyatı *" required />
        <input id="np-sel" type="number" step="any" placeholder="Satış Fiyatı *" required />
        <input id="np-qty" type="number" step="any" placeholder="Başlangıç Stok" value="10" />
        <input id="np-cri" type="number" step="any" placeholder="Kritik Sınır" value="5" />
        <input id="np-tgt" type="number" step="any" placeholder="Hedef Stok" value="25" />
        <input id="np-lot" placeholder="Parti / Lot No" /><input id="np-skt" placeholder="SKT (YYYY-AA-GG)" />
        <input id="np-wmin" type="number" step="any" placeholder="Toptan Min Adet" value="0" />
        <input id="np-wpr" type="number" step="any" placeholder="Toptan Fiyat" value="0" />
        <button class="btn btn-success" type="submit">💾 Ürünü Kaydet</button>
      </form>
    </div>
    <div class="card tbl-wrap"><table><thead><tr><th>Foto</th><th>SKU</th><th>Ürün / Marka</th><th>Kur</th><th>TL Maliyet</th><th>TL Satış (Dahil)</th><th>Marj</th><th>Stok</th><th>SKT</th><th>İşlemler</th></tr></thead><tbody>
      ${PRODS_CACHE.map((p) => `<tr class="${Number(p.quantity) <= Number(p.critical_level) ? "crit" : ""}">
        <td>${p.image_path ? `<img src="/${esc(p.image_path.replace(/\\/g, "/"))}" style="width:30px;height:30px;border-radius:6px;object-fit:cover"/>` : "📦"}</td>
        <td>${esc(p.sku)}</td>
        <td><b>${esc(p.name)}</b><div class="muted">${esc(p.brand || "-")} ${esc(p.variant || "")} • ${esc(p.barcode)}</div></td>
        <td>${esc(p.currency)}</td><td>${fmtTL(p.purchase_price_tl)}</td><td><b>${fmtTL(p.sale_price_tl_incl)}</b></td>
        <td>%${Number(p.profit_margin_pct || 0).toFixed(1)}</td><td><b>${fmtQ(p.quantity)} ${esc(p.unit)}</b></td><td>${esc(p.expiry_date || "-")}</td>
        <td class="row gap">
          <button class="btn btn-sm btn-primary" title="Düzenle" onclick="openEditProd(${p.id})">✏️</button>
          <button class="btn btn-sm btn-teal" title="Stok Hareketi" onclick="openProdMov(${p.id})">🔄</button>
          <button class="btn btn-sm btn-purple" title="Barkod & QR" onclick="openBarcodeQr(${p.id})">🏷️</button>
          <button class="btn btn-sm btn-ghost" title="Fotoğraf Yükle" onclick="pickProdPhoto(${p.id})">🖼️</button>
          <button class="btn btn-sm btn-ghost" title="Fiyat Geçmişi & Grafik" onclick="showPriceHistPro(${p.id},'${esc(p.name)}')">📈</button>
          ${isAdmin() ? `<button class="btn btn-sm btn-danger" title="Sil" onclick="delProd(${p.id})">🗑️</button>` : ""}
        </td></tr>`).join("")}
    </tbody></table></div>
    <input id="photo-file" type="file" accept="image/*" class="hidden" onchange="doUploadProdPhoto(this)" />`;

  $("p-smart").addEventListener("keydown", (e) => { if (e.key === "Enter") renderProducts($("p-smart").value); });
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
          target_level: Number($("np-tgt").value || 25), lot_number: $("np-lot").value, expiry_date: $("np-skt").value,
          wholesale_min_qty: Number($("np-wmin").value || 0), wholesale_price: Number($("np-wpr").value || 0),
        }),
      });
      toast("✅ Ürün eklendi."); renderProducts();
    } catch (err) { toast(err.message); }
  });
};

window.showPriceHistPro = async (id, nm) => {
  const h = await api(`/api/products/${id}/price-history`);
  const labels = h.map((x) => String(x.change_date || "").slice(5));
  const buys = h.map((x) => Number(x.new_purchase_price || 0));
  const sells = h.map((x) => Number(x.new_sale_price || 0));
  openModal(`📈 Fiyat Değişim Grafiği & Geçmiş — ${nm}`, `
    ${h.length ? `<div class="card">${svgMonthlyTrend(labels, sells, buys)}<div class="muted center">Yeşil: Satış Fiyatı | Kırmızı: Alış Fiyatı</div></div>` : ""}
    <div class="tbl-wrap"><table><thead><tr><th>Tarih</th><th>Kur</th><th>Eski Alış</th><th>Yeni Alış</th><th>Eski Satış</th><th>Yeni Satış</th><th>Kullanıcı</th></tr></thead><tbody>${h.map((x) => `<tr><td>${esc(x.change_date)}</td><td>${esc(x.currency)}</td><td>${x.old_purchase_price}</td><td>${x.new_purchase_price}</td><td>${x.old_sale_price}</td><td>${x.new_sale_price}</td><td>${esc(x.username)}</td></tr>`).join("")}</tbody></table></div>`);
};

window.doBulkImport = async (inp) => {
  if (!inp.files.length) return;
  try {
    const r = await apiUpload("/api/products/bulk-import", inp.files[0]); inp.value = "";
    openModal("📤 Toplu Aktarım Raporu", `<div class="kpi-grid"><div class="kpi"><span>İncelenen</span><strong>${r.total_rows}</strong></div><div class="kpi success"><span>Aktarılan</span><strong>${r.imported}</strong></div><div class="kpi danger"><span>Atlanan</span><strong>${r.skipped}</strong></div></div><pre class="term">${esc((r.errors || []).join("\n") || "✅ Tüm satırlar hatasız aktarıldı.")}</pre>`);
    renderProducts();
  } catch (e) { toast(e.message); }
};
window._photoPid = null;
window.pickProdPhoto = (pid) => { window._photoPid = pid; $("photo-file").click(); };
window.doUploadProdPhoto = async (inp) => {
  if (!inp.files.length || !window._photoPid) return;
  try { await apiUpload(`/api/products/${window._photoPid}/image`, inp.files[0]); inp.value = ""; toast("🖼️ Ürün fotoğrafı güncellendi."); renderProducts(); } catch (e) { toast(e.message); }
};
window.openBarcodeQr = (pid) => {
  const p = PRODS_CACHE.find((x) => x.id === pid); if (!p) return;
  openModal(`🏷️ Barkod, QR & Etiket — ${p.name}`, `
    <div class="grid2">
      <div class="card center"><h4>Code128 Barkod</h4><img src="${dlUrl(`/api/products/${pid}/barcode-png`)}" style="max-width:100%;background:#fff;padding:8px;border-radius:8px"/></div>
      <div class="card center"><h4>Kurumsal QR Kod</h4><img src="${dlUrl(`/api/products/${pid}/qr-png`)}" style="max-width:180px;background:#fff;padding:8px;border-radius:8px"/></div>
    </div>
    <div class="row gap mt10">
      <a class="btn btn-primary" target="_blank" href="${dlUrl(`/api/products/${pid}/barcode-png`)}">Barkod PNG</a>
      <a class="btn btn-teal" target="_blank" href="${dlUrl(`/api/products/${pid}/qr-png`)}">QR PNG</a>
      <a class="btn btn-purple" target="_blank" href="${dlUrl(`/api/products/${pid}/label-pdf`)}">🖨️ Etiket PDF</a>
    </div>`);
};
window.openEditProd = (pid) => {
  const p = PRODS_CACHE.find((x) => x.id === pid); if (!p) return;
  openModal(`✏️ Ürün Düzenle — ${p.name}`, `
    <form id="ep-form" class="form-grid">
      <input id="ep-bc" value="${esc(p.barcode)}" required /><input id="ep-sku" value="${esc(p.sku)}" />
      <input id="ep-nm" value="${esc(p.name)}" required /><input id="ep-br" value="${esc(p.brand)}" placeholder="Marka" />
      <input id="ep-vr" value="${esc(p.variant)}" placeholder="Varyant" /><input id="ep-ct" value="${esc(p.category)}" required />
      <select id="ep-sup"><option value="">Tedarikçi</option>${SUP_CACHE.map((s) => `<option ${s.company_name === p.supplier ? "selected" : ""}>${esc(s.company_name)}</option>`).join("")}</select>
      <select id="ep-un">${["Adet", "Kg", "Litre", "Koli", "Paket"].map((u) => `<option ${u === p.unit ? "selected" : ""}>${u}</option>`).join("")}</select>
      <select id="ep-cur">${["TL", "USD", "EUR"].map((c) => `<option ${c === p.currency ? "selected" : ""}>${c}</option>`).join("")}</select>
      <select id="ep-vat">${[20, 10, 1, 0].map((v) => `<option value="${v}" ${Number(p.vat_rate) === v ? "selected" : ""}>%${v} KDV</option>`).join("")}</select>
      <input id="ep-buy" type="number" step="any" value="${p.purchase_price}" required />
      <input id="ep-sel" type="number" step="any" value="${p.sale_price}" required />
      <input value="Stok: ${fmtQ(p.quantity)} (Hareketten değişir)" disabled />
      <input id="ep-cri" type="number" step="any" value="${p.critical_level}" />
      <input id="ep-tgt" type="number" step="any" value="${p.target_level}" />
      <input id="ep-lot" value="${esc(p.lot_number)}" placeholder="Lot" /><input id="ep-skt" value="${esc(p.expiry_date)}" placeholder="SKT" />
      <input id="ep-wmin" type="number" step="any" value="${p.wholesale_min_qty || 0}" placeholder="Toptan Min" />
      <input id="ep-wpr" type="number" step="any" value="${p.wholesale_price || 0}" placeholder="Toptan Fiyat" />
      <button class="btn btn-primary" type="submit">💾 Güncelle</button>
    </form>`);
  $("ep-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api(`/api/products/${pid}`, {
        method: "PUT", body: JSON.stringify({
          barcode: $("ep-bc").value, sku: $("ep-sku").value, name: $("ep-nm").value, brand: $("ep-br").value,
          variant: $("ep-vr").value, category: $("ep-ct").value, supplier: $("ep-sup").value, unit: $("ep-un").value,
          currency: $("ep-cur").value, vat_rate: Number($("ep-vat").value), purchase_price: Number($("ep-buy").value),
          sale_price: Number($("ep-sel").value), quantity: Number(p.quantity), critical_level: Number($("ep-cri").value),
          target_level: Number($("ep-tgt").value), lot_number: $("ep-lot").value, expiry_date: $("ep-skt").value,
          wholesale_min_qty: Number($("ep-wmin").value || 0), wholesale_price: Number($("ep-wpr").value || 0),
        }),
      });
      closeModal(); toast("✅ Ürün güncellendi."); renderProducts();
    } catch (err) { toast(err.message); }
  });
};
window.openProdMov = (pid) => {
  const p = PRODS_CACHE.find((x) => x.id === pid); if (!p) return;
  openModal(`🔄 Stok Hareketi — ${p.name}`, `
    <div class="muted">Mevcut Toplam Stok: <b>${fmtQ(p.quantity)} ${esc(p.unit)}</b></div>
    <form id="pm-form" class="form-grid mt10">
      <select id="pm-wh">${WH_CACHE.map((w) => `<option value="${w.id}">${esc(w.name)}</option>`).join("")}</select>
      <select id="pm-tp"><option>Satın Alma</option><option>Satış</option><option>Müşteri İadesi</option><option>Fire / Zayi</option><option>Sayım Düzeltme</option></select>
      <select id="pm-dir"><option value="IN">Artır (+)</option><option value="OUT">Azalt (-)</option></select>
      <input id="pm-qty" type="number" step="any" placeholder="Miktar *" required />
      <input id="pm-nt" placeholder="Açıklama" />
      <button class="btn btn-success" type="submit">✅ Kaydet</button>
    </form>`);
  $("pm-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/movements", { method: "POST", body: JSON.stringify({ product_id: pid, warehouse_id: Number($("pm-wh").value), movement_type: $("pm-tp").value, direction_override: $("pm-tp").value === "Sayım Düzeltme" ? $("pm-dir").value : null, quantity: Number($("pm-qty").value), note: $("pm-nt").value }) });
      closeModal(); toast("✅ Stok hareketi işlendi."); renderProducts();
    } catch (err) { toast(err.message); }
  });
};

// === MÜŞTERİLER & CARİ (Arama + Düzenle + Ekstre + Tahsilat + PDF) ===
renderCustomers = async function () {
  const q = $("c-search")?.value?.trim() || "";
  CUST_CACHE = await api(`/api/customers?q=${encodeURIComponent(q)}`);
  const totBal = CUST_CACHE.reduce((a, c) => a + Number(c.balance || 0), 0);
  $("page-root").innerHTML = `
    <div class="page-hdr"><div><h2>Müşteriler &amp; Cari Hesap</h2><p>Müşteri borç bakiyesi, veresiye takibi, tahsilat alma ve PDF cari hesap ekstresi</p></div></div>
    <div class="kpi-grid">
      <div class="kpi"><span>Toplam Müşteri</span><strong>${CUST_CACHE.length}</strong></div>
      <div class="kpi warning"><span>Borçlu Müşteri</span><strong>${CUST_CACHE.filter((c) => Number(c.balance) > 0).length}</strong></div>
      <div class="kpi danger"><span>Toplam Cari Alacak</span><strong>${fmtTL(totBal)}</strong></div>
    </div>
    <div class="card row gap">
      <input id="c-search" class="grow" value="${esc(q)}" placeholder="Firma/kişi adı, telefon, VKN/TC veya adres ara..." />
      <button class="btn btn-sm btn-primary" onclick="renderCustomers()">🔍 Ara</button>
      <button class="btn btn-sm btn-success" onclick="$('cust-add-box').classList.toggle('hidden')">➕ Yeni Müşteri</button>
    </div>
    <div id="cust-add-box" class="card hidden">
      <form id="cust-form" class="form-grid"><input id="c-name" placeholder="Firma / Kişi Adı *" required /><input id="c-phone" placeholder="Telefon" /><input id="c-tax" placeholder="VKN / TCKN" /><input id="c-addr" placeholder="Adres" /><input id="c-note" placeholder="Not" /><button class="btn btn-success" type="submit">Kaydet</button></form>
    </div>
    <div class="card tbl-wrap"><table><thead><tr><th>Müşteri</th><th>Telefon</th><th>VKN/TC</th><th>Adres</th><th>Borç Bakiyesi</th><th>İşlemler</th></tr></thead><tbody>
      ${CUST_CACHE.map((c) => `<tr class="${Number(c.balance) > 0 ? "warn" : ""}"><td><b>${esc(c.name)}</b></td><td>${esc(c.phone || "-")}</td><td>${esc(c.tax_no || "-")}</td><td>${esc((c.address || "-").slice(0, 28))}</td><td><b>${fmtTL(c.balance)}</b></td><td class="row gap">
        <button class="btn btn-sm btn-teal" title="Cari Hareketler" onclick="showCustLedger(${c.id},'${esc(c.name)}')">📋</button>
        <button class="btn btn-sm btn-ghost" title="Düzenle" onclick="editCust(${c.id})">✏️</button>
        ${Number(c.balance) > 0 ? `<button class="btn btn-sm btn-success" onclick="collectCust(${c.id},'${esc(c.name)}',${c.balance})">💰 Tahsilat</button>` : ""}
        <a class="btn btn-sm btn-primary" target="_blank" href="${dlUrl(`/api/customers/${c.id}/statement-pdf`)}">📄 PDF</a>
        ${isAdmin() ? `<button class="btn btn-sm btn-danger" onclick="delCust(${c.id})">🗑️</button>` : ""}
      </td></tr>`).join("")}
    </tbody></table></div>`;
  $("c-search").addEventListener("keydown", (e) => { if (e.key === "Enter") renderCustomers(); });
  $("cust-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try { await api("/api/customers", { method: "POST", body: JSON.stringify({ name: $("c-name").value, phone: $("c-phone").value, tax_no: $("c-tax").value, address: $("c-addr").value, notes: $("c-note").value }) }); toast("✅ Müşteri eklendi."); renderCustomers(); } catch (err) { toast(err.message); }
  });
};
window.showCustLedger = async (id, nm) => {
  const rows = await api(`/api/customers/${id}/ledger`);
  openModal(`📋 Cari Hareketler — ${nm}`, `<div class="tbl-wrap"><table><thead><tr><th>Tarih</th><th>Tür</th><th>Açıklama</th><th>Tutar</th></tr></thead><tbody>${rows.map((r) => `<tr><td>${esc(r.date || r.created_at || "-")}</td><td>${esc(r.type || "-")}</td><td>${esc(r.description || r.note || "-")}</td><td><b>${fmtTL(r.amount || 0)}</b></td></tr>`).join("") || `<tr><td colspan="4" class="muted center">Hareket yok.</td></tr>`}</tbody></table></div>`);
};
window.editCust = (id) => {
  const c = CUST_CACHE.find((x) => x.id === id); if (!c) return;
  openModal(`✏️ Müşteri Düzenle — ${c.name}`, `<form id="ec-f" class="form-grid"><input id="ec-n" value="${esc(c.name)}" required/><input id="ec-p" value="${esc(c.phone)}"/><input id="ec-t" value="${esc(c.tax_no)}"/><input id="ec-a" value="${esc(c.address)}"/><input id="ec-nt" value="${esc(c.notes)}"/><button class="btn btn-primary" type="submit">Kaydet</button></form>`);
  $("ec-f").onsubmit = async (e) => { e.preventDefault(); await api(`/api/customers/${id}`, { method: "PUT", body: JSON.stringify({ name: $("ec-n").value, phone: $("ec-p").value, tax_no: $("ec-t").value, address: $("ec-a").value, notes: $("ec-nt").value }) }); closeModal(); toast("✅ Güncellendi."); renderCustomers(); };
};

// === DEPOLAR & TRANSFER (Depo Düzenle/Sil + Stok Filtresi + Raf Güncelle) ===
renderWarehouses = async function () {
  const wf = $("ws-wh-f")?.value || "";
  const wq = $("ws-q")?.value?.trim() || "";
  const [whs, ws, pr] = await Promise.all([api("/api/warehouses"), api(`/api/warehouse-stocks?${wf ? "warehouse_id=" + wf + "&" : ""}q=${encodeURIComponent(wq)}`), api("/api/products")]);
  WH_CACHE = whs; PRODS_CACHE = pr.products || [];
  $("page-root").innerHTML = `
    <div class="page-hdr"><div><h2>Depolar, Raf Konumu &amp; Transfer</h2><p>Çoklu depo yönetimi, raf takibi ve depolar arası stok transferi</p></div></div>
    <div class="grid2">
      <div class="card">
        <div class="card-hdr"><h3>🏭 Depolar (${whs.length})</h3></div>
        ${isAdmin() ? `<form id="wh-form" class="row gap"><input id="w-code" placeholder="Kod" style="width:80px" /><input id="w-name" class="grow" placeholder="Depo Adı *" required /><input id="w-addr" placeholder="Adres" /><button class="btn btn-success btn-sm" type="submit">➕ Ekle</button></form>` : ""}
        <div class="tbl-wrap mt10"><table><thead><tr><th>Kod</th><th>Depo</th><th>Ürün</th><th>Stok</th>${isAdmin() ? "<th></th>" : ""}</tr></thead><tbody>
          ${whs.map((w) => `<tr><td>${esc(w.code)}</td><td><b>${esc(w.name)}</b></td><td>${w.product_count}</td><td>${fmtQ(w.total_qty)}</td>${isAdmin() ? `<td class="row gap"><button class="btn btn-sm btn-ghost" onclick="editWh(${w.id})">✏️</button><button class="btn btn-sm btn-danger" onclick="delWh(${w.id})">🗑️</button></td>` : ""}</tr>`).join("")}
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
    <div class="card row gap">
      <select id="ws-wh-f" onchange="renderWarehouses()"><option value="">Tüm Depolar</option>${whs.map((w) => `<option value="${w.id}" ${String(w.id) === String(wf) ? "selected" : ""}>${esc(w.name)}</option>`).join("")}</select>
      <input id="ws-q" class="grow" value="${esc(wq)}" placeholder="Ürün, SKU veya raf ara..." />
      <button class="btn btn-sm btn-primary" onclick="renderWarehouses()">🔍 Filtrele</button>
    </div>
    <div class="card tbl-wrap"><table><thead><tr><th>Depo</th><th>Raf</th><th>SKU</th><th>Ürün</th><th>Depo Stoğu</th><th>Raf Güncelle</th></tr></thead><tbody>
      ${ws.map((r) => `<tr><td>${esc(r.warehouse_name)}</td><td><b>${esc(r.shelf_location)}</b></td><td>${esc(r.sku)}</td><td>${esc(r.product_name)}</td><td><b>${fmtQ(r.quantity)} ${esc(r.unit)}</b></td><td><button class="btn btn-sm btn-teal" onclick="updShelf(${r.product_id},${r.warehouse_id},'${esc(r.shelf_location)}')">📍 Raf</button></td></tr>`).join("")}
    </tbody></table></div>`;
  $("wh-form")?.addEventListener("submit", async (e) => { e.preventDefault(); try { await api("/api/warehouses", { method: "POST", body: JSON.stringify({ code: $("w-code").value, name: $("w-name").value, address: $("w-addr").value }) }); toast("✅ Depo eklendi."); renderWarehouses(); } catch (err) { toast(err.message); } });
  $("tr-form").addEventListener("submit", async (e) => { e.preventDefault(); try { await api("/api/warehouses/transfer", { method: "POST", body: JSON.stringify({ product_id: Number($("tr-prod").value), from_warehouse_id: Number($("tr-from").value), to_warehouse_id: Number($("tr-to").value), quantity: Number($("tr-qty").value), target_shelf: $("tr-shelf").value }) }); toast("✅ Transfer tamamlandı."); renderWarehouses(); } catch (err) { toast(err.message); } });
};
window.updShelf = async (pid, wid, cur) => { const s = prompt("Yeni Raf Konumu:", cur); if (!s) return; try { await api("/api/warehouse-stocks/shelf", { method: "PUT", body: JSON.stringify({ product_id: pid, warehouse_id: wid, shelf_location: s }) }); toast("📍 Raf güncellendi."); renderWarehouses(); } catch (e) { toast(e.message); } };
window.editWh = (id) => { const w = WH_CACHE.find((x) => x.id === id); if (!w) return; openModal(`✏️ Depo Düzenle`, `<form id="ew-f" class="form-grid"><input id="ew-c" value="${esc(w.code)}"/><input id="ew-n" value="${esc(w.name)}" required/><input id="ew-a" value="${esc(w.address)}"/><button class="btn btn-primary" type="submit">Kaydet</button></form>`); $("ew-f").onsubmit = async (e) => { e.preventDefault(); await api(`/api/warehouses/${id}`, { method: "PUT", body: JSON.stringify({ code: $("ew-c").value, name: $("ew-n").value, address: $("ew-a").value }) }); closeModal(); toast("✅ Depo güncellendi."); renderWarehouses(); }; };
window.delWh = async (id) => { if (!confirm("Depo silinsin mi?")) return; try { await api(`/api/warehouses/${id}`, { method: "DELETE" }); toast("Depo silindi."); renderWarehouses(); } catch (e) { toast(e.message); } };

// === ÜRETİM REÇETESİ / BOM (Üretim Çalıştır + Geçmiş + Yeni Reçete Tanımlama) ===
window._bomDraft = [];
renderBOM = async function (tab = "run") {
  const [b, whs, pr] = await Promise.all([api("/api/bom"), api("/api/warehouses"), api("/api/products")]);
  PRODS_CACHE = pr.products || [];
  $("page-root").innerHTML = `
    <div class="page-hdr"><div><h2>Üretim Reçetesi (BOM)</h2><p>Ham maddeleri reçeteye bağlayın; üretimde ham maddeler düşülüp mamul stoğa eklensin</p></div></div>
    <div class="tabs-bar">
      <button class="tab-pill ${tab === "run" ? "active" : ""}" onclick="renderBOM('run')">🏭 Üretim Kaydı &amp; Geçmiş</button>
      <button class="tab-pill ${tab === "def" ? "active" : ""}" onclick="renderBOM('def')">📝 Reçete Tanımlama</button>
    </div>
    ${tab === "run" ? `
    <div class="card">
      ${b.recipes.length ? `<form id="bom-run" class="form-grid"><select id="bm-rec">${b.recipes.map((r) => `<option value="${r.id}">${esc(r.finished_sku)} — ${esc(r.finished_name)}</option>`).join("")}</select><select id="bm-wh">${whs.map((w) => `<option value="${w.id}">${esc(w.name)}</option>`).join("")}</select><input id="bm-qty" type="number" step="any" value="1" required /><input id="bm-nt" placeholder="Üretim notu" /><button class="btn btn-success" type="submit">🏭 Üretimi İşle</button></form>` : `<div class="muted">Henüz reçete yok.</div>`}
    </div>
    <div class="card">
      <div class="card-hdr"><h3>📋 Tanımlı Reçeteler (${b.recipes.length})</h3></div>
      ${b.recipes.map((r) => `<div class="card" style="background:var(--surface-alt)"><b>${esc(r.finished_name)} (${esc(r.finished_sku)})</b><div class="muted mt6">${(r.materials || []).map((m) => `• ${esc(m.material_name)}: ${fmtQ(m.quantity_per_unit)} ${esc(m.unit)}`).join(" | ")}</div></div>`).join("")}
    </div>
    <div class="card tbl-wrap"><table><thead><tr><th>Tarih</th><th>Mamul</th><th>Üretilen</th><th>Depo</th><th>Kullanıcı</th><th>Not</th></tr></thead><tbody>
      ${(b.runs || []).map((x) => `<tr><td>${esc(x.run_date || x.created_at || "-")}</td><td><b>${esc(x.finished_name || "-")}</b></td><td>${fmtQ(x.quantity_produced || x.quantity)}</td><td>${esc(x.warehouse_name || "-")}</td><td>${esc(x.username || "-")}</td><td>${esc(x.note || "-")}</td></tr>`).join("") || `<tr><td colspan="6" class="muted center">Henüz üretim kaydı yok.</td></tr>`}
    </tbody></table></div>` : `
    <div class="card">
      <div class="form-grid">
        <select id="bd-fin">${PRODS_CACHE.map((p) => `<option value="${p.id}">Mamul: ${esc(p.sku)} — ${esc(p.name)}</option>`).join("")}</select>
        <select id="bd-mat">${PRODS_CACHE.map((p) => `<option value="${p.id}">Ham Madde: ${esc(p.sku)} — ${esc(p.name)}</option>`).join("")}</select>
        <input id="bd-mq" type="number" step="any" value="1" placeholder="Birim Başına Miktar" />
        <button class="btn btn-primary" onclick="addBomMat()">+ Ham Madde Ekle</button>
      </div>
      <div id="bd-list" class="mt10"></div>
      <div class="row gap mt10"><input id="bd-nt" class="grow" placeholder="Reçete notu" /><button class="btn btn-success" onclick="saveBomDef()">💾 Reçeteyi Kaydet</button></div>
    </div>`}`;
  $("bom-run")?.addEventListener("submit", async (e) => { e.preventDefault(); try { await api("/api/bom/produce", { method: "POST", body: JSON.stringify({ recipe_id: Number($("bm-rec").value), warehouse_id: Number($("bm-wh").value), quantity: Number($("bm-qty").value), note: $("bm-nt").value }) }); toast("✅ Üretim işlendi!"); renderBOM("run"); } catch (err) { toast(err.message); } });
  drawBomDraft();
};
function drawBomDraft() { if ($("bd-list")) $("bd-list").innerHTML = window._bomDraft.map((x, i) => `<div class="row gap mt6"><span>• <b>${esc(x.name)}</b>: ${fmtQ(x.qty)}</span><button class="btn btn-sm btn-danger" onclick="window._bomDraft.splice(${i},1);drawBomDraft()">✖</button></div>`).join("") || `<div class="muted">Reçete taslağı boş.</div>`; }
window.addBomMat = () => { const pid = Number($("bd-mat").value), p = PRODS_CACHE.find((x) => x.id === pid); if (!p) return; window._bomDraft.push({ id: pid, name: p.name, qty: Number($("bd-mq").value || 1) }); drawBomDraft(); };
window.saveBomDef = async () => { if (!window._bomDraft.length) return toast("En az 1 ham madde ekleyin."); try { await api("/api/bom", { method: "POST", body: JSON.stringify({ finished_product_id: Number($("bd-fin").value), materials: window._bomDraft.map((x) => [x.id, x.qty]), notes: $("bd-nt").value }) }); window._bomDraft = []; toast("✅ Reçete kaydedildi."); renderBOM("run"); } catch (e) { toast(e.message); } };

// === TEDARİKÇİLER (Arama + Düzenle + Cari Geçmiş + Ödeme + Sil) ===
renderSuppliers = async function () {
  const q = $("s-search")?.value?.trim() || "";
  SUP_CACHE = await api(`/api/suppliers?q=${encodeURIComponent(q)}`);
  $("page-root").innerHTML = `
    <div class="page-hdr"><div><h2>Tedarikçiler &amp; Tedarikçi Carisi</h2><p>Firma yönetimi, tedarikçi borç takibi ve ödeme kayıtları</p></div></div>
    <div class="card row gap">
      <input id="s-search" class="grow" value="${esc(q)}" placeholder="Firma, yetkili, telefon veya e-posta ara..." />
      <button class="btn btn-sm btn-primary" onclick="renderSuppliers()">🔍 Ara</button>
      <button class="btn btn-sm btn-success" onclick="$('sup-add').classList.toggle('hidden')">➕ Yeni Tedarikçi</button>
    </div>
    <div id="sup-add" class="card hidden"><form id="sup-form" class="form-grid"><input id="s-nm" placeholder="Firma Adı *" required /><input id="s-ct" placeholder="Yetkili" /><input id="s-ph" placeholder="Telefon" /><input id="s-em" placeholder="E-posta" /><input id="s-nt" placeholder="Not" /><button class="btn btn-success" type="submit">Kaydet</button></form></div>
    <div class="card tbl-wrap"><table><thead><tr><th>Firma</th><th>Yetkili</th><th>Telefon</th><th>E-posta</th><th>Borcumuz</th><th>İşlemler</th></tr></thead><tbody>
      ${SUP_CACHE.map((s) => `<tr class="${Number(s.balance || 0) > 0 ? "warn" : ""}"><td><b>${esc(s.company_name)}</b></td><td>${esc(s.contact_person || "-")}</td><td>${esc(s.phone || "-")}</td><td>${esc(s.email || "-")}</td><td><b>${fmtTL(s.balance || 0)}</b></td><td class="row gap">
        <button class="btn btn-sm btn-teal" onclick="showSupLedger(${s.id},'${esc(s.company_name)}')">📋</button>
        <button class="btn btn-sm btn-ghost" onclick="editSup(${s.id})">✏️</button>
        ${Number(s.balance || 0) > 0 ? `<button class="btn btn-sm btn-warning" onclick="paySup(${s.id},'${esc(s.company_name)}',${s.balance})">💸 Öde</button>` : ""}
        ${isAdmin() ? `<button class="btn btn-sm btn-danger" onclick="delSup(${s.id})">🗑️</button>` : ""}
      </td></tr>`).join("")}
    </tbody></table></div>`;
  $("s-search").addEventListener("keydown", (e) => { if (e.key === "Enter") renderSuppliers(); });
  $("sup-form").addEventListener("submit", async (e) => { e.preventDefault(); try { await api("/api/suppliers", { method: "POST", body: JSON.stringify({ company_name: $("s-nm").value, contact_person: $("s-ct").value, phone: $("s-ph").value, email: $("s-em").value, notes: $("s-nt").value }) }); toast("✅ Tedarikçi eklendi."); renderSuppliers(); } catch (err) { toast(err.message); } });
};
window.showSupLedger = async (id, nm) => { const rows = await api(`/api/suppliers/${id}/ledger`); openModal(`📋 Tedarikçi Carisi — ${nm}`, `<div class="tbl-wrap"><table><thead><tr><th>Tarih</th><th>Tür</th><th>Açıklama</th><th>Tutar</th></tr></thead><tbody>${rows.map((r) => `<tr><td>${esc(r.date || r.created_at || "-")}</td><td>${esc(r.type || "-")}</td><td>${esc(r.description || r.note || "-")}</td><td><b>${fmtTL(r.amount || 0)}</b></td></tr>`).join("") || `<tr><td colspan="4" class="muted center">Hareket yok.</td></tr>`}</tbody></table></div>`); };
window.editSup = (id) => { const s = SUP_CACHE.find((x) => x.id === id); if (!s) return; openModal(`✏️ Tedarikçi Düzenle`, `<form id="es-f" class="form-grid"><input id="es-n" value="${esc(s.company_name)}" required/><input id="es-c" value="${esc(s.contact_person)}"/><input id="es-p" value="${esc(s.phone)}"/><input id="es-e" value="${esc(s.email)}"/><input id="es-nt" value="${esc(s.notes)}"/><button class="btn btn-primary" type="submit">Kaydet</button></form>`); $("es-f").onsubmit = async (e) => { e.preventDefault(); await api(`/api/suppliers/${id}`, { method: "PUT", body: JSON.stringify({ company_name: $("es-n").value, contact_person: $("es-c").value, phone: $("es-p").value, email: $("es-e").value, notes: $("es-nt").value }) }); closeModal(); toast("✅ Güncellendi."); renderSuppliers(); }; };
window.delSup = async (id) => { if (!confirm("Tedarikçi silinsin mi?")) return; try { await api(`/api/suppliers/${id}`, { method: "DELETE" }); toast("Silindi."); renderSuppliers(); } catch (e) { toast(e.message); } };

// === SATIN ALMA SİPARİŞLERİ, SAYIM, YZ TAHMİN, ANALİTİK ===
renderPurchaseOrders = async function () {
  const st = $("po-st")?.value || "Tümü";
  const q = $("po-q")?.value?.trim() || "";
  const pos = await api(`/api/purchase-orders?status=${encodeURIComponent(st)}&q=${encodeURIComponent(q)}`);
  $("page-root").innerHTML = `
    <div class="page-hdr"><div><h2>Satın Alma Siparişleri</h2><p>Bekliyor / Teslim Alındı / İptal takibi (teslimde otomatik depo girişi + tedarikçi borç kaydı)</p></div></div>
    <div class="card row gap">
      <select id="po-st" onchange="renderPurchaseOrders()">${["Tümü", "Bekliyor", "Teslim Alındı", "İptal"].map((x) => `<option ${x === st ? "selected" : ""}>${x}</option>`).join("")}</select>
      <input id="po-q" class="grow" value="${esc(q)}" placeholder="Sipariş no veya tedarikçi ara..." />
      <button class="btn btn-sm btn-primary" onclick="renderPurchaseOrders()">🔍 Ara</button>
    </div>
    <div class="card tbl-wrap"><table><thead><tr><th>Sipariş No</th><th>Tarih</th><th>Tedarikçi</th><th>Depo</th><th>Durum</th><th>Tutar</th><th>İşlemler</th></tr></thead><tbody>
      ${pos.map((o) => `<tr class="${o.status === "Bekliyor" ? "warn" : ""}"><td><b>${esc(o.order_no)}</b></td><td>${esc(o.order_date)}</td><td>${esc(o.supplier_name)}</td><td>${esc(o.warehouse_name)}</td><td><b>${esc(o.status)}</b></td><td>${fmtTL(o.total_amount)}</td><td class="row gap">${o.status === "Bekliyor" ? `<button class="btn btn-sm btn-success" onclick="poAct(${o.id},'receive')">✅ Teslim Al</button><button class="btn btn-sm btn-danger" onclick="poAct(${o.id},'cancel')">✖ İptal</button>` : "-"}</td></tr>`).join("") || `<tr><td colspan="7" class="muted center">Sipariş yok.</td></tr>`}
    </tbody></table></div>`;
};

function svgForecastSeries(hist, fc) {
  const h = (hist || []).map((v) => Number(v || 0));
  const f = (fc || []).map((v) => Number(v || 0));
  const all = [...h, ...f];
  if (!all.length) return `<div class="muted center">Grafik verisi yok</div>`;
  const W = 540, H = 175, padL = 38, padR = 14, padT = 18, padB = 26, cw = W - padL - padR, ch = H - padT - padB;
  const maxV = Math.max(...all, 1);
  const totalN = all.length;
  const px = (i) => padL + (totalN <= 1 ? cw / 2 : (i / (totalN - 1)) * cw);
  const py = (v) => padT + ch - (v / maxV) * ch;
  const splitX = px(Math.max(0, h.length - 1));
  const histPts = h.map((v, i) => `${px(i)},${py(v)}`).join(" ");
  const fcPts = (h.length ? [[h.length - 1, h[h.length - 1]], ...f.map((v, j) => [h.length + j, v])] : f.map((v, j) => [j, v]))
    .map(([idx, v]) => `${px(idx)},${py(v)}`).join(" ");
  const dotsH = h.map((v, i) => `<circle cx="${px(i)}" cy="${py(v)}" r="3.2" fill="#3B82F6"/>`).join("");
  const dotsF = f.map((v, j) => `<circle cx="${px(h.length + j)}" cy="${py(v)}" r="3.6" fill="#A855F7"/>`).join("");
  const lbls = all.map((_, i) => `<text x="${px(i)}" y="${H - 6}" text-anchor="middle" fill="var(--muted)" font-size="9">${i < h.length ? `H-${h.length - i}` : `T+${i - h.length + 1}`}</text>`).join("");
  const grid = [0, 0.5, 1].map((t) => {
    const y = padT + ch * (1 - t);
    return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="var(--border)" stroke-dasharray="3,3" stroke-opacity="0.5"/><text x="${padL - 5}" y="${y + 3}" text-anchor="end" fill="var(--muted)" font-size="9">${(maxV * t).toFixed(0)}</text>`;
  }).join("");
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block">
    <rect x="${splitX}" y="${padT}" width="${W - padR - splitX}" height="${ch}" fill="#8B55F7" fill-opacity="0.08"/>
    ${grid}
    <line x1="${splitX}" y1="${padT}" x2="${splitX}" y2="${padT + ch}" stroke="#A855F7" stroke-dasharray="4,3" stroke-opacity="0.65"/>
    <polyline fill="none" stroke="#3B82F6" stroke-width="2.4" points="${histPts}"/>
    <polyline fill="none" stroke="#A855F7" stroke-width="2.4" stroke-dasharray="6,3" points="${fcPts}"/>
    ${dotsH}${dotsF}${lbls}
    <circle cx="${W - 190}" cy="9" r="3.5" fill="#3B82F6"/><text x="${W - 182}" y="12" fill="var(--text)" font-size="9.5">Son 8 Hafta Gerçek</text>
    <circle cx="${W - 92}" cy="9" r="3.5" fill="#A855F7"/><text x="${W - 84}" y="12" fill="var(--text)" font-size="9.5">4 Hafta ML Tahmin</text>
  </svg>`;
}

renderForecast = async function () {
  const mode = $("fc-mode")?.value || window._fcState?.mode || "Hibrit (30+90g ML)";
  const cover = Number($("fc-cover")?.value || window._fcState?.cover || 30);
  const safety = Number($("fc-safety")?.value ?? window._fcState?.safety ?? 7);
  window._fcState = { mode, cover, safety };
  const [fc, whs] = await Promise.all([
    api(`/api/forecast?mode=${encodeURIComponent(mode)}&cover_days=${cover}&safety_days=${safety}`),
    WH_CACHE.length ? Promise.resolve(WH_CACHE) : api("/api/warehouses"),
  ]);
  WH_CACHE = whs;
  const rows = fc.rows || [];
  window._fcRows = rows;
  const sum = fc.summary || {};
  const modes = ["Hibrit (30+90g ML)", "Ridge ML + Mevsimsellik", "Holt Çift Üstel Trend", "Son 30 Gün", "Son 90 Gün"];
  const qs = `mode=${encodeURIComponent(mode)}&cover_days=${cover}&safety_days=${safety}`;
  $("page-root").innerHTML = `
    <div class="page-hdr">
      <div><h2>🤖 Stok Tükenme &amp; ML Talep Tahmini</h2><p>Motor: <b>${esc(fc.engine)}</b> • 14 günlük geriye dönük doğrulama (Backtest), ABC-XYZ ve İstatistiksel Emniyet Stoğu</p></div>
      <div class="row gap">
        <a class="btn btn-sm btn-success" target="_blank" href="${dlUrl(`/api/forecast/export/xlsx?${qs}`)}">📊 Excel</a>
        <a class="btn btn-sm btn-danger" target="_blank" href="${dlUrl(`/api/forecast/export/pdf?${qs}`)}">📄 PDF</a>
      </div>
    </div>
    <div class="card row gap">
      <label class="muted">ML Modeli: <select id="fc-mode" onchange="renderForecast()">${modes.map((m) => `<option ${m === mode ? "selected" : ""}>${esc(m)}</option>`).join("")}</select></label>
      <label class="muted">Hedef Kapsama: <select id="fc-cover" onchange="renderForecast()">${[15, 30, 45, 60].map((d) => `<option value="${d}" ${d === cover ? "selected" : ""}>${d} Gün</option>`).join("")}</select></label>
      <label class="muted">Tedarik/Emniyet (Gün): <input id="fc-safety" type="number" min="0" max="90" value="${safety}" style="width:68px"/></label>
      <button class="btn btn-sm btn-purple" onclick="renderForecast()">🔄 ML Hesapla</button>
    </div>
    <div class="kpi-grid">
      <div class="kpi danger"><span>🚨 Acil / Tükendi</span><strong>${sum.urgent_count ?? 0}</strong></div>
      <div class="kpi teal"><span>🎯 Ort. Backtest Doğruluğu</span><strong>%${Number(sum.avg_accuracy_pct || 0).toFixed(1)}</strong></div>
      <div class="kpi"><span>📦 Sipariş Önerilen</span><strong>${sum.order_count ?? 0} / ${rows.length}</strong></div>
      <div class="kpi purple"><span>💰 Tahmini Bütçe (KDV Dahil)</span><strong>${fmtTL(sum.total_budget_incl || 0)}</strong></div>
    </div>
    <div class="card tbl-wrap"><table><thead><tr><th>SKU / Ürün</th><th>ABC-XYZ</th><th>Mevcut</th><th>30g / 90g</th><th>ML Hız</th><th>Trend</th><th>Model &amp; Doğruluk</th><th>Emniyet / ROP</th><th>Tükenme</th><th>Sipariş</th><th>Risk</th><th>İşlem</th></tr></thead><tbody>
      ${rows.map((r) => `<tr class="${r.risk.includes("ACİL") || r.risk.includes("TÜKENDİ") ? "crit" : r.risk.includes("YAKIN") ? "warn" : ""}">
        <td><b>${esc(r.name)}</b><div class="muted">${esc(r.sku)} • ${esc(r.supplier || "-")}</div></td>
        <td><span class="badge ${String(r.abc_xyz || "").startsWith("A") ? "b-crit" : String(r.abc_xyz || "").startsWith("B") ? "b-warn" : "b-ok"}">${esc(r.abc_xyz || "-")}</span></td>
        <td>${fmtQ(r.current_qty)} ${esc(r.unit)}</td>
        <td>${fmtQ(r.sold_30d)} / ${fmtQ(r.sold_90d)}</td>
        <td><b>${Number(r.predicted_daily_demand || 0).toFixed(2)}/g</b></td>
        <td>${esc(r.trend_label || "-")}</td>
        <td><b>${esc(r.model_used || "-")}</b><div class="muted">${r.accuracy_pct ? `%${Number(r.accuracy_pct).toFixed(0)} • MAE:${Number(r.mae || 0).toFixed(1)}` : "Veri bekleniyor"}</div></td>
        <td>${fmtQ(r.safety_stock_qty || 0)} / <b>${fmtQ(r.reorder_point || 0)}</b></td>
        <td>${r.days_until_stockout === 0 ? "TÜKENDİ" : r.days_until_stockout ? r.days_until_stockout.toFixed(1) + " gün" : "Durağan"}</td>
        <td><b>${fmtQ(r.recommended_order_qty)}</b><div class="muted">${fmtTL(r.estimated_cost_incl)}</div></td>
        <td><b>${esc(r.risk)}</b></td>
        <td class="row gap">
          <button class="btn btn-sm btn-teal" title="ML Grafik & Açıklama" onclick="showForecastDetail(${r.product_id})">📊</button>
          ${Number(r.recommended_order_qty || 0) > 0 && r.supplier && r.supplier !== "-" ? `<button class="btn btn-sm btn-success" title="Satın Alma Siparişi Oluştur" onclick="createPoFromForecast(${r.product_id})">🛒</button>` : ""}
        </td></tr>`).join("")}
    </tbody></table></div>`;
};
window.showForecastDetail = (pid) => {
  const r = (window._fcRows || []).find((x) => x.product_id === pid); if (!r) return;
  openModal(`🤖 ML Talep Analizi — ${r.name}`, `
    <div class="card" style="background:var(--surface-alt)">${svgForecastSeries(r.weekly_history, r.weekly_forecast)}</div>
    <div class="kpi-grid mt10">
      <div class="kpi"><span>Seçilen Model</span><strong style="font-size:13px">${esc(r.model_used || "-")}</strong></div>
      <div class="kpi teal"><span>14g Backtest Doğruluğu</span><strong>%${Number(r.accuracy_pct || 0).toFixed(1)}</strong></div>
      <div class="kpi purple"><span>ABC-XYZ Sınıfı</span><strong>${esc(r.abc_xyz || "-")}</strong></div>
      <div class="kpi warning"><span>Emniyet / ROP</span><strong>${fmtQ(r.safety_stock_qty)} / ${fmtQ(r.reorder_point)}</strong></div>
    </div>
    <div class="card mt10"><b>🧠 Yapay Zeka Karar Özeti:</b><div class="muted mt6">${esc(r.ai_explanation || "")}</div></div>`);
};
window.createPoFromForecast = async (pid) => {
  const r = (window._fcRows || []).find((x) => x.product_id === pid); if (!r) return;
  const whId = WH_CACHE[0]?.id; if (!whId) return toast("Önce depo tanımlı olmalıdır.");
  try {
    const res = await api("/api/order-suggestions/create-po", {
      method: "POST",
      body: JSON.stringify({
        suggestion: { id: r.product_id, name: r.name, supplier: r.supplier, suggested_qty: r.recommended_order_qty, urgency: r.risk },
        warehouse_id: whId,
      }),
    });
    toast(`✅ AI Tahmininden Satın Alma Siparişi oluşturuldu: ${res.order_no}`);
  } catch (e) { toast(e.message); }
};

renderCount = async function (whId) {
  WH_CACHE = await api("/api/warehouses");
  const wid = whId || WH_CACHE[0]?.id;
  const rows = await api(`/api/count/${wid}`);
  $("page-root").innerHTML = `
    <div class="page-hdr"><div><h2>Stok Sayım &amp; Düzeltme</h2><p>Depodaki gerçek sayımı girin, farkları tek tıkla sayım düzeltme hareketi olarak işleyin</p></div></div>
    <div class="card row gap">
      <select id="cnt-wh" onchange="renderCount(Number(this.value))">${WH_CACHE.map((w) => `<option value="${w.id}" ${w.id === wid ? "selected" : ""}>${esc(w.name)}</option>`).join("")}</select>
      <input id="cnt-note" class="grow" placeholder="Sayım açıklaması (örn: Aylık genel sayım)" />
      <button class="btn btn-success" onclick="applyCountPro(${wid})">✅ Farkları İşle</button>
    </div>
    <div class="card tbl-wrap"><table><thead><tr><th>SKU</th><th>Ürün</th><th>Raf</th><th>Sistem Stoğu</th><th>Gerçek Sayım</th><th>Fark</th></tr></thead><tbody>
      ${rows.map((p) => `<tr><td>${esc(p.sku)}</td><td><b>${esc(p.name)}</b></td><td>${esc(p.shelf_location || "-")}</td><td>${fmtQ(p.warehouse_qty)} ${esc(p.unit)}</td><td><input class="cnt-inp" data-pid="${p.id}" data-sys="${p.warehouse_qty}" type="number" step="any" value="${p.warehouse_qty}" style="width:90px" oninput="updCntDiff(this)"/></td><td class="cnt-df">Eşit</td></tr>`).join("")}
    </tbody></table></div>`;
};
window.updCntDiff = (el) => {
  const df = Number(el.value) - Number(el.dataset.sys);
  const td = el.closest("tr").querySelector(".cnt-df");
  td.textContent = Math.abs(df) < 1e-6 ? "Eşit" : `${df > 0 ? "+" : ""}${df.toFixed(2)}`;
  el.closest("tr").classList.toggle("warn", Math.abs(df) >= 1e-6);
};
window.applyCountPro = async (wid) => {
  const counts = [];
  document.querySelectorAll(".cnt-inp").forEach((el) => { const rq = Number(el.value), sq = Number(el.dataset.sys); if (Math.abs(rq - sq) > 1e-6) counts.push([Number(el.dataset.pid), rq]); });
  if (!counts.length) return toast("Fark girilen ürün yok.");
  try { const r = await api("/api/count/apply", { method: "POST", body: JSON.stringify({ warehouse_id: wid, counts, note: $("cnt-note").value || "Stok sayım düzeltmesi" }) }); toast(`✅ ${r.adjusted_count} ürün düzeltildi.`); renderCount(wid); } catch (e) { toast(e.message); }
};

// === HAREKETLER & e-BELGE, PAZARYERİ & 5 SEKMELİ LOCALHOST ADMİN PANELİ ===
renderMovements = async function (tab = "mov") {
  const q = $("mv-q")?.value?.trim() || "";
  const mt = $("mv-tp")?.value || "Tümü";
  const d = await api(`/api/movements?q=${encodeURIComponent(q)}&mtype=${encodeURIComponent(mt)}`);
  $("page-root").innerHTML = `
    <div class="page-hdr"><div><h2>Hareket Geçmişi &amp; e-Belge</h2><p>Stok hareketleri, PDF hareket fişleri, e-Fatura / e-İrsaliye (PDF &amp; XML) ve Kısmi İade</p></div></div>
    <div class="tabs-bar">
      <button class="tab-pill ${tab === "mov" ? "active" : ""}" onclick="renderMovements('mov')">🔄 Stok Hareketleri (${d.movements.length})</button>
      <button class="tab-pill ${tab === "inv" ? "active" : ""}" onclick="renderMovements('inv')">🧾 e-Fatura &amp; e-İrsaliye (${d.invoices.length})</button>
    </div>
    <div class="card row gap">
      <input id="mv-q" class="grow" value="${esc(q)}" placeholder="Ürün, barkod, belge no, cari ara..." />
      ${tab === "mov" ? `<select id="mv-tp" onchange="renderMovements('mov')">${["Tümü", "Satın Alma", "Satış", "Müşteri İadesi", "Fire / Zayi", "Sayım Düzeltme", "Depo Transferi", "Üretim Girişi", "Üretim Tüketimi"].map((x) => `<option ${x === mt ? "selected" : ""}>${x}</option>`).join("")}</select>` : ""}
      <button class="btn btn-sm btn-primary" onclick="renderMovements('${tab}')">🔍 Filtrele</button>
    </div>
    ${tab === "mov" ? `
    <div class="card tbl-wrap"><table><thead><tr><th>Tarih</th><th>Tür</th><th>Depo</th><th>Ürün</th><th>Miktar</th><th>Önceki → Yeni</th><th>Kullanıcı</th><th>İşlem</th></tr></thead><tbody>
      ${d.movements.map((m) => `<tr><td>${esc(m.movement_date)} ${esc(String(m.movement_time).slice(0, 5))}</td><td>${esc(m.movement_type)}</td><td>${esc(m.warehouse_name)}</td><td><b>${esc(m.product_name)}</b></td><td>${fmtQ(m.quantity)} ${esc(m.unit)}</td><td>${fmtQ(m.previous_qty)} → ${fmtQ(m.new_qty)}</td><td>${esc(m.username)}</td><td class="row gap">
        <a class="btn btn-sm btn-purple" target="_blank" href="${dlUrl(`/api/movements/${m.id}/slip-pdf`)}">🧾 Fiş</a>
        ${(m.movement_type === "Satış" || m.movement_type === "Satın Alma") ? `<button class="btn btn-sm btn-primary" onclick="movToInv(${m.id})">📄 e-Belge</button>` : ""}
      </td></tr>`).join("")}
    </tbody></table></div>` : `
    <div class="card tbl-wrap"><table><thead><tr><th>Belge No</th><th>Tür</th><th>Durum</th><th>Tarih</th><th>Cari</th><th>Toplam</th><th>İşlemler</th></tr></thead><tbody>
      ${d.invoices.map((i) => {
        const st = i.status || "Tamamlandı";
        return `<tr class="${st === "İptal Edildi" ? "crit" : st === "Kısmi İade" ? "warn" : ""}"><td><b>${esc(i.invoice_no)}</b></td><td>${esc(i.doc_type)}</td><td><b>${esc(st)}</b></td><td>${esc(i.invoice_date)}</td><td>${esc(i.party_name)}</td><td><b>${fmtTL(i.grand_total)}</b></td><td class="row gap">
          <a class="btn btn-sm btn-success" target="_blank" href="${dlUrl(`/api/invoices/${i.id}/receipt-pdf`)}">Fiş</a>
          <a class="btn btn-sm btn-primary" target="_blank" href="${dlUrl(`/api/invoices/${i.id}/efatura/pdf?doc_kind=e-Fatura`)}">e-Fat</a>
          <a class="btn btn-sm btn-purple" target="_blank" href="${dlUrl(`/api/invoices/${i.id}/efatura/xml?doc_kind=e-Fatura`)}">XML</a>
          <a class="btn btn-sm btn-teal" target="_blank" href="${dlUrl(`/api/invoices/${i.id}/efatura/pdf?doc_kind=e-İrsaliye`)}">e-İrs</a>
          <a class="btn btn-sm btn-ghost" target="_blank" href="${dlUrl(`/api/invoices/${i.id}/efatura/xml?doc_kind=e-İrsaliye`)}">İrs XML</a>
          <button class="btn btn-sm btn-ghost" onclick="showThermal(${i.id})">🖨️</button>
          <button class="btn btn-sm btn-warning" onclick="sendInt(${i.id})">🚀</button>
          ${i.doc_type === "Satış" && st !== "İptal Edildi" ? `<button class="btn btn-sm btn-danger" onclick="openPartialReturn(${i.id})">↩️ İade</button>` : ""}
        </td></tr>`;
      }).join("")}
    </tbody></table></div>`}`;
};
window.movToInv = async (mid) => { try { const r = await api(`/api/movements/${mid}/create-invoice`, { method: "POST" }); toast(`✅ e-Belge üretildi: ${r.invoice_no}`); renderMovements("inv"); } catch (e) { toast(e.message); } };
window.sendInt = async (iid) => { try { const r = await api(`/api/invoices/${iid}/send-integrator`, { method: "POST" }); toast(r.message); } catch (e) { toast(e.message); } };
window.openPartialReturn = async (iid) => {
  const { invoice: inv, items } = await api(`/api/invoices/${iid}`);
  openModal(`↩️ Satış İptal / Kısmi İade — ${inv.invoice_no}`, `
    <div class="muted">Müşteri: <b>${esc(inv.party_name)}</b> | Tutar: <b>${fmtTL(inv.grand_total)}</b> | Ödeme: ${esc(inv.payment_method)}</div>
    <div class="tbl-wrap mt10"><table><thead><tr><th>Ürün</th><th>Satılan</th><th>Kalan</th><th>İade Miktarı</th></tr></thead><tbody>
      ${items.map((it) => { const rem = Math.max(0, Number(it.quantity) - Number(it.returned_qty || 0)); return `<tr><td>${esc(it.product_name)}</td><td>${fmtQ(it.quantity)}</td><td><b>${fmtQ(rem)}</b></td><td><input class="pr-q" data-id="${it.id}" type="number" step="any" min="0" max="${rem}" value="0" style="width:85px"/></td></tr>`; }).join("")}
    </tbody></table></div>
    <input id="pr-reason" class="mt10" style="width:100%" placeholder="İptal / İade Nedeni..." />
    <div class="row gap mt10">
      <button class="btn btn-warning" onclick="doPartRet(${iid},false)">↩️ Seçili Miktarları İade Al</button>
      <button class="btn btn-danger" onclick="doPartRet(${iid},true)">⛔ Belgeyi Tamamen İptal Et</button>
    </div>`);
};
window.doPartRet = async (iid, full) => {
  let rmap = null;
  if (!full) { rmap = {}; document.querySelectorAll(".pr-q").forEach((el) => { if (Number(el.value) > 0) rmap[Number(el.dataset.id)] = Number(el.value); }); if (!Object.keys(rmap).length) return toast("En az bir satırda iade miktarı girin."); }
  try { const r = await api(`/api/invoices/${iid}/return`, { method: "POST", body: JSON.stringify({ return_quantities: rmap, reason: $("pr-reason").value || "İade" }) }); closeModal(); toast(`✅ ${r.result.invoice_no}: ${r.result.status} (${fmtTL(r.result.refund_amount)})`); renderMovements("inv"); } catch (e) { toast(e.message); }
};

renderMarketplace = async function (plat = "Trendyol") {
  const feed = await api(`/api/marketplace?platform=${encodeURIComponent(plat)}`);
  $("page-root").innerHTML = `
    <div class="page-hdr"><div><h2>Pazaryeri Stok Eşitleme (Trendyol / Hepsiburada)</h2><p>Canlı TL fiyatlarla CSV/JSON akışı, bağlantı testi, sipariş simülasyonu ve canlı API gönderimi</p></div></div>
    <div class="card row gap">
      <select id="mp-plat" onchange="renderMarketplace(this.value)"><option ${plat === "Trendyol" ? "selected" : ""}>Trendyol</option><option ${plat === "Hepsiburada" ? "selected" : ""}>Hepsiburada</option></select>
      <a class="btn btn-sm btn-teal" target="_blank" href="${dlUrl(`/api/marketplace/export/csv?platform=${encodeURIComponent(plat)}`)}">📄 CSV</a>
      <a class="btn btn-sm btn-primary" target="_blank" href="${dlUrl(`/api/marketplace/export/json?platform=${encodeURIComponent(plat)}`)}">{ } JSON</a>
      <button class="btn btn-sm btn-ghost" onclick="mpTest('${plat}')">🔌 API Test</button>
      <button class="btn btn-sm btn-warning" onclick="mpAct('${plat}','simulate')">⚡ Simülasyon</button>
      <button class="btn btn-sm btn-success" onclick="mpAct('${plat}','push')">🚀 Canlı API</button>
    </div>
    <div class="card tbl-wrap"><table><thead><tr><th>SKU</th><th>Barkod</th><th>Ürün Adı</th><th>Marka</th><th>Stok</th><th>Satış (KDV Dahil)</th><th>Durum</th></tr></thead><tbody>
      ${feed.map((r) => `<tr class="${r.stock <= 0 ? "crit" : ""}"><td>${esc(r.sku)}</td><td>${esc(r.barcode)}</td><td><b>${esc(r.title)}</b></td><td>${esc(r.brand || "-")}</td><td>${fmtQ(r.stock)}</td><td><b>${fmtTL(r.price_incl_vat)}</b></td><td>${esc(r.status)}</td></tr>`).join("")}
    </tbody></table></div>`;
};
window.mpTest = async (plat) => { try { const r = await api("/api/marketplace/test", { method: "POST", body: JSON.stringify({ platform: plat }) }); toast(r.message); } catch (e) { toast(e.message); } };

renderAdmin = async function (tab = "usr") {
  if (!isAdmin()) { $("page-root").innerHTML = `<div class="card err-msg">Admin Paneli yalnızca yerel bilgisayardan (localhost) erişilebilir.</div>`; return; }
  const aq = $("aud-q")?.value?.trim() || "";
  const au = $("aud-u")?.value || "Tümü";
  const aa = $("aud-a")?.value || "Tümü";
  const ws = Number($("ano-ws")?.value ?? (window._anoParams?.ws ?? 8));
  const we = Number($("ano-we")?.value ?? (window._anoParams?.we ?? 20));
  const wp = Number($("ano-wp")?.value ?? (window._anoParams?.wp ?? 12));
  window._anoParams = { ws, we, wp };

  const [users, anoms, logs, st, hw] = await Promise.all([
    api("/api/admin/users"),
    api(`/api/anomalies?work_start=${ws}&work_end=${we}&waste_pct=${wp}`),
    api(`/api/admin/audit-logs?username=${encodeURIComponent(au)}&action_type=${encodeURIComponent(aa)}&q=${encodeURIComponent(aq)}`),
    api("/api/admin/settings"),
    api("/api/admin/hardware-api"),
  ]);
  window._admUsers = users;
  window._admHw = hw;
  const anoList = anoms.anomalies || [];
  const hiAno = anoList.filter((a) => a.severity === "Yüksek").length;
  const actTypes = ["Tümü", "Demo Girişi", "Yeni Kayıt", "Giriş Yapıldı", "Çıkış Yapıldı", "Ürün Ekleme", "Ürün Güncelleme", "Ürün Silme", "Stok Hareketi", "POS Satış", "Satış İptal / İade", "Depo Transferi", "Satın Alma Siparişi", "Müşteri / Cari Yönetimi", "Tahsilat İşlemi", "Kullanıcı Yönetimi", "Ayar Güncelleme", "Kur Güncelleme", "Canlı Entegrasyon", "Termal Yazıcı / Donanım", "Veritabanı Yedekleme", "Veritabanı Geri Yükleme"];

  $("page-root").innerHTML = `
    <div class="page-hdr">
      <div><h2>🛡️ Admin Paneli (Yalnızca Localhost)</h2><p>Kullanıcı yetkileri, AI anomali tarama, denetim kayıtları, canlı kur, yedekleme/geri yükleme ve donanım/API</p></div>
      <button class="btn btn-sm btn-ghost" onclick="renderAdmin('${tab}')">🔄 Yenile</button>
    </div>
    <div class="tabs-bar">
      ${[["usr", `👤 Kullanıcılar (${users.length})`], ["ano", `🚨 Anomali Uyarıları (${anoList.length})`], ["aud", `📜 Denetim Kayıtları (${logs.length})`], ["set", "⚙️ Ayarlar, Kur & Yedek"], ["hw", "🖨️ Donanım, Yazıcı & API"]].map(([k, l]) => `<button class="tab-pill ${tab === k ? "active" : ""}" onclick="renderAdmin('${k}')">${l}</button>`).join("")}
    </div>

    ${tab === "usr" ? `
    <div class="card">
      <div class="card-hdr"><h3>➕ Yeni Kullanıcı Oluştur</h3></div>
      <form id="adm-usr" class="form-grid">
        <input id="au-u" placeholder="Kullanıcı Adı (en az 3 krk) *" required />
        <input id="au-fn" placeholder="Ad Soyad *" required />
        <input id="au-p" type="password" placeholder="Şifre (en az 4 krk) *" required />
        <select id="au-r"><option value="Personel">Personel</option><option value="Yönetici">Yönetici</option></select>
        <button class="btn btn-success btn-sm" type="submit">➕ Kullanıcı Ekle</button>
      </form>
      <div class="tbl-wrap mt10"><table><thead><tr><th>Kullanıcı</th><th>Ad Soyad</th><th>Şirket / E-posta</th><th>Rol</th><th>Durum</th><th>Son Giriş</th><th>İşlemler</th></tr></thead><tbody>
        ${users.map((u) => `<tr class="${u.is_active ? "" : "warn"}">
          <td><b>${esc(u.username)}</b></td><td>${esc(u.full_name)}</td>
          <td><b>${esc(u.company_name || "-")}</b><div class="muted">${esc(u.email || "-")} ${u.tc_no ? `• ${String(u.tc_no).length === 10 ? "VKN" : "TCKN"}: ` + esc(u.tc_no) : ""}</div></td>
          <td><span class="badge ${u.role === "Yönetici" ? "b-crit" : "b-ok"}">${esc(u.role)}</span></td>
          <td>${u.is_active ? "🟢 Aktif" : "⚪ Pasif"}</td>
          <td>${esc(u.last_login || "-")}</td>
          <td class="row gap">
            <button class="btn btn-sm btn-teal" title="Üye & Şirket Bilgileri" onclick="showUserDetail(${u.id})">👁️</button>
            <button class="btn btn-sm btn-primary" title="Düzenle / Şifre Değiştir" onclick="editUser(${u.id})">✏️</button>
            <button class="btn btn-sm btn-warning" title="Aktif/Pasif Değiştir" onclick="toggleUserActive(${u.id})">${u.is_active ? "⏸" : "▶"}</button>
            <button class="btn btn-sm btn-danger" title="Sil" onclick="delUser(${u.id})">🗑️</button>
          </td></tr>`).join("")}
      </tbody></table></div>
    </div>` : tab === "ano" ? `
    <div class="card danger-border row gap">
      <label class="muted">Mesai Başlangıç: <input id="ano-ws" type="number" min="0" max="23" value="${ws}" style="width:62px"/></label>
      <label class="muted">Bitiş: <input id="ano-we" type="number" min="1" max="24" value="${we}" style="width:62px"/></label>
      <label class="muted">Fire Eşiği (%): <input id="ano-wp" type="number" step="any" min="1" max="100" value="${wp}" style="width:68px"/></label>
      <button class="btn btn-sm btn-danger" onclick="renderAdmin('ano')">🔍 Anomalileri Tara</button>
      <a class="btn btn-sm btn-success" target="_blank" href="${dlUrl(`/api/admin/anomalies/export/xlsx?work_start=${ws}&work_end=${we}&waste_pct=${wp}`)}">📊 Excel</a>
      <a class="btn btn-sm btn-primary" target="_blank" href="${dlUrl(`/api/admin/anomalies/export/pdf?work_start=${ws}&work_end=${we}&waste_pct=${wp}`)}">📄 PDF</a>
    </div>
    <div class="card"><b>${anoList.length ? `🚨 Toplam ${anoList.length} anomali (Yüksek Risk: ${hiAno} | Orta Risk: ${anoList.length - hiAno}) — Motor: ${esc(anoms.engine)}` : `✅ Olağandışı hareket tespit edilmedi (${ws}:00–${we}:00, Fire ≥%${wp}).`}</b></div>
    <div class="card danger-border tbl-wrap"><table><thead><tr><th>Önem</th><th>Tür</th><th>Tarih/Saat</th><th>Kullanıcı</th><th>Hedef</th><th>Depo</th><th>Miktar</th><th>Ölçüm</th><th>Tespit Nedeni</th></tr></thead><tbody>
      ${anoList.map((a) => `<tr class="crit"><td><b>${esc(a.severity)}</b></td><td>${esc(a.anomaly_type)}</td><td>${esc(a.date_time)}</td><td>${esc(a.username)}</td><td>${esc(a.target)}</td><td>${esc(a.warehouse)}</td><td>${esc(a.qty_text)}</td><td>${esc(a.metric)}</td><td>${esc(a.reason)}</td></tr>`).join("") || `<tr><td colspan="9" class="muted center">✅ Temiz — şüpheli işlem yok.</td></tr>`}
    </tbody></table></div>` : tab === "aud" ? `
    <div class="card row gap">
      <select id="aud-u" onchange="renderAdmin('aud')"><option value="Tümü">Kullanıcı: Tümü</option>${users.map((u) => `<option ${u.username === au ? "selected" : ""}>${esc(u.username)}</option>`).join("")}<option ${au === "sistem" ? "selected" : ""}>sistem</option></select>
      <select id="aud-a" onchange="renderAdmin('aud')">${actTypes.map((a) => `<option ${a === aa ? "selected" : ""}>${esc(a)}</option>`).join("")}</select>
      <input id="aud-q" class="grow" value="${esc(aq)}" placeholder="Hedef veya detay ara..." />
      <button class="btn btn-sm btn-primary" onclick="renderAdmin('aud')">🔍 Filtrele</button>
      <a class="btn btn-sm btn-success" target="_blank" href="${dlUrl(`/api/admin/audit-logs/export/xlsx?username=${encodeURIComponent(au)}&action_type=${encodeURIComponent(aa)}&q=${encodeURIComponent(aq)}`)}">📊 Excel</a>
      <a class="btn btn-sm btn-teal" target="_blank" href="${dlUrl(`/api/admin/audit-logs/export/csv?username=${encodeURIComponent(au)}&action_type=${encodeURIComponent(aa)}&q=${encodeURIComponent(aq)}`)}">CSV</a>
    </div>
    <div class="card tbl-wrap"><table><thead><tr><th>Tarih/Saat</th><th>Kullanıcı</th><th>Rol</th><th>İşlem Türü</th><th>Hedef</th><th>Detay</th></tr></thead><tbody>
      ${logs.slice(0, 150).map((l) => `<tr><td>${esc(l.log_date)} ${esc(String(l.log_time).slice(0, 5))}</td><td><b>${esc(l.username)}</b></td><td>${esc(l.user_role)}</td><td>${esc(l.action_type)}</td><td>${esc(l.target)}</td><td>${esc(l.details)}</td></tr>`).join("") || `<tr><td colspan="6" class="muted center">Kayıt bulunamadı.</td></tr>`}
    </tbody></table></div>` : tab === "set" ? `
    <div class="card">
      <div class="card-hdr"><h3>🏢 Genel İşletme Ayarları</h3></div>
      <form id="adm-set" class="form-grid">
        <input id="as-comp" value="${esc(st.company_name)}" placeholder="İşletme Adı *" required />
        <input id="as-crit" type="number" min="0" value="${st.default_critical_level}" placeholder="Varsayılan Kritik Sınır" required />
        <button class="btn btn-primary" type="submit">💾 Ayarları Kaydet</button>
      </form>
    </div>
    <div class="card teal-border">
      <div class="card-hdr"><h3>💱 Canlı Döviz Kuru Motoru (WebSocket + 6 Kaynak)</h3></div>
      <div class="form-grid">
        <label class="row gap" style="font-size:12.5px"><input id="fx-en" type="checkbox" ${st.fx_live_enabled ? "checked" : ""}/> Canlı Otomatik Güncelle</label>
        <select id="fx-src">${(st.fx_sources || []).map((s) => `<option ${s === st.fx_source ? "selected" : ""}>${esc(s)}</option>`).join("")}</select>
        <select id="fx-iv">${(st.fx_intervals || []).map((iv) => `<option ${iv === st.fx_interval ? "selected" : ""}>${esc(iv)}</option>`).join("")}</select>
        <button class="btn btn-success btn-sm" onclick="applyFxCfg(true)">⚡ Canlı Ayarı Uygula &amp; Çek</button>
      </div>
      <div class="row gap mt10">
        <label class="muted">1 USD (₺): <input id="as-usd" type="number" step="any" value="${Number(st.rates.USD).toFixed(4)}" style="width:110px"/></label>
        <label class="muted">1 EUR (₺): <input id="as-eur" type="number" step="any" value="${Number(st.rates.EUR).toFixed(4)}" style="width:110px"/></label>
        <button class="btn btn-teal btn-sm" onclick="applyFxCfg(false)">💾 Manuel Kur Sabitle</button>
      </div>
      <div class="muted mt6">Durum: <b>${st.rates.enabled ? (st.rates.connected ? "🟢 CANLI" : "🟡 BAĞLANIYOR") : "⚪ MANUEL"}</b> • Kaynak: ${esc(st.rates.source || "-")} • Saat: ${esc(st.rates.fetched_at || "-")} • Tik: #${st.rates.tick_count || 0}</div>
    </div>
    <div class="grid2">
      <div class="card">
        <div class="card-hdr"><h3>💾 SQLite Veritabanı Yedekleme &amp; Geri Yükleme</h3></div>
        <div class="muted">Konum: ${esc(st.db_path || "-")} • Boyut: <b>${st.db_size_kb || 0} KB</b></div>
        <div class="row gap mt10">
          <a class="btn btn-success btn-sm" target="_blank" href="${dlUrl('/api/admin/backup-download')}">💾 Yedek İndir (.db)</a>
          <button class="btn btn-warning btn-sm" onclick="$('db-restore-file').click()">♻️ Yedekten Geri Yükle</button>
          <input id="db-restore-file" type="file" accept=".db" class="hidden" onchange="doRestoreDb(this)" />
        </div>
      </div>
      <div class="card" style="border-color:var(--purple)">
        <div class="card-hdr"><h3 style="color:var(--purple)">🎬 Sunum Demo Verisi &amp; Sıfırlama</h3></div>
        <div class="muted">90 günlük satışlar, SKT/kritik/ölü stoklar, anomaliler ve cari bakiyeler tek tıkla oluşur.</div>
        <div class="row gap mt10">
          <button class="btn btn-purple btn-sm" onclick="admDemoPro()">🚀 Zengin Demo Yükle</button>
          <button class="btn btn-danger btn-sm" onclick="admResetPro()">🗑️ Veritabanını Sıfırla</button>
        </div>
      </div>
    </div>` : `
    <div class="card teal-border">
      <div class="card-hdr"><h3>🖨️ Termal Fiş Yazıcı (58/80mm ESC/POS) &amp; Kasa Çekmecesi</h3></div>
      <form id="hw-pr-form" class="form-grid">
        <select id="hw-pmode">${(st.printer_modes || []).map((m) => `<option ${m === hw.printer.mode ? "selected" : ""}>${esc(m)}</option>`).join("")}</select>
        <select id="hw-ppaper">${(st.paper_widths || []).map((p) => `<option ${p === hw.printer.paper_width ? "selected" : ""}>${esc(p)}</option>`).join("")}</select>
        <input id="hw-host" value="${esc(hw.printer.host)}" placeholder="Yazıcı IP (192.168.1.100)" />
        <input id="hw-port" type="number" value="${hw.printer.port}" placeholder="Port (9100)" />
        <input id="hw-com" value="${esc(hw.printer.com_port || "COM3")}" placeholder="COM Port" />
        <label class="row gap" style="font-size:12px"><input id="hw-cut" type="checkbox" ${hw.printer.auto_cut ? "checked" : ""}/> Otomatik Kes</label>
        <label class="row gap" style="font-size:12px"><input id="hw-drw" type="checkbox" ${hw.printer.open_drawer ? "checked" : ""}/> Satışta Çekmece Aç</label>
        <button class="btn btn-teal btn-sm" type="submit">💾 Yazıcıyı Kaydet</button>
      </form>
      <div class="row gap mt10">
        <button class="btn btn-primary btn-sm" onclick="admHwAct('/api/admin/printer/test')">🖨️ Test Fişi Yazdır</button>
        <button class="btn btn-warning btn-sm" onclick="admHwAct('/api/admin/printer/drawer')">💵 Kasa Çekmecesi Aç</button>
      </div>
    </div>
    <div class="card" style="border-color:var(--primary)">
      <div class="card-hdr"><h3>🌐 Canlı Pazaryeri (Trendyol / Hepsiburada) &amp; e-Fatura Entegratör API</h3></div>
      <form id="hw-api-form" class="form-grid">
        <input id="hw-tysid" value="${esc(hw.integrations.ty_seller_id)}" placeholder="Trendyol Seller ID" />
        <input id="hw-tykey" value="${esc(hw.integrations.ty_api_key)}" placeholder="Trendyol API Key" />
        <input id="hw-tysec" type="password" value="${esc(hw.integrations.ty_api_secret)}" placeholder="Trendyol API Secret" />
        <label class="row gap" style="font-size:12px"><input id="hw-tylive" type="checkbox" ${hw.integrations.ty_live ? "checked" : ""}/> Trendyol Canlı</label>
        <input id="hw-hbmid" value="${esc(hw.integrations.hb_merchant_id)}" placeholder="Hepsiburada Merchant ID" />
        <input id="hw-hbusr" value="${esc(hw.integrations.hb_username)}" placeholder="HB Kullanıcı Adı" />
        <input id="hw-hbpwd" type="password" value="${esc(hw.integrations.hb_password)}" placeholder="HB Şifre" />
        <label class="row gap" style="font-size:12px"><input id="hw-hblive" type="checkbox" ${hw.integrations.hb_live ? "checked" : ""}/> HB Canlı</label>
        <input id="hw-efurl" value="${esc(hw.integrations.efat_url)}" placeholder="e-Fatura Entegratör URL" />
        <input id="hw-eftok" type="password" value="${esc(hw.integrations.efat_token)}" placeholder="e-Fatura Bearer Token" />
        <label class="row gap" style="font-size:12px"><input id="hw-eftest" type="checkbox" ${hw.integrations.efat_test_mode ? "checked" : ""}/> e-Fatura Test/Taslak</label>
        <button class="btn btn-primary btn-sm" type="submit">💾 API Ayarlarını Kaydet</button>
      </form>
      <div class="row gap mt10">
        <button class="btn btn-warning btn-sm" onclick="mpTest('Trendyol')">🔌 Trendyol Test</button>
        <button class="btn btn-purple btn-sm" onclick="mpTest('Hepsiburada')">🔌 HB Test</button>
        <button class="btn btn-teal btn-sm" onclick="admHwAct('/api/admin/efatura/test')">🔌 e-Fatura Test</button>
        <button class="btn btn-ghost btn-sm" onclick="showAppLogs()">📋 Hata Günlüğü (app.log)</button>
        <button class="btn btn-danger btn-sm" onclick="admClearLogs()">🗑️ Günlüğü Temizle</button>
      </div>
    </div>`}`;

  $("aud-q")?.addEventListener("keydown", (e) => { if (e.key === "Enter") renderAdmin("aud"); });
  $("adm-set")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/admin/settings", { method: "PUT", body: JSON.stringify({ company_name: $("as-comp").value, default_critical_level: Number($("as-crit").value || 10) }) });
      $("sb-company").textContent = $("as-comp").value;
      if ($("tb-info")) $("tb-info").textContent = `${$("as-comp").value} • ${USER.full_name}`;
      toast("✅ Genel ayarlar kaydedildi."); renderAdmin("set");
    } catch (err) { toast(err.message); }
  });
  $("adm-usr")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/admin/users", { method: "POST", body: JSON.stringify({ username: $("au-u").value, full_name: $("au-fn").value, password: $("au-p").value, role: $("au-r").value }) });
      toast("✅ Yeni kullanıcı eklendi."); renderAdmin("usr");
    } catch (err) { toast(err.message); }
  });
  $("hw-pr-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/admin/hardware-api", { method: "PUT", body: JSON.stringify({ printer: { ...hw.printer, mode: $("hw-pmode").value, paper_width: $("hw-ppaper").value, host: $("hw-host").value, port: Number($("hw-port").value || 9100), com_port: $("hw-com").value, auto_cut: $("hw-cut").checked, open_drawer: $("hw-drw").checked } }) });
      toast("✅ Termal yazıcı ayarları kaydedildi.");
    } catch (err) { toast(err.message); }
  });
  $("hw-api-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/admin/hardware-api", { method: "PUT", body: JSON.stringify({ integrations: { ...hw.integrations, ty_seller_id: $("hw-tysid").value, ty_api_key: $("hw-tykey").value, ty_api_secret: $("hw-tysec").value, ty_live: $("hw-tylive").checked, hb_merchant_id: $("hw-hbmid").value, hb_username: $("hw-hbusr").value, hb_password: $("hw-hbpwd").value, hb_live: $("hw-hblive").checked, efat_url: $("hw-efurl").value, efat_token: $("hw-eftok").value, efat_test_mode: $("hw-eftest").checked } }) });
      toast("✅ Canlı API ayarları kaydedildi.");
    } catch (err) { toast(err.message); }
  });
};

window.toggleUserActive = async (id) => {
  const u = (window._admUsers || []).find((x) => x.id === id); if (!u) return;
  try {
    await api(`/api/admin/users/${id}`, { method: "PUT", body: JSON.stringify({ full_name: u.full_name, role: u.role, new_password: "", is_active: !u.is_active }) });
    toast(u.is_active ? "Kullanıcı pasif yapıldı." : "Kullanıcı aktif edildi."); renderAdmin("usr");
  } catch (err) { toast(err.message); }
};
window.applyFxCfg = async (live) => {
  try {
    const r = await api("/api/admin/fx-config", { method: "POST", body: JSON.stringify({ live_enabled: live ? $("fx-en").checked : false, source: $("fx-src").value, interval_label: $("fx-iv").value, usd_rate: Number($("as-usd").value), eur_rate: Number($("as-eur").value) }) });
    paintFx(r.rates); toast(live ? "🟢 Canlı kur ayarları uygulandı." : "💾 Manuel kur sabitlendi."); renderAdmin("set");
  } catch (err) { toast(err.message); }
};
window.doRestoreDb = async (inp) => {
  if (!inp.files.length) return;
  if (!confirm("Mevcut veriler seçilen .db yedeği ile değiştirilecek. Devam edilsin mi?")) { inp.value = ""; return; }
  try { const r = await apiUpload("/api/admin/restore", inp.files[0]); inp.value = ""; toast("✅ " + r.message); renderAdmin("set"); } catch (err) { inp.value = ""; toast(err.message); }
};
window.admDemoPro = async () => { if (!confirm("Zengin 90 günlük demo verisi yüklensin mi?")) return; try { const r = await api("/api/admin/demo", { method: "POST" }); toast(`🚀 Demo yüklendi (${r.stats.products} ürün, ${r.stats.movements} hareket)`); renderAdmin("set"); } catch (e) { toast(e.message); } };
window.admResetPro = async () => { if (!confirm("Tüm stok/hareket/cari kayıtları sıfırlansın mı?")) return; try { await api("/api/admin/reset", { method: "POST" }); toast("Veritabanı sıfırlandı."); renderAdmin("set"); } catch (e) { toast(e.message); } };
window.admHwAct = async (ep) => { try { const r = await api(ep, { method: "POST" }); toast(r.message || "Tamamlandı."); } catch (e) { toast(e.message); } };
window.admClearLogs = async () => { if (!confirm("Sistem günlüğü temizlensin mi?")) return; try { await api("/api/admin/logs/clear", { method: "POST" }); toast("🗑️ Günlük temizlendi."); } catch (e) { toast(e.message); } };
window.editUser = (id) => {
  const u = (window._admUsers || []).find((x) => x.id === id); if (!u) return;
  openModal(`✏️ Kullanıcı Düzenle — ${u.username}`, `<form id="eu-f" class="form-grid"><input id="eu-fn" value="${esc(u.full_name)}" required/><select id="eu-r"><option ${u.role === "Personel" ? "selected" : ""}>Personel</option><option ${u.role === "Yönetici" ? "selected" : ""}>Yönetici</option></select><input id="eu-p" type="password" placeholder="Yeni Şifre (boş=değişmez)"/><label class="row gap"><input id="eu-a" type="checkbox" ${u.is_active ? "checked" : ""}/> Aktif</label><button class="btn btn-primary" type="submit">Kaydet</button></form>`);
  $("eu-f").onsubmit = async (e) => { e.preventDefault(); try { await api(`/api/admin/users/${id}`, { method: "PUT", body: JSON.stringify({ full_name: $("eu-fn").value, role: $("eu-r").value, new_password: $("eu-p").value, is_active: $("eu-a").checked }) }); closeModal(); toast("✅ Kullanıcı güncellendi."); renderAdmin("usr"); } catch (err) { toast(err.message); } };
};
window.showUserDetail = (id) => {
  const u = (window._admUsers || []).find((x) => x.id === id); if (!u) return;
  openModal(`👤 Üye & Şirket Bilgileri — ${u.username}`, `
    <div class="tbl-wrap"><table><tbody>
      <tr><th>Ad Soyad</th><td><b>${esc(u.full_name || "-")}</b></td></tr>
      <tr><th>Kullanıcı Adı / Rol</th><td><b>${esc(u.username)}</b> • <span class="badge ${u.role === "Yönetici" ? "b-crit" : "b-ok"}">${esc(u.role)}</span> (${u.is_active ? "🟢 Aktif" : "⚪ Pasif"})</td></tr>
      <tr><th>Hesap Türü</th><td><b>${esc(u.account_type || "Bireysel / Şahıs")}</b></td></tr>
      <tr><th>TCKN / VKN</th><td>${esc(u.tc_no || "-")} ${u.tc_no ? (String(u.tc_no).length === 10 ? "(10 Haneli VKN)" : "(11 Haneli TCKN)") : ""}</td></tr>
      <tr><th>E-posta</th><td>${esc(u.email || "-")}</td></tr>
      <tr><th>Telefon</th><td>${esc(u.phone || "-")}</td></tr>
      <tr><th>Şirket / İşletme Adı</th><td><b>${esc(u.company_name || "-")}</b></td></tr>
      <tr><th>Şirket Adresi</th><td>${esc(u.company_address || "-")}</td></tr>
      <tr><th>Şirket Tarifi / Faaliyet</th><td>${esc(u.company_description || "-")}</td></tr>
      <tr><th>Kayıt / Son Giriş</th><td>${esc(u.created_at || "-")} / ${esc(u.last_login || "-")}</td></tr>
    </tbody></table></div>`);
};
