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
   **en az bir kez**dir: posta kaybolmaz, nadir durumda iki kez gidebilir.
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

## Sonuçlar

- (+) Sıfırlama/doğrulama postaları yeniden başlatmada kaybolmaz; çok işçide tek gönderim.
- (+) Doğrulama açıkken kayıt, giriş ve yeniden gönderme hesap varlığını sızdırmaz.
- (−) Bekleyen postanın gövdesi (sıfırlama/doğrulama bağlantısı dahil) gönderilene kadar
  veritabanında açık metindir; veritabanını okuyabilen biri bu kısa pencerede bağlantıyı
  kullanabilir. Jetonun kendisi `*_tokens` tablolarında yalnız özet olarak durur.
- (−) En az bir kez teslim: sahiplik süresi içinde SMTP'yi beklerken çöken gönderici nadiren
  aynı postayı iki kez gönderebilir.
- (−) Uygulama içi gönderici kapatılırsa (`EMAIL_OUTBOX_POLL_SECONDS=0`) cron zorunludur.
