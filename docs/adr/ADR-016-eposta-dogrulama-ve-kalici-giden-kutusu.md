# ADR-016: E-posta doğrulaması ve kalıcı e-posta giden kutusu

- **Durum:** Kabul edildi (Accepted), 5 Aralık 2026
- **Karar veren:** Meryem Tekeli (backend çekirdek)
- **Yerine geçtiği:** [ADR-011](ADR-011-eposta-commit-sonrasi.md)'in **gönderim** kısmı (süreç içi thread havuzu).
  ADR-011'in asıl kuralı (işlem geri alınırsa posta gitmez) korunur.
- **İlgili:** D-023, D-027 (denetim raporu), M01, FR-38–FR-41, NFR-15/16, KVKK envanteri,
  `app/modules/notifications/outbox.py`, `app/modules/auth/service.py`

## Bağlam

- **D-027:** postalar commit sonrası süreç içi kuyruğa (2 iş parçacığı) veriliyordu. Süreç commit'ten
  sonra kapanırsa (dağıtım, çökme) kuyruktakiler kayboluyordu; parola sıfırlama postası sessizce
  gitmiyor, kullanıcı 60 sn beklemeye takılıyordu. Çok işçide her işçinin kendi kuyruğu vardı.
- **D-023:** kayıt e-posta sahipliğini doğrulamıyordu (başkasının adresiyle hesap açılabiliyordu) ve
  kayıtlı adresi `409 duplicate_user` ile açığa vuruyordu. Parola sıfırlama zaten sabit yanıt veriyordu.

## Karar

### Kalıcı giden kutusu (`email_outbox`, migration 0009)

1. `notify` / `queue_email` postayı oturumun bekleyen listesine koyar. `before_commit` kancası bu
   listeyi `email_outbox` satırlarına çevirir: satırlar iş verisiyle **aynı commit'te** yazılır,
   rollback'te yoktur.
2. Gönderici: uygulama içi `OutboxWorker` (commit sonrası `wake` ile hemen, ayrıca
   `EMAIL_OUTBOX_POLL_SECONDS` aralıkla) ya da `EMAIL_OUTBOX_POLL_SECONDS=0` iken cron ile
   `python -m cli.send_emails`.
3. Sahiplenme: PostgreSQL'de `SELECT ... FOR UPDATE SKIP LOCKED` ile aday seçimi + koşullu
   `UPDATE ... WHERE status='pending' AND next_attempt_at<=now OR (status='sending' AND lease_until<now)`;
   SQLite'ta yalnız koşullu UPDATE. Her iki veritabanında aynı posta tek göndericiye düşer.
   Sahiplik commit edilir, SMTP işlem DIŞINDA beklenir (kilit/bağlantı tutulmaz).
4. Hata: üstel geri çekilme (`EMAIL_RETRY_BASE_SECONDS` × 2^(deneme-1), en çok 1 saat), en çok
   `EMAIL_SEND_ATTEMPTS` deneme, sonra `failed` + hata günlüğü. Kayda yalnız hata türü/SMTP kodu
   yazılır (alıcı adresi yazılmaz).
5. Çöken gönderici: `sending` kaydı `EMAIL_OUTBOX_LEASE_SECONDS` sonra yeniden alınır. Teslim
   **en az bir kez**dir: posta kaybolmaz, nadir durumda iki kez gidebilir (sınır aşağıda, r6).
6. KVKK: gönderilen ya da kalıcı başarısız kaydın gövdesi hemen boşaltılır; kayıt
   `EMAIL_OUTBOX_RETENTION_DAYS` (7) sonra günlük temizlikte silinir. Bekleyen kayıt silinmez.
7. `EMAIL_BACKEND=memory` (yalnız testler) teslimi commit anında yapar (satır `sent` yazılır),
   testler deterministik kalır. `console` (geliştirme) ve `smtp` gönderici üzerinden gider.
8. Geri alma (0009 downgrade) gönderilmemiş posta varsa reddedilir.

### E-posta doğrulaması (`EMAIL_VERIFICATION_REQUIRED`, migration 0010)

- Ayar kapalıyken (geliştirme/demo varsayılanı) sözleşme değişmez: kayıt `201` ve hemen giriş,
  çakışmada `409 duplicate_user`, profil e-postası anında değişir. **Seçim:** bu modda 409
  kaldırılmadı; adres sahipliği doğrulanmadan "her durumda aynı yanıt" verilirse var olan adresle
  kayıt olan meşru kullanıcı neden giriş yapamadığını anlayamaz ve ön yüz kayıt sonrası girişi
  bozulurdu. Sızıntının gerçek çözümü doğrulamadır; üretimde açılması önerilir (kapalıysa açılış
  uyarısı yazılır). Kayıt uç noktası hız sınırlıdır.
- Açıkken kayıt **her durumda** `202 {status: "verification_sent", message}` döner ve her dal aynı
  bcrypt maliyetini öder. Adres kayıtlıysa sahibine (15 dk'da bir) "kayıt denemesi / parolanı mı
  unuttun" postası gider; öğrenci numarası kayıtlıysa posta sahibine açıklama gider (anonim
  saldırgana sızmaz); yeni hesaba doğrulama bağlantısı gider.
- Doğrulama jetonu parola sıfırlama jetonuyla aynı özelliklerde: `secrets.token_urlsafe(32)`,
  yalnız SHA-256 özeti, tek kullanım (koşullu UPDATE), süre (`EMAIL_VERIFICATION_MINUTES`),
  yeniden göndermede 60 sn bekleme; yenisi eskileri geçersiz kılar.
- **Doğrulanmamış hesap giriş yapamaz** (seçilen yol, "sınırlı erişim" yerine): sınırlı erişim
  her uca ayrı yetki kuralı ve sızıntı yüzeyi demekti; tam engel en basit ve en güvenlisidir.
  Doğru parolada `403 email_not_verified`, yanlış parolada her zamanki `401`: hesabın varlığı ya da
  doğrulama durumu yalnız parolayı bilen kişiye görünür.
- Uçlar: `POST /auth/verify-email/confirm {token}`, `POST /auth/verify-email/resend {email}`
  (sabit `202`, hız sınırı). Ön yüzde jeton sayfa açılışında değil düğmeyle gönderilir (bağlantı
  önizleyicileri jetonu tüketmesin).
- Profil e-posta değişimi (mevcut parola zaten gerekli): yeni adres `pending_email` olur, eski adres
  ve oturumlar onaya kadar geçerlidir; eski adrese "değişiklik istendi" postası gider. Onayda adres
  değişir, `token_version` artar (tüm oturumlar düşer; eski davranışla tutarlı), eski adrese maskeli
  bilgi gider, bekleyen sıfırlama/doğrulama bağlantıları ölür. Mevcut adresi yeniden göndermek
  bekleyen değişimi iptal eder. Onay anında adres başka hesaba geçmişse `409 duplicate_email`.
- Parola sıfırlama da adresi doğrular: başkasının adresiyle açılmış doğrulanmamış hesap, gerçek
  sahibinin sıfırladığı parolaya geçer (ön-ele geçirme önlemi).
- Kayıt dışı yollar (admin, kulüp yöneticisi, seed, `create_admin`) hesabı doğrulanmış açar
  (sütun varsayılanı). Migration mevcut tüm kullanıcıları doğrulanmış sayar
  (`email_verified_at = created_at`). Doğrulanmamış kayıt `UNVERIFIED_ACCOUNT_DAYS` (7) sonra
  silinir. Kayıp doğuracak geri alma (doğrulanmamış hesap, bekleyen değişim, canlı jeton) reddedilir.

## r6 eki (5 Aralık 2026, `fix/meryem-guvenlik-r6`, 10-dusman-r4 bulguları)

**Giden kutusu (R4-X-005, R4-X-008)**
- Sahiplik süresi **posta başına**dır. Parti (`BATCH_SIZE` 20) tek seferde sahiplenilir, ama her postadan hemen önce
  koşullu `renew_lease` (yalnız `claimed_by = bu gönderici` ve `status='sending'` ise süre yenilenir, deneme sayılır)
  çalışır; sonuç (`sent/pending/failed`) da aynı koşulla yazılır. Partinin sonundaki posta yavaş SMTP yüzünden başka
  göndericiye geçtiyse bu gönderici onu atlar (`lost` sayacı), `sent` saymaz. Deneme sayısı gerçek gönderimden önce
  artar: sırası gelmeden başka göndericiye geçen posta deneme harcamaz.
- **Kalan sınır (en az bir kez):** SMTP sunucusu postayı kabul ettikten SONRA ama sonuç yazılmadan ÖNCE çöken
  gönderici, ya da tek bir gönderimi `EMAIL_OUTBOX_LEASE_SECONDS`'ı aşan (`SMTP_TIMEOUT_SECONDS` her ağ işlemi
  içindir, toplam süreyi sınırlamaz; ayar doğrulaması LEASE ≥ 4 × TIMEOUT ister) gönderici varsa posta süre dolunca
  bir kez daha gönderilir. Her posta her denemede aynı `Message-ID`'yi (`<outbox-<id>.<özet>@alan>`) taşır; alıcı
  sunucular/istemciler yineleneni bununla ayırt edebilir. Tam "tam bir kez" SMTP ile mümkün değildir.
- Postalar artık ORM satırı olarak oturuma eklenir (`enqueue` → `db.add`). SAVEPOINT geri alınınca SQLAlchemy o
  SAVEPOINT'te eklenen satırları oturumdan atar: geri alınan SAVEPOINT'in postası gitmez (ADR-011'in SAVEPOINT hâli),
  bırakılan SAVEPOINT'in postası dış commit'le yazılır.

**Hesap işleri: zamanlama ile hesap varlığı (R4-X-006)**
- `POST /auth/password-reset/request`, `POST /auth/verify-email/resend` ve doğrulama açıkken `POST /auth/register`
  istekte yalnız **sabit iş** yapar: (kayıtta bcrypt +) giden kutusuna tek bir `job:<ad>` satırı + commit. Hesap
  araması, hesap açma, jeton üretimi ve postalar göndericide, işin kendi işleminde yapılır. İşin etkileri ve
  "işlendi" sonucu tek işlemde, sahiplik koşuluyla yazılır: bir iş en çok bir kez etkili olur (iki gönderici aynı işi
  alsa bile). İş gövdesi işlenince boşaltılır (kayıtta ad/öğrenci no/parola özeti saniyeler içinde silinir).
- Sonuç: yanıt süresi hesabın var olup olmamasına bağlı değildir (ölçüm: rapor 11, AUC ≈ 0,5). Kalan yan kanal:
  aynı süreçte arka planda işlenen işin (var olan hesapta biraz daha uzun) CPU/DB payı, hemen ardından gelen başka bir
  isteği etkileyebilir; ölçümde ayırt edilemedi. `EMAIL_OUTBOX_POLL_SECONDS=0` iken işler cron'u bekler (kayıt
  postası en geç bir cron aralığı gecikir).
- `EMAIL_BACKEND=memory` (testler) işleri istek içinde, commit'ten hemen sonra işler (`outbox.kick`).

**Tek canlı jeton, bekleme süresi yarışı (R4-X-007)**
- İşler adres kilidi altında denetle-yaz yapar (`lock_account_scope`: PostgreSQL'de adres başına advisory kilit,
  SQLite'ta işlemin ilk ifadesi olan yazma ile yazıcı kilidi). `_issue_verification` ayrıca kullanıcı satırını yazma
  kilidiyle alır (profil e-posta değişimi yolu). Aynı anda tek canlı doğrulama jetonu; parola sıfırlamada da yeni
  bağlantı öncekileri geçersiz kılar (önceden birden çok canlı sıfırlama bağlantısı olabiliyordu). Bekleme
  süreleri içinde fazladan posta yok.

**Doğrulanmamış hesap temizliği (R4-X-001..003, R4-X-012)**
- Yalnız `EMAIL_VERIFICATION_REQUIRED=true` iken çalışır. Ayar kapalıyken doğrulanmamış hesap giriş yapabildiği için
  "doğrulanmamış" artık "kullanılmamış" demek değildir.
- **true → false geçişi:** ayar kapalıyken başarılı giriş yapan hesap girişte doğrulanmış işaretlenir (kişi parolayı
  biliyor ve hesabı kullanıyor). Ayar yeniden açılınca bu hesaplar girişe açık kalır ve temizliğe girmez. Kapalıyken
  hiç giriş yapmamış hesap doğrulanmamış kalır: ayar yeniden açılırsa doğrulama bağlantısı ister (yeniden gönder) ve
  hiçbir verisi yoksa 7 gün kuralına girer.
- Silinecek hesap: doğrulanmamış, etkin, öğrenci rolünde, bekleyen değişimi yok, `UNVERIFIED_ACCOUNT_DAYS` önce açılmış,
  canlı doğrulama/sıfırlama bağlantısı yok, audit'te hedef değil ve hesaba ya da öğrenci profiline yabancı anahtarla
  bağlı **hiçbir** satırı yok (yalnız profil, tercih, bildirim ve jetonlar CASCADE ile gider). Bağlı tablolar meta
  veriden bulunur: ileride eklenen tablo varsayılan olarak silmeyi engeller.
- Koşullar silme ifadesinin kendisinde yeniden denetlenir (aday listesi sonrası doğrulanan/veri üreten hesap
  silinmez). PostgreSQL: satır koşullarla `FOR UPDATE SKIP LOCKED` kilitlenir (kayıt/mesaj/onay yolları kullanıcı
  satırını kilitler); SQLite: ilk yazma yazıcı kilidini alır, koşullu DELETE tek ifadedir. Her hesap kendi işleminde.
- KVKK savunması: silmeden önce hesap kapatmadaki mesaj anonimleştirmesi çalışır; bir mesaja bile dokunursa silme
  yapılmaz ve işlem geri alınır. Adı/içeriği açık mesaj bırakan silme hiçbir koşulda olmaz.
- Migration 0012: `users.email_verified_at` veritabanı varsayılanı (PostgreSQL `SET DEFAULT`, SQLite'ta INSERT
  tetikleyicisi). Ham SQL ile eklenen hesap doğrulanmış sayılır. Sınır: SQLite tetikleyicisi açıkça NULL yazılan
  eklemeyi de doğrulanmış yapar (kayıt akışı satırı ekledikten SONRA NULL yazdığı için etkilenmez).

**E-posta değişimi postası (R4-X-011):** yeni adrese giden posta kayıt postasıyla karıştırılamaz ("VAR OLAN bir
hesabın adresini bu adres yapma isteği", hesabın maskeli mevcut adresi, "kayıt postası DEĞİLDİR", "siz istemediyseniz
AÇMAYIN"); eski adrese ayrı bilgilendirme ("adresiniz değiştiriliyor; siz değilseniz değişikliği iptal edin, parolanızı
değiştirin") gider. Kayıt postası da "bu adresle YENİ bir hesap açıldı" der.

**Migration işlemi (R4-X-009):** `env.py` tüm adımları tek işlemde koşar (`transaction_per_migration=False`); SQLite'ta
pysqlite'ın örtük işlem yönetimi kapatılıp BEGIN açıkça gönderilir (işlemsel DDL). Geri almada çalışacak adımların
`downgrade_blockers(bind)` denetimleri ilk DDL'den önce çağrılır. Reddedilen geri alma şemaya dokunmaz. İstisna: 0005
SQLite'ta tabloyu kendi işleminde yeniden kurar (`autocommit_block`), o adım kendi başına atomiktir.

## Sonuçlar

- (+) Sıfırlama/doğrulama postaları yeniden başlatmada kaybolmaz; çok işçide tek gönderim.
- (+) Doğrulama açıkken kayıt, giriş ve yeniden gönderme hesap varlığını sızdırmaz.
- (−) Bekleyen postanın gövdesi (sıfırlama/doğrulama bağlantısı dahil) gönderilene kadar
  veritabanında açık metindir; veritabanını okuyabilen biri bu kısa pencerede bağlantıyı
  kullanabilir. Jetonun kendisi `*_tokens` tablolarında yalnız özet olarak durur.
- (−) En az bir kez teslim: SMTP kabul ettikten sonra, sonucu yazmadan çöken (ya da tek gönderimi sahiplik
  süresini aşan) gönderici aynı postayı bir kez daha gönderebilir; ileti aynı `Message-ID`'yi taşır (r6).
- (−) Hesap işleri arka planda işlendiği için kayıt/sıfırlama postası göndericinin hızına bağlıdır; uygulama içi
  gönderici kapalıysa cron aralığı kadar gecikir (r6).
- (−) Uygulama içi gönderici kapatılırsa (`EMAIL_OUTBOX_POLL_SECONDS=0`) cron zorunludur.
