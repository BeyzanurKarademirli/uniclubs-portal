# Backend notları (Meryem'in kısmı)

Bu dosya dokümandaki (UniClubs Portal Proje Dokümantasyonu v1.1) tasarımdan **sapmaları**, ekip arkadaşlarına
**devir noktalarını** ve **bilinen sınırları** listeler. Mimari kararlar: `docs/adr/`.

## Tamamlanan modüller
M01–M12 (M13 hariç), M14, M16, M17, M20, M24, M27, M28 + M25'in brute-force/audit kısmı (audit log görüntüleme dahil).
Dilara'da kalan: M13 mesajlaşma, M15 sohbet, M18 takvim/.ics, M19 galeri butonu (alan hazır), M21 analitik,
M22 rozet, M23 dışa aktarma, M25 kotalarının M13/M15 uç noktalarına bağlanması.

## Katmanlar (ADR-005)
Her modül `router → service → repository`. Router yalnızca HTTP (doğrulama, yanıt şekli), service iş kuralları
ve işlem sınırı (commit/rollback), repository yalnızca sorgular. Servis ve router'larda doğrudan sorgu yoktur.
Liste uç noktaları ortak `app/core/pagination.py` (`page`, `size` ≤ 100; yanıt `{items, total, page, size}`) kullanır.

## Dokümandan sapmalar / ek kararlar
- **ADR-011** (ADR-007'nin yerine geçti): e-posta `BackgroundTasks` yerine `after_commit` kancası + küçük thread
  havuzu ile gönderilir. Rollback'te gitmez; CLI ve arka plan işinde de çalışır.
- **ADR-012**: etkinlik durumu her okumada saatten hesaplanır (`events.starts_at/ends_at`, migration 0003);
  **GET istekleri hiçbir şey yazmaz** (§4). Zamana bağlı yazmalar `app/jobs.py` bakım işinde:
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
- **Dilara / M13**: yanıt bildirimi için `notify(db, user_id, "message_reply", ...)` hazır tip. Mesaj saklama (1 yıl)
  `python -m cli.prune_notifications --all` içinde.
- **Dilara / M22 rozet**: yoklama kapanışı (`attendance.service.close_attendance` / `manual_mark` ve bakım işi
  `app/jobs.run_maintenance`), puanlama (`ratings.service.rate`) ve ekip kabulü (`teams.service.decide`) sonrası
  çağrılacak yerler.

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
python -m cli.export_openapi          # openapi.json'u yeniden üretir (--check: CI kontrolü)
```

## Testler
- `pytest` (SQLite). Eşzamanlılık testleri (`-m concurrency`) `TEST_POSTGRES_URL` tanımlıysa PostgreSQL'de koşar;
  CI'da `backend-postgres` işi bunu yapar (doküman §16 adım 3).
- `tests/test_query_counts.py`: liste uç noktalarının sorgu sayısı kayıt sayısından bağımsız (NFR-06).
- `tests/test_doc_compliance.py`: bu dosyadaki sapma/karar maddelerinin testleri.

## Bilinen sınırlar
- **Swagger**: `/docs` → Authorize (kullanıcı adı = e-posta). `POST /auth/token` yalnızca geliştirmede açıktır, ENV=production'da 404. Bearer başlığı CSRF'ye tabi değildir; tarayıcı uygulaması çerez + `X-CSRF-Token` kullanır (ADR-009).
- `requirements.txt` doğrudan bağımlılıkları tam sürümle sabitler; dolaylı bağımlılıklar `pip-audit` ile CI'da denetlenir
  (platforma özgü paketler — ör. Windows'ta olmayan `uvloop` — yüzünden tam kilit dosyası tutulmadı).
- SQLite tek yazıcı; yoğun yazmada PostgreSQL'e geçiş: `pip install "psycopg[binary]"` ve
  `DATABASE_URL=postgresql+psycopg://...` (sürücü geliştirme bağımlılıklarında zaten var).
- Yük testi (Locust) ve ölçülmüş performans değerleri yapılmadı (doküman bölüm 25'te "ölçülecek"; Dilara'nın 6. hafta işi).
- Hesap silme: kişisel veri anonimleşir; yönetici/admin hesapları bu uç noktadan silinemez
  (yönetici önce `PATCH /clubs/{id}/manager` ile devredilir).
