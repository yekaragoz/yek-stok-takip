@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================
echo   YEK ERP ^| Akilli Stok, POS ve Cari Yonetim Sistemi
echo   Gelistirici: Yusuf Efe Karagoz
echo   Tarayici / Telefon adresi: http://localhost:8000
echo ============================================================
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":8000 " ^| findstr "LISTENING"') do taskkill /F /PID %%a >nul 2>&1
python -m uvicorn web_app.server:app --host 0.0.0.0 --port 8000 --reload
pause
