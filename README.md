# UniClubs Portal

Üniversite kulüp ve etkinlik yönetim sistemi. Fırat Üniversitesi Teknoloji Fakültesi, YMH220.

| Katman | Teknoloji |
|---|---|
| Backend | Python 3.11+, FastAPI, SQLAlchemy 2, Alembic |
| Ön yüz | React, TypeScript, Vite, PWA |
| Veritabanı | SQLite (WAL), PostgreSQL'e geçiş yolu açık |

## Klasör yapısı

```
backend/    FastAPI uygulaması (app/core, app/modules/<modül>, migrations, cli, tests)
frontend/   React + TypeScript PWA (src/pages, components, api, hooks, routes)
.github/    CI (GitHub Actions) ve PR şablonu
```

## Kurulum

```bash
git clone https://github.com/BeyzanurKarademirli/uniclubs-portal.git
cd uniclubs-portal
cp .env.example backend/.env
```

**Backend** (http://localhost:8000, Swagger: `/docs`):

```bash
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

Üretimde (`ENV=production`) uygulama ters vekil arkasında çalıştırılır:
`uvicorn app.main:app --proxy-headers --forwarded-allow-ips=<vekil-ip>`. Bu bayraklar olmadan tüm istemciler
vekilin IP'sini paylaşır; IP bazlı hız sınırı ve giriş kilidi herkesi birlikte etkiler. Hız sınırlayıcı süreç içidir
(çok işçili kurulumda işçi başına sayılır).

`SECRET_KEY` üretimde (`ENV=production`) zorunludur ve en az 32 karakterlik güçlü bir değer olmalıdır; boş,
varsayılan ya da zayıfsa uygulama BAŞLAMAZ. Geliştirmede (`ENV` verilmeden ya da `development`) varsayılan anahtar
kullanılmaz: makineye özgü rastgele bir anahtar `backend/.dev_secret_key` dosyasına yazılır (git'te yok; oturumlar
yeniden başlatmada korunur, çok işçili/kalıcı kurulum için `.env`'e kendi anahtarınızı yazın). Üretim ayrıca
`EMAIL_BACKEND=smtp` (+ `SMTP_HOST`, yerel olmayan `SMTP_FROM`, `SMTP_SECURITY=starttls|ssl`), `BCRYPT_ROUNDS>=10` ve
açık hız sınırı ister. SMTP bağlantısında sertifika ve sunucu adı doğrulanır. İstek gövdesi `MAX_REQUEST_BODY_BYTES`
(1 MB; görsel yükleme için `MAX_UPLOAD_BODY_BYTES`, 6 MB) üstündeyse uygulamaya girmeden `413 payload_too_large` döner.
Sistem yöneticisi hesabı kapatılamaz/silinemez; etkin yönetici kalmadıysa açılışta uyarı yazılır
(`python -m cli.create_admin` ile eklenir).

**E-posta doğrulaması** (`EMAIL_VERIFICATION_REQUIRED`): geliştirme/demo varsayılanı `false` (kayıt hemen açılır,
kayıtlı adres `409` döner). **Üretimde `true` önerilir** (false ise açılışta uyarı yazılır): kayıt her durumda aynı
`202` yanıtını verir, yeni hesaba tek kullanımlık doğrulama bağlantısı, adres zaten kayıtlıysa sahibine bilgilendirme
gider; doğrulanmamış hesap giriş yapamaz; profilde e-posta değişimi yeni adres onaylanınca uygulanır
(ADR-016). **E-postalar** veritabanındaki giden kutusuna (`email_outbox`) iş verisiyle aynı işlemde yazılır ve uygulama
içindeki gönderici tarafından yollanır; sunucu yeniden başlasa da kaybolmaz, hata olursa üstel aralıklarla yeniden
denenir (`EMAIL_SEND_ATTEMPTS`). Çok işçide her posta tek kez gönderilir (sahiplik posta başına yenilenir; sınır:
SMTP kabul ettikten sonra çöken gönderici aynı postayı bir kez daha gönderebilir, ileti aynı `Message-ID`'yi taşır).
Kayıt (doğrulama açıkken), doğrulama yeniden gönder ve parola sıfırlama istekleri de bu kuyruğa **iş** olarak yazılır;
hesap araması ve postalar göndericide yapılır (yanıt süresi hesabın varlığını göstermez). Uygulama içi gönderici
kapalıysa (`EMAIL_OUTBOX_POLL_SECONDS=0`) bu işler de `python -m cli.send_emails` (cron) ile işlenir.
Doğrulanmamış kayıtların temizliği yalnız doğrulama açıkken çalışır ve iş verisi olan hesaba dokunmaz; ayar
kapalıyken giriş yapan hesap doğrulanmış sayılır. **Çıkış** yalnız o cihazı kapatır (CSRF'siz çıkış isteği açık
oturumu kapatamaz, 403); profildeki "Sign out of all devices" tüm cihazları kapatır.

**Migration geri alma:** bir `alembic downgrade` komutunun tüm adımları tek işlemde koşar (SQLite dahil) ve veri
kaybı denetimleri ilk DDL'den önce yapılır; reddedilen geri alma veritabanına dokunmaz. 0009/0010'u geri almadan
önce `python -m cli.send_emails` ile bekleyen posta ve işleri gönderin, doğrulama bekleyen hesapların doğrulanmasını
ya da bağlantılarının dolmasını bekleyin.

PostgreSQL'de her işçi en fazla 10 API isteğini aynı anda işler (`API_DB_CONCURRENCY`). Aktif ve
bekleyen isteklerin toplamı 128'e (`API_DB_QUEUE`) ulaştığında veya kuyrukta 5 saniye
(`API_DB_WAIT_SECONDS`) dolduğunda API `503` ve `Retry-After` döner. Sağlık uçları, statik dosyalar,
CORS ön kontrolü, sohbet (dış sağlayıcıyı beklerken slot tutmaz) ve dosya yüklemeleri (gövde okunmadan
slot alınmasın diye) kuyruğun dışındadır; onları havuz sınırlar. Havuz `DB_POOL_SIZE` + `DB_MAX_OVERFLOW`
(5 + 10), kopuk bağlantı denetimi (`pool_pre_ping`) ve `DB_POOL_RECYCLE_SECONDS` (1800) ile yenileme açıktır.
Uygulama açılışta `API_DB_CONCURRENCY + DB_MAINTENANCE_RESERVE <= DB_POOL_SIZE + DB_MAX_OVERFLOW`
koşulunu denetler. Dağıtımda bağlantı bütçesi:
**işçi sayısı × (DB_POOL_SIZE + DB_MAX_OVERFLOW) + migration/bakım bağlantıları <= PostgreSQL `max_connections`**.

Veritabanı ve demo verisi (backend klasöründe, ilk kurulumda bir kez):

```bash
alembic upgrade head
python -m cli.seed               # parola Demo1234!: admin@demo.edu, yonetici@demo.edu, ogrenci1..5@demo.edu
python -m cli.create_admin e-posta@firat.edu.tr "Parola123!"   # gerçek admin hesabı
```

Windows'ta kısa yol: `backend\calistir_windows.bat` dosyasına çift tıklayın (kurulum + migration + seed + sunucu).

Windows'ta sık görülen sorunlar:

- **Tarayıcıda `ERR_CONNECTION_REFUSED` ("localhost bağlanmayı reddetti"):** o portta çalışan sunucu yok. Backend, `calistir_windows.bat` penceresi açık kaldığı sürece; ön yüz, `npm run dev` çalıştırılan terminal (`frontend` klasöründe) açık kaldığı sürece çalışır. Pencerelerden biri kapandıysa yeniden başlatın; pencerede `[HATA]` satırı varsa son satırlarına bakın.
- **Adres:** Vite yalnızca `localhost` üzerinde dinler. `http://localhost:5173` yazın; `127.0.0.1:5173` yanıt vermeyebilir.
- **Sayfa açılıyor ama demo hesapla giriş olmuyor:** `backend\.env` içindeki `DATABASE_URL` eski veya dolu bir veritabanını gösteriyordur; seed dolu veritabanına yüklenmez. Eski satırı silmeden yorum yapıp `DATABASE_URL=sqlite:///./uniclubs.db` ekleyin, ardından `alembic upgrade head` ve `python -m cli.seed` çalıştırın.
Swagger'da **Authorize** → kullanıcı adı = e-posta. Backend ayrıntıları ve bilinen sınırlar: `backend/NOTES.md`.
Zamana bağlı işler (etkinlik durumu, süresi dolan yoklamanın sertifikaları) uygulama içinde dakikada bir,
etkinlik hatırlatmaları saatte bir, saklama temizliği (bildirim 90 gün, mesaj ve audit log 1 yıl) günde bir çalışır;
ayrı bir zamanlayıcı gerekmez. `MAINTENANCE_INTERVAL_SECONDS=0` ile kapatılırsa `cli.maintenance`,
`cli.send_reminders` (saatlik) ve `cli.prune_notifications --all` (günlük) cron ile çalıştırılmalıdır.
E-posta göndericisi `EMAIL_OUTBOX_POLL_SECONDS=0` ile kapatılırsa `cli.send_emails` dakikada bir cron ile çalıştırılır. Mimari kararlar: `docs/adr/`.

**Ön yüz** (http://localhost:5173):

```bash
cd frontend
npm install
npm run dev
```

**Demo verisi** (boş veritabanına, `backend/` içinde):

```bash
alembic upgrade head
python -m cli.seed
```

Demo hesapların parolası `Demo1234!`: `ogrenci1@demo.edu` … `ogrenci5@demo.edu`, `yonetici@demo.edu` (kulüp yöneticisi), `admin@demo.edu`.

**API tipleri:** Ön yüzdeki API istemcisinin tipleri `backend/openapi.json`'dan üretilir. Backend'de bir uç değişince:

```bash
cd backend && python -c "import json;from app.main import app;json.dump(app.openapi(),open('openapi.json','w'),ensure_ascii=False,indent=1)"
cd ../frontend && npm run gen:api
```

## Çalışma kuralları

- `main` korumalıdır. Doğrudan push yapılmaz, her değişiklik PR ile gelir.
- Her iş için ayrı dal açılır: `feature/<kısa-ad>` veya `fix/<kısa-ad>`.
- PR açıklamasına ilgili FR/NFR numarası yazılır.
- PR, CI kontrolleri (backend, backend-postgres, frontend, security) yeşil olunca birleştirilir. Onay zorunlu değildir; PR'ı açan kişi kendisi birleştirebilir.
- Her PR doğrudan `main`'e açılır, başka bir PR'ın dalına açılmaz.
- PR açınca ekibe haber verilir; isteyen göz atıp yorum bırakabilir.

```bash
git checkout main && git pull
git checkout -b feature/club-list-page
# ... çalış ...
git add . && git commit -m "Kulüp listesi sayfası eklendi"
git push -u origin feature/club-list-page
# GitHub'da PR aç, CI yeşil olunca Merge
```

## Testler

```bash
cd backend  && ruff check . && black --check . && mypy app && pytest
cd backend  && python -m cli.export_openapi --check   # openapi.json güncel mi
# eşzamanlılık testlerini PostgreSQL'de koşmak için (CI bunu kendisi yapar):
# TEST_POSTGRES_URL=postgresql+psycopg://kullanici:parola@localhost:5432/uc_test pytest -m concurrency
cd frontend && npm run lint && npm run typecheck && npm test && npm audit
```

### Yük testi (doküman §25: 100 eşzamanlı kullanıcı, p95 < 3 sn, hata < %1)

`backend/tools/load_test.py` çalışan bir backend'e 100 eşzamanlı kayıt, QR yoklama ve herkese açık
liste isteği gönderir; p95 süresini, hata oranını ve kayıt/bekleme/yoklama sayılarını denetler.
Verisini sunucuyla aynı veritabanına doğrudan yazar, bu yüzden `ENV=production` ile çalışmaz.

```bash
cd backend   # aynı DATABASE_URL ile, tek worker
uvicorn app.main:app --port 8000 &
python -m tools.load_test --base-url http://127.0.0.1:8000 --out yuk-testi.json   # hedef tutmazsa çıkış 1
```

Ölçüm (4 Aralık 2026, PostgreSQL 16, tek Uvicorn worker, 4 çekirdekli bulut makinesi, ağ gecikmesi
yok): kayıt p95 1,0 sn (40 kayıt + 60 bekleme), yoklama 0,6 sn, `/stats/home` 0,2 sn, `/clubs` 0,4 sn,
`/events` 0,5 sn; tüm senaryolarda hata %0. Aynı ölçüm SQLite ile denendiğinde (tek deneme) bağlantı havuzu
30 sn'de tükendi ve kayıtların %80'i 500 döndü: yük testi ve demo PostgreSQL ile yapılmalıdır.
