# Backend notları (Meryem'in kısmı)

Bu dosya dokümandaki (UniClubs Portal Proje Dokümantasyonu v1.1) tasarımdan **sapmaları**, ekip arkadaşlarına
**devir noktalarını** ve **bilinen sınırları** listeler. Mimari kararlar: `docs/adr/`.

## Tamamlanan modüller
M01–M12 (M13 hariç), M14, M16, M17, M20, M24, M27, M28 + M25'in brute-force/audit kısmı (audit log görüntüleme dahil).
Dilara'da kalan: M13 mesajlaşma, M15 sohbet, M18 takvim/.ics, M19 galeri butonu (alan hazır), M21 analitik,
M22 rozet, M23 dışa aktarma, M25 hız sınırı (slowapi).

## Katmanlar (ADR-005)
Her modül `router → service → repository`. Router yalnızca HTTP (doğrulama, yanıt şekli), service iş kuralları
ve işlem sınırı (commit/rollback), repository yalnızca sorgular. Servis ve router'larda doğrudan sorgu yoktur.
Liste uç noktaları ortak `app/core/pagination.py` (`page` ≤ 100000, `size` ≤ 100; denetim günlüğü uç noktası istisna: `size` ≤ 200; yanıt `{items, total, page, size}`) kullanır.

## Dokümandan sapmalar / ek kararlar
- **ADR-011** (ADR-007'nin yerine geçti): e-posta `BackgroundTasks` yerine `after_commit` kancası + küçük thread
  havuzu ile gönderilir. Rollback'te gitmez; CLI ve arka plan işinde de çalışır.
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
- **Dilara / M13**: yanıt bildirimi için `notify(db, user_id, "message_reply", ...)` hazır tip. Mesaj saklama (1 yıl)
  `python -m cli.prune_notifications --all` içinde.
- **Dilara / M22 rozet**: yoklama kapanışı (`attendance.service.close_attendance` / `manual_mark` ve bakım işi
  `app/jobs.run_maintenance`), puanlama (`ratings.service.rate`) ve ekip kabulü (`teams.service.decide`) sonrası
  çağrılacak yerler.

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
- Yük testi (Locust) ve ölçülmüş performans değerleri yapılmadı (doküman bölüm 25'te "ölçülecek"; Dilara'nın 6. hafta işi).
- Hesap silme: kişisel veri anonimleşir; yönetici/admin hesapları bu uç noktadan silinemez
  (yönetici önce `PATCH /clubs/{id}/manager` ile devredilir).

## fix/backend-hatasiz: davranış değişiklikleri ve bilinçli kararlar
- **Yapılandırma**: `ENV` yalnızca development/production/test. Production'da varsayılan `SECRET_KEY`, https olmayan
  `FRONTEND_URL`/`ALLOWED_ORIGINS` ve `EMAIL_BACKEND=console` açılışı durdurur. Göreli `MEDIA_DIR` ve `.env`
  artık çalışma dizinine değil `backend/` dizinine göre çözülür (cron/CLI nereden başlatılırsa başlatılsın aynı yer).
  `seed` production'da çalışmaz. Yeni ayarlar: `SESSION_MAX_HOURS` (12, mutlak oturum sınırı), `PASSWORD_RESET_MINUTES`,
  `BCRYPT_ROUNDS`, `RATE_LIMIT_*`, `LOGIN_MAX_ATTEMPTS_PER_EMAIL`.
- **Oturum**: JWT'de `tv` (token_version) var; çıkış, parola/e-posta değişimi, sıfırlama ve hesap kapatma kullanıcının
  TÜM oturumlarını düşürür. Çıkış yalnızca geçerli CSRF ile iptal eder. CSRF çerezi erişim çerezi ile birlikte yenilenir.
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
  admin düzenlemesi onayı korur. Katılımcılara `event_updated`, silme/ret'te `event_cancelled` bildirimi gider.
- **Kilit sırası**: kullanıcı -> etkinlik (artan kimlik). Bekleme listesi yükseltmesi kapanmakta olan hesabı atlar.
- **Bilinçli değişmeyenler**: (#36) `is_recruiting=False` iken katılma açık kalır: doküman FR-09 katılımı üye alımına
  bağlamaz. QR yoklama jetonu tek etkinliğe bağlı, 120 sn ömürlü ve öğrenciye bağlı değildir (kabul edilen risk).
  Text sütunlarına uzunluk sınırı konmadı (yalnızca String sütunlar).
