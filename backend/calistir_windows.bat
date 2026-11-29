@echo off
chcp 65001 >nul
REM UniClubs backend - Windows kurulum ve calistirma
REM Bu dosyayi uniclubs\backend klasorune koyup cift tikla.
cd /d "%~dp0"

py -3.12 --version >nul 2>&1 && (set PY=py -3.12) || (py -3.11 --version >nul 2>&1 && (set PY=py -3.11) || (set PY=python))
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)"
if errorlevel 1 (
  echo [HATA] Python 3.11 veya ustu gerekli. python.org'dan 3.12 kur.
  pause & exit /b 1
)

if exist .venv\Scripts\python.exe goto venv_ok
if exist .venv rmdir /s /q .venv
echo [1/5] Sanal ortam olusturuluyor...
%PY% -m venv .venv || (echo [HATA] venv olusturulamadi & pause & exit /b 1)
:venv_ok

echo [2/5] Paketler kuruluyor...
.venv\Scripts\python -m pip install -q -r requirements.txt || (echo [HATA] pip install basarisiz & pause & exit /b 1)

if not exist .env copy ..\.env.example .env >nul

echo [3/5] Veritabani migration...
.venv\Scripts\alembic upgrade head || (echo [HATA] alembic basarisiz & pause & exit /b 1)

echo [4/5] Demo verisi (DB doluysa atlanir)...
.venv\Scripts\python -m cli.seed 2>nul || echo     Seed atlandi (veritabani zaten dolu).

echo [5/5] Sunucu basliyor: http://localhost:8000/docs
echo     Giris: admin@demo.edu / Demo1234!   (durdurmak icin Ctrl+C)
start "" http://localhost:8000/docs
.venv\Scripts\uvicorn app.main:app --port 8000
pause
