@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ======================================================
echo   Yusuf Efe Karagoz'un Stok Takip Programi (YEK) - .EXE Paketleyici
echo ======================================================
python -m pip show pyinstaller >nul 2>&1
if errorlevel 1 (
    echo PyInstaller bulunamadi, kuruluyor...
    python -m pip install pyinstaller
)
python build_exe.py %*
echo.
pause
