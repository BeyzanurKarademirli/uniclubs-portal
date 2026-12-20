# UniClubs Portal: Claude için çalışma notları

Bu dosya, depoda çalışan her Claude oturumunun (Beyza, Meryem ve Dilara'nınkiler) aynı kuralları ve güncel durumu bilmesi için var. Kaynak doküman: **UniClubs Portal Proje Dokümantasyonu v1.2** (PDF, depoda değil). Bölüm (§) ve modül (M01-M28) numaraları o dokümana aittir.

## Ekip ve sorumluluklar (doküman §17)
| Kişi | GitHub | Alan |
|---|---|---|
| Beyza | BeyzanurKarademirli (depo sahibi, admin) | Ön yüzün tamamı (`frontend/`) |
| Meryem | Meryemtekeli | Backend çekirdeği. İşinin çoğu bitti. |
| Dilara | dildasoftware | Kalan backend: mesajlaşma M13, sohbet M15, takvim/.ics M18, galeri M19, analitik M21, rozetler M22, hız sınırı M25, dışa aktarma M23; entegrasyon, doküman, sunum |

Başkasının alanındaki koda dokunmadan önce kullanıcıya sor. Gerekirse küçük ve testli bir PR aç, ilgili kişiyi PR açıklamasında belirt (örnek: #17).

## İlgili mimari karar kayıtları

- M13 temel mesaj gizliliği ve M13.2 moderasyon dilimi **Accepted** (5 Aralık 2026; şikâyet, admin incelemesi, gizleme; ekran #65). [ADR-013](docs/adr/ADR-013-mesaj-gizliligi-ve-moderasyon.md)
- Herkese açık AI asistanı güvenliği **Accepted** (5 Aralık 2026; demo kapsamı, anahtar yalnız yerel `backend/.env`). [ADR-014](docs/adr/ADR-014-herkese-acik-yapay-zeka-guvenligi.md)
- Bildirim saklama politikası **Accepted** (4 Aralık 2026, #46 ile uygulandı). [ADR-015](docs/adr/ADR-015-bildirim-saklama-politikasi.md)
- E-posta doğrulaması (`EMAIL_VERIFICATION_REQUIRED`) ve kalıcı e-posta giden kutusu **Accepted** (5 Aralık 2026). [ADR-016](docs/adr/ADR-016-eposta-dogrulama-ve-kalici-giden-kutusu.md)

## Git ve PR kuralları
- `main` korumalı: doğrudan push yok, PR zorunlu, CI (backend, backend-postgres, frontend, security) yeşil olmalı. **Onay zorunlu değil**; PR'ı açan kişi CI yeşil olunca kendisi merge eder.
- Her iş ayrı dal: `feature/<kısa-ad>`, `fix/<kısa-ad>`, `docs/<kısa-ad>`. Her PR doğrudan `main`'e açılır.
- PR açıklaması `.github/pull_request_template.md` başlıklarını izler ve ilgili M/FR/NFR numaralarını içerir.
- **Paralel PR açarken:** açmadan önce yerelde iki sırada da (`A → B`, `B → A`) birleştirip dene. Çakışma varsa birini diğerinin dalına merge edip çözümü orada yap ve kullanıcıya merge sırasını söyle.
  - Çakışma noktaları genelde `frontend/src/routes/AppRoutes.tsx` (komşu satırlar) ve `frontend/src/i18n/en.json`.
  - Bunları azaltmak için her sayfanın stili kendi `.css` dosyasında olur (`theme.css`'e ekleme yapma). Yeni çeviri blokları `en.json`'da farklı yerlere eklenir.
- Commit/PR metinleri Türkçe.

## Çalıştırma
```bash
# Backend (backend/)
python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt
alembic upgrade head && python -m cli.seed      # demo: parola Demo1234!
uvicorn app.main:app --reload                   # :8000, Swagger /docs
# Demo hesaplar: admin@demo.edu, yonetici@demo.edu (Yazılım Kulübü), yonetici2@demo.edu, ogrenci1..5@demo.edu

# Ön yüz (frontend/)
npm ci && npm run dev                           # :5173, /api ve /media backend'e proxy
npm run lint && npm run typecheck && npm test && npm run build
```
Backend kontrolleri: `ruff check . && black --check . && mypy app && pytest`.

## Backend ↔ ön yüz sözleşmesi
- Backend'de bir uç değişince:
  1. `cd backend && python -m cli.export_openapi` (CI `--check` ile denetler)
  2. `cd frontend && npm run gen:api` (`src/api/schema.d.ts`)
  3. Ön yüzü etkiliyorsa PR'da belirt. #7'de dolu etkinliğe kaydın 409 yerine 202 + sıra döndürmesi ön yüzü bozmuştu; #8'de düzeltildi.
- Hata gövdesi `{code, message, details}`. Ön yüz `code`'u `i18n/en.json > apiErrors` altında çeviriye çevirir (`hooks/useApiError.ts`).
- Liste uçları `{items, total, page, size}` döndürür.
- **Zaman damgaları** (`created_at`, `rated_at`, `published_at`...) backend'den **saat dilimi olmadan UTC** gelir (`backend/app/core/clock.py`). Ön yüzde her zaman `utils/format.ts > parseUtc / formatDateTime / formatDate` kullan; gösterim `Europe/Istanbul`. `event_date` / `event_time` zaten Türkiye yerel saatidir.
- Çerez oturumu + CSRF: `api/client.ts` yazma isteklerine `X-CSRF-Token` ekler.
- Şemasız uçlar (`/stats/home`, `/admin/stats`, `/admin/pending`): tipleri ön yüzde elle tanımlı.

## Ön yüz kalıpları
- İstemci: `api/client.ts` (`openapi-fetch` + `unwrap()` → `ApiError`).
- Oturum: `auth/AuthContext.tsx` (`user`, `login`, `register`, `logout`, `refresh`, `clear`). Rotalar: `routes/AppRoutes.tsx` + `ProtectedRoute` (rol kontrolü, girişe dönüşte `?t=` gibi sorgu parametreleri korunur).
- Paneller: alt menü `components/SubNav`, ortak liste/form stilleri `styles/admin.css`; kulüp paneli sayfaları `pages/clubAdmin/ClubAdminShell` (kulübü yükler, `useAction` ile mesaj/meşgul durumu). Görsel yükleme `api/client.ts > uploadImage`; `ApiError.details` (ör. `event_conflict` çakışan etkinlikler).
- **Tema (bordo + buzlu cam, Beyza'nın tasarım ilhamı):** koyu zemin, sayfa metni beyaz. **Düz beyaz yüzey yok:** beyaz olan her yer buzlu beyaz (`--frost-white` %74 + `--frost-blur`; üst menüdeki "Sign up" düğmesi, kullanıcı adı rozeti, tarih rozeti, etiketler, rozet kartları, kutu içi giriş alanları %80, sohbet penceresi). Yalnız logoların arka dairesi (`.auth-card__logo`, `.club-card__logo`) ve tarayıcının açılır liste seçenekleri düz beyaz. Renkler yalnızca `styles/theme.css > :root` değişkenlerinden. `--color-primary` artık **altın vurgu** (aktif sekme, sayılar, odak), bordo yüzeyler `--brand*`, cam kart `--color-bg` + `--glass-blur`, giriş alanları `--color-input`. **Kutular açık:** `.card`, `.panel`, `.empty-state`, `.auth-card`, `.action-card`, `.notif`, `.kpi`, `.slide__link`, `.admin-item` buzlu beyaz cam (%64 opak sıcak beyaz, `blur(26px)`, üstte ışık yansıması, parlak kenar; kutu içi bağlantı `#6e001c`, soluk metin `#4a2d34`, en koyu zeminde ikisi de ~5:1 ölçüldü, daha saydam yapma); içlerinde renk değişkenleri koyu metne göre yeniden tanımlı (`theme.css` sonundaki "Açık kutular" bölümü). Yeni kutu tipi eklersen o listeye ekle; sayfa zemininde (kutu dışında) metin beyaz kalır. Yeni sayfada sabit renk (`#fff`, `#800020`) yazma; kart/panel için mevcut `.card`, `.panel`, `.admin-item` sınıflarını kullan. Arka plan `components/PageBackground` (sabit katman, yükseklik `100lvh` ki telefonda kaydırırken zıplamasın): giriş/kayıtta gündüzden geceye kampüs kapısı videosu (ileri-geri döngü, sessiz), yatay ekranda `kampus.{webm,mp4}`, dikey ekranda (`max-aspect-ratio: 4/5`) `kampus-telefon.{webm,mp4}`; diğer sayfalarda Beyza'nın verdiği gün batımında havadan kampüs fotoğrafı (`kampus-gunbatimi.jpg` 1920 px, dikeyde `kampus-gunbatimi-telefon.jpg` 798 px; kaynak 768 px olduğu için EDSR x3 ile büyütüldü, izleri yumuşatmak için `blur(1px)`) + üstünde koyu bordo cam örtüsü (`.page-bg--photo::after`, gökyüzü tarafı daha koyu ki beyaz başlık okunsun). Önceki havadan fotoğraf, renkli "duvar kâğıdı" ve açık zemin denendi, kaldırıldı. 4 rolde 35 sayfa x 2 genişlikte (üst menü dahil) metin kontrastı ölçüldü, AA altında metin yok; kutu içi kırmızı `--color-danger` bu yüzden `#74101a`. "Hareketi azalt" ve veri tasarrufunda video yerine kapak fotoğrafı. Video değişirse iki biçimi de üret, `sw.js` videoları önbelleğe almaz. Üst menü 8 bağlantıda `site-header--long`, girişte `site-header--auth` olur; yeni menü bağlantısı eklerken 1024-1920 px'te tek satır kaldığını ölç. Yazı tipi `@fontsource/inter` (gömülü, PWA'da da çalışır). Üst menü ve alt bilgi aynı opak koyu bordo `--chrome-bg` (ikisini ayrı renklendirme). Üst menüde marka: Beyza'nın afişinin üst satırı, mühür | UniClubs kırpılmadan (afişte "u"nun sapındaki üçgen "b"ye taşındı) (`public/brand/uniclubs-logo-{56,112,168}.webp`, koyu zemini saydam), kendi şekliyle maskeli parlama animasyonu (`.brand__wordmark::after`, "hareketi azalt"ta kapalı). Alt bilgi afişin alt satırı: "FIRAT ÜNİVERSİTESİ / ÖĞRENCİ TOPLULUKLARI PLATFORMU" gerçek metin (`app.footerUniversity/footerPlatform`, büyük harfle yazılı çünkü CSS `uppercase` Türkçe İ'yi bozar) + `birlikte-daha-fazlasi-*.webp` imzası. Giriş/kayıt kartında `firat-logo-320.png`; küçük ikonlarda (`public/icons`) yalnızca ortadaki amblem. Üst menü giriş yapmış kullanıcıda 1024-1179 px'te, uzun menüde (yönetici/admin) 1024-1359 px'te açılır menüye geçer.
- Ortak bileşenler: `EmptyState`, `StatusBadge`, `EventStatusBadge`, `ClubCard`, `EventCard`, `CertificateCard`, `AnnouncementCard`, `Stars` / `StarInput`, `Pager`, `NotificationBell`.
- Metinler İngilizce, `react-i18next` ile çeviriye hazır (`i18n/en.json`); `<html lang="en">`.
- Dış bağlantılar yalnızca `utils/format.ts > safeUrl` ile (http/https). Bildirim bağlantıları yalnızca uygulama içi göreli adresler.
- Erişilebilirlik ve mobil: 320-375 px önce, 44 px dokunma alanı, yatay kaydırma yok, form etiketleri ve `role="alert"` / `status`.
- Testler (Vitest + Testing Library): sahte backend `test/mockApi.ts` (`mockApi(({method, path, query, body}) => ...)`). Her sayfa için `src/*.test.tsx`. `src/styles/theme.test.ts` bozuk CSS'i yakalar.
- Her PR'dan önce gerçek backend + `cli.seed` ile tarayıcıda (Playwright, 360 px ve 1280 px) dene; testlerin yakalamadığı hatalar böyle bulundu (UTC kayması, CSS çakışması, yönlendirme yarışı).

## Durum (son güncelleme: 5 Aralık 2026, #65 sonrası main)
**Bitti (main'de):**
- giriş, kayıt, profil ve hesap silme, parola sıfırlama (`/forgot-password`, `/reset-password`)
- ana sayfa ve duyurular
- kulüp listesi ve detayı (katıl/ayrıl, çekirdek ekip başvurusu)
- etkinlik listesi, arşiv ve detayı (kayıt, iptal, bekleme listesi)
- puanlama
- QR kayıt ve QR yoklama (öğrenci); kulüp yöneticisi yoklama ekranı (dönen QR, canlı sayaç)
- öğrenci paneli, sertifikalar ve doğrulama
- bildirimler
- proje ekipleri
- sistem paneli: genel bakış, etkinlik onayları, kulüp yönetimi (#18), `managed_club_id` (#17)
- sistem paneli: öğrenciler (arama, ekleme, düzenleme, silme) ve denetim kaydı (işlem, hedef, kişi, Türkiye günü tarih filtresi; `utils/format.ts > istanbulDayToUtc`)
- kulüp paneli: özet (sayılar, üye/çekirdek ekip alımı, kulüp bilgisi), üyeler ve çekirdek ekip başvuruları, etkinlikler (çakışma uyarısı + "yine de kaydet", görsel, yoklama bağlantısı), duyurular (taslak/yayın, görsel), toplantı özetleri
- sohbet asistanı (M15): `components/ChatWidget` sağ altta, her sayfada. Ziyaretçi önce `POST /chat/csrf` (jeton bellekte, süresi bitince/403'te bir kez yenilenir), oturumlu kullanıcı oturum CSRF'i. 503 = "şu anda kullanılamıyor" (GROQ_API_KEY yoksa). Konuşma kaydedilmez; "kişisel bilgi yazmayın" uyarısı
- profilde rozetler (`components/BadgeList`, M22; simge koddan eşlenir), etkinlik detayında `.ics` indirme (M18, yalnız onaylı ve geçmemiş), KVKK aydınlatma metni `/privacy` (Türkçe, `docs/kvkk-veri-envanteri.md` §3) + kayıt ekranında ve alt bilgide bağlantı
- mesajlar (M13.1): öğrenci `/messages` (kulübe yaz, konuşmalarım, `?t=` konuşma, `?club=` kulüp seçili; kulüp detayında "Message the club"), kulüp gelen kutusu `/club-admin/messages` (okunmamış sayısı, açınca okundu, yanıt). Yalnız kulüp yanıtlar. Karşı tarafın mesajında "Report" (M13.2 şikâyet); gizli mesajda "This message was hidden." Ortak parçalar `pages/messages/MessageParts.tsx`
- kulüp analitiği ve dışa aktarma (`/club-admin/analytics`, M21/M23): tarih aralığı, sayılar, aylık kayıt/katılım grafiği (+ tablo), puan dağılımı, bekleme listesi, CSV/Excel indirme bağlantıları. Grafik renkleri doğrulandı: kayıt `#b0284f`, katılım `#b8810b`
- denetim düzeltmeleri (`fix/denetim`): oturum düşünce (401) girişe yönlendirme (`api/client.ts > SESSION_EXPIRED_EVENT`), kayıt QR'ı indirme ve doluluk/"Full" rozeti, görüntüleyenin durumu etkinlik yanıtından, puan formu mevcut puanla açılır, panelde bekleme sıraları, ana sayfada dört sıralama, yoklama listesinde arama + sayfalama, kulüp logosu yükleme, kulüp detayında üye sayısı ve toplantı özetleri, sistem panelinde kulüp düzenleme/pasifleştirme/yönetici devri/kayıtlı hesapla kulüp ekleme, öğrenci listesinde rol rozeti

- mesaj şikâyetleri (M13.2): sistem paneli `/system-admin/reports` (Open / Hidden / Dismissed sekmeleri). Listede içerik yok; "Open message" düğmesi `POST .../review` çağırır (sayfa açılışında çağrılmaz, audit'e yazılır), "Hide message" (onaylı) / "Dismiss report" `POST .../resolve`. Denetim kaydında şikâyet işlemleri filtrelenebilir

**Demo provası (5 Aralık 2026, `b54df82`):** UC-01–05 + mesajlar temiz seed ile 360 ve 1280 px'te uçtan uca geçti; kayıt ve bulgular [docs/teslim-ve-demo.md](docs/teslim-ve-demo.md) "Prova kaydı".

**Sıradaki ön yüz işleri:** backend'in tüm uçlarının ekranı var (sohbet #60, şikâyetler #65). Proje sonunda Beyza ile: Türkçe arayüz, hız/erişilebilirlik turu, gerçek telefonda deneme.

**Backend'de karar bekleyen yok:** ADR-013 (M13.2) ve ADR-014 (M15 canlı Groq) 5 Aralık 2026'da Accepted.

**Backend altyapısı (Dilara):** ortak hız sınırı M25 (#31), OpenAPI güvenlik metadatası (#41), PostgreSQL'de API istek eşzamanlılık sınırı (#42: aynı anda 10 istek, kuyruk 128, 5 sn sonra 503 + `Retry-After`; SQLite etkilenmez). Hız sınırı sayaçları süreç içidir: dağıtımda tek worker ve vekil arkasında `--proxy-headers` kullanın. Bakım döngüsü saatte bir hatırlatma ve günde bir saklama temizliği (bildirim 90 gün, mesaj/audit 1 yıl) çalıştırır (`app/periodic.py`, #46). KVKK envanteri: [docs/kvkk-veri-envanteri.md](docs/kvkk-veri-envanteri.md).

**PWA:** manifest + ikonlar (`public/icons`, maskable dahil), `public/sw.js` (yalnızca üretimde, `src/pwa.ts`), `offline.html`. `/api` ve `/media` önbelleğe alınmaz; statik dosya stratejisi değişirse `sw.js` içindeki `CACHE` adını artır. Denemek için: `npm run build && npx vite preview` (backend'e proxy var).

**Backend sözleşmesi (fix/denetim ile geldi):**
- Herkese açık listeler yalnızca onaylı etkinlik, yayımlanmış duyuru, aktif kulüp döndürür. Paneller açıkça ister: `GET /events?include_pending=true`, `GET /announcements?include_drafts=true`, `GET /clubs?include_inactive=true` (admin).
- `EventOut`: `club_name`, `registered_count`, `my_status` (registered | waiting | null), `my_position`, `my_attended`. Ayrı kayıt/bekleme sorgusu gerekmez.
- `ClubOut`: `member_count`, `is_member` (ziyaretçide null), `manager_email` (yalnızca admin). `TeamOut`: `is_owner`, `my_request_status`. `StudentOut.role`.
- `GET /events/{id}/registrations`: `q` araması, yanıtta `registered_count` ve `attended_count`. `/students/me/registrations` bekleme sıralarını da döndürür (`status: waiting`, `position`).
- Yeni uçlar: `GET /events/{id}/ratings/me`, `GET /clubs/categories`, `PATCH /clubs/{id}/manager {email}`. `POST /clubs` `manager_password` olmadan kayıtlı hesabı yönetici yapar.
- `/stats/home`, `/admin/stats`, `/admin/pending` artık şemalı (`HomeStats`, `AdminStats`, `PendingOut`); elle tip gerekmez.
- Yoklaması/sertifikası olan etkinlik ve kulüp silinemez (409 `has_certificates`); hesap silme kişisel veriyi anonimleştirir, kalıcı silmez.

## Bilinen kararlar
- Onay zorunluluğu kapalı. Doküman §16, §17, §19'daki inceleme ifadeleri ekip kararıyla olduğu gibi kalıyor; düzeltme önerme.
- Dolu etkinliğe kayıt otomatik bekleme listesine alır (202 + `position`).
- Admin'in de öğrenci profili var ve etkinliğe kayıt olabilir (yetki matrisi §4).
