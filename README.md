<div align="center">
  <img src="assets/yek_logo_256.png" alt="YEK ERP Logo" width="112" />
  <h1>YEK ERP | Akıllı Stok, POS ve Cari Yönetim Sistemi</h1>
  <p>
    <strong>Tam 16 Modüllü, Yerel Makine Öğrenmesi (scikit-learn) Destekli Kurumsal Envanter, Hızlı Satış POS, Cari, Üretim (BOM) &amp; Mobil PWA Platformu</strong>
  </p>

  <p>
    <a href="https://yek-stok-takip-9hi5.onrender.com" target="_blank">
      <img src="https://img.shields.io/badge/Canl%C4%B1%20Demo-yek--stok--takip--9hi5.onrender.com-2563EB?style=for-the-badge&logo=render&logoColor=white" alt="Canlı Demo" />
    </a>
    <img src="https://img.shields.io/badge/Python-3.12+-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.12+" />
    <img src="https://img.shields.io/badge/FastAPI-PWA%20%26%20REST-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI" />
    <img src="https://img.shields.io/badge/scikit--learn-Yerel%20ML%20AI-F7931E?style=for-the-badge&logo=scikitlearn&logoColor=white" alt="scikit-learn" />
    <img src="https://img.shields.io/badge/Uptime-7%2F24%20Keep--Alive-22C55E?style=for-the-badge&logo=statuspage&logoColor=white" alt="7/24 Uptime" />
  </p>

  <img src="assets/hero_banner.webp" alt="YEK ERP Hero Banner" width="100%" />
</div>

---

## Canlı Vitrin (Demo) & Hızlı İnceleme

- **Canlı Adres:** **[https://yek-stok-takip-9hi5.onrender.com](https://yek-stok-takip-9hi5.onrender.com)**
- **Tek Tıkla Şifresiz Vitrin Modu:** Giriş ekranındaki **🛡️ Yönetici Demosu ile Giriş Yap** veya **👤 Personel Demosu ile Giriş Yap** butonları şifreleri istemciye açmadan sunucu taraflı 2 saatlik HMAC-SHA256 imzalı demo tokenı ile oturum başlatır.
- **Saatlik Otomatik Temizleme:** Bulut vitrin ortamındaki test değişiklikleri her saat başı otomatik olarak 90 günlük zengin demo verisine sıfırlanır *(yerel kurulumlarda veritabanına dokunulmaz)*.
- **Bireysel & Kurumsal Üyelik Kaydı:** **📝 Kayıt Ol** sekmesinden **Bireysel / Şahıs (11 haneli resmi TCKN algoritması)** veya **Kurumsal — Limited / A.Ş. (10 haneli resmi GİB VKN algoritması)** seçimiyle şirket profili oluşturularak sisteme kayıt olunabilir.

---

## Neden YEK ERP? (Mimari Öne Çıkanlar)

### 1. Tek Çekirdek, Çift Platform (Masaüstü + Web & Mobil PWA)
- **Masaüstü Uygulaması (`CustomTkinter`):** Tam ekran (`F11` / Windows DPI uyumlu), koyu/açık tema, klavye kısayolları (`F1`, `F2`, `F5`, `Ctrl+F`), canlı kamera barkod/QR okuyucu (`OpenCV` + `pyzbar`), gömülü Matplotlib grafikleri, termal fiş yazıcı (58/80mm ESC/POS + kasa çekmecesi) ve tek tıkla Windows `.exe` paketleme (`build_exe.bat`).
- **Web & Mobil PWA (`FastAPI` + Vanilla JS + Service Worker):** Telefonlara ana ekran uygulaması olarak kurulabilen, telefon kamerasıyla `BarcodeDetector` barkod/QR okutan, masaüstüyle **birebir 16 modüllü** web arayüzü.

### 2. Gerçek Çoklu-Model Yerel Yapay Zeka (`analytics.py`)
Ücretli dış API gerektirmeden tamamen yerel olarak **scikit-learn + istatistik** ile çalışır ve Ana Paneldeki **🤖 AI Akıllı Öngörü Kartı** ile ilk bakışta aksiyon alınabilir tahminler sunar:

- **Çoklu-Model Zaman Serisi Tahmini:**
  - **Ridge Regresyon + Fourier Haftalık Mevsimsellik + Hareketli Gecikmeler** (`sklearn.linear_model.Ridge`)
  - **Sönümlü Holt Çift Üstel Düzeltme** (Level + Damped Trend)
  - **14 Günlük Walk-Forward Holdout Backtest:** Görünmeyen son 2 haftada MAE ve WAPE doğruluk skoru ölçülür; ters-MAE ağırlıklı **Adaptive Ensemble** en başarılı modeli otomatik seçer.
  - **Dayanıklı Medyan + IQR Uç Değer Kırpma ($Q_3 + 2.5 \cdot \text{IQR}$):** Tek günlük aşırı anomali/hata çıkışlarının gelecek ayın sipariş bütçesini saptırmasını önler.
  - **Envanter Bilimi:** 95% hizmet seviyesi istatistiksel Emniyet Stoğu ($SS = 1.65 \cdot \sigma_d \cdot \sqrt{L}$), Yeniden Sipariş Noktası ($ROP$) ve **ABC-XYZ** (Pareto ciro + oynaklık CV) sınıflandırması.
- **Anomali Tespiti (`IsolationForest` + Z-Score):** Ani stok çıkışı sıçramalarını, yüksek fire/zayi oranlarını ve belirlenen mesai saatleri dışındaki şüpheli stok/yönetim işlemlerini otomatik yakalar.
- **Doğal Türkçe Akıllı Arama (Local NLP):** `"kritik seviyedeki gıda ürünleri"`, `"son 30 günde en çok satılan 5 ürün"`, `"en kârlı ürünler"`, `"hareketsiz stoklar"` gibi doğal Türkçe cümleleri anlayarak filtreler.

#### Gerçek Veri ML Doğrulama Sonuçları (`tests/test_deep_16_modules_and_ai.py`)

| Senaryo (84 Günlük Gerçek Zaman Serisi) | 90g Basit Ort. | ML Tahmin | Trend | Seçilen Model | Backtest Doğruluk | ABC-XYZ |
| :--- | :---: | :---: | :---: | :--- | :---: | :---: |
| **Yükselen + Hafta Sonu Mevsimsel Ürün** | `3.61/gün` | **`6.15/gün`** | `↗ Artan` | `Ensemble (Ridge+Holt ML)` | **%93.9** | `AY` |
| **Talebi Düşen Ürün** | `3.32/gün` | **`0.38/gün`** | `↘ Azalan` | `Ridge ML (Backtest Kazanan)` | **%88.0** | `AY` |
| **Düzenli Stabil Ürün** *(gece 15x anomali enjeksiyonlu)* | `2.80/gün` | **`2.92/gün`** | `→ Stabil` | `Ridge ML (Backtest Kazanan)` | **%92.3** | `AX` |
| **Hareketsiz Ölü Stok** | `0/gün` | `0/gün` | `Durağan` | `Durağan (Satış Yok)` | — | `CZ` |

---

## 16 Kurumsal Modül

| # | Modül | Öne Çıkan Özellikler |
| :-: | :--- | :--- |
| **1** | **📊 Ana Panel (Dashboard)** | **🤖 AI Akıllı Öngörü Kartı**, 5 canlı KPI, Stok Sağlık Halkası, Kategori & Aylık Trend grafikleri, SKT uyarıları, tek merkezli Bildirim Çanı |
| **2** | **💳 Hızlı Satış POS** | Barkod/QR/kamera okutma, toptan fiyat kademesi, yüzdelik/sabit indirim, Nakit/Kart/Veresiye, kısmi iade & tam iptal, 58/80mm termal fiş |
| **3** | **👥 Müşteriler & Cari** | Veresiye borç takibi, tahsilat alma, cari ekstre geçmişi ve tek tıkla **PDF Hesap Ekstresi** |
| **4** | **⚡ Hızlı Barkod / QR** | Barkod okuyucu uyumlu seri giriş/çıkış, Code128 PNG, QR PNG ve yazdırmaya hazır **PDF Ürün Etiketi** |
| **5** | **📦 Ürün Yönetimi** | SKU, varyant, birim dönüşümü (Koli↔Adet), **TL/USD/EUR canlı kur**, fiyat değişim geçmişi grafiği, fotoğraf önizleme, **Excel/CSV Toplu İçe Aktarma**, AI Türkçe Akıllı Arama |
| **6** | **🏭 Depolar & Transfer** | Çoklu depo, raf konumu takibi, depolar arası transfer, parti/lot, seri no ve SKT takibi |
| **7** | **🔄 Hareketler & e-Belge** | Satın Alma, Satış, İade, Fire/Zayi, Sayım, Transfer ve Üretim kayıtları; **KDV dökümlü e-Fatura & e-İrsaliye (PDF + UBL-TR XML)** |
| **8** | **⚙️ Üretim Reçetesi (BOM)** | Ham madde reçete tanımlama; üretim girildiğinde ham maddeleri otomatik düşüp mamulü stoğa ekleme |
| **9** | **🏢 Tedarikçiler & Cari** | Tedarikçi rehberi, sipariş tesliminde otomatik borç yazımı, ödeme kayıtları ve cari ekstresi |
| **10** | **🛒 Sipariş Önerisi** | Hedef stok & kritik sınıra göre otomatik sipariş miktarı, KDV dahil bütçe hesabı ve tek tıkla PO oluşturma |
| **11** | **🛍️ Satın Alma Siparişleri (PO)** | `Bekliyor` / `Teslim Alındı` / `İptal` takibi; teslim alındığında otomatik depo stoğu artışı + tedarikçi borç kaydı |
| **12** | **🤖 Talep Tahmini (AI)** | Çoklu-model ML (Ridge + Holt + Backtest), ABC-XYZ, Emniyet Stoğu, ROP, **8+4 haftalık tahmin grafiği**, PDF/Excel dışa aktarım ve tek tıkla PO |
| **13** | **📋 Stok Sayım** | Depo bazlı gerçek sayım girişi, fark analizi ve tek tıkla Sayım Düzeltme hareketi |
| **14** | **🌐 Pazaryeri Eşitleme** | Trendyol & Hepsiburada uyumlu CSV/JSON akışı, sipariş/stok simülasyonu ve canlı API bağlantı testi |
| **15** | **📈 Gelişmiş Raporlar** | Hareketsiz **Ölü Stok** raporu (bağlı sermaye), ürün bazlı **Stok Devir Hızı** ve KDV dahil/hariç kârlılık analizi |
| **16** | **🛡️ Admin Paneli (Localhost)** | Rol tabanlı yetkilendirme, üye/şirket (`TCKN/VKN`) detayları, **AI Anomali Tespiti**, Denetim Kayıtları, Canlı Döviz Motoru (WebSocket + 6 kaynak), SQLite Yedekleme/Geri Yükleme, Termal Yazıcı & LAN Sync |

---

## Hosting Performansı, Güvenlik & Uptime Mimarisi

- **7/24 Sıfır Uyku Modu (Çift Katmanlı Keep-Alive):**
  - Harici **UptimeRobot** 5 dakikalık `HEAD/GET /api/health` monitörü + yedek **GitHub Actions** 10 dakikalık cron iş akışı (`.github/workflows/keepalive.yml`).
  - Giriş ekranındaki canlı sağlık göstergesi (`🟢 Sunucu Hazır (ms) • 🤖 ML Aktif • 16 Modül`) ve olası soğuk başlangıçta `502/503/504` otomatik yeniden deneme akışı.
- **Hız & Bant Genişliği Optimizasyonu:**
  - `GZipMiddleware` (**%73.6** statik sıkıştırma: `172 KB → 45.5 KB`), **48 KB WebP** Hero görseli (**%95.4** küçülme), Docker inşa sırasında Python bayt kodu ön-derleme (`compileall`) ve `OMP_NUM_THREADS=1` RAM/CPU optimizasyonu (`~590 ms` soğuk başlangıç).
  - PWA Service Worker (`sw.js`): HTML için **Network-First**, görseller için **Cache-First**, versiyonlu statik dosyalar için **Stale-While-Revalidate**.
- **Kurumsal Güvenlik:**
  - `PBKDF2-HMAC-SHA256` şifre özetleme, `HMAC-SHA256` imzalı tokenlar, SQLite `WAL` modu + kapanışta son 5 gün otomatik yedekleme.
  - **Localhost-Only Admin Koruması:** Canlı bulut ortamında (`RENDER` / `X-Forwarded-For`) tüm `/api/admin/*` uç noktaları `HTTP 403` ile kapatılır; kritik yönetim işlemleri yalnızca yerel sunucudan yapılabilir.
  - **Resmi Kimlik/Vergi Doğrulaması:** 11 haneli **TCKN** ve 10 haneli **GİB VKN** kontrol hanesi doğrulaması.

---

## Kurulum ve Çalıştırma

### 1. Web & Mobil PWA Sunucusunu Başlatma
```bash
pip install -r requirements-web.txt
python -m uvicorn web_app.server:app --host 0.0.0.0 --port 8000 --reload
```
Windows'ta doğrudan **`start_web.bat`** dosyasına çift tıklayabilirsiniz. Ardından tarayıcıda `http://localhost:8000` adresini açın.

### 2. Masaüstü Uygulamasını (`CustomTkinter`) Başlatma
```bash
pip install customtkinter pillow matplotlib openpyxl reportlab python-barcode qrcode numpy scikit-learn opencv-python pyzbar
python main.py
```

### 3. Docker ile Çalıştırma (Render Blueprint Uyumlu)
```bash
docker build -t yek-erp .
docker run -p 8000:8000 yek-erp
```

### 4. Windows Tek Tıkla `.EXE` Paketleme
```bash
pip install pyinstaller
python build_exe.py
```
*(veya doğrudan `build_exe.bat` dosyasını çalıştırın.)*

### 5. Otomatik Test Suite (16 Modül + ML + Güvenlik)
```bash
python -m unittest discover tests -v
```

---

## Proje Yapısı

```text
stok_takip_uygulamasi/
├── main.py                     # Masaüstü uygulama giriş noktası
├── ui.py                       # CustomTkinter 16 modüllü masaüstü arayüzü
├── ui_dialogs_pro.py           # İade/iptal, termal önizleme, TCKN/VKN kayıt & detay modalları
├── database.py                 # SQLite WAL veritabanı, otomatik şema göçü, RBAC & kayıt
├── models.py                   # Sabitler, PBKDF2, resmi TCKN & GİB VKN doğrulayıcıları
├── analytics.py                # Yerel AI: Ridge+Holt ML, 14g Backtest, IsolationForest, NLP
├── finance.py                  # Cari hesap, tahsilat, TL/USD/EUR kur, fiyat geçmişi
├── commerce.py                 # POS indirim/toptan, kısmi iade, PO, tedarikçi cari, bildirimler
├── fx_live.py                  # WebSocket + 6 kaynaklı gerçek zamanlı canlı döviz akışı
├── reports.py                  # PDF/Excel/CSV raporlar, Code128 barkod, QR & UBL-TR XML
├── thermal_printer.py          # 58/80mm ESC/POS termal fiş yazıcı & kasa çekmecesi
├── integrations.py             # Trendyol, Hepsiburada & e-Fatura entegratör köprüsü
├── lan_sync.py                 # Yerel ağ (LAN) çoklu cihaz eşitleme sunucusu
├── scanner.py                  # OpenCV + pyzbar canlı kamera barkod/QR okuyucu
├── desktop_extras.py           # Toplu Excel/CSV içe aktarma, ürün görselleri, 5 günlük yedek
├── demo_data.py                # 90 günlük gerçekçi sunum & vitrin demo veri üreteci
├── branding.py                 # Programatik YEK logo (.png/.ico) ve pencere simgesi üretimi
├── web_app/
│   ├── server.py               # FastAPI 16 modüllü REST API, GZip, Cache & Vitrin Demo
│   └── static/                 # index.html, style.css, app.js, pages_pro.js, sw.js (PWA)
├── tests/
│   ├── test_stokpro.py                 # Çekirdek DB, POS, yazıcı, LAN, FX, kayıt/TCKN/VKN testleri
│   └── test_deep_16_modules_and_ai.py  # 16 modül uçtan uca + gerçek ML backtest + HTTP hız testi
├── .github/workflows/keepalive.yml     # 10 dakikalık yedek Render uyanık tutma iş akışı
├── Dockerfile & render.yaml            # Ücretsiz Render Docker dağıtım yapılandırması
└── start_web.bat & build_exe.bat       # Windows hızlı başlatma ve .EXE paketleme betikleri
```

---

<div align="center">
  <strong>Geliştirici: Yusuf Efe Karagöz</strong><br/>
  <sub>YEK ERP v4.6 • Python • FastAPI • CustomTkinter • SQLite WAL • scikit-learn</sub>
</div>
