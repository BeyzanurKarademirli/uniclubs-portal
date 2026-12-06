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

if exist .env goto env_ok
copy ..\.env.example .env >nul
REM .env.example'daki SECRET_KEY yer tutucudur: her kurulum kendi rastgele anahtarini alir
for /f %%i in ('.venv\Scripts\python -c "import secrets;print(secrets.token_urlsafe(48))"') do set NEWKEY=%%i
.venv\Scripts\python -c "import re,sys;p='.env';t=open(p,encoding='utf-8').read();t=re.sub(r'(?m)^SECRET_KEY=.*$','SECRET_KEY='+sys.argv[1],t);open(p,'w',encoding='utf-8').write(t)" %NEWKEY%
if errorlevel 1 (echo [HATA] .env SECRET_KEY yazilamadi & pause & exit /b 1)
:env_ok

echo [3/5] Veritabani migration...
.venv\Scripts\alembic upgrade head || (echo [HATA] alembic basarisiz & pause & exit /b 1)

echo [4/5] Demo verisi (yalnizca bos veritabanina yuklenir)...
REM seed bos olmayan DB'de SystemExit(mesaj) ile cikar (kod 1); gercek hatalar da kod 1 verir,
REM bu yuzden hata mesaji gizlenmez: kullanici ne oldugunu gorur.
.venv\Scripts\python -m cli.seed
if errorlevel 1 echo     Seed calismadi (yukaridaki mesaja bakin; veritabani doluysa bu normaldir).

echo [5/5] Sunucu basliyor: http://localhost:8000/docs
echo     Giris: admin@demo.edu / Demo1234!   (durdurmak icin Ctrl+C)
REM tarayici sunucu hazir olduktan sonra acilir (uvicorn ayaga kalkmadan acilirsa ERR_CONNECTION_REFUSED)
start "" cmd /c "timeout /t 5 /nobreak >nul & start http://localhost:8000/docs"
.venv\Scripts\uvicorn app.main:app --port 8000
pause
