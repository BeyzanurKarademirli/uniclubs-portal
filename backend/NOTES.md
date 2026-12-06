# Backend notları (Meryem'in kısmı)

Bu dosya dokümandaki (UniClubs Portal Proje Dokümantasyonu v1.1) tasarımdan **sapmaları**, ekip arkadaşlarına
**devir noktalarını** ve **bilinen sınırları** listeler. Mimari kararlar: `docs/adr/`.

## Tamamlanan modüller
M01–M12 (M13 hariç), M14, M16, M17, M20, M24, M27, M28 + M25'in brute-force/audit kısmı (audit log görüntüleme dahil).
Dilara'nın modülleri (M13 mesajlaşma ve M13.2 moderasyon, M15 sohbet, M18 takvim/.ics, M19 galeri, M21 analitik,
M22 rozet, M23 dışa aktarma, M25 kotası) 5 Aralık 2026 itibarıyla backend ve ekranlarıyla `main`'de. Güncel durum: `CLAUDE.md`.

## Katmanlar (ADR-005)
Her modül `router → service → repository`. Router yalnızca HTTP (doğrulama, yanıt şekli), service iş kuralları
ve işlem sınırı (commit/rollback), repository yalnızca sorgular. Servis ve router'larda doğrudan sorgu yoktur.
Liste uç noktaları ortak `app/core/pagination.py` (`page` ≤ 100000, `size` ≤ 100; denetim günlüğü uç noktası istisna: `size` ≤ 200; yanıt `{items, total, page, size}`) kullanır.

## Dokümandan sapmalar / ek kararlar
- **ADR-011** (ADR-007'nin yerine geçti) + **ADR-016**: e-posta iş verisiyle aynı commit'te kalıcı giden kutusuna
  (`email_outbox`) yazılır, arka plan göndericisi yollar. Rollback'te gitmez; CLI ve arka plan işinde de çalışır;
  sunucu yeniden başlasa da kaybolmaz.
- **ADR-012**: etkinlik durumu her okumada saatten hesaplanır (`events.starts_at/ends_at`, migration 0003);
  **GET istekleri iş verisi yazmaz** (§4; tek istisna oturum çerezlerinin kayan yenilenmesidir, veritabanına yazmaz). Zamana bağlı yazmalar `app/jobs.py` bakım işinde:
  saklanan `status` sütunu, başlamış etkinliğin bekleme listesinin kapanması ve **penceresi kendiliğinden dolan
  yoklamanın sertifikaları** (FR-21; yönetici "kapat"a basmasa da üretilir, audit: `attendance.auto_close`).
- **Dolu etkinliğe kayıt** (§11.3/1, TC-06): `POST /events/{id}/registrations` kontenjan doluysa öğrenciyi otomatik
  bekleme listesine alır ve **202** `{status: "waiting", position}` döner (boşsa 201 `{status: "registered"}`).
  Ayrı `POST /events/{id}/waitlist` de çalışmaya devam eder.
- **Kontenjan** (FR-17): `PATCH /events/{id}` ile kontenjan kayıtlı kişi sayısının altına indirilemez
  (409 `capacity_below_registered`); işlem satır kilidiyle yapılır. Artırınca bekleyenler sırayla kayda geçer
  (etkinlik başladıysa geçmez).
- **Profil** (M01, FR-02): `PATCH /users/me` e-posta ve öğrenci numarasını da değiştirir; çakışmada 409
  (`duplicate_email`, `duplicate_student_id`). JWT `sub` artık kullanıcı kimliği: e-posta değişince oturum düşmez.
- **Çekirdek ekip başvuru durumu** (FR-11): `GET /students/me/core-team-applications`.
- **Sertifika**: kulüp logosu sol üstte (Ek A Q4: logo var, imza yok). Uzun ad/başlık önce küçülür, sonra iki
  satıra bölünür, gerekirse "…" ile kısalır; sayfadan taşmaz.
- **Ana sayfa önbelleği** (`STATS_CACHE_SECONDS`, 5 dk): ana sayfayı etkileyen bir kayıt (duyuru, kulüp, etkinlik,
  kayıt, puan, üyelik, öğrenci) commit edildiği anda temizlenir; yeni duyuru beklemeden görünür.
- **Audit log salt eklemelidir** (§10, NFR-14): ORM nesne güncellemesi/silmesi **ve toplu UPDATE/DELETE** engellenir.
  Tek istisna saklama süresi: `python -m cli.prune_notifications --all` (1 yıl).
- **Kontenjan kilidi**: `UPDATE events SET id=id` ile işlemin ilk yazma ifadesinde kilit (SQLite: yazıcı kilidi,
  PostgreSQL: satır kilidi). Aynı teknik proje ekibi kabul sayısında da var. CI'da PostgreSQL'de de test edilir.
- **Yoklama penceresi (Q3)**: etkinlik başladıktan sonra açılır, bitişten en geç 60 dk sonra kapanır
  (dokümandaki "yönetici başlatınca açılır"ın daha katı yorumu: başlamadan açılamaz).
- **Yoklama kaldırılırsa sertifika silinir**, kapalı yoklamada manuel işaretlenirse hemen üretilir.
- Kulüp yöneticisi hesabı açılınca otomatik **Student** profili oluşur (yetki matrisi: yönetici öğrenci yeteneklerine sahip).
- **Tablo sayısı**: 20 doküman tablosu + `login_attempts` (§11.8'de adı geçen brute-force tablosu) = 21.
  Doküman §10'daki "20 tablo" ifadesi güncellenmeli.
- **Etkinlik reddi**: `POST /events/{id}/reject` (yalnızca admin) onaylanmamış etkinliği siler, yöneticiye bildirim
  gönderir, audit log yazar. Doküman §12 API tablosuna eklenmeli.
- **Görseller** (`/clubs/{id}/logo`, `/events/{id}/image`, `/announcements/{id}/image`) ayrı `multipart` uç noktalarıdır
  (§12 "ilgili POST/PATCH'te multipart" yerine; JSON uç noktaları sade kalır). Yalnızca `/media/images` sunulur;
  sertifika PDF'leri dışarı açılmaz. Doküman §12 güncellenmeli.

## Denetim düzeltmeleri (fix/denetim)
- **Kayan oturum:** çerez jetonunun ömrünün yarısından azı kaldıysa başarılı her istekte yenilenir
  (`current_user` işaretler, `main.py` ara katmanı yazar). Çıkış/hesap silmede yenilenmez.
- **Hesap kapatma tek yol:** `DELETE /users/me` ve admin `DELETE /students/{id}` aynı
  `close_account`'u kullanır: başlamamış kayıtlar iptal edilir ve koltuk sıradakine geçer, bekleme
  sıraları `left`, üyelik/başvuru/ekip istekleri silinir, açık ekip ilanları kapanır; geçmiş katılım
  ve sertifika adsız kalır. Kalıcı silme yok.
- **Silme koruması:** yoklaması/sertifikası olan etkinlik veya kulüp silinemez (409 `has_certificates`);
  kulüp pasifleştirilir. Kulüp silinince yöneticisi öğrenci rolüne döner.
- **Yönetici atama:** `PATCH /clubs/{id}/manager {email}` var olan hesabı atar; eski yönetici öğrenci olur
  (`manager.assign` / `manager.unassign` denetim kaydı).
- **Görünürlük:** listeler varsayılan olarak yalnızca onaylı etkinlik, yayımlanmış duyuru, aktif kulüp
  döndürür. Paneller `include_pending` / `include_drafts` / `include_inactive` ister. Pasif/onaysız
  kulübün etkinliği herkese görünmez ve kayıt alınmaz (iptal serbest).
- **Yeni alanlar:** `EventOut.registered_count, club_name, my_status, my_position`;
  `ClubOut.member_count, is_member, manager_email(admin)`; `TeamOut.is_owner, my_request_status`;
  `StudentOut.role`; yoklama listesinde `registered_count, attended_count` ve `q` araması;
  `/students/me/registrations` bekleme sıralarını da (`status: waiting`, `position`) döndürür.
- **Filtreler:** arşivde `club_id`, `q`; çekirdek ekip başvurularında `status`.
- **Sayımlar:** öğrenci sayıları yalnızca etkin `student` hesaplarını sayar; silinmiş hesap listede yok.
- **İkinci tur:** ana sayfa sıralamaları, yaklaşan etkinlik sayısı ve slayt pasif kulüp içeriğini
  göstermez; pasif kulübün duyurusu doğrudan bağlantıyla da açılmaz. `GET /events/{id}/ratings/me`,
  `GET /clubs/categories`, `POST /clubs` kayıtlı hesabı yönetici yapabilir (`manager_password` boş),
  `EventOut.my_attended`, `/stats/home` ve `/admin/*` yanıt şemaları, onay bekleyen etkinlikte kulüp adı.

## Backend taraması (fix/backend-tarama)
Tüm testler üç ortamda koşuldu: SQLite, PostgreSQL (oturum saat dilimi Europe/Istanbul),
göreli `MEDIA_DIR`. Bulunan ve düzeltilenler:
- **Zaman damgaları uygulamada UTC yazılır** (`default=utcnow`). Önce veritabanının `now()`'ına
  bırakılıyordu: PostgreSQL saat dilimi Türkiye ise kayıtlar 3 saat ileri, giriş kilidi 15 dk yerine
  3 sa 15 dk sürüyordu.
- **Göreli yollar backend klasörüne göre çözülür** (`MEDIA_DIR`, SQLite dosyası, `.env`). Eski logo
  göreli `MEDIA_DIR`'de silinmiyordu (`delete_image`); komut başka klasörden çalışınca başka
  veritabanı açılabiliyordu.
- **PATCH'te zorunlu alana `null` 500 vermez** (`app/core/patch.py > changes_of`); yalnızca boş
  olabilen alanlar (`website_url`, `gallery_url`, öğrenci no, sınıf) `null` ile temizlenir.
- **Boş öğrenci numarası NULL sayılır**; ikinci boş numara benzersizlik hatası vermez.
- **Sertifika PDF'i içerik özetiyle saklanır**: ad/etkinlik/kulüp/logo değişince yeniden üretilir;
  hesap kapanınca adlı PDF diskten silinir (KVKK).
- Beklenmeyen hata yığın iziyle günlüğe yazılır (NFR-13); temel güvenlik başlıkları (üretimde CSP,
  HSTS); CSRF karşılaştırması sabit zamanlı; süresi dolmuş oturumda çıkış çerezleri temizler;
  kapatılmış hesaba e-posta gitmez; ekip rolündeki virgül listeyi bölmez;
  `GET /students/me/core-team-applications?club_id=` (kulüp sayfası ilk 100'e takılmaz).

## Devir noktaları
- **Beyza (ön yüz)**:
  - Tüm uçlar `/docs` ve `backend/openapi.json` içinde (`python -m cli.export_openapi` ile üretilir; CI güncel
    olmadığında kırmızı olur). TS istemcisi bu dosyadan üretilmeli (ADR-010).
  - Giriş çerezle: `POST /auth/login` sonrası `csrf_token` çerezini her POST/PUT/PATCH/DELETE'te `X-CSRF-Token`
    başlığına yazın; `fetch(..., { credentials: "include" })`. Sayfa açılışında `GET /users/me` ile oturumu geri
    yükleyin, çıkışta `POST /auth/logout` çağırın.
  - Kullanıcı yanıtı: `/auth/login` → `{id, email, role}`, `/users/me` → `{id, email, role, full_name, student_id, ...}`.
  - **Liste yanıtları sayfalıdır**: `{items, total, page, size}`. Bu turda sayfalıya geçenler: üyeler, katılımcılar,
    çekirdek ekip başvuruları, toplantılar, puanlar (ek olarak `average`, `count`), `/certificates/me`,
    `/students/me/registrations` (ek alan `event_status`), `/students/me/clubs`, `/teams/{id}/requests`.
  - Bekleme listesi durumu backend'de `waiting` (ön yüzdeki `waitlisted` ile eşleyin).
  - Hata yanıtı her yerde `{code, message, details}`.
  - `/events/:id/check-in?t=<token>` sayfası onay ekranı gösterip `POST /events/{id}/check-in` {token} atmalı;
    girişe yönlendirirken `?t=` korunmalı. Kayıt QR'ı `FRONTEND_URL/events/{id}/register` adresine gider.
  - Geliştirmede görseller için Vite proxy'ye `/media` ekleyin (yalnızca `/api` var).
- **Dilara / M13**: `sent` ve `inbox` kapsamları `GET /api/v1/messages` üzerinden sayfalanır.
  Aynı uçtaki `thread_id` ana mesajı ve sayfalı yanıtlarını açar. `unread` yetkili gelen kutusundaki
  okunmamış ana mesaj sayısıdır. Yönetici yanıtının bildirimi göndereni `/messages?t=<ana_mesaj_id>` adresine yönlendirir.
- **Dilara / M22 rozet**: yoklama kapanışı (`attendance.service.close_attendance` / `manual_mark` ve bakım işi
  `app/jobs.run_maintenance`), puanlama (`ratings.service.rate`) ve ekip kabulü (`teams.service.decide`) sonrası
  çağrılacak yerler.

## M13.1 mesajlaşma

- Migration 0005 `message_kind` ekler. Mevcut kayıtlar `unknown` olarak korunur. Yeni kök ve
  yanıtlar servis tarafından açıkça işaretlenir. Yanıt sadece aynı kulüpteki yetkili bir köke yazılır.
- Güncel kulüp yöneticisi gelen kutusunu devralır. Eski yöneticinin yazdığı yanıt erişim vermez.
  Gönderen kendi konuşmasına erişmeye devam eder. Pasif veya onaysız kulüpte geçmiş ve okundu işlemi
  yetkili taraflara açık kalır. Yeni mesaj ve yönetici yanıtı etkin ve onaylı kulüp ister.
- PostgreSQL'de kullanıcılar artan ID ile kilitlenir ve yazma öncesi kulüp ile ana mesaj korunur.
  SQLite aynı denetimden önce yazıcı kilidini alır. Öğrencinin zincir içi cevabı M13.1 kapsamının dışındadır.
- `python -m cli.prune_notifications --all` her mesajın 365 günlük süresini ayrı uygular.
  Üst bağlantısı boşalan yanıtın kökeni korunur. API bu yanıtı konuşma veya okunmamış sayaç olarak sunmaz.
  SQLite `AUTOINCREMENT` ve PostgreSQL dizisi eski konuşma bağlantıları için kimlik tekrarını önler.
- Yanıt ve genel içerikli bildirim aynı işlemde kaydedilir. M13.1 her yeni yanıt için mevcut
  `notify` servisini ayrı çağırır ve `dedupe_key` göndermez. Bildirim e-postası dış commit sonrasında iletilir.

## M25 hız sınırı

- `app/core/rate_limit.py` her FastAPI uygulamasına ayrı bir SlowAPI bellek deposu açar.
  M13 gönderme ve yanıt işlemleri doğrulanmış `User.id` başına 60 saniyede 5 ortak hak kullanır.
  M15 doğrulanmış kullanıcı ve ziyaretçi IP'si için ayrı anahtar alanlarında 60 saniyede 10 hak verir.
- Uç nokta, şema ve kimlik doğrulaması tamamlandıktan sonra `check_message_rate` veya
  `check_chat_rate` çağırır. Geçersiz veri, oturum ve CSRF kotayı tüketmez. Denetimden geçen istek,
  iş mantığı daha sonra hata verse de sayılır. Okuma uçları bu denetimi çağırmaz.
- Kayan pencere monoton saatle her kabulün zamanını tutar. Tam 60 saniye önceki kabul pencereden
  çıkar. Kota dolduğunda `429 rate_limit_exceeded` döner. `Retry-After` en eski kabulün kalan süresini
  monoton saatle hesaplar ve bir sonraki tam saniyeye yuvarlar. `RATE_LIMIT_RESPONSES` kimlik/CSRF
  hatalarını, kota aşımını ve `503 rate_limiter_unavailable` yanıtını ortak şemayla belgeler.
- Her politika ayrı bir kilitle kapasite ve kota denetimini kabul kaydıyla birlikte yapar. Politika
  başına 4096 etkin anahtar tutulur. Süresi dolan sayaçlar sıradaki denetimde temizlenir. Kapasite
  dolduğunda yeni anahtarlar, depo hatasında ise etkilenen denetimler `503` alır. Mevcut anahtarların
  kotası devam eder. Ziyaretçi kapasitesinin dolması yeni meşru ziyaretçileri de etkileyebilir.
- Bu bellek deposu tek çalışan süreç içindir. Yeniden başlatmada sayaçlar sıfırlanır ve farklı
  worker'lar veya sunucular kota paylaşmaz. Çok süreçli/sunuculu dağıtım paylaşımlı depo ve kapasite
  politikasının yeniden doğrulanmasını gerektirir.
- Ziyaretçi IP'si ASGI `request.client` alanından alınır. Adresi bulunamayan istekler ortak bir kota
  kullanır. Vite ve Uvicorn dağıtımında vekil güven zinciri doğrulanmalıdır. Doğrudan çalıştırmada
  `--no-proxy-headers`, vekilli dağıtımda başlıkları temizleyen ve yalnızca kendisi güvenilen bir
  vekil gerekir. Anonim sohbet yayını öncesinde vekil güven zinciri, anonim CSRF ve çok sayıda
  farklı IP'den gelen yük için giriş katmanındaki koruma ADR-014 kapsamında doğrulanmalıdır.

## Çalıştırma
```
python -m cli.seed                    # demo verisi (boş DB'ye; parola Demo1234!: admin@demo.edu, yonetici@demo.edu, ogrenci1..5@demo.edu)
python -m cli.create_admin admin@firat.edu.tr "Parola123!"
python -m cli.maintenance             # bakım işi (uygulama içinde zaten dakikada bir çalışır; MAINTENANCE_INTERVAL_SECONDS=0 ise cron)
python -m cli.send_reminders          # saatlik
python -m cli.prune_notifications     # günlük (--all: mesaj + audit 1 yıl)
python -m cli.send_emails             # e-posta giden kutusu (uygulama içi gönderici kapalıysa cron, dakikada bir)
python -m cli.export_openapi          # openapi.json'u yeniden üretir (--check: CI kontrolü)
```

## Testler
- `pytest` (SQLite; bcrypt turu testte `BCRYPT_ROUNDS=4`, hız sınırı kapalı). `TEST_ALL_ON_POSTGRES=1` +
  `TEST_POSTGRES_URL` tüm paketi PostgreSQL'de koşar (`@pytest.mark.postgres` testleri yalnızca orada çalışır);
  CI bunu `PGOPTIONS=-c timezone=America/New_York` ile yapar. Eşzamanlılık testleri (`-m concurrency`) `TEST_POSTGRES_URL` tanımlıysa PostgreSQL'de koşar;
  CI'da `backend-postgres` işi bunu yapar (doküman §16 adım 3).
- `tests/test_query_counts.py`: liste uç noktalarının sorgu sayısı kayıt sayısından bağımsız (NFR-06).
- `tests/test_doc_compliance.py`: bu dosyadaki sapma/karar maddelerinin testleri.

## Bilinen sınırlar
- **Swagger**: `/docs` → Authorize (kullanıcı adı = e-posta). `POST /auth/token` yalnızca geliştirmede açıktır, ENV=production'da 404. Bearer başlığı CSRF'ye tabi değildir; tarayıcı uygulaması çerez + `X-CSRF-Token` kullanır (ADR-009).
- `requirements.txt` doğrudan bağımlılıkları tam sürümle sabitler; dolaylı bağımlılıklar `pip-audit` ile CI'da denetlenir
  (platforma özgü paketler — ör. Windows'ta olmayan `uvloop` — yüzünden tam kilit dosyası tutulmadı).
- SQLite tek yazıcı; yoğun yazmada PostgreSQL'e geçiş: `pip install "psycopg[binary]"` ve
  `DATABASE_URL=postgresql+psycopg://...` (`psycopg[binary]` artık `requirements.txt` içindedir).
- Yük testi: `backend/tools/load_test.py` (§25); 4 Aralık 2026 PostgreSQL 16 ölçümü README "Yük testi" bölümünde.
- Hesap silme: kişisel veri anonimleşir; yönetici/admin hesapları bu uç noktadan silinemez
  (yönetici önce `PATCH /clubs/{id}/manager` ile devredilir).

## fix/backend-hatasiz: davranış değişiklikleri ve bilinçli kararlar
- **Yapılandırma**: `ENV` yalnızca development/production/test. Production'da varsayılan `SECRET_KEY`, https olmayan
  `FRONTEND_URL`/`ALLOWED_ORIGINS` ve `EMAIL_BACKEND=console` açılışı durdurur. Göreli `MEDIA_DIR` ve `.env`
  artık çalışma dizinine değil `backend/` dizinine göre çözülür (cron/CLI nereden başlatılırsa başlatılsın aynı yer).
  `seed` production'da çalışmaz. Yeni ayarlar: `SESSION_MAX_HOURS` (12, mutlak oturum sınırı), `PASSWORD_RESET_MINUTES`,
  `BCRYPT_ROUNDS`, `RATE_LIMIT_*`, `LOGIN_MAX_ATTEMPTS_PER_EMAIL`.
- **Oturum**: JWT'de `tv` (token_version) var; parola/e-posta değişimi, sıfırlama, hesap kapatma ve
  `POST /auth/logout-all` kullanıcının TÜM oturumlarını düşürür. `POST /auth/logout` r4'ten beri yalnız bu cihazı
  kapatır (`sid`, aşağıda). Çıkış yalnızca geçerli CSRF ile iptal eder. CSRF çerezi erişim çerezi ile birlikte yenilenir.
- **Giriş kilidi** (e-posta, IP) çiftine göredir; ayrıca e-posta başına genel eşik vardır. Bilinmeyen/pasif hesapta da
  sahte bcrypt doğrulaması yapılır (zamanlama sızıntısı yok). Hız sınırlayıcı süreç içidir (çok işçili dağıtımda
  işçi başına sayılır); bilinçli olarak slowapi/Redis eklenmedi.
- **Yeni uç noktalar**: `POST /users/me/password`, `POST /auth/password-reset/request|confirm` (jeton SHA-256 ile saklanır,
  tek kullanımlık, 60 sn bekleme). E-posta değişimi `current_password` ister (yoksa 422 `current_password_required`); ön yüz profil sayfası
  e-posta değişince parola alanını gösterir.
- **Audit**: eklemeye açık, üç katman (ORM, toplu SQL, PostgreSQL tetikleyicisi); silme yalnızca bakım komutunda
  (`uniclubs.audit_retention`). `target_repr` e-posta yerine `user=<id>` taşır (KVKK). Migration 0004; tablo sayısı 22.
- **Yetki (#26)**: pasif kulübün yöneticisi hiçbir yazma yapamaz (403 `club_inactive`), okuma serbest, admin serbest.
- **Etkinlik düzenleme**: katılım/yoklama/sertifika kaydı varsa başlık/tarih/saat/süre değişmez (409 `event_locked`);
  onaylı etkinliği yönetici düzenlerse yeniden onaya düşer (admin'e `event_review`; onaya kadar herkese gizli),
  admin düzenlemesi onayı korur. Yeniden onay yalnızca BAŞLAMAMIŞ ve yoklama/sertifika kaydı olmayan etkinlikte
  uygulanır (aşağıdaki "Denetim turu"). Katılımcılara `event_updated`, silme/ret'te `event_cancelled` bildirimi gider.
- **Kilit sırası**: kullanıcı -> etkinlik (artan kimlik). Bekleme listesi yükseltmesi kapanmakta olan hesabı atlar.
- **Bilinçli değişmeyenler**: (#36) `is_recruiting=False` iken katılma açık kalır: doküman FR-09 katılımı üye alımına
  bağlamaz. QR yoklama jetonu tek etkinliğe bağlı, 120 sn ömürlü ve öğrenciye bağlı değildir (kabul edilen risk).
  Text sütunlarına uzunluk sınırı konmadı (yalnızca String sütunlar).

## Denetim turu (B1-B7): davranış değişiklikleri ve bilinçli kararlar
- **Yeniden onay kapsamı (B1)**: yönetici düzenlemesi etkinliği yalnızca henüz başlamamış ve yoklama/sertifika (katılım)
  kaydı olmayan durumda yeniden onaya düşürür. Başlamış/bitmiş ya da sertifikalı etkinlik onaylı kalır: aksi halde
  gizlenir, yoklama/sertifika akışı bozulur ve ret ile silinebilirdi. `POST /events/{id}/reject` da silme ile aynı
  kuralı uygular: yoklaması/sertifikası olan etkinlik 409 `has_certificates`.
- **Gizli (yeniden onay bekleyen) etkinliğe erişim (B2)**: kayıtlı/bekleyen öğrenci etkinliği görür (`GET /events/{id}`,
  bildirim bağlantısı çalışır; kulüp aktif ve onaylı olmalı). Yoklama uçları (aç/kapat/jeton/check-in/manuel) etkinlik
  onaylı YA DA kayıtlısı/bekleyeni/yoklaması/sertifikası varsa çalışır. Kaydı olmayan onaysız etkinlik 404 kalır.
  Yeniden onaya düşmüş etkinlik, kayıtlıları olsa da, herkese açık listelerde ve yeni kayıtlara kapalıdır.
- **`event_updated` bildirimi (B2/B7)**: başlık, açıklama, yer, tarih, saat, süre değişince kayıtlı ve bekleyenlere gider
  (yeniden onay alanlarıyla aynı küme); BİTMİŞ etkinlikte gönderilmez. Yinelenme anahtarı saatlik kova yerine
  eski+yeni içerik özeti ve dakikadır: aynı saatteki farklı düzenleme kaybolmaz, aynı düzenlemenin eşzamanlı tekrarı tek
  bildirim üretir.
- **Bekleme listesi koltuğu (B3)**: `first_waiting`, kullanıcı satırı başka işlemde kilitliyse (çıkış, parola vb.)
  o bekleyeni atlar (kilit çevrimi olmasın diye BEKLEMEZ). Sıra bozulmaz: atlanan bekleyenden sonraki adaylar da o turda
  alınmaz, koltuk geçici boş kalır. Bakım işinin yeni adımı (`registrations.service.promote_open_seats`) boş kontenjanlı,
  bekleyenli başlamamış etkinlikleri her biri KENDİ işleminde ve etkinlik kilidi altında tarar; atlanan bekleyen önce
  yükselir. Sonuç sayacı: `waiting_promoted`. Bekleyen en geç bir bakım aralığı (varsayılan 60 sn) sonra yükselir.
- **Sıfırlama jetonları (B5)**: parola değişimi ve e-posta değişimi bekleyen tüm sıfırlama jetonlarını iptal eder.
- **Hız sınırlayıcı (B6)**: süresi dolan kovalar pencere başına en fazla bir kez taranır; anahtar sayısı `MAX_KEYS`
  (10000) üstüne çıkarsa en eskiler atılır (CPU/bellek sınırı). Süreç içidir; ters vekil arkasında uvicorn
  `--proxy-headers --forwarded-allow-ips=<vekil-ip>` ile çalıştırılmalıdır, yoksa tüm istemciler vekilin IP'sini paylaşır
  ve IP bazlı sınır/giriş kilidi herkesi birlikte etkiler.
- **Audit tetikleyicisi istisnası (B7, bilinçli)**: PostgreSQL tetikleyicisi yalnızca `actor_id`'nin NULL'a düşmesine izin verir
  (kullanıcı silinince FK `ON DELETE SET NULL`; diğer tüm sütunlar aynı kalmalı). Başka her UPDATE/DELETE reddedilir.
  Hesap kapatma satırı silmez (anonimleştirir), bu yüzden istisna yalnızca `users` satırı gerçekten silinirse (CLI/elle
  müdahale) işler; aksi halde audit kaydı kimliksiz kalmaz.
- **`LoginIn` bayt sınırı yok (B7, bilinçli)**: giriş şeması yalnızca 72 KARAKTER sınırı koyar; bayt sınırı kayıt/parola
  değiştirme şemalarındadır. Eski sürümde daha uzun bayt dizisiyle oluşturulmuş parolalar girebilsin diye.
- **Ön yüz**: `/forgot-password` ve `/reset-password` sayfaları (e-postadaki bağlantı), girişte "Forgot your password?".
  `apiErrors` çevirileri backend hata kodlarıyla bir testle (`apiErrors.test.ts`) eşleştirilir. Profil sayfasında
  parola DEĞİŞTİRME formu vardır (`POST /users/me/password`): başarıda alanlar temizlenir, bilgi mesajı gösterilir ve
  backend'in yenilediği çerezle oturum `refresh()` ile doğrulanır (doğrulanamazsa `/login`'e yönlendirilir; diğer
  cihazlar `token_version` artışıyla düşer).

## fix/meryem-guvenlik: davranış değişiklikleri ve bilinçli kararlar

Denetim raporlarının (D-xxx) kimlik, açılış, dosya ve arama ile ilgili düzeltmeleri.

**Davranış değişiklikleri**
- Açılış: üretimde zayıf/varsayılan `SECRET_KEY`, `EMAIL_BACKEND` dışı değer, boş `SMTP_HOST`, yerel `SMTP_FROM`,
  `SMTP_SECURITY=none`, `BCRYPT_ROUNDS<10` ve kapalı hız sınırı reddedilir (D-004, D-005). Geliştirmede varsayılan anahtar
  yerine makineye özgü kalıcı rastgele anahtar (`backend/.dev_secret_key`, git'te yok) kullanılır; böylece depodaki
  herkese açık anahtarla imzalanmış sahte yönetici jetonu kabul edilmez. `ENV` verilmemişse uyarı yazılır.
- Oturum: jetondaki `orig_iat` sayı değilse ya da gelecekteyse oturum süresi dolmuş sayılır (401); geçersiz tipin
  sessizce `iat`'a düşmesiyle mutlak oturum ömrü atlatılamaz (D-004).
- SMTP: STARTTLS/SSL'de sertifika ve sunucu adı doğrulanır (`SMTP_SECURITY=starttls|ssl|none`); bekleyen posta
  kuyruğu sınırlıdır (`EMAIL_QUEUE_MAX`), geçici hatada `EMAIL_SEND_ATTEMPTS` kez denenir (D-006). (r4: kuyruk
  kalıcı giden kutusuna taşındı, `EMAIL_QUEUE_MAX` kaldırıldı; aşağıya bakın.)
- Giriş kilidi: deneme bcrypt'ten ÖNCE yazılır ve e-posta başına serileştirilir (PostgreSQL advisory kilidi, SQLite yazıcı
  kilidi); eşzamanlı patlama 5 deneme sınırını aşamaz. Kilitliyken yazılan geçici kayıt geri alınır (D-021).
- Hesap kapatma: sistem yöneticisi hesabı `close_account` ile kapatılamaz (409 `admin_delete`); açılışta etkin yönetici
  yoksa uyarı yazılır, `python -m cli.create_admin` ile kurtarılır.
- İstek gövdesi üst sınırı (`RequestBodyLimit`): `MAX_REQUEST_BODY_BYTES` (1 MB), yalnız görsel yükleme yollarında
  (`middleware.UPLOAD_ROUTES`, POST) `MAX_UPLOAD_BODY_BYTES` (6 MB); sınır Content-Type'a göre seçilmez (R3-D-009).
  Aşım uygulamaya girmeden `413 payload_too_large`. Kulüp/etkinlik açıklaması en çok 5000 karakter (D-007).
- Yüklemeler `def` (iş parçacığı havuzu): Pillow/disk/DB işi olay döngüsünü ve `/api/health`'i bloklamaz (D-003).
  Windows'ta yarım görsel silinirken `PermissionError` asıl hatayı gizlemez (D-034).
- Arama: Türkçe büyük/küçük harf duyarsız (İ/ı/I/i aynı harf), SQLite ve PostgreSQL'de aynı sonuç (`core/textsearch.py`);
  aksan silinmez ("sık" ile "şık" ayrı kalır) (D-009).
  Ölçek sınırı (R3-X-002): katlama sütunu işlevle sardığı için (`translate`/`uc_fold`) indeks kullanılmaz, her arama
  tam tarama yapar. 10k öğrencide PostgreSQL ~60–120 ms, SQLite ~20–60 ms (LIMIT 50); proje ölçeğinde yeterli.
  Kayıt sayısı büyürse: katlanmış değeri ayrı bir arama sütununda (generated column ya da yazarken doldurulan)
  tutup indekslemek; PostgreSQL'de `%...%` araması için bu sütuna `pg_trgm` GIN indeksi.
- Sertifika PDF parmak izi logo dosyası sürümünü ve `TEMPLATE_VERSION`'ı kapsar; okunamayan logoyla üretilen PDF
  önbelleğe yazılmaz; öğrenci adı değişince eski adlı PDF'ler silinir (D-020).
- Zaman damgası `server_default` değerleri `utc_now()` (PostgreSQL'de `now() AT TIME ZONE 'utc'`); migration 0008
  mevcut PostgreSQL varsayılanlarını değiştirir, veri değişmez, SQLite'ta işlem yok (D-033).
- `calistir_windows.bat` tarayıcıyı sunucu ayağa kalkınca açar; CI'da Windows işi (Python 3.12, SQLite) eklendi (D-029).

**Bilinçli kabuller (tasarım kararı; gerekçe)**
- D-022, D-023, D-025, D-027: `fix/meryem-guvenlik-r4` ile uygulandı (aşağıda). Rozetlerin geri alınmaması (M22) ve
  yorum şikâyeti / dışa aktarma audit'i (M23) Dilara'da açık.
- D-012/D-019 (sertifika PDF `PermissionError`, `_drop_pdfs` öneki) `main`'de zaten düzeltilmişti; bu dalda yalnız D-020 eklendi.

## fix/meryem-guvenlik-r4: davranış değişiklikleri ve bilinçli kararlar (D-022, D-023, D-025, D-027)

Ayrıntı ve gerekçe: [ADR-016](../docs/adr/ADR-016-eposta-dogrulama-ve-kalici-giden-kutusu.md). Migration 0009–0011;
tablo sayısı 26 (`email_outbox`, `email_verification_tokens`, `revoked_sessions`).

**E-posta (D-027)**
- Süreç içi thread havuzu ve `EMAIL_QUEUE_MAX` kaldırıldı; tek mekanizma `email_outbox`. Uygulama içi gönderici
  (`OutboxWorker`, `EMAIL_OUTBOX_POLL_SECONDS`, varsayılan 5 sn; commit sonrası hemen uyanır) ya da cron ile
  `python -m cli.send_emails`. Yeniden deneme üstel (`EMAIL_RETRY_BASE_SECONDS` 30 sn, en çok `EMAIL_SEND_ATTEMPTS` 5),
  sonra `failed` + `uniclubs.mail` hata günlüğü. Gönderilen/başarısız kaydın gövdesi hemen boşaltılır, kayıt 7 gün sonra
  silinir. Teslim en az bir kez (çöken göndericinin postası `EMAIL_OUTBOX_LEASE_SECONDS` sonra yeniden alınır).
- `EMAIL_BACKEND=memory` (testler) commit anında teslim eder; `mailer.outbox` davranışı değişmedi.
- Seed/CLI gibi süreçlerde yazılan postalar o süreçte gönderilmez, çalışan uygulamanın göndericisi (ya da
  `cli.send_emails`) yollar.

**E-posta doğrulaması (D-023)**: `EMAIL_VERIFICATION_REQUIRED` (varsayılan false: demo ve ön yüz sözleşmesi aynen).
- true: kayıt her durumda `202 {status:"verification_sent", message}`; doğrulanmamış hesap giriş yapamaz
  (`403 email_not_verified`, yalnız doğru parolada); `POST /auth/verify-email/confirm|resend`; profil e-posta
  değişimi `pending_email` ile onaya bağlı (`ProfileOut.pending_email`). Parola sıfırlama adresi doğrular.
- Kayıt dışı yollarla açılan hesaplar (admin, kulüp yöneticisi, seed, CLI) ve migration öncesi tüm hesaplar doğrulanmış.
  Doğrulanmamış ve hiç kullanılmamış kayıt 7 gün sonra prune ile silinir (`UNVERIFIED_ACCOUNT_DAYS`; r6'da daraltıldı,
  aşağıya bakın).
- false modunda kayıt 409'u bilinçli olarak korundu (ADR-016 "Karar"): doğrulama olmadan sabit yanıt meşru kullanıcıyı
  bozar; sızıntının çözümü doğrulamayı açmaktır. Üretimde false ise açılışta uyarı yazılır.
- Profil ekranı e-postayı yalnız değişince gönderir; mevcut adresi göndermek bekleyen değişimi iptal eder ("Cancel email
  change"). Bağlantısı kullanılmış/süresi dolmuş bekleyen değişim günlük temizlikte düşer (`stale_pending_emails`).
- Profilde e-posta değişiminde çakışan adres için `409 duplicate_email` korunur (oturum + mevcut parola + giriş kilidi
  arkasında; anonim sızıntı değil).

**Oturumlar (D-025)**
- JWT'ye `sid` (oturum/cihaz kimliği) eklendi: girişte üretilir, kayan yenilemede korunur. `jti` yerine oturum kimliği
  seçildi: yenileme jetonu değiştirdiği için jeton başına `jti` iptali, yenilemeden önceki kopyayı açık bırakırdı.
- `POST /auth/logout` yalnız bu oturumu `revoked_sessions`'a yazar (oturumun mutlak ömrü sonuna kadar; prune siler).
  İptal denetimi kullanıcı sorgusuyla birleşik TEK sorgudur (istek başına ek sorgu yok; NFR-06 sayımları aynı).
- `POST /auth/logout-all`: `token_version` artar, bu cihaz dahil hepsi düşer.
- Geçiş: `sid` taşımayan (r4 öncesi) jetonlar ömürleri dolana kadar (en çok `SESSION_MAX_HOURS`) geçerli; bunlarla
  çıkış eski davranışla tüm oturumları kapatır. Biçimi bozuk `sid` 401.
- 0011 geri alınırsa canlı iptaller kaybolmaz: ilgili kullanıcıların `token_version` değeri artırılır.

**Etkinlik kilidi (D-025)**: `event_locked` kulüp yöneticisi için aynen. Sistem yöneticisi `PATCH /events/{id}` gövdesine
`override_reason` (10–500 karakter, kırpılır) ekleyerek kilitli alanları düzeltebilir: satır kilidi, audit
`event.locked_override` (`{reason, changes: {alan: {old, new}}}`), kayıtlılara + bekleyenlere + sertifika sahiplerine
`event_updated` bildirimi (bitmiş etkinlikte de). Sertifika PDF parmak izi başlık ve tarihi kapsadığı için PDF yeniden
üretilir (test: `test_certificate_pdf_fingerprint_follows_the_override`). Gerekçesiz/yetersiz gerekçe: 409/422.
r6: override etkinliği geleceğe taşıyamaz (422 `override_future_date`), gerekçe normalize edilir (aşağıda).

**KVKK (D-022)**
- Hesap kapatma mesaj İÇERİĞİNİ de maskeler (`[Silinmiş kullanıcı mesajı]`). Açık şikâyeti olan mesaj inceleme için
  korunur (gönderen bağı kapalı/adsız hesapta kalır); şikâyet sonuçlanınca günlük temizlik maskeler
  (`auth/repository.py > erase_closed_sender_messages`, `prune_notifications` çıktısında `closed_account_messages`).
  En geç 24 saat gecikme bilinçli: mesaj modülünün `resolve` akışına dokunulmadı.
- `RatingOut.rated_at` → `rated_on` (Türkiye günü). Ön yüz güncellendi.

**Dilara'ya notlar**
- `tests/test_messages.py::test_unusable_sessions_cannot_read_or_write[logout]`: çıkış artık `token_version`
  artırmıyor, oturumu iptal ediyor; beklenti buna göre güncellendi (tek değişiklik).
- `tests/test_badge_migration.py`: 0005 şemasında kullanıcı ham SQL ile ekleniyor (ORM `User` yeni sütunları da
  yazmaya çalışıyordu); test mantığı aynı.
- M22: yoklama sonradan kaldırılınca rozet geri alınmıyor (D-025); rozet yeniden hesaplama işi önerilir.
- M23: dışa aktarmada `export.download` audit kaydı (kulüp, tür, biçim, satır sayısı) ve herkese açık puan yorumları
  için şikâyet yolu hâlâ yok (D-022).
- M13.2: kapalı hesabın şikâyetli mesajında `sender_id` inceleme bitene kadar kalır; `resolve` sonrası maskeleme günlük
  temizliktedir. İstenirse `resolve` içinde anında maskeleme küçük bir değişiklikle eklenebilir. Şikâyet gerekçesi
  (`message_reports.reason`, 300 karakter) hesap kapanınca anonimleşmiyor.

## fix/meryem-guvenlik-r6: davranış değişiklikleri ve bilinçli kararlar (10-dusman-r4, R4-X-001..014)

Ayrıntı: [ADR-016 r6 eki](../docs/adr/ADR-016-eposta-dogrulama-ve-kalici-giden-kutusu.md). Migration 0012.

**Doğrulanmamış hesap temizliği (R4-X-001..003)**
- Yalnız `EMAIL_VERIFICATION_REQUIRED=true` iken çalışır. Ayar kapalıyken başarılı giriş hesabı doğrulanmış işaretler
  (true → false → true geçişinde kullanılan hesap korunur).
- Yalnız HİÇ kullanılmamış hesap silinir: etkin öğrenci, bekleyen değişim yok, canlı bağlantı yok, audit hedefi değil,
  hesaba/öğrenci profiline bağlı hiçbir satır yok (`auth/repository.py > PURGE_CASCADE_TABLES` dışındaki her tablo
  silmeyi engeller; yeni tablo eklenince varsayılan "koru"). Kapalı (anonim) hesaplar asla silinmez.
- Koşullar DELETE ifadesinde yeniden denetlenir (PostgreSQL `FOR UPDATE SKIP LOCKED`, SQLite yazıcı kilidi); her hesap
  kendi işleminde. Silmeden önce mesaj anonimleştirmesi çalışır; bir mesaja dokunursa silme yapılmaz.
- Migration 0012: `email_verified_at` veritabanı varsayılanı (PG `SET DEFAULT`, SQLite tetikleyici; R4-X-012).

**Etkinlik ve katılım (R4-X-004)**
- Yoklaması/sertifikası olan etkinliğin admin override'ı yeni başlangıcı şimdiden sonraya koyamaz; bitmiş etkinlik
  bitmiş kalmalıdır (422 `override_future_date`). Gerekçe: yoklama/sertifika etkinliğin GERÇEKLEŞTİĞİNİN kaydıdır;
  override yanlış girilmiş bilgiyi geçmiş içinde düzeltir, etkinliği yeniden yaklaşan hâle getiremez (aksi halde
  iptal/yeniden kayıt yoklamayı siler, hatırlatma/bildirim yeniden gider, sertifika olmamış tarihi doğrular).
- Savunma: yoklaması ya da sertifikası olan kayıt iptal edilemez (409 `attendance_recorded`); yeniden kayıt yoklama
  işaretini silmez; hesap kapatma yoklamalı/sertifikalı kaydı (tarihten bağımsız) iptal etmez, adsız bırakır;
  `GET /certificates/verify/{kod}` başlamamış etkinliğin sertifikasına 404 döner.
- `override_reason` (R4-X-010): NFKC, görünmez/yön değiştiren/kontrol karakterleri (Cc, Cf, Cs, Co, Cn) atılır, her
  boşluk tek boşluğa iner; en az 10 karakter ve en az 6 harf/rakam (yalnız noktalama 422 `validation_error`).

**E-posta ve hesap işleri (R4-X-005..008, R4-X-011)**
- Giden kutusu sahipliği posta başına yenilenir; sonuç koşullu yazılır; `dispatch_due`/`drain` çıktısında yeni
  `lost` sayacı. Deneme gerçek gönderimden önce sayılır (sahiplenip göndermeden çöken işçi deneme harcamaz;
  `test_expired_lease_is_reclaimed_after_worker_crash` beklentisi 2 → 1). Sabit `Message-ID`. En az bir kez sınırı ADR'de.
- Kayıt (doğrulama açıkken), doğrulama yeniden gönder ve parola sıfırlama istekleri giden kutusuna `job:*` iş satırı
  yazar; hesap araması/jeton/posta göndericide (`auth/service.py > _job_*`, `cli.send_emails` de işler). Yanıt ve süre
  hesaba göre değişmez. Doğrulama açıkken kayıt yanıtından hemen sonra hesap henüz yoktur (gönderici işleyince oluşur).
- Tek canlı jeton: adres/kullanıcı kilidi altında denetle-yaz; yeni sıfırlama bağlantısı eskilerini geçersiz kılar.
- Postalar ORM satırı: geri alınan SAVEPOINT'in postası gitmez.
- E-posta değişimi: yeni adrese ayrı şablon (`kind=email_change`), eski adrese `email_change_notice`.

**Diğer**
- Migration'lar tek işlemde (SQLite dahil); geri alma veri kaybı denetimleri ilk DDL'den önce (`migrations/env.py`,
  `downgrade_blockers`). Reddedilen geri alma şemaya dokunmaz (R4-X-009).
- Puan yorumları gün → puan → yorum → öğrenci kimliği sırasıyla listelenir; gün içi zaman sırası verilmez (R4-X-013).
- `POST /auth/logout`: geçerli oturumda CSRF doğrulanamazsa 403 `csrf_failed`, çerezler silinmez (zorla çıkış yok);
  oturum zaten geçersizse çerezler yine temizlenir (R4-X-014).

**Dilara'ya / Beyza'ya notlar**
- `tests/test_openapi_security.py`: çıkışın 403 yanıtı artık belgeli (tek satır beklenti değişikliği).
- Ön yüz: `en.json > apiErrors` altına `override_future_date`, `attendance_recorded` eklendi; `schema.d.ts` yeniden
  üretildi (çıkış 403). Davranış değişikliği yok: doğrulama ekranları ve kayıt 202 akışı aynı. İstenirse
  `/verify-email` onay sayfası e-posta değişiminde hangi hesabın etkileneceğini (maskeli) gösterebilir.
